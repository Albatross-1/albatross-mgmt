"""선택한 EC2 한 대에 대한 SSM 및 FIS 실행 조건과 요청을 확인한다."""

from datetime import UTC, datetime
from botocore.exceptions import BotoCoreError, ClientError
from ..aws_clients import aws_client
from ..failover_demo_policy import DOCUMENTS, FIS_APPROVAL_TAG, DemoUnavailable, approved_fis_template
from ..failover_demo_recovery import service_result
from ..failover_demo_routes import DemoConfig
from ..failover_demo_state import DemoRun
from ..inventory import tag
from .contracts import Route


def client(service: str, region: str):
    return aws_client(service, region, demo=True)


def ssm_command(ssm, run: DemoRun, address: str | None = None) -> str:
    parameters = {"Action": ["pause"]}
    if run.workload == "db" and address:
        parameters["Address"] = [address]
    return ssm.send_command(
        InstanceIds=[run.target.id], DocumentName=DOCUMENTS[run.workload], DocumentVersion="1",
        Parameters=parameters, Comment=f"Albatross demo {run.run_id} pause",
        TimeoutSeconds=30, MaxConcurrency="1", MaxErrors="0",
    )["Command"]["CommandId"]


def verify_ssm(ssm, node_id: str):
    managed = ssm.describe_instance_information(Filters=[{"Key": "InstanceIds", "Values": [node_id]}])
    agent = next((node for node in managed.get("InstanceInformationList", [])
                  if (node["InstanceId"], node.get("PingStatus"), node.get("PlatformType"))
                  == (node_id, "Online", "Linux")), None)
    if not agent:
        raise DemoUnavailable("선택한 EC2의 Linux SSM Agent 연결을 확인하세요.")
    version = str(agent.get("AgentVersion", "")).split(".")
    if not all(part.isdecimal() for part in version) or tuple(map(int, version)) < (3, 3, 2746, 0):
        raise DemoUnavailable("고정된 SSM 문서를 실행할 수 있도록 SSM Agent 3.3.2746.0 이상을 준비하세요.")


def selected_fis_template(fis, target_arn: str, *, template_id: str | None = None, vpc_id: str | None = None) -> str:
    matches = []
    node_id = target_arn.rsplit("/", 1)[-1]
    try:
        # A state reference is only an index. Check the live target and stop-only policy again on POST.
        if template_id:
            current = fis.get_experiment_template(id=template_id)["experimentTemplate"]
            tags = current.get("tags", {})
            if (approved_fis_template(current, target_arn)
                    and tags.get("AlbatrossFailoverVpc") == vpc_id
                    and tags.get("AlbatrossFailoverNode") == node_id):
                return template_id
            raise DemoUnavailable("FIS 대상이 다르거나 재기동 예약이 남아 있습니다. 인프라 구성에서 중지 전용 템플릿을 확인하세요.")
        for page in fis.get_paginator("list_experiment_templates").paginate():
            for item in page.get("experimentTemplates", []):
                tags = item.get("tags", {})
                if (tags.get(FIS_APPROVAL_TAG) != "true"
                        or (vpc_id and tags.get("AlbatrossFailoverVpc", vpc_id) != vpc_id)
                        or tags.get("AlbatrossFailoverNode", node_id) != node_id):
                    continue
                try:
                    template = fis.get_experiment_template(id=item["id"])["experimentTemplate"]
                except ClientError as exc:
                    if exc.response.get("Error", {}).get("Code") != "ResourceNotFoundException":
                        raise
                    continue
                if not approved_fis_template(template, target_arn):
                    continue
                matches.append(item["id"])
                if len(matches) > 1:
                    raise DemoUnavailable("이 EC2의 중지 전용 FIS 템플릿이 여러 개입니다. 사용할 템플릿 하나만 승인하세요.")
    except (BotoCoreError, ClientError) as exc:
        if template_id and isinstance(exc, ClientError) and exc.response.get("Error", {}).get("Code") == "ResourceNotFoundException":
            raise DemoUnavailable("이 EC2의 중지 전용 템플릿이 AWS에서 사라졌습니다. 인프라 구성에서 새 계획을 확인하세요.") from None
        raise DemoUnavailable("FIS 템플릿을 조회하지 못했습니다. 이 리전의 FIS 조회 권한과 AWS 연결을 확인하세요.") from None
    if not matches:
        raise DemoUnavailable("이 EC2의 중지 전용 FIS 템플릿이 없습니다. 인프라 구성에서 선택한 스택의 시연 리소스를 확인하세요.")
    return matches[0]


def verify_ec2(ec2, vpc_id: str, route: Route, region: str, *, owner: str | None = None, manual=False) -> str:
    response = ec2.describe_instances(InstanceIds=[route.node.id])
    instances = [(reservation["OwnerId"], node) for reservation in response["Reservations"]
                 for node in reservation["Instances"]]
    if len(instances) != 1:
        raise DemoUnavailable("시연에 등록한 EC2 한 대를 확인할 수 없습니다.")
    (account, node), = instances
    identity = (node["InstanceId"], node.get("VpcId"), node.get("RootDeviceType"))
    if (identity != (route.node.id, vpc_id, "ebs") or node.get("State", {}).get("Name") != "running"
            or tag(node, "aws:autoscaling:groupName")):
        raise DemoUnavailable("EBS를 사용하고 실행 중인 독립 EC2만 중지할 수 있습니다.")
    if manual:
        if tag(node, "AutoRecover") != "false" or tag(node, "AlbatrossManualRecovery") != "true":
            raise DemoUnavailable("서버 수동 복구 설정이 변경됐습니다. 다시 확인하세요.")
    elif (tag(node, "AutoRecover") or "").strip().lower() == "false":
        raise DemoUnavailable("이 EC2는 AutoRecover=false 태그로 자동 복구에서 제외돼 있습니다.")
    if owner is not None and owner != account:
        raise DemoUnavailable("선택한 EC2와 VPC의 AWS 소유 계정이 일치하지 않습니다.")
    partition = route.edge_arn.split(":")[1]
    return f"arn:{partition}:ec2:{region}:{account}:instance/{route.node.id}"


def provider_status(run: DemoRun, region: str, evidence: dict) -> str | None:
    if not run.provider_id:
        return None
    if run.kind == "ec2":
        try:
            return client("fis", region).get_experiment(id=run.provider_id)["experiment"]["state"]["status"]
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "ResourceNotFoundException":
                raise
    else:
        try:
            invocation = client("ssm", region).get_command_invocation(
                CommandId=run.provider_id, InstanceId=run.target.id,
            )
            if run.autonomous and not run.outage_at:
                evidence.update(service_result(invocation, run, datetime.now(UTC)))
            return invocation["Status"]
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "InvocationDoesNotExist":
                raise
    return None


def find_provider_id(run: DemoRun, config: DemoConfig, region: str) -> str | None:
    if run.kind == "ec2" and (template_id := run.fis_template_id or config.template_for(run)):
        experiments = client("fis", region).list_experiments(experimentTemplateId=template_id, maxResults=25)
        return next((item["id"] for item in experiments.get("experiments", [])
                     if item.get("tags", {}).get("AlbatrossDemoRun") == str(run.run_id)), None)
    if run.kind == "service":
        results = client("ssm", region).list_commands(Filters=[
            {"key": "DocumentName", "value": DOCUMENTS[run.workload]},
            {"key": "InvokedAfter", "value": run.started_at.isoformat().replace("+00:00", "Z")},
        ], MaxResults=25)
        return next((item["CommandId"] for item in results.get("Commands", [])
                     if item.get("Comment") == f"Albatross demo {run.run_id} pause"
                     and item.get("InstanceIds") == [run.target.id]), None)
    return None
