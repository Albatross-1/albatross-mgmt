"""등록 인벤토리에서 점검할 서버와 SSH 설정을 찾는다."""  # 점검 대상 모듈의 책임을 문서화한다

import json  # 점검 대상에 필요한 json 모듈을 불러온다
import os  # 점검 대상에 필요한 os 모듈을 불러온다
import time  # 점검 대상에 필요한 time 모듈을 불러온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from pydantic import TypeAdapter  # pydantic에서 TypeAdapter을 가져온다
from ..audit_models import NodeId, NodeSettings, Revision  # audit_models에서 NodeId 등 3개 이름을 가져온다
from ..audit_source import AuditUnavailable, active_source, audit_base_revision  # audit_source에서 AuditUnavailable 등 3개 이름을 가져온다
from ..stack_state import VPC  # stack_state에서 VPC를 가져온다
from ..stacks import StackConfig, load_stack_registry  # stacks에서 StackConfig, load_stack_registry를 가져온다
from .catalog import DEFAULT_AUDIT_KEY, AuditSettings  # catalog에서 DEFAULT_AUDIT_KEY, AuditSettings을 가져온다


def vmware_nodes() -> dict[str, NodeSettings]:  # 점검 대상의 vmware_nodes 결과를 dict[str, NodeSettings] 형식으로 반환한다
    registry = os.getenv("MGMT_AUDIT_VMWARE_NODES")  # 등록 정보를 MGMT_AUDIT_VMWARE_NODES에서 읽는다
    if not registry:  # 등록 정보 조건이 성립하지 않는 경우를 처리한다
        return {}  # 점검 대상 처리 결과를 호출부에 반환한다
    try:  # 점검 대상 작업 중 발생할 예외를 이 범위에서 처리한다
        return TypeAdapter(dict[NodeId, NodeSettings]).validate_json(Path(registry).read_bytes())  # TypeAdapter 호출 결과를 반환한다
    except (OSError, ValueError, TypeError):  # 점검 대상에서 OSError, ValueError, TypeError을 받아 처리한다
        raise AuditUnavailable("VMware 노드 인벤토리 파일을 확인하세요.") from None  # 점검 대상의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다


def automatic_audit_targets() -> dict:  # 점검 대상의 automatic_audit_targets 결과를 dict 형식으로 반환한다
    directory = os.getenv("MGMT_AUDIT_SSM_DIR", "")  # 디렉터리를 MGMT_AUDIT_SSM_DIR에서 읽는다
    if not directory:  # 디렉터리 조건이 성립하지 않는 경우를 처리한다
        return {}  # 점검 대상 처리 결과를 호출부에 반환한다
    try:  # 점검 대상 작업 중 발생할 예외를 이 범위에서 처리한다
        snapshot = json.loads((Path(directory) / "cce-targets.json").read_bytes())  # JSON을 해석해 스냅샷을 얻는다
        return snapshot["stacks"] if snapshot["version"] == 1 and isinstance(snapshot["stacks"], dict) else {}  # 점검 대상의 조건 충족 여부를 반환한다
    except (OSError, KeyError, TypeError, ValueError):  # 점검 대상에서 OSError, KeyError, TypeError을 받아 처리한다
        return {}  # 점검 대상 처리 결과를 호출부에 반환한다


def automatic_stack_entry(stack: StackConfig, publication: dict) -> dict | None:  # 점검 대상의 automatic_stack_entry 결과를 dict | None 형식으로 반환한다
    entry = publication.get(stack.stack_id)  # get 호출 결과를 항목 값으로 사용한다
    if not isinstance(entry, dict):  # 점검 대상에서 예상한 자료형과 다른지 확인한다
        return None  # 점검 대상 결과가 없음을 반환한다
    try:  # 점검 대상 작업 중 발생할 예외를 이 범위에서 처리한다
        lineage = str(stack.terraform_lineage) if stack.terraform_lineage else None  # 조건에 맞춰 lineage를 선택한다
        vpc = entry["vpc_id"]  # 지정한 위치에서 VPC를 읽는다
        if (not isinstance(vpc, str) or not VPC.fullmatch(vpc)  # 점검 대상에서 예상한 자료형과 다른지 확인한다
                or (entry["region"], entry["project"], entry["terraform_lineage"]) != (stack.region, stack.project, lineage)  # 앞 조건이 거짓이면 이 조건도 검사한다
                or not 0 <= time.time() - entry["observed_at"] <= 90):  # 앞 조건이 거짓이면 이 조건도 검사한다
            return None  # 점검 대상 결과가 없음을 반환한다
        if "registered_vpc_id" in entry:  # 점검 대상 조건에 따라 점검 대상 처리를 나눈다
            if entry["registered_vpc_id"] != stack.vpc_id:  # 점검 대상의 VPC 식별자 조건을 검사한다
                return None  # 점검 대상 결과가 없음을 반환한다
        elif stack.vpc_id not in (None, vpc):  # 점검 대상의 VPC 식별자 조건을 검사한다
            return None  # 점검 대상 결과가 없음을 반환한다
        return entry  # 항목을 호출부에 반환한다
    except (KeyError, TypeError, ValueError):  # 점검 대상에서 KeyError, TypeError, ValueError을 받아 처리한다
        return None  # 점검 대상 결과가 없음을 반환한다


def automatic_stack_nodes(stack: StackConfig, entry: dict | None, node_registry) -> dict[str, NodeSettings]:  # 점검 대상의 automatic_stack_nodes 결과를 dict[str, NodeSettings] 형식으로 반환한다
    if entry is None or entry.get("conflict"):  # conflict 값이 있는지 확인한다
        return {}  # 점검 대상 처리 결과를 호출부에 반환한다
    try:  # 점검 대상 작업 중 발생할 예외를 이 범위에서 처리한다
        vpc = entry["vpc_id"]  # 지정한 위치에서 VPC를 읽는다
        nodes = node_registry.validate_python(entry["nodes"])  # validate_python 호출 결과를 노드 목록 값으로 사용한다
        directory = Path(os.environ["MGMT_AUDIT_SSM_DIR"])  # 디렉터리를 MGMT_AUDIT_SSM_DIR에서 읽는다
        return {key: value for key, value in nodes.items() if value.ssm and not value.allow_auditd_repair  # 점검 대상 처리 결과를 호출부에 반환한다
                and (value.ssm.region, value.ssm.vpc_id, value.ssm.node_id) == (stack.region, vpc, key)  # value.ssm.region 조건도 함께 만족해야 한다
                and (directory / value.ssm.socket_name).is_socket()}  # 디렉터리 조건도 함께 만족해야 한다
    except (OSError, KeyError, TypeError, ValueError):  # 점검 대상에서 OSError, KeyError, TypeError을 받아 처리한다
        return {}  # 점검 대상 처리 결과를 호출부에 반환한다


def audit_nodes(stack: StackConfig | None) -> dict[str, NodeSettings]:  # 점검 대상의 audit_nodes 결과를 dict[str, NodeSettings] 형식으로 반환한다
    node_registry = TypeAdapter(dict[NodeId, NodeSettings])  # TypeAdapter 호출 결과를 노드 등록 정보 값으로 사용한다
    registry = load_stack_registry()  # load_stack_registry 호출 결과를 등록 정보 값으로 사용한다
    seen = set()  # seen 항목을 모을 빈 공간을 준비한다
    publication = automatic_audit_targets()  # automatic_audit_targets 호출 결과를 publication 값으로 사용한다
    if registry is None:  # 등록 정보 값이 있는지 확인한다
        if stack is not None and not stack.legacy:  # 스택 값이 있는지 확인한다
            raise AuditUnavailable("스택 등록이 변경되었습니다. 점검 대상을 다시 조회하세요.")  # 점검 대상에서 AuditUnavailable를 호출부에 전달한다
        location = os.getenv("MGMT_AUDIT_NODES")  # location을 MGMT_AUDIT_NODES에서 읽는다
        if not location:  # location 조건이 성립하지 않는 경우를 처리한다
            raise AuditUnavailable("점검 대상 인벤토리를 설정하세요.")  # 점검 대상에서 AuditUnavailable를 호출부에 전달한다
        nodes = node_registry.validate_json(Path(location).read_bytes())  # validate_json 호출 결과를 노드 목록 값으로 사용한다
    else:  # 점검 대상에서 앞 조건에 해당하지 않는 경우를 처리한다
        if stack is not None and not any((entry.stack_id, entry.project, entry.region) == (stack.stack_id, stack.project, stack.region)  # 스택 값이 있는지 확인한다
                                         for entry in registry.stacks):  # 점검 대상에서 항목을 하나씩 처리한다
            raise AuditUnavailable("스택 등록이 변경되었습니다. 점검 대상을 다시 조회하세요.")  # 점검 대상에서 AuditUnavailable를 호출부에 전달한다
        nodes = {}  # 노드 목록 항목을 모을 빈 공간을 준비한다
        for registered in registry.stacks:  # 점검 대상에서 등록된을 하나씩 처리한다
            if registered.vpc_mode in ("pending", "terraform"):  # 미구성 스택과 일반 폴더에서는 CCE 대상을 찾지 않는다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            automatic = automatic_stack_entry(registered, publication)  # automatic_stack_entry 호출 결과를 자동 값으로 사용한다
            replaced_or_conflicted = automatic is not None and (  # replaced_or_conflicted 값을 결정할 조건을 비교한다
                automatic.get("conflict") or registered.vpc_id not in (None, automatic["vpc_id"])  # 점검 대상에서 get을 호출한다
            )  # audit_nodes의 인수 구성을 마친다
            current = {}  # 현재 항목을 모을 빈 공간을 준비한다
            try:  # 점검 대상 작업 중 발생할 예외를 이 범위에서 처리한다
                if registered.audit_nodes_file and not replaced_or_conflicted:  # registered.audit_nodes_file 조건이 성립하지 않는 경우를 처리한다
                    current = node_registry.validate_json(registered.audit_nodes_file.read_bytes())  # validate_json 호출 결과를 현재 값으로 사용한다
            except FileNotFoundError:  # 점검 대상에서 FileNotFoundError을 받아 처리한다
                pass  # 이 분기에서는 추가 처리 없이 진행한다
            if not current:  # 현재 조건이 성립하지 않는 경우를 처리한다
                current = automatic_stack_nodes(registered, automatic, node_registry)  # automatic_stack_nodes 호출 결과를 현재 값으로 사용한다
            if seen.intersection(current):  # seen.intersection 조건에 따라 점검 대상 처리를 나눈다
                raise ValueError("Duplicate node identity in stack registry")  # 점검 대상에서 ValueError을 호출부에 전달한다
            seen.update(current)  # seen을 갱신한다
            if stack is None or registered.stack_id == stack.stack_id:  # 스택 값이 있는지 확인한다
                nodes.update(current)  # 노드 목록을 갱신한다

    local_nodes = vmware_nodes()  # vmware_nodes 호출 결과를 로컬 노드 목록 값으로 사용한다
    if (seen if registry else nodes.keys()) & local_nodes.keys():  # seen 조건에 따라 점검 대상 처리를 나눈다
        raise ValueError("Duplicate AWS and VMware node identity")  # 점검 대상에서 ValueError을 호출부에 전달한다
    if stack is None or (stack.includes_vmware and not (stack.vpc_id or stack.vpc_mode or stack.stack_id in publication)):  # 스택 값이 있는지 확인한다
        nodes.update(local_nodes)  # 노드 목록을 갱신한다
    return nodes  # 노드 목록을 호출부에 반환한다


def load_settings(stack: StackConfig | None = None) -> AuditSettings:  # 점검 대상에서 등록 정보와 파일에서 실행 설정을 읽고 검증한다
    base_revision = audit_base_revision()  # audit_base_revision 호출 결과를 base_revision 값으로 사용한다
    required = {  # 점검 대상의 required를 정한다
        name: os.getenv(name)  # 이름 필드의 자료형을 지정한다
        for name in ("MGMT_AUDIT_REPO", "MGMT_AUDIT_KNOWN_HOSTS")  # 점검 대상에서 이름을 하나씩 처리한다
    }  # load_settings의 처리 범위를 닫는다
    if not base_revision or not all(required.values()):  # base_revision 조건이 성립하지 않는 경우를 처리한다
        raise AuditUnavailable("점검 저장소, 고정 커밋, 대상 인벤토리와 SSH 호스트 키를 설정하세요.")  # 점검 대상에서 AuditUnavailable를 호출부에 전달한다
    try:  # 점검 대상 작업 중 발생할 예외를 이 범위에서 처리한다
        revision = TypeAdapter(Revision).validate_python(base_revision)  # TypeAdapter 호출 결과를 리비전 값으로 사용한다
        repo = Path(required["MGMT_AUDIT_REPO"]).resolve(strict=True)  # Path 호출 결과를 저장소 값으로 사용한다
        nodes = audit_nodes(stack)  # audit_nodes 호출 결과를 노드 목록 값으로 사용한다
        known_hosts = Path(required["MGMT_AUDIT_KNOWN_HOSTS"]).resolve(strict=True)  # Path 호출 결과를 known_hosts 값으로 사용한다
        private_key_value = os.getenv("MGMT_AUDIT_SSH_KEY")  # 사설 키 값을 MGMT_AUDIT_SSH_KEY에서 읽는다
        ssm_key_value = os.getenv("MGMT_AUDIT_SSM_SSH_KEY")  # SSM 키 값을 MGMT_AUDIT_SSM_SSH_KEY에서 읽는다
        ssm_key = Path(ssm_key_value).resolve() if ssm_key_value else None  # 조건에 맞춰 SSM 키를 선택한다
        ssm_key = ssm_key if ssm_key and ssm_key.is_file() else None  # SSM 키 값을 결정할 조건을 비교한다
        if private_key_value == DEFAULT_AUDIT_KEY and ssm_key and not Path(private_key_value).exists():  # 사설 키 값 값이 비교 기준과 일치하는지 확인한다
            private_key = None  # 사설 키 값이 아직 없음을 나타낸다
        else:  # 점검 대상에서 앞 조건에 해당하지 않는 경우를 처리한다
            private_key = Path(private_key_value).resolve(strict=True) if private_key_value else None  # 조건에 맞춰 사설 키를 선택한다
        if not repo.is_dir() or not known_hosts.is_file() or (private_key is not None and not private_key.is_file()):  # repo.is_dir 값이 있는지 확인한다
            raise ValueError  # 점검 대상에서 ValueError을 호출부에 전달한다
    except (OSError, ValueError, TypeError):  # 점검 대상에서 OSError, ValueError, TypeError을 받아 처리한다
        raise AuditUnavailable("CCE 대상 인벤토리 또는 SSH 설정 파일을 확인하세요.") from None  # 점검 대상의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    source = active_source(repo, revision)  # active_source 호출 결과를 원본 값으로 사용한다
    return AuditSettings(source.revision if source else revision, repo, nodes, known_hosts, private_key, source, ssm_key)  # AuditSettings 호출 결과를 반환한다
