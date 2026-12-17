"""선택한 EC2 한 대에 대한 SSM 및 FIS 실행 조건과 요청을 확인한다."""  # AWS 장애 시연 모듈의 책임을 문서화한다

from datetime import UTC, datetime  # datetime에서 UTC, datetime를 가져온다
from botocore.exceptions import BotoCoreError, ClientError  # botocore.exceptions에서 BotoCoreError, ClientError을 가져온다
from ..aws_clients import aws_client  # aws_clients에서 aws_client을 가져온다
from ..failover_demo_policy import DOCUMENTS, FIS_APPROVAL_TAG, DemoUnavailable, approved_fis_template  # failover_demo_policy에서 DOCUMENTS 등 4개 이름을 가져온다
from ..failover_demo_recovery import service_result  # failover_demo_recovery에서 service_result을 가져온다
from ..failover_demo_routes import DemoConfig  # failover_demo_routes에서 DemoConfig을 가져온다
from ..failover_demo_state import DemoRun  # failover_demo_state에서 DemoRun을 가져온다
from ..inventory import tag  # inventory에서 tag을 가져온다
from .contracts import Route  # contracts에서 Route를 가져온다


def client(service: str, region: str):  # AWS 장애 시연에서 지정한 AWS 서비스와 리전에 맞는 클라이언트를 얻는다
    return aws_client(service, region, demo=True)  # aws_client 호출 결과를 반환한다


def ssm_command(ssm, run: DemoRun, address: str | None = None) -> str:  # AWS 장애 시연의 ssm_command 결과를 str 형식으로 반환한다
    parameters = {"Action": ["pause"]}  # AWS 장애 시연의 parameters을 정한다
    if run.workload == "db" and address:  # run.workload 값이 비교 기준과 일치하는지 확인한다
        parameters["Address"] = [address]  # parameters에 키별 값을 기록한다
    return ssm.send_command(  # send_command 호출 결과를 반환한다
        InstanceIds=[run.target.id], DocumentName=DOCUMENTS[run.workload], DocumentVersion="1",  # AWS 장애 시연의 인스턴스 ID 목록을 정한다
        Parameters=parameters, Comment=f"Albatross demo {run.run_id} pause",  # AWS 장애 시연의 Parameters을 정한다
        TimeoutSeconds=30, MaxConcurrency="1", MaxErrors="0",  # AWS 장애 시연의 제한 시간 초를 정한다
    )["Command"]["CommandId"]  # 명령을 ssm_command 처리에 사용한다


def verify_ssm(ssm, node_id: str):  # AWS 장애 시연에서 verify_ssm을 호출할 때 필요한 입력과 처리 순서를 정의한다
    managed = ssm.describe_instance_information(Filters=[{"Key": "InstanceIds", "Values": [node_id]}])  # describe_instance_information 호출 결과를 관리 대상 값으로 사용한다
    agent = next((node for node in managed.get("InstanceInformationList", [])  # InstanceInformationList 항목을 읽어 agent 값으로 사용한다
                  if (node["InstanceId"], node.get("PingStatus"), node.get("PlatformType"))  # 인스턴스 ID 조건에 따라 AWS 장애 시연 처리를 나눈다
                  == (node_id, "Online", "Linux")), None)  # 노드 ID를 verify_ssm 처리에 사용한다
    if not agent:  # agent 조건이 성립하지 않는 경우를 처리한다
        raise DemoUnavailable("선택한 EC2의 Linux SSM Agent 연결을 확인하세요.")  # AWS 장애 시연에서 DemoUnavailable를 호출부에 전달한다
    version = str(agent.get("AgentVersion", "")).split(".")  # AgentVersion 항목을 읽어 버전 값으로 사용한다
    if not all(part.isdecimal() for part in version) or tuple(map(int, version)) < (3, 3, 2746, 0):  # AWS 장애 시연에서 조건을 어긴 항목이 있는지 확인한다
        raise DemoUnavailable("고정된 SSM 문서를 실행할 수 있도록 SSM Agent 3.3.2746.0 이상을 준비하세요.")  # AWS 장애 시연에서 DemoUnavailable를 호출부에 전달한다


def selected_fis_template(fis, target_arn: str, *, template_id: str | None = None, vpc_id: str | None = None) -> str:  # 선택한 한 대만 중지할 수 있는 FIS 템플릿을 찾는다
    matches = []  # matches 항목을 모을 빈 공간을 준비한다
    node_id = target_arn.rsplit("/", 1)[-1]  # rsplit 호출 결과를 노드 ID 값으로 사용한다
    try:  # AWS 장애 시연 작업 중 발생할 예외를 이 범위에서 처리한다
        # A state reference is only an index. Check the live target and stop-only policy again on POST.
        if template_id:  # 템플릿 ID 조건에 따라 AWS 장애 시연 처리를 나눈다
            current = fis.get_experiment_template(id=template_id)["experimentTemplate"]  # get_experiment_template 호출 결과를 현재 값으로 사용한다
            tags = current.get("tags", {})  # 태그 목록을 읽고 키가 없을 때의 처리를 정한다
            if (approved_fis_template(current, target_arn)  # approved_fis_template 조건에 따라 AWS 장애 시연 처리를 나눈다
                    and tags.get("AlbatrossFailoverVpc") == vpc_id  # AlbatrossFailoverVpc 조건도 함께 만족해야 한다
                    and tags.get("AlbatrossFailoverNode") == node_id):  # AlbatrossFailoverNode 조건도 함께 만족해야 한다
                return template_id  # 템플릿 ID를 호출부에 반환한다
            raise DemoUnavailable("FIS 대상이 다르거나 재기동 예약이 남아 있습니다. 인프라 구성에서 중지 전용 템플릿을 확인하세요.")  # AWS 장애 시연에서 DemoUnavailable를 호출부에 전달한다
        for page in fis.get_paginator("list_experiment_templates").paginate():  # AWS 장애 시연에서 페이지를 하나씩 처리한다
            for item in page.get("experimentTemplates", []):  # AWS 장애 시연에서 항목을 하나씩 처리한다
                tags = item.get("tags", {})  # 태그 목록을 읽고 키가 없을 때의 처리를 정한다
                if (tags.get(FIS_APPROVAL_TAG) != "true"  # true 값이 비교 기준과 일치하는지 확인한다
                        or (vpc_id and tags.get("AlbatrossFailoverVpc", vpc_id) != vpc_id)  # 앞 조건이 거짓이면 이 조건도 검사한다
                        or tags.get("AlbatrossFailoverNode", node_id) != node_id):  # 앞 조건이 거짓이면 이 조건도 검사한다
                    continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                try:  # AWS 장애 시연 작업 중 발생할 예외를 이 범위에서 처리한다
                    template = fis.get_experiment_template(id=item["id"])["experimentTemplate"]  # get_experiment_template 호출 결과를 템플릿 값으로 사용한다
                except ClientError as exc:  # AWS 장애 시연에서 ClientError을 받아 처리한다
                    if exc.response.get("Error", {}).get("Code") != "ResourceNotFoundException":  # 오류 값이 비교 기준과 일치하는지 확인한다
                        raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
                    continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                if not approved_fis_template(template, target_arn):  # approved_fis_template 조건이 성립하지 않는 경우를 처리한다
                    continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                matches.append(item["id"])  # matches에 항목을 추가한다
                if len(matches) > 1:  # AWS 장애 시연에서 항목 수가 허용 범위에 있는지 확인한다
                    raise DemoUnavailable("이 EC2의 중지 전용 FIS 템플릿이 여러 개입니다. 사용할 템플릿 하나만 승인하세요.")  # AWS 장애 시연에서 DemoUnavailable를 호출부에 전달한다
    except (BotoCoreError, ClientError) as exc:  # AWS 장애 시연에서 BotoCoreError, ClientError을 받아 처리한다
        if template_id and isinstance(exc, ClientError) and exc.response.get("Error", {}).get("Code") == "ResourceNotFoundException":  # AWS 장애 시연 값의 자료형을 검사한다
            raise DemoUnavailable("이 EC2의 중지 전용 템플릿이 AWS에서 사라졌습니다. 인프라 구성에서 새 계획을 확인하세요.") from None  # AWS 장애 시연의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
        raise DemoUnavailable("FIS 템플릿을 조회하지 못했습니다. 이 리전의 FIS 조회 권한과 AWS 연결을 확인하세요.") from None  # AWS 장애 시연의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    if not matches:  # matches 조건이 성립하지 않는 경우를 처리한다
        raise DemoUnavailable("이 EC2의 중지 전용 FIS 템플릿이 없습니다. 인프라 구성에서 선택한 스택의 시연 리소스를 확인하세요.")  # AWS 장애 시연에서 DemoUnavailable를 호출부에 전달한다
    return matches[0]  # AWS 장애 시연 처리 결과를 호출부에 반환한다


def verify_ec2(ec2, vpc_id: str, route: Route, region: str, *, owner: str | None = None, manual=False) -> str:  # AWS 장애 시연에서 verify_ec2를 호출할 때 필요한 입력과 처리 순서를 정의한다
    response = ec2.describe_instances(InstanceIds=[route.node.id])  # describe_instances 호출 결과를 응답 값으로 사용한다
    instances = [(reservation["OwnerId"], node) for reservation in response["Reservations"]  # 인스턴스 목록 값을 결정할 조건을 비교한다
                 for node in reservation["Instances"]]  # AWS 장애 시연에서 노드를 하나씩 처리한다
    if len(instances) != 1:  # AWS 장애 시연에서 항목 수가 허용 범위에 있는지 확인한다
        raise DemoUnavailable("시연에 등록한 EC2 한 대를 확인할 수 없습니다.")  # AWS 장애 시연에서 DemoUnavailable를 호출부에 전달한다
    (account, node), = instances  # 계정을 verify_ec2 처리에 사용한다
    identity = (node["InstanceId"], node.get("VpcId"), node.get("RootDeviceType"))  # 인스턴스 ID 항목을 읽어 식별 정보 값으로 사용한다
    if (identity != (route.node.id, vpc_id, "ebs") or node.get("State", {}).get("Name") != "running"  # AWS 장애 시연의 VPC 식별자 조건을 검사한다
            or tag(node, "aws:autoscaling:groupName")):  # 앞 조건이 거짓이면 이 조건도 검사한다
        raise DemoUnavailable("EBS를 사용하고 실행 중인 독립 EC2만 중지할 수 있습니다.")  # AWS 장애 시연에서 DemoUnavailable를 호출부에 전달한다
    if manual:  # 수동 조건에 따라 AWS 장애 시연 처리를 나눈다
        if tag(node, "AutoRecover") != "false" or tag(node, "AlbatrossManualRecovery") != "true":  # 태그 값이 비교 기준과 일치하는지 확인한다
            raise DemoUnavailable("서버 수동 복구 설정이 변경됐습니다. 다시 확인하세요.")  # AWS 장애 시연에서 DemoUnavailable를 호출부에 전달한다
    elif (tag(node, "AutoRecover") or "").strip().lower() == "false":  # 태그 값이 비교 기준과 일치하는지 확인한다
        raise DemoUnavailable("이 EC2는 AutoRecover=false 태그로 자동 복구에서 제외돼 있습니다.")  # AWS 장애 시연에서 DemoUnavailable를 호출부에 전달한다
    if owner is not None and owner != account:  # 소유자 값이 있는지 확인한다
        raise DemoUnavailable("선택한 EC2와 VPC의 AWS 소유 계정이 일치하지 않습니다.")  # AWS 장애 시연에서 DemoUnavailable를 호출부에 전달한다
    partition = route.edge_arn.split(":")[1]  # split 호출 결과를 partition 값으로 사용한다
    return f"arn:{partition}:ec2:{region}:{account}:instance/{route.node.id}"  # AWS 장애 시연 처리 결과를 호출부에 반환한다


def provider_status(run: DemoRun, region: str, evidence: dict) -> str | None:  # AWS 장애 시연의 provider_status 결과를 str | None 형식으로 반환한다
    if not run.provider_id:  # run.provider_id 조건이 성립하지 않는 경우를 처리한다
        return None  # AWS 장애 시연 결과가 없음을 반환한다
    if run.kind == "ec2":  # run.kind 값이 비교 기준과 일치하는지 확인한다
        try:  # AWS 장애 시연 작업 중 발생할 예외를 이 범위에서 처리한다
            return client("fis", region).get_experiment(id=run.provider_id)["experiment"]["state"]["status"]  # client 호출 결과를 반환한다
        except ClientError as exc:  # AWS 장애 시연에서 ClientError을 받아 처리한다
            if exc.response["Error"]["Code"] != "ResourceNotFoundException":  # 오류 값이 비교 기준과 일치하는지 확인한다
                raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
    else:  # AWS 장애 시연에서 앞 조건에 해당하지 않는 경우를 처리한다
        try:  # AWS 장애 시연 작업 중 발생할 예외를 이 범위에서 처리한다
            invocation = client("ssm", region).get_command_invocation(  # client 호출 결과를 invocation 값으로 사용한다
                CommandId=run.provider_id, InstanceId=run.target.id,  # AWS 장애 시연의 명령 ID를 정한다
            )  # provider_status의 인수 구성을 마친다
            if run.autonomous and not run.outage_at:  # run.autonomous 조건이 성립하지 않는 경우를 처리한다
                evidence.update(service_result(invocation, run, datetime.now(UTC)))  # 판정 근거를 갱신한다
            return invocation["Status"]  # AWS 장애 시연 처리 결과를 호출부에 반환한다
        except ClientError as exc:  # AWS 장애 시연에서 ClientError을 받아 처리한다
            if exc.response["Error"]["Code"] != "InvocationDoesNotExist":  # 오류 값이 비교 기준과 일치하는지 확인한다
                raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
    return None  # AWS 장애 시연 결과가 없음을 반환한다


def find_provider_id(run: DemoRun, config: DemoConfig, region: str) -> str | None:  # AWS 장애 시연에서 provider_id를 찾는다
    if run.kind == "ec2" and (template_id := run.fis_template_id or config.template_for(run)):  # run.kind 값이 비교 기준과 일치하는지 확인한다
        experiments = client("fis", region).list_experiments(experimentTemplateId=template_id, maxResults=25)  # client 호출 결과를 experiments 값으로 사용한다
        return next((item["id"] for item in experiments.get("experiments", [])  # next 호출 결과를 반환한다
                     if item.get("tags", {}).get("AlbatrossDemoRun") == str(run.run_id)), None)  # 태그 목록 값이 비교 기준과 일치하는지 확인한다
    if run.kind == "service":  # run.kind 값이 비교 기준과 일치하는지 확인한다
        results = client("ssm", region).list_commands(Filters=[  # client 호출 결과를 결과 목록 값으로 사용한다
            {"key": "DocumentName", "value": DOCUMENTS[run.workload]},  # 키를 find_provider_id 처리에 사용한다
            {"key": "InvokedAfter", "value": run.started_at.isoformat().replace("+00:00", "Z")},  # 키를 find_provider_id 처리에 사용한다
        ], MaxResults=25)  # 최대 결과 목록을 find_provider_id 처리에 사용한다
        return next((item["CommandId"] for item in results.get("Commands", [])  # next 호출 결과를 반환한다
                     if item.get("Comment") == f"Albatross demo {run.run_id} pause"  # Comment 값이 비교 기준과 일치하는지 확인한다
                     and item.get("InstanceIds") == [run.target.id]), None)  # 인스턴스 ID 목록 조건도 함께 만족해야 한다
    return None  # AWS 장애 시연 결과가 없음을 반환한다
