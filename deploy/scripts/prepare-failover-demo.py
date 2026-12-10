"""Prepare AWS recovery resources for one registered Terraform VPC without calling them."""

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from time import sleep

from compose_settings import ops_path, read

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "api"))
from app.failover_demo_policy import (  # noqa: E402
    DB_ROLES, DOCUMENTS, FIS_APPROVAL_TAG, PROXY_DOCUMENT,
    DemoUnavailable, approved_fis_template, managed_instance_ids, matches_document,
)
from app.stack_state import matches_vpc, owned_scope, read_state, web_rows, web_state_root  # noqa: E402

ASSET = REPO / "deploy/failover-demo"
DOCUMENT_FILES = {
    DOCUMENTS["web"]: "ssm-document.json",
    DOCUMENTS["api"]: "api-ssm-document.json",
    DOCUMENTS["db"]: "db-ssm-document.json",
    PROXY_DOCUMENT: "api-proxy-ssm-document.json",
}
ROLE_PATH = "/albatross/failover/"
POLICY_NAME = "AlbatrossFailoverRecovery"
VERSION = "2012-10-17"
MANAGED_TAG = "AlbatrossFailoverManaged"
VPC_TAG = "AlbatrossFailoverVpc"


class AwsError(DemoUnavailable):
    def __init__(self, operation: str, code: str):
        self.code = code
        super().__init__(f"AWS {operation} 실패 ({code}). 관리용 AWS 프로필과 작업 권한을 확인하세요.")


class Aws:
    def __init__(self, region: str, profile: str | None):
        self.options = ["--region", region, "--no-cli-pager", "--output", "json",
                        "--cli-connect-timeout", "5", "--cli-read-timeout", "10"]
        if profile:
            self.options += ["--profile", profile]

    def call(self, service, action, *options, payload=None):
        command = ["aws", *self.options, service, action, *options]
        if payload is not None:
            command += ["--cli-input-json", json.dumps(payload, separators=(",", ":"))]
        try:
            result = subprocess.run(command, text=True, capture_output=True, timeout=50, check=False)
        except (OSError, subprocess.TimeoutExpired):
            raise AwsError(f"{service} {action}", "CLI 실행 또는 연결 실패") from None
        if result.returncode:
            match = re.search(r"An error occurred \(([A-Za-z0-9_.:-]+)\)", result.stderr)
            raise AwsError(f"{service} {action}", match[1] if match else "CLI 입력 또는 인증 오류")
        return json.loads(result.stdout) if result.stdout.strip() else {}

    def optional(self, service, action, *options, missing: str):
        try:
            return self.call(service, action, *options)
        except AwsError as exc:
            if exc.code == missing:
                return None
            raise


@dataclass(frozen=True)
class Target:
    instance_id: str
    arn: str
    role: str
    volumes: tuple[str, ...]


def tags(value: dict) -> dict:
    return {item["Key"]: item["Value"] for item in value.get("Tags", [])}


def document_entries(aws: Aws):
    entries = {}
    for name, filename in DOCUMENT_FILES.items():
        content = (ASSET / filename).read_text(encoding="utf-8")
        if not matches_document(name, {"Content": content, "Status": "Active",
                                       "DocumentType": "Command", "DocumentVersion": "1"}):
            raise DemoUnavailable(f"Git의 팀 공용 SSM 문서 {name} 버전 1을 확인하세요.")
        current = aws.optional("ssm", "get-document", "--name", name, "--document-version", "1",
                               "--document-format", "JSON", missing="InvalidDocument")
        if current is not None and not matches_document(name, current):
            raise DemoUnavailable(f"기존 SSM 문서 {name} 버전 1의 내용 또는 상태가 팀 공용 문서와 다릅니다.")
        entries[name] = content if current is None else None
    return entries


def registered_state(stack_id: str):
    config_file = REPO / "deploy/.env"
    ops = ops_path(config_file, read(config_file))
    rows = [row for row in web_rows(ops) if row.get("stack_id") == stack_id]
    if len(rows) != 1:
        raise DemoUnavailable("관리 웹에 등록된 스택 ID를 확인하세요.")
    row, = rows
    if not row.get("configuration_id") or not (row.get("vpc_mode") == "new" or row.get("state_source")):
        raise DemoUnavailable("이 스택에 VPC를 관리하는 Terraform state를 연결하세요.")
    root = web_state_root(row, {"workspace": ops / "terraform", "checkout": REPO / "terraform"})
    if (root / ".terraform.tfstate.lock.info").exists():
        raise DemoUnavailable("Terraform 실행이 끝난 뒤 다시 준비하세요.")
    state = read_state(root)
    scope = owned_scope(state)
    if (scope.lineage, scope.region, scope.project) != (
        row["terraform_lineage"], row["region"], row.get("vpc_project") or row["project"],
    ) or (row.get("vpc_id") and (scope.vpc_id, scope.account) != (row["vpc_id"], row.get("vpc_owner"))):
        raise DemoUnavailable("등록 스택과 Terraform state의 VPC 범위가 일치하지 않습니다.")
    return root, state, scope


def discover_targets(aws: Aws, scope, state: dict):
    identity = aws.call("sts", "get-caller-identity")
    partition = identity["Arn"].split(":")[1]
    if identity["Account"] != scope.account or not re.fullmatch(r"aws(?:-[a-z0-9-]+)?", partition):
        raise DemoUnavailable("관리용 AWS 프로필과 선택한 VPC의 소유 계정이 일치해야 합니다.")
    vpcs = aws.call("ec2", "describe-vpcs", "--vpc-ids", scope.vpc_id)["Vpcs"]
    if len(vpcs) != 1 or not matches_vpc(scope, scope.region, vpcs[0]):
        raise DemoUnavailable("AWS에서 선택한 VPC의 계정과 프로젝트를 확인할 수 없습니다.")
    managed = managed_instance_ids(state)
    reservations = aws.call(
        "ec2", "describe-instances", "--filters", f"Name=vpc-id,Values={scope.vpc_id}",
        # Keep a node in the recovery policy while a running experiment stops or restarts it.
        "Name=instance-state-name,Values=pending,running,stopping,stopped",
    )["Reservations"]
    targets = []
    for reservation in reservations:
        if reservation["OwnerId"] != scope.account:
            continue
        for node in reservation["Instances"]:
            node_id = node["InstanceId"]
            labels = tags(node)
            if (node_id not in managed or node.get("VpcId") != scope.vpc_id
                    or node.get("RootDeviceType") != "ebs" or labels.get("aws:autoscaling:groupName")
                    or not re.fullmatch(r"i-[a-f0-9]{8}(?:[a-f0-9]{9})?", node_id)
                    or labels.get("Role") not in {"web", "api", *DB_ROLES}):
                continue
            arn = f"arn:{partition}:ec2:{scope.region}:{scope.account}:instance/{node_id}"
            volumes = tuple(mapping["Ebs"]["VolumeId"] for mapping in node.get("BlockDeviceMappings", []) if "Ebs" in mapping)
            if not volumes:
                raise DemoUnavailable("시연 대상 EC2의 EBS 볼륨을 확인할 수 없습니다.")
            targets.append(Target(node_id, arn, labels["Role"], volumes))
    if not targets:
        raise DemoUnavailable("이 VPC의 Terraform state에 시연용 Web·FastAPI·PostgreSQL EC2가 없습니다.")
    return partition, sorted(targets, key=lambda target: target.instance_id)


def encrypted_keys(aws: Aws, targets: list[Target], prefix: str) -> list[str]:
    requested = set(volume for target in targets for volume in target.volumes)
    if not requested:
        return []
    volumes = aws.call("ec2", "describe-volumes", "--volume-ids", *sorted(requested))["Volumes"]
    if {volume["VolumeId"] for volume in volumes} != requested:
        raise DemoUnavailable("이 VPC의 시연 대상 EBS 암호화 정보를 확인할 수 없습니다.")
    keys = {volume.get("KmsKeyId", "") for volume in volumes if volume.get("Encrypted")}
    if any(not key.startswith(prefix) for key in keys):
        raise DemoUnavailable("EBS 암호화 키가 실습 리전과 소유 계정 범위에 있는지 확인하세요.")
    return sorted(keys)


def experiment_policies(partition: str, scope, targets, keys):
    trust = {"Version": VERSION, "Statement": [{
        "Effect": "Allow", "Principal": {"Service": "fis.amazonaws.com"}, "Action": "sts:AssumeRole",
        "Condition": {"StringEquals": {"aws:SourceAccount": scope.account},
                      "ArnLike": {"aws:SourceArn": f"arn:{partition}:fis:{scope.region}:{scope.account}:experiment/*"}},
    }]}
    statements = [
        {"Effect": "Allow", "Action": ["ec2:StartInstances", "ec2:StopInstances"],
         "Resource": [target.arn for target in targets]},
        {"Effect": "Allow", "Action": "ec2:DescribeInstances", "Resource": "*",
         "Condition": {"StringEquals": {"aws:RequestedRegion": scope.region}}},
    ]
    if keys:
        statements.append({"Effect": "Allow", "Action": "kms:CreateGrant", "Resource": keys,
                           "Condition": {"Bool": {"kms:GrantIsForAWSResource": "true"}}})
    return trust, {"Version": VERSION, "Statement": statements}


def role_policy(aws: Aws, role_name: str, role_arn: str, owner_tags: dict, trust: dict):
    response = aws.optional("iam", "get-role", "--role-name", role_name, missing="NoSuchEntity")
    if response is None:
        return False, None
    role = response["Role"]
    if (role["Arn"] != role_arn or role["AssumeRolePolicyDocument"] != trust
            or any(tags(role).get(key) != value for key, value in owner_tags.items())):
        raise DemoUnavailable("기존 FIS 역할의 신뢰 관계 또는 관리 범위가 다릅니다. 역할을 확인하세요.")
    args = ("--role-name", role_name)
    inline = set(aws.call("iam", "list-role-policies", *args)["PolicyNames"])
    managed = aws.call("iam", "list-attached-role-policies", *args)["AttachedPolicies"]
    if inline - {POLICY_NAME} or managed:
        raise DemoUnavailable("기존 FIS 역할에 팀 시연 범위 밖의 IAM 정책이 연결돼 있습니다.")
    return True, aws.call("iam", "get-role-policy", *args, "--policy-name", POLICY_NAME)["PolicyDocument"] if inline else None


def approved_templates(aws: Aws, targets: list[Target]):
    summaries = aws.call("fis", "list-experiment-templates")["experimentTemplates"]
    chosen = {}
    for summary in summaries:
        if summary.get("tags", {}).get(FIS_APPROVAL_TAG) != "true":
            continue
        response = aws.optional("fis", "get-experiment-template", "--id", summary["id"],
                                missing="ResourceNotFoundException")
        if response is None:
            continue
        template = response["experimentTemplate"]
        for target in targets:
            if approved_fis_template(template, target.arn):
                if target.instance_id in chosen:
                    raise DemoUnavailable("한 EC2의 승인된 FIS 템플릿이 여러 개입니다. 템플릿을 확인하세요.")
                chosen[target.instance_id] = template
    return chosen


def register_documents(aws: Aws, entries: dict):
    for name, content in entries.items():
        if content is None:
            continue
        try:
            aws.call("ssm", "create-document", payload={"Name": name, "DocumentType": "Command",
                                                       "DocumentFormat": "JSON", "Content": content})
        except AwsError as exc:
            if exc.code != "DocumentAlreadyExists":
                raise
        for _ in range(10):
            current = aws.optional("ssm", "get-document", "--name", name, "--document-version", "1",
                                   "--document-format", "JSON", missing="InvalidDocument")
            if current and matches_document(name, current):
                break
            if current and current.get("Status") in {"Active", "Failed", "Deleting"}:
                raise DemoUnavailable(f"SSM 문서 {name} 버전 1을 확인하세요.")
            sleep(1)
        else:
            raise DemoUnavailable(f"SSM 문서 {name} 버전 1의 활성 상태를 다시 확인하세요.")


def bootstrap(stack_id: str, profile: str | None, apply: bool):
    root, state, scope = registered_state(stack_id)
    aws = Aws(scope.region, profile)
    partition, targets = discover_targets(aws, scope, state)
    documents = document_entries(aws)
    templates = approved_templates(aws, targets)
    role_name = f"albatross-fis-{scope.region}-{scope.vpc_id}"
    role_arn = f"arn:{partition}:iam::{scope.account}:role{ROLE_PATH}{role_name}"
    owner_tags = {MANAGED_TAG: "true", VPC_TAG: scope.vpc_id}
    needs_template = [target for target in targets if target.instance_id not in templates]
    own_targets = [target for target in targets if target.instance_id not in templates
                   or templates[target.instance_id].get("roleArn") == role_arn]
    role_exists, existing_policy = False, None
    policy = None
    if own_targets:
        keys = encrypted_keys(aws, own_targets, f"arn:{partition}:kms:{scope.region}:{scope.account}:key/")
        trust, policy = experiment_policies(partition, scope, own_targets, keys)
        role_exists, existing_policy = role_policy(aws, role_name, role_arn, owner_tags, trust)
    missing_documents = sum(content is not None for content in documents.values())
    roles = [target.role for target in targets]
    print(f"선택 스택 {stack_id} · {scope.region} · Web {roles.count('web')}대 · FastAPI {roles.count('api')}대"
          f" · PostgreSQL {sum(role in DB_ROLES for role in roles)}대")
    print(f"SSM 문서 {len(documents) - missing_documents}/{len(documents)} 준비"
          f" · FIS 템플릿 {len(templates)}/{len(targets)} 준비")
    if not apply:
        return
    current = read_state(root)
    if ((current["lineage"], current["serial"]) != (state["lineage"], state["serial"])
            or (root / ".terraform.tfstate.lock.info").exists()):
        raise DemoUnavailable("Terraform state가 바뀌었습니다. 선택 스택을 다시 확인하세요.")
    register_documents(aws, documents)
    changes = missing_documents + len(needs_template)
    if own_targets and not role_exists:
        try:
            aws.call("iam", "create-role", payload={
                "RoleName": role_name, "Path": ROLE_PATH, "AssumeRolePolicyDocument": json.dumps(trust),
                "Tags": [{"Key": key, "Value": value} for key, value in owner_tags.items()],
            })
            changes += 1
        except AwsError as exc:
            if exc.code != "EntityAlreadyExists":
                raise
            role_exists, existing_policy = role_policy(aws, role_name, role_arn, owner_tags, trust)
            if not role_exists:
                raise
    if own_targets and existing_policy != policy:
        aws.call("iam", "put-role-policy", "--role-name", role_name, "--policy-name", POLICY_NAME,
                 "--policy-document", json.dumps(policy))
        changes += 1
    for target in needs_template:
        template = json.loads((ASSET / "fis-template.example.json").read_text(encoding="utf-8"))
        template["targets"]["WebInstance"]["resourceArns"] = [target.arn]
        template["roleArn"] = role_arn
        template["tags"].update(owner_tags)
        template["clientToken"] = f"albatross-{scope.vpc_id}-{target.instance_id}"
        if not approved_fis_template(template, target.arn):
            raise DemoUnavailable("팀 FIS 템플릿의 단일 EC2 대상과 자동 재기동 설정을 확인하세요.")
        aws.call("fis", "create-experiment-template", payload=template)
    if len(approved_templates(aws, targets)) != len(targets):
        raise DemoUnavailable("AWS에 등록한 FIS 템플릿이 모두 조회되는지 다시 확인하세요.")
    print(f"준비 확인 · SSM 문서 {len(documents)}개 · 단일 EC2 FIS 템플릿 {len(targets)}개 · 준비 변경 {changes}건")


def main():
    parser = argparse.ArgumentParser(description="선택한 실습 스택의 장애 시연용 AWS 리소스를 준비합니다.")
    parser.add_argument("stack_id", metavar="STACK_ID", help="관리 웹에서 선택한 스택 ID")
    parser.add_argument("--profile", help="같은 계정의 관리자 AWS CLI 프로필")
    parser.add_argument("--apply", action="store_true", help="누락된 AWS 리소스를 실제로 준비")
    args = parser.parse_args()
    try:
        bootstrap(args.stack_id, args.profile, args.apply)
    except (DemoUnavailable, OSError, ValueError, KeyError) as exc:
        print(str(exc) if isinstance(exc, DemoUnavailable) else "스택의 Terraform state와 AWS 응답을 확인하세요.",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
