"""Link a web VPC to the local Terraform state that owns it."""  # 등록 스택 상태의 용도와 사용 조건을 설명한다

import ipaddress  # 등록 스택 상태에 필요한 ipaddress 모듈을 불러온다
import json  # 등록 스택 상태에 필요한 json 모듈을 불러온다
import os  # 등록 스택 상태에 필요한 os 모듈을 불러온다
import re  # 등록 스택 상태에 필요한 re 모듈을 불러온다
from dataclasses import dataclass  # dataclasses에서 dataclass을 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from uuid import UUID  # uuid에서 UUID를 가져온다


DIRECTORY = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}"  # 등록 스택 상태의 디렉터리를 정한다
REFERENCE = rf"^(workspace|checkout):{DIRECTORY}$"  # 등록 스택 상태의 REFERENCE를 정한다
VPC = re.compile(r"vpc-[a-f0-9]{8}(?:[a-f0-9]{9})?")  # VPC 검사에 쓸 정규식을 미리 컴파일한다
ACCOUNT = re.compile(r"[0-9]{12}")  # 계정 검사에 쓸 정규식을 미리 컴파일한다
PROJECT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")  # 프로젝트 검사에 쓸 정규식을 미리 컴파일한다


@dataclass(frozen=True)  # 선언한 필드를 기준으로 데이터 객체의 생성자를 만든다
class StateScope:  # 등록 스택 상태 관련 데이터와 동작을 StateScope 클래스에 모은다
    lineage: str  # lineage 필드의 자료형을 지정한다
    region: str  # 리전 필드의 자료형을 지정한다
    project: str  # 프로젝트 필드의 자료형을 지정한다
    vpc_id: str  # VPC ID 필드의 자료형을 지정한다
    account: str  # 계정 필드의 자료형을 지정한다
    cidr: str  # CIDR 필드의 자료형을 지정한다


def api_roots(registry: Path) -> dict[str, Path]:  # 등록 스택 상태의 api_roots 결과를 dict[str, Path] 형식으로 반환한다
    roots = {"workspace": registry.parent}  # 등록 스택 상태의 roots을 정한다
    if checkout := os.getenv("MGMT_TERRAFORM_CONFIGURATIONS_DIR"):  # 체크아웃 조건에 따라 등록 스택 상태 처리를 나눈다
        roots["checkout"] = Path(checkout)  # roots에 키별 값을 기록한다
    return roots  # roots을 호출부에 반환한다


def state_root(roots, reference: str) -> Path:  # 등록 스택 상태의 state_root 결과를 Path 형식으로 반환한다
    if not re.fullmatch(REFERENCE, reference):  # re.fullmatch 조건이 성립하지 않는 경우를 처리한다
        raise ValueError("Invalid Terraform state reference")  # 등록 스택 상태에서 ValueError을 호출부에 전달한다
    kind, name = reference.split(":", 1)  # 유형, 이름을 결과에서 나누어 받는다
    if kind not in roots:  # 유형 조건이 성립하지 않는 경우를 처리한다
        raise ValueError("Terraform state root is unavailable")  # 등록 스택 상태에서 ValueError을 호출부에 전달한다
    root = roots[kind] / name  # 등록 스택 상태의 루트를 정한다
    if not root.is_absolute() or root.resolve(strict=True) != root or not root.is_dir():  # root.is_absolute 값이 비교 기준과 일치하는지 확인한다
        raise ValueError("Invalid Terraform state directory")  # 등록 스택 상태에서 ValueError을 호출부에 전달한다
    return root  # 루트를 호출부에 반환한다


def read_state(root: Path) -> dict:  # 등록 스택 상태에서 상태를 읽는다
    state = root / "terraform.tfstate"  # 등록 스택 상태의 상태를 정한다
    data = root / ".terraform"  # 등록 스택 상태의 데이터를 정한다
    backend = data / "terraform.tfstate"  # 등록 스택 상태의 backend를 정한다
    if (data.is_symlink() or backend.is_symlink() or backend.exists()  # 심볼릭 링크를 통한 경로 변경을 검사한다
            or state.is_symlink() or not state.is_file() or state.stat().st_nlink != 1):  # 앞 조건이 거짓이면 이 조건도 검사한다
        raise ValueError("Only the registered local Terraform state is supported")  # 등록 스택 상태에서 ValueError을 호출부에 전달한다
    value = json.loads(state.read_bytes())  # JSON을 해석해 값을 얻는다
    if value["version"] != 4 or type(value["serial"]) is not int or value["serial"] < 0:  # 버전 값이 비교 기준과 일치하는지 확인한다
        raise ValueError("Invalid Terraform state")  # 등록 스택 상태에서 ValueError을 호출부에 전달한다
    UUID(value["lineage"])  # 등록 스택 상태에서 UUID를 호출한다
    return value  # 값을 호출부에 반환한다


def owned_scope(state: dict) -> StateScope:  # 등록 스택 상태의 owned_scope 결과를 StateScope 형식으로 반환한다
    outputs = state["outputs"]  # 지정한 위치에서 출력값을 읽는다
    scope = outputs["management_env"]["value"]  # 등록 스택 상태의 범위를 정한다
    region, project = scope["AWS_REGION"], scope["MGMT_AWS_PROJECT"]  # 리전, 프로젝트를 결과에서 나누어 받는다
    vpc_id = outputs["vpc_id"]["value"]  # 등록 스택 상태의 VPC ID를 정한다
    vpcs = [instance["attributes"] for resource in state["resources"]  # VPC 목록 값을 결정할 조건을 비교한다
            if resource["mode"] == "managed" and resource["type"] == "aws_vpc"  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
            for instance in resource["instances"]]  # 등록 스택 상태에서 인스턴스를 하나씩 처리한다
    if len(vpcs) != 1:  # 등록 스택 상태에서 항목 수가 허용 범위에 있는지 확인한다
        raise ValueError("Expected exactly one managed VPC")  # 등록 스택 상태에서 ValueError을 호출부에 전달한다
    vpc, = vpcs  # VPC를 관련 항목에 포함한다
    account = vpc["owner_id"]  # 지정한 위치에서 계정을 읽는다
    tags = vpc.get("tags_all") or vpc.get("tags") or {}  # tags_all 항목을 읽어 태그 목록 값으로 사용한다
    if (not re.fullmatch(r"[a-z][a-z0-9-]{1,31}", region) or not PROJECT.fullmatch(project)  # re.fullmatch 조건이 성립하지 않는 경우를 처리한다
            or not VPC.fullmatch(vpc_id) or not ACCOUNT.fullmatch(account)  # 앞 조건이 거짓이면 이 조건도 검사한다
            or vpc["id"] != vpc_id or tags.get("Project") != project  # 앞 조건이 거짓이면 이 조건도 검사한다
            or not re.fullmatch(r"arn:aws(?:-[a-z0-9-]+)?:" + f"ec2:{region}:{account}:vpc/{vpc_id}", vpc["arn"])):  # 앞 조건이 거짓이면 이 조건도 검사한다
        raise ValueError("Terraform VPC ownership does not match")  # 등록 스택 상태에서 ValueError을 호출부에 전달한다
    return StateScope(str(UUID(state["lineage"])), region, project, vpc_id, account,  # StateScope 호출 결과를 반환한다
                      str(ipaddress.IPv4Network(vpc["cidr_block"])))  # 등록 스택 상태에서 str을 호출한다


def local_states(roots):  # roots을 받아 등록 스택 상태의 local_states 작업을 처리한다
    for kind, base in roots.items():  # 등록 스택 상태에서 kind, base를 하나씩 처리한다
        if not base.is_dir():  # base.is_dir 조건이 성립하지 않는 경우를 처리한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        for directory in base.iterdir():  # 등록 스택 상태에서 디렉터리를 하나씩 처리한다
            reference = f"{kind}:{directory.name}"  # reference를 현재 값에 맞춰 구성한다
            try:  # 등록 스택 상태 작업 중 발생할 예외를 이 범위에서 처리한다
                root = state_root(roots, reference)  # state_root 호출 결과를 루트 값으로 사용한다
                if not any(path.is_file() and not path.is_symlink() and path.name.endswith((".tf", ".tf.json"))  # 등록 스택 상태에서 조건을 만족하는 항목이 없는지 확인한다
                           for path in root.iterdir()):  # 등록 스택 상태에서 경로를 하나씩 처리한다
                    continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                yield reference, owned_scope(read_state(root))  # 등록 스택 상태 결과를 하나씩 넘기고 다음 호출을 기다린다
            except (OSError, ValueError, TypeError, KeyError, AttributeError):  # 등록 스택 상태에서 OSError, ValueError, TypeError을 받아 처리한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다


def matches_vpc(scope: StateScope, region: str, vpc: dict) -> bool:  # 등록 스택 상태에서 vpc 조건을 확인한다
    project = next((tag["Value"] for tag in vpc.get("Tags", ()) if tag["Key"] == "Project"), None)  # 값 항목을 읽어 프로젝트 값으로 사용한다
    return (region, vpc.get("VpcId"), vpc.get("OwnerId"), project, vpc.get("State")) == (  # 등록 스택 상태의 조건 충족 여부를 반환한다
        scope.region, scope.vpc_id, scope.account, scope.project, "available",  # 범위를 matches_vpc 처리에 사용한다
    )  # matches_vpc의 인수 구성을 마친다


def web_state_root(row: dict, roots) -> Path:  # 등록 스택 상태의 web_state_root 결과를 Path 형식으로 반환한다
    reference = row.get("state_source") or f"workspace:{row['stack_id']}"  # 상태 원본 항목을 읽어 reference 값으로 사용한다
    return state_root(roots, reference)  # state_root 호출 결과를 반환한다


def web_state_scope(row: dict, roots, *, follow_vpc_replacement: bool = False) -> StateScope:  # 등록 스택 상태의 web_state_scope 결과를 StateScope 형식으로 반환한다
    scope = owned_scope(read_state(web_state_root(row, roots)))  # owned_scope 호출 결과를 범위 값으로 사용한다
    if (scope.lineage, scope.region, scope.project) != (row["terraform_lineage"], row["region"], row["project"]):  # terraform_lineage 값이 비교 기준과 일치하는지 확인한다
        raise ValueError("Registered Terraform state scope changed")  # 등록 스택 상태에서 ValueError을 호출부에 전달한다
    if row.get("vpc_id") and (scope.account != row.get("vpc_owner")  # 등록 스택 상태의 VPC 식별자 조건을 검사한다
                              or (not follow_vpc_replacement and scope.vpc_id != row["vpc_id"])):  # 앞 조건이 거짓이면 이 조건도 검사한다
        raise ValueError("Registered Terraform VPC changed")  # 등록 스택 상태에서 ValueError을 호출부에 전달한다
    return scope  # 범위를 호출부에 반환한다


def web_rows(ops: Path) -> list[dict]:  # 등록 스택 상태의 web_rows 결과를 list[dict] 형식으로 반환한다
    try:  # 등록 스택 상태 작업 중 발생할 예외를 이 범위에서 처리한다
        rows = json.loads((ops / "terraform/web-stacks.json").read_bytes())["stacks"]  # JSON을 해석해 조회한 행을 얻는다
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):  # 등록 스택 상태에서 예상한 자료형과 다른지 확인한다
            raise ValueError("Invalid web stack list")  # 등록 스택 상태에서 ValueError을 호출부에 전달한다
        # Only VPC stacks belong in Ansible, monitoring and CCE discovery.
        return [row for row in rows if row.get("vpc_mode") not in ("pending", "terraform")]  # VPC와 서비스가 없는 스택은 Ansible 워커에 전달하지 않는다
    except FileNotFoundError:  # 등록 스택 상태에서 FileNotFoundError을 받아 처리한다
        return []  # 등록 스택 상태 처리 결과를 호출부에 반환한다


WORKER_INDEX = "vpc-runtimes.json"  # 등록 스택 상태의 워커 순번을 정한다
