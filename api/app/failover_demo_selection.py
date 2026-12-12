"""Derive a single demo target from the selected stack's live, managed resources."""

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from botocore.exceptions import BotoCoreError, ClientError
from pydantic import BaseModel

from .failover_demo_policy import DB_ROLES, DemoUnavailable, managed_instance_ids, matches_document
from .failover_demo_routes import APP_PATHS, ApiTarget, AppTarget, DbTarget, DemoConfig, NodeId
from .failover_demo_state import DemoWorkload
from .inventory import AwsInventory, describe_vpc
from .stack_state import StateScope, api_roots, matches_vpc, owned_scope, read_state, state_root
from .stacks import AlbProbeSettings, StackConfig, VpcId, web_registry_path
from .traffic import Edge


class DemoSelection(BaseModel):
    vpc_id: VpcId
    node_id: NodeId
    workload: DemoWorkload


@dataclass(frozen=True)
class ManagedVpc:
    ownership: StateScope
    instance_ids: frozenset[str]
    outputs: dict
    lab_certificate: str | None = field(default=None, repr=False)
    templates: dict[str, str] = field(default_factory=dict)


def state_recovery(state: dict) -> tuple[str | None, dict[str, str]]:
    # Read the public ALB certificate only. The TLS private key stays in state.
    certificate = None
    templates = {}
    for resource in state["resources"]:
        if resource.get("mode") != "managed" or resource.get("module"):
            continue
        kind = resource.get("type"), resource.get("name")
        for item in resource["instances"]:
            if item.get("deposed"):
                continue
            attributes = item["attributes"]
            if kind == ("tls_self_signed_cert", "lab") and item.get("index_key") == "alb":
                certificate = attributes.get("cert_pem")
            if kind == ("aws_fis_experiment_template", "demo"):
                node = (attributes.get("tags") or {}).get("AlbatrossFailoverNode")
                template_id = attributes.get("id")
                if node and isinstance(template_id, str) and re.fullmatch(r"EXT[a-zA-Z0-9]{1,61}", template_id):
                    templates[node] = template_id
    return certificate, templates


def managed_vpc(stack: StackConfig, vpc_id: str, ec2, sts) -> ManagedVpc:
    registry = web_registry_path()
    if (not registry or not stack.terraform_lineage or not stack.configuration_id
            or not (stack.vpc_mode == "new" or stack.state_source)):
        raise DemoUnavailable("이 VPC를 관리하는 Terraform 작업 경로와 state를 연결한 뒤 시연할 수 있습니다.")
    try:
        root = state_root(api_roots(registry), stack.state_source or f"workspace:{stack.stack_id}")
        state = read_state(root)
        ownership = owned_scope(state)
        instance_ids = managed_instance_ids(state)
        certificate, templates = state_recovery(state)
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        raise DemoUnavailable("이 스택에서 VPC와 EC2를 관리하는 Terraform state를 확인할 수 없습니다.") from None
    if (ownership.lineage, ownership.region, ownership.project, ownership.vpc_id) != (
        str(stack.terraform_lineage), stack.region, stack.vpc_project or stack.project, vpc_id,
    ) or (stack.vpc_id and (vpc_id, ownership.account) != (stack.vpc_id, stack.vpc_owner)):
        raise DemoUnavailable("선택한 VPC가 이 스택의 Terraform state와 일치하지 않습니다.")
    if sts.get_caller_identity().get("Account") != ownership.account:
        raise DemoUnavailable("관리 VM의 AWS 인증 계정이 선택한 VPC의 소유 계정과 일치하지 않습니다.")
    vpc = describe_vpc(ec2, vpc_id)
    if not vpc or not matches_vpc(ownership, stack.region, vpc):
        raise DemoUnavailable("AWS에서 선택한 VPC의 소유 계정, 리전 또는 프로젝트를 확인할 수 없습니다.")
    return ManagedVpc(ownership, instance_ids, state["outputs"], certificate, templates)


def managed_inventory(inventory: AwsInventory, managed: ManagedVpc) -> AwsInventory:
    return inventory.model_copy(update={
        "instances": [node for node in inventory.instances if node.id in managed.instance_ids],
    })


def automatic_config(selection: DemoSelection, inventory: AwsInventory) -> DemoConfig:
    node = next((item for item in inventory.instances if item.id == selection.node_id), None)
    if not node or ("db" if node.role in DB_ROLES else node.role) != selection.workload:
        raise DemoUnavailable("선택한 EC2가 이 VPC에서 관리하는 해당 서비스 대상과 일치하지 않습니다.")
    if selection.workload == "web":
        return DemoConfig(vpc_id=selection.vpc_id, web=AppTarget(node_id=node.id))
    if selection.workload == "api":
        return DemoConfig(vpc_id=selection.vpc_id, api=ApiTarget(node_id=node.id))
    db_nodes = [item for item in inventory.instances if item.role in DB_ROLES]
    api_nodes = sorted(
        (item for item in inventory.instances if item.role == "api" and item.state == "running" and item.private_ip),
        key=lambda item: (item.availability_zone == node.availability_zone, item.id),
    )
    if len(db_nodes) != 2 or not api_nodes:
        raise DemoUnavailable("이 VPC에서 관리하는 DB 두 대와 Writer를 확인할 정상 API EC2가 필요합니다.")
    return DemoConfig(vpc_id=selection.vpc_id, db=DbTarget(
        members=dict.fromkeys(item.id for item in db_nodes), writer_probe_node_id=api_nodes[0].id,
    ))


def automatic_probe(stack: StackConfig, managed: ManagedVpc, edges: list[Edge]) -> AlbProbeSettings:
    outputs = managed.outputs
    alb = outputs.get("alb", {}).get("value") or {}
    configured = stack.alb_probe
    origin = configured.origin if configured else outputs.get("public_url", {}).get("value")
    use_lab = not configured and origin is None and bool(managed.lab_certificate)
    if use_lab:
        # The ALB is dialled by its verified AWS DNS name. Only SNI and Host use this SAN.
        origin = "https://albatross.lab"
    url = urlsplit(origin) if isinstance(origin, str) else None
    if (not url or url.scheme != "https" or not url.hostname or url.username is not None
            or url.path not in {"", "/"} or url.query or url.fragment):
        raise DemoUnavailable("이 스택의 HTTPS 주소와 공개 ALB를 먼저 설정하세요.")
    if not isinstance(alb, dict):
        raise DemoUnavailable("Terraform state에서 공개 ALB 출력을 확인할 수 없습니다.")
    dns_name = alb.get("dns_name")
    dns_pattern = rf"[a-z0-9-]+\.{re.escape(stack.region)}\.elb\.amazonaws\.com(?:\.cn)?"
    if (not isinstance(dns_name, str) or not re.fullmatch(dns_pattern, dns_name)
            or not any((edge.name, edge.dns_name, edge.scheme) == (alb.get("name"), dns_name, "internet-facing")
                       for edge in edges)
            or (configured and configured.name != alb.get("name"))):
        raise DemoUnavailable("Terraform state와 AWS에서 같은 공개 ALB를 확인할 수 없습니다.")
    probe = AlbProbeSettings(origin=origin, name=alb["name"], paths=list(APP_PATHS.values()),
                             ca_file=configured.ca_file if configured else None)
    if use_lab:
        probe._lab_certificate = managed.lab_certificate
    return probe


def verify_document(ssm, name: str):
    try:
        data = ssm.get_document(Name=name, DocumentVersion="1", DocumentFormat="JSON")
        verified = matches_document(name, data)
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")
        if code in {"InvalidDocument", "InvalidDocumentVersion"}:
            raise DemoUnavailable(f"이 AWS 계정과 리전에 팀 공용 SSM 문서 {name} 버전 1을 등록하세요.") from None
        raise DemoUnavailable(f"SSM 문서 {name}을 읽지 못했습니다. SSM 문서 조회 권한과 AWS 연결을 확인하세요.") from None
    except BotoCoreError:
        raise DemoUnavailable("AWS Systems Manager에 연결해 자동 복구 문서를 확인할 수 없습니다.") from None
    if not verified:
        raise DemoUnavailable(f"SSM 문서 {name} 버전 1이 팀 공용 문서와 일치하는지 확인하세요.")
