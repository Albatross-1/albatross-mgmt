"""Derive a single demo target from the selected stack's live, managed resources."""  # 모의 장애 대상의 용도와 사용 조건을 설명한다

import re  # 모의 장애 대상에 필요한 re 모듈을 불러온다
from dataclasses import dataclass, field  # dataclasses에서 dataclass, field를 가져온다
from urllib.parse import urlsplit  # urllib.parse에서 urlsplit을 가져온다

from botocore.exceptions import BotoCoreError, ClientError  # botocore.exceptions에서 BotoCoreError, ClientError을 가져온다
from pydantic import BaseModel  # pydantic에서 BaseModel을 가져온다

from .failover_demo_policy import DB_ROLES, DemoUnavailable, managed_instance_ids, matches_document, state_recovery  # failover_demo_policy에서 DB_ROLES 등 5개 이름을 가져온다
from .failover_demo_routes import APP_PATHS, ApiTarget, AppTarget, DbTarget, DemoConfig, NodeId  # failover_demo_routes에서 APP_PATHS 등 6개 이름을 가져온다
from .failover_demo_state import DemoWorkload  # failover_demo_state에서 DemoWorkload를 가져온다
from .inventory import AwsInventory, describe_vpc  # inventory에서 AwsInventory, describe_vpc를 가져온다
from .stack_state import StateScope, api_roots, matches_vpc, owned_scope, read_state, state_root  # stack_state에서 StateScope 등 6개 이름을 가져온다
from .stacks import AlbProbeSettings, StackConfig, VpcId, web_registry_path  # stacks에서 AlbProbeSettings 등 4개 이름을 가져온다
from .traffic import Edge  # traffic에서 Edge를 가져온다


class DemoSelection(BaseModel):  # 모의 장애 대상 요청이나 응답에서 DemoSelection을 검증할 기준을 정한다
    vpc_id: VpcId  # VPC ID 필드의 자료형을 지정한다
    node_id: NodeId  # 노드 ID 필드의 자료형을 지정한다
    workload: DemoWorkload  # 워크로드 필드의 자료형을 지정한다


@dataclass(frozen=True)  # 선언한 필드를 기준으로 데이터 객체의 생성자를 만든다
class ManagedVpc:  # 모의 장애 대상 관련 데이터와 동작을 ManagedVpc 클래스에 모은다
    ownership: StateScope  # ownership 필드의 자료형을 지정한다
    instance_ids: frozenset[str]  # 인스턴스 ID 목록 필드의 자료형을 지정한다
    outputs: dict  # 출력값 필드의 자료형을 지정한다
    lab_certificate: str | None = field(default=None, repr=False)  # field 호출 결과를 lab_certificate 값으로 사용한다
    templates: dict[str, str] = field(default_factory=dict)  # field 호출 결과를 templates 값으로 사용한다


def managed_vpc(stack: StackConfig, vpc_id: str, ec2, sts) -> ManagedVpc:  # 모의 장애 대상의 managed_vpc 결과를 ManagedVpc 형식으로 반환한다
    registry = web_registry_path()  # web_registry_path 호출 결과를 등록 정보 값으로 사용한다
    if (not registry or not stack.terraform_lineage or not stack.configuration_id  # 등록 정보 조건이 성립하지 않는 경우를 처리한다
            or not (stack.vpc_mode == "new" or stack.state_source)):  # 앞 조건이 거짓이면 이 조건도 검사한다
        raise DemoUnavailable("이 VPC를 관리하는 Terraform 작업 경로와 state를 연결한 뒤 시연할 수 있습니다.")  # 모의 장애 대상에서 DemoUnavailable를 호출부에 전달한다
    try:  # 모의 장애 대상 작업 중 발생할 예외를 이 범위에서 처리한다
        root = state_root(api_roots(registry), stack.state_source or f"workspace:{stack.stack_id}")  # 루트 값을 결정할 조건을 비교한다
        state = read_state(root)  # read_state 호출 결과를 상태 값으로 사용한다
        ownership = owned_scope(state)  # owned_scope 호출 결과를 ownership 값으로 사용한다
        instance_ids = managed_instance_ids(state)  # managed_instance_ids 호출 결과를 인스턴스 ID 목록 값으로 사용한다
        certificate, templates = state_recovery(state)  # certificate, templates을 결과에서 나누어 받는다
    except (OSError, KeyError, TypeError, ValueError, AttributeError):  # 모의 장애 대상에서 OSError, KeyError, TypeError을 받아 처리한다
        raise DemoUnavailable("이 스택에서 VPC와 EC2를 관리하는 Terraform state를 확인할 수 없습니다.") from None  # 모의 장애 대상의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    if (ownership.lineage, ownership.region, ownership.project, ownership.vpc_id) != (  # 모의 장애 대상의 VPC 식별자 조건을 검사한다
        str(stack.terraform_lineage), stack.region, stack.vpc_project or stack.project, vpc_id,  # 모의 장애 대상에서 str을 호출한다
    ) or (stack.vpc_id and (vpc_id, ownership.account) != (stack.vpc_id, stack.vpc_owner)):  # 모의 장애 대상 값과 기대값을 비교한다
        raise DemoUnavailable("선택한 VPC가 이 스택의 Terraform state와 일치하지 않습니다.")  # 모의 장애 대상에서 DemoUnavailable를 호출부에 전달한다
    if sts.get_caller_identity().get("Account") != ownership.account:  # 계정 값이 비교 기준과 일치하는지 확인한다
        raise DemoUnavailable("관리 VM의 AWS 인증 계정이 선택한 VPC의 소유 계정과 일치하지 않습니다.")  # 모의 장애 대상에서 DemoUnavailable를 호출부에 전달한다
    vpc = describe_vpc(ec2, vpc_id)  # describe_vpc 호출 결과를 VPC 값으로 사용한다
    if not vpc or not matches_vpc(ownership, stack.region, vpc):  # VPC 조건이 성립하지 않는 경우를 처리한다
        raise DemoUnavailable("AWS에서 선택한 VPC의 소유 계정, 리전 또는 프로젝트를 확인할 수 없습니다.")  # 모의 장애 대상에서 DemoUnavailable를 호출부에 전달한다
    return ManagedVpc(ownership, instance_ids, state["outputs"], certificate, templates)  # ManagedVpc 호출 결과를 반환한다


def managed_inventory(inventory: AwsInventory, managed: ManagedVpc) -> AwsInventory:  # 모의 장애 대상의 managed_inventory 결과를 AwsInventory 형식으로 반환한다
    return inventory.model_copy(update={  # model_copy 호출 결과를 반환한다
        "instances": [node for node in inventory.instances if node.id in managed.instance_ids],  # 인스턴스 목록 항목에 대응하는 값을 지정한다
    })  # managed_inventory의 처리 범위를 닫는다


def automatic_config(selection: DemoSelection, inventory: AwsInventory) -> DemoConfig:  # 모의 장애 대상의 automatic_config 결과를 DemoConfig 형식으로 반환한다
    node = next((item for item in inventory.instances if item.id == selection.node_id), None)  # 노드 값을 결정할 조건을 비교한다
    if not node or ("db" if node.role in DB_ROLES else node.role) != selection.workload:  # 노드 값이 비교 기준과 일치하는지 확인한다
        raise DemoUnavailable("선택한 EC2가 이 VPC에서 관리하는 해당 서비스 대상과 일치하지 않습니다.")  # 모의 장애 대상에서 DemoUnavailable를 호출부에 전달한다
    if selection.workload == "web":  # selection.workload 값이 비교 기준과 일치하는지 확인한다
        return DemoConfig(vpc_id=selection.vpc_id, web=AppTarget(node_id=node.id))  # DemoConfig 호출 결과를 반환한다
    if selection.workload == "api":  # selection.workload 값이 비교 기준과 일치하는지 확인한다
        return DemoConfig(vpc_id=selection.vpc_id, api=ApiTarget(node_id=node.id))  # DemoConfig 호출 결과를 반환한다
    db_nodes = [item for item in inventory.instances if item.role in DB_ROLES]  # DB 노드 목록 값을 결정할 조건을 비교한다
    api_nodes = sorted(  # sorted 호출 결과를 API 노드 목록 값으로 사용한다
        (item for item in inventory.instances if item.role == "api" and item.state == "running" and item.private_ip),  # 모의 장애 대상 값과 기대값을 비교한다
        key=lambda item: (item.availability_zone == node.availability_zone, item.id),  # 키 값을 결정할 조건을 비교한다
    )  # automatic_config의 인수 구성을 마친다
    if len(db_nodes) != 2 or not api_nodes:  # 모의 장애 대상에서 항목 수가 허용 범위에 있는지 확인한다
        raise DemoUnavailable("이 VPC에서 관리하는 DB 두 대와 Writer를 확인할 정상 API EC2가 필요합니다.")  # 모의 장애 대상에서 DemoUnavailable를 호출부에 전달한다
    return DemoConfig(vpc_id=selection.vpc_id, db=DbTarget(  # DemoConfig 호출 결과를 반환한다
        members=dict.fromkeys(item.id for item in db_nodes), writer_probe_node_id=api_nodes[0].id,  # members 값을 결정할 조건을 비교한다
    ))  # automatic_config의 인수 구성을 마친다


def automatic_probe(stack: StackConfig, managed: ManagedVpc, edges: list[Edge]) -> AlbProbeSettings:  # 모의 장애 대상의 automatic_probe 결과를 AlbProbeSettings 형식으로 반환한다
    outputs = managed.outputs  # 모의 장애 대상의 출력값을 정한다
    alb = outputs.get("alb", {}).get("value") or {}  # ALB를 읽고 키가 없을 때의 처리를 정한다
    configured = stack.alb_probe  # 모의 장애 대상의 설정 여부를 정한다
    origin = configured.origin if configured else outputs.get("public_url", {}).get("value")  # 공개 URL 항목을 읽어 출처 값으로 사용한다
    use_lab = not configured and origin is None and bool(managed.lab_certificate)  # use_lab 값을 결정할 조건을 비교한다
    if use_lab:  # use_lab 조건에 따라 모의 장애 대상 처리를 나눈다
        # The ALB is dialled by its verified AWS DNS name. Only SNI and Host use this SAN.
        origin = "https://albatross.lab"  # 모의 장애 대상의 출처를 정한다
    url = urlsplit(origin) if isinstance(origin, str) else None  # 조건에 맞춰 URL을 선택한다
    if (not url or url.scheme != "https" or not url.hostname or url.username is not None  # URL 값이 있는지 확인한다
            or url.path not in {"", "/"} or url.query or url.fragment):  # 앞 조건이 거짓이면 이 조건도 검사한다
        raise DemoUnavailable("이 스택의 HTTPS 주소와 공개 ALB를 먼저 설정하세요.")  # 모의 장애 대상에서 DemoUnavailable를 호출부에 전달한다
    if not isinstance(alb, dict):  # 모의 장애 대상에서 예상한 자료형과 다른지 확인한다
        raise DemoUnavailable("Terraform state에서 공개 ALB 출력을 확인할 수 없습니다.")  # 모의 장애 대상에서 DemoUnavailable를 호출부에 전달한다
    dns_name = alb.get("dns_name")  # DNS 이름을 읽고 키가 없을 때의 처리를 정한다
    dns_pattern = rf"[a-z0-9-]+\.{re.escape(stack.region)}\.elb\.amazonaws\.com(?:\.cn)?"  # 모의 장애 대상의 DNS 패턴을 정한다
    if (not isinstance(dns_name, str) or not re.fullmatch(dns_pattern, dns_name)  # 모의 장애 대상에서 예상한 자료형과 다른지 확인한다
            or not any((edge.name, edge.dns_name, edge.scheme) == (alb.get("name"), dns_name, "internet-facing")  # 앞 조건이 거짓이면 이 조건도 검사한다
                       for edge in edges)  # 모의 장애 대상에서 외부 진입점을 하나씩 처리한다
            or (configured and configured.name != alb.get("name"))):  # 앞 조건이 거짓이면 이 조건도 검사한다
        raise DemoUnavailable("Terraform state와 AWS에서 같은 공개 ALB를 확인할 수 없습니다.")  # 모의 장애 대상에서 DemoUnavailable를 호출부에 전달한다
    probe = AlbProbeSettings(origin=origin, name=alb["name"], paths=list(APP_PATHS.values()),  # AlbProbeSettings 호출 결과를 응답 검사 값으로 사용한다
                             ca_file=configured.ca_file if configured else None)  # 조건에 맞춰 ca_file를 선택한다
    if use_lab:  # use_lab 조건에 따라 모의 장애 대상 처리를 나눈다
        probe._lab_certificate = managed.lab_certificate  # 모의 장애 대상의 probe._lab_certificate를 정한다
    return probe  # 응답 검사를 호출부에 반환한다


def verify_document(ssm, name: str):  # 모의 장애 대상에서 문서를 검증한다
    try:  # 모의 장애 대상 작업 중 발생할 예외를 이 범위에서 처리한다
        data = ssm.get_document(Name=name, DocumentVersion="1", DocumentFormat="JSON")  # get_document 호출 결과를 데이터 값으로 사용한다
        verified = matches_document(name, data)  # matches_document 호출 결과를 verified 값으로 사용한다
    except ClientError as exc:  # 모의 장애 대상에서 ClientError을 받아 처리한다
        code = exc.response.get("Error", {}).get("Code")  # 오류 항목을 읽어 코드 값으로 사용한다
        if code in {"InvalidDocument", "InvalidDocumentVersion"}:  # 코드 조건에 따라 모의 장애 대상 처리를 나눈다
            raise DemoUnavailable(f"이 AWS 계정과 리전에 팀 공용 SSM 문서 {name} 버전 1을 등록하세요.") from None  # 모의 장애 대상의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
        raise DemoUnavailable(f"SSM 문서 {name}을 읽지 못했습니다. SSM 문서 조회 권한과 AWS 연결을 확인하세요.") from None  # 모의 장애 대상의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    except BotoCoreError:  # 모의 장애 대상에서 BotoCoreError을 받아 처리한다
        raise DemoUnavailable("AWS Systems Manager에 연결해 자동 복구 문서를 확인할 수 없습니다.") from None  # 모의 장애 대상의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    if not verified:  # verified 조건이 성립하지 않는 경우를 처리한다
        raise DemoUnavailable(f"SSM 문서 {name} 버전 1이 팀 공용 문서와 일치하는지 확인하세요.")  # 모의 장애 대상에서 DemoUnavailable를 호출부에 전달한다
