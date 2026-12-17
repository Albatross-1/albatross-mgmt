"""Web-managed stack records and local Terraform state registration."""  # 스택 등록의 용도와 사용 조건을 설명한다

import json  # 스택 등록에 필요한 json 모듈을 불러온다
import os  # 스택 등록에 필요한 os 모듈을 불러온다
import tempfile  # 스택 등록에 필요한 tempfile 모듈을 불러온다
from contextlib import contextmanager  # contextlib에서 contextmanager을 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from uuid import uuid4  # uuid에서 uuid4를 가져온다

from fastapi import HTTPException  # fastapi에서 HTTPException을 가져온다
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_validator  # pydantic에서 BaseModel 등 6개 이름을 가져온다

from .stack_state import ACCOUNT, PROJECT, api_roots, local_states, matches_vpc, read_state  # stack_state에서 ACCOUNT 등 6개 이름을 가져온다
from .stacks import (  # stacks 모듈에서 스택 등록에 필요한 이름을 가져온다
    StackConfig, StackId, StackRegistry, VpcId, VpcMode, load_stack_registry, load_web_stack_registry, web_registry_path,  # 스택 설정을 관련 항목에 포함한다
)  # 스택 등록의 인수 구성을 마친다
from .terraform_configurations import CONFIGURATION_ID, WORKTREE, catalogue, configuration_modes  # terraform_configurations에서 CONFIGURATION_ID 등 4개 이름을 가져온다
from .terraform.contracts import TerraformTarget  # 검토한 Plan의 실행 범위를 기준으로 등록한다
from .terraform_execution import write_runtime_json  # terraform_execution에서 write_runtime_json을 가져온다


class StackFields(BaseModel):  # 스택 등록 요청이나 응답에서 StackFields을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    display_name: str | None = Field(default=None, min_length=1, max_length=80)  # 표시 이름 필드의 허용값과 기본 동작을 지정한다
    configuration_id: str | None = Field(default=None, pattern=CONFIGURATION_ID)  # 스택 등록에서 허용하는 입력 형식을 정규식으로 제한한다

    @field_validator("display_name", mode="before")  # 모델 검증 과정에서 아래 검사를 수행한다
    @classmethod  # 스택 등록에 classmethod 데코레이터를 적용한다
    def trim_name(cls, value):  # 값을 받아 스택 등록의 trim_name 작업을 처리한다
        return value.strip() if isinstance(value, str) else value  # strip 호출 결과를 반환한다


class StackCreate(StackFields):  # 스택 등록 관련 데이터와 동작을 StackCreate 클래스에 모은다
    display_name: str = Field(min_length=1, max_length=80)  # 표시 이름 필드의 허용값과 기본 동작을 지정한다
    region: str = Field(pattern=r"^[a-z][a-z0-9-]{1,31}$")  # 스택 등록에서 허용하는 입력 형식을 정규식으로 제한한다
    vpc_mode: VpcMode = "pending"  # 이름과 리전만 받으면 첫 Plan을 기다리는 스택을 등록한다
    vpc_id: VpcId | None = None  # VPC ID 값이 아직 없음을 나타낸다

    @model_validator(mode="after")  # 모델 검증 과정에서 아래 검사를 수행한다
    def validate_choice(self):  # 스택 등록 입력값이 모델의 조건에 맞는지 검증한다
        if self.vpc_mode == "pending" and (self.configuration_id is not None or self.vpc_id is not None):  # 등록 요청으로 폴더나 VPC를 미리 연결할 수 없다
            raise ValueError("Choose the Terraform folder when planning")  # 기존 모드의 명시적 등록 형식은 아래에서 따로 검증한다
        if self.vpc_mode in ("new", "terraform") and (not self.configuration_id or self.vpc_id):  # 스택 등록의 VPC 식별자 조건을 검사한다
            raise ValueError("Choose a configuration without an existing VPC")  # 스택 등록에서 ValueError을 호출부에 전달한다
        if self.vpc_mode == "existing" and not self.vpc_id:  # 스택 등록의 VPC 식별자 조건을 검사한다
            raise ValueError("Select the VPC to connect")  # 스택 등록에서 ValueError을 호출부에 전달한다
        return self  # self을 호출부에 반환한다


class StackUpdate(StackFields):  # 스택 등록 관련 데이터와 동작을 StackUpdate 클래스에 모은다
    @model_validator(mode="after")  # 모델 검증 과정에서 아래 검사를 수행한다
    def require_update(self):  # 스택 등록 입력값이 모델의 조건에 맞는지 검증한다
        if not self.display_name and not self.configuration_id:  # self.display_name 조건이 성립하지 않는 경우를 처리한다
            raise ValueError("Provide a display name or configuration")  # 스택 등록에서 ValueError을 호출부에 전달한다
        return self  # self을 호출부에 반환한다


class StackVisibility(BaseModel):  # 스택 등록 요청이나 응답에서 StackVisibility를 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid", strict=True)  # 모델에 정의하지 않은 필드를 거부한다

    hidden: bool  # hidden 필드의 자료형을 지정한다


VISIBILITY_FILE = "web-stack-visibility.json"  # 스택 등록의 VISIBILITY_FILE를 정한다
HIDDEN_STACK_IDS = TypeAdapter(set[StackId])  # TypeAdapter 호출 결과를 HIDDEN_STACK_IDS 값으로 사용한다


def registration_error(status, code, message):  # 상태, 코드를 받아 스택 등록의 registration_error 작업을 처리한다
    return HTTPException(status, detail={"code": code, "message": message})  # HTTPException 호출 결과를 반환한다


@contextmanager  # 작업 전후의 자원 관리를 한 곳에서 처리한다
def registry_lock():  # 스택 등록에서 registry_lock 작업을 처리한다
    registry = web_registry_path()  # web_registry_path 호출 결과를 등록 정보 값으로 사용한다
    if registry is None or os.name != "posix" or not registry.parent.is_dir():  # 등록 정보 값이 있는지 확인한다
        raise registration_error(503, "STACK_REGISTRATION_DISABLED", "웹 스택을 저장할 관리 VM 경로를 확인하세요.")  # 스택 등록 처리를 중단하고 STACK_REGISTRATION_DISABLED 오류를 알린다
    import fcntl  # 스택 등록에 필요한 fcntl 모듈을 불러온다

    try:  # 스택 등록 작업 중 발생할 예외를 이 범위에서 처리한다
        descriptor = os.open(registry.with_suffix(".lock"), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)  # open 호출 결과를 descriptor 값으로 사용한다
        with os.fdopen(descriptor, "r+b") as lock:  # 같은 스택 등록 작업이 겹치지 않도록 잠금을 유지한다
            fcntl.flock(lock, fcntl.LOCK_EX)  # 스택 등록에서 flock을 호출한다
            yield registry  # 스택 등록 결과를 하나씩 넘기고 다음 호출을 기다린다
    except OSError:  # 스택 등록에서 OSError을 받아 처리한다
        raise registration_error(503, "STACK_REGISTRATION_UNAVAILABLE", "관리 VM에 스택을 저장하지 못했습니다.") from None  # 스택 등록 처리를 중단하고 STACK_REGISTRATION_UNAVAILABLE 오류를 알린다


def current_stacks() -> list[StackConfig]:  # 스택 등록의 current_stacks 결과를 list[StackConfig] 형식으로 반환한다
    registry: StackRegistry | None = load_stack_registry()  # load_stack_registry 호출 결과를 등록 정보 값으로 사용한다
    return registry.stacks if registry else []  # 스택 등록 처리 결과를 호출부에 반환한다


def hidden_stack_ids(registry: Path | None) -> set[str]:  # 스택 등록의 hidden_stack_ids 결과를 set[str] 형식으로 반환한다
    if registry is None:  # 등록 정보 값이 있는지 확인한다
        return set()  # set 호출 결과를 반환한다
    try:  # 스택 등록 작업 중 발생할 예외를 이 범위에서 처리한다
        saved = json.loads(registry.with_name(VISIBILITY_FILE).read_bytes())  # JSON을 해석해 저장된을 얻는다
        return HIDDEN_STACK_IDS.validate_python(saved["hidden"])  # validate_python 호출 결과를 반환한다
    except FileNotFoundError:  # 스택 등록에서 FileNotFoundError을 받아 처리한다
        return set()  # set 호출 결과를 반환한다
    except (OSError, KeyError, ValueError, TypeError):  # 스택 등록에서 OSError, KeyError, ValueError을 받아 처리한다
        raise registration_error(503, "STACK_VISIBILITY_UNAVAILABLE", "숨긴 VPC 목록을 읽지 못했습니다.") from None  # 스택 등록 처리를 중단하고 STACK_VISIBILITY_UNAVAILABLE 오류를 알린다


def set_stack_hidden(stack_id: str, hidden: bool) -> None:  # 스택 등록에서 stack_hidden을 설정한다
    with registry_lock() as registry:  # 같은 스택 등록 작업이 겹치지 않도록 잠금을 유지한다
        if not any(stack.stack_id == stack_id for stack in current_stacks()):  # 스택 등록에서 조건을 만족하는 항목이 없는지 확인한다
            raise registration_error(404, "STACK_NOT_FOUND", "등록된 스택을 찾지 못했습니다.")  # 스택 등록 처리를 중단하고 STACK_NOT_FOUND 오류를 알린다
        hidden_ids = hidden_stack_ids(registry)  # hidden_stack_ids 호출 결과를 hidden_ids 값으로 사용한다
        if (stack_id in hidden_ids) == hidden:  # 스택 등록의 스택 식별자 조건을 검사한다
            return  # 스택 등록 처리를 여기서 끝낸다
        if hidden:  # hidden 조건에 따라 스택 등록 처리를 나눈다
            hidden_ids.add(stack_id)  # hidden_ids에 항목을 추가한다
        else:  # 스택 등록에서 앞 조건에 해당하지 않는 경우를 처리한다
            hidden_ids.discard(stack_id)  # hidden_ids을 목록에서 뺀다
        write_runtime_json(registry.with_name(VISIBILITY_FILE), {"hidden": sorted(hidden_ids)})  # 스택 등록에서 write_runtime_json을 호출한다


def check_configuration(configuration_id: str, mode: VpcMode):  # 스택 등록에서 구성을 점검한다
    root = catalogue().get(configuration_id)  # catalogue 호출 결과를 루트 값으로 사용한다
    if root is None or mode not in configuration_modes(root):  # 루트 값이 있는지 확인한다
        raise registration_error(409, "STACK_CONFIGURATION_UNSUPPORTED", "스택 유형에 맞는 Terraform 구성을 선택하세요.")  # 스택 등록 처리를 중단하고 STACK_CONFIGURATION_UNSUPPORTED 오류를 알린다


def vpc_registered(stacks, region: str, vpc_id: str, project_tag: str | None) -> bool:  # 스택 등록에서 vpc_registered 조건을 판정한다
    return any(stack.vpc_mode not in ("pending", "terraform") and stack.region == region and (  # any 호출 결과를 반환한다
        stack.vpc_id == vpc_id or (stack.vpc_id is None and stack.project == project_tag)  # 스택 등록 값과 기대값을 비교한다
    ) for stack in stacks)  # 스택 등록의 각 항목을 조건에 맞춰 변환한다


def vpc_metadata(vpc) -> dict:  # 스택 등록의 vpc_metadata 결과를 dict 형식으로 반환한다
    owner = vpc.get("OwnerId", "")  # 소유자 ID 항목을 읽어 소유자 값으로 사용한다
    project = next((tag["Value"] for tag in vpc.get("Tags", ()) if tag["Key"] == "Project"), "")  # 값 항목을 읽어 프로젝트 값으로 사용한다
    return {"vpc_owner": owner if ACCOUNT.fullmatch(owner) else None,  # 스택 등록 처리 결과를 호출부에 반환한다
            "vpc_project": project if PROJECT.fullmatch(project) else None}  # VPC 프로젝트 항목에 대응하는 값을 지정한다


def choose_state(candidates, registry: Path, stack: StackConfig, existing, vpc) -> dict:  # 스택 등록의 choose_state 결과를 dict 형식으로 반환한다
    targets = Path(os.getenv("MGMT_TERRAFORM_TARGETS_FILE", "") or registry.with_name("targets.json"))  # 대상 목록을 MGMT_TERRAFORM_TARGETS_FILE에서 읽는다
    try:  # 스택 등록 작업 중 발생할 예외를 이 범위에서 처리한다
        claimed = {target["lineage"] for target in json.loads(targets.read_bytes())}  # JSON을 해석해 claimed를 얻는다
    except FileNotFoundError:  # 스택 등록에서 FileNotFoundError을 받아 처리한다
        claimed = set()  # claimed 항목을 모을 빈 공간을 준비한다
    except (OSError, KeyError, TypeError, ValueError):  # 스택 등록에서 OSError, KeyError, TypeError을 받아 처리한다
        return {}  # 스택 등록 처리 결과를 호출부에 반환한다
    others = [other for other in existing if other.stack_id != stack.stack_id]  # others 값을 결정할 조건을 비교한다
    claimed.update(str(other.terraform_lineage) for other in others if other.terraform_lineage)  # claimed를 갱신한다
    projects = {other.project for other in others}  # projects 값을 결정할 조건을 비교한다
    matches = [(reference, scope) for reference, scope in candidates if matches_vpc(scope, stack.region, vpc)]  # matches 값을 결정할 조건을 비교한다
    if len(matches) != 1:  # 스택 등록에서 항목 수가 허용 범위에 있는지 확인한다
        return {}  # 스택 등록 처리 결과를 호출부에 반환한다
    reference, scope = matches.pop()  # reference, 범위를 결과에서 나누어 받는다
    if scope.lineage in claimed or scope.project in projects:  # scope.lineage 조건에 따라 스택 등록 처리를 나눈다
        return {}  # 스택 등록 처리 결과를 호출부에 반환한다
    return {"state_source": reference, "terraform_lineage": scope.lineage, "project": scope.project,  # 스택 등록 처리 결과를 호출부에 반환한다
            "configuration_id": WORKTREE, **vpc_metadata(vpc)}  # 구성 ID 항목에 대응하는 값을 지정한다


def empty_web_state(registry: Path, stack: StackConfig) -> bool:  # 스택 등록에서 empty_web_state 조건을 판정한다
    root = registry.parent / stack.stack_id  # 스택 등록의 루트를 정한다
    if not root.exists() and not root.is_symlink():  # 심볼릭 링크를 통한 경로 변경을 검사한다
        return not stack.configuration_id  # 스택 등록의 조건 충족 여부를 반환한다
    if root.resolve() != root or (root / ".terraform.tfstate.lock.info").exists():  # root.resolve 값이 비교 기준과 일치하는지 확인한다
        return False  # 스택 등록 조건의 판정 결과를 거짓으로 반환한다
    try:  # 스택 등록 작업 중 발생할 예외를 이 범위에서 처리한다
        current = read_state(root)  # read_state 호출 결과를 현재 값으로 사용한다
        return (current["lineage"], current["serial"]) == (str(stack.terraform_lineage), 0) and not (  # 스택 등록의 조건 충족 여부를 반환한다
            current["resources"] or current["outputs"]  # 현재를 empty_web_state 처리에 사용한다
        )  # empty_web_state의 인수 구성을 마친다
    except (OSError, KeyError, TypeError, ValueError):  # 스택 등록에서 OSError, KeyError, TypeError을 받아 처리한다
        return False  # 스택 등록 조건의 판정 결과를 거짓으로 반환한다


def link_existing_states(stacks, describe):  # 스택 목록, describe를 받아 스택 등록의 link_existing_states 작업을 처리한다
    """Update old web-only VPC cards when their original local workspace is found."""  # 스택 등록의 용도와 사용 조건을 설명한다
    registry = web_registry_path()  # web_registry_path 호출 결과를 등록 정보 값으로 사용한다
    runtime = os.getenv("MGMT_TERRAFORM_RUN_DIR")  # 런타임을 MGMT_TERRAFORM_RUN_DIR에서 읽는다
    pending = [registered_stack for registered_stack in stacks if registered_stack.vpc_mode == "existing" and not registered_stack.state_source]  # 대기 중인 값을 결정할 조건을 비교한다
    if not (registry and runtime and pending and Path(runtime).is_dir()):  # 등록 정보 조건이 성립하지 않는 경우를 처리한다
        return stacks  # 스택 목록을 호출부에 반환한다
    from .terraform_execution import TerraformExecutor, TerraformTarget, ExecutionError  # terraform_execution에서 TerraformExecutor 등 3개 이름을 가져온다

    candidates = list(local_states(api_roots(registry)))  # 스택 등록의 candidates을 정한다
    actions = []  # 작업 목록 항목을 모을 빈 공간을 준비한다
    for stack in pending:  # 스택 등록에서 스택을 하나씩 처리한다
        if not any(scope.vpc_id == stack.vpc_id and scope.region == stack.region for _, scope in candidates):  # 스택 등록에서 조건을 만족하는 항목이 없는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        if (vpc := describe(stack.region, stack.vpc_id)) is not None:  # VPC 값이 있는지 확인한다
            actions.append((stack.stack_id, vpc))  # 작업 목록에 항목을 추가한다
    if not actions:  # 작업 목록 조건이 성립하지 않는 경우를 처리한다
        return stacks  # 스택 목록을 호출부에 반환한다

    changed = False  # 변경된을 거짓으로 설정한다
    with registry_lock():  # 같은 스택 등록 작업이 겹치지 않도록 잠금을 유지한다
        web = load_web_stack_registry()  # load_web_stack_registry 호출 결과를 Web 값으로 사용한다
        for stack_id, vpc in actions:  # 스택 등록에서 stack_id, vpc를 하나씩 처리한다
            for index, stack in enumerate(web.stacks):  # 스택 등록에서 index, stack을 하나씩 처리한다
                if stack.stack_id != stack_id or stack.state_source or not empty_web_state(registry, stack):  # 스택 등록의 스택 식별자 조건을 검사한다
                    continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                changes = choose_state(candidates, registry, stack, current_stacks(), vpc)  # choose_state 호출 결과를 변경 목록 값으로 사용한다
                if not changes:  # 변경 목록 조건이 성립하지 않는 경우를 처리한다
                    break  # 스택 등록의 현재 반복을 끝낸다
                old = TerraformTarget(stack_id=stack_id, project=stack.project, region=stack.region,  # TerraformTarget 호출 결과를 이전 값으로 사용한다
                                      root=registry.parent / stack_id, lineage=stack.terraform_lineage)  # 스택 등록의 루트를 정한다
                try:  # 스택 등록 작업 중 발생할 예외를 이 범위에서 처리한다
                    with TerraformExecutor(old, Path(runtime), "").reserve():  # 스택 등록 처리 후 자원을 정리할 수 있게 범위를 정한다
                        if not empty_web_state(registry, stack):  # 비어 있는 Web 상태 조건이 성립하지 않는 경우를 처리한다
                            break  # 스택 등록의 현재 반복을 끝낸다
                        web.stacks[index] = StackConfig.model_validate({**stack.model_dump(), **changes})  # web.stacks에 키별 값을 기록한다
                        write_runtime_json(registry, web.model_dump(mode="json", exclude_none=True))  # 스택 등록에서 write_runtime_json을 호출한다
                        changed = True  # 변경된을 참으로 설정한다
                except (OSError, ExecutionError):  # 스택 등록에서 OSError, ExecutionError을 받아 처리한다
                    pass  # 이 분기에서는 추가 처리 없이 진행한다
                break  # 스택 등록의 현재 반복을 끝낸다
    return current_stacks() if changed else stacks  # current_stacks 호출 결과를 반환한다


def initialize_state(registry: Path, stack: StackConfig):  # 스택 등록에서 상태를 초기화한다
    root = registry.parent / stack.stack_id  # 스택 등록의 루트를 정한다
    state = {"version": 4, "terraform_version": "1.17.2", "serial": 0, "lineage": str(stack.terraform_lineage),  # 스택 등록의 상태를 정한다
             "outputs": {}, "resources": []}  # 출력값 항목에 대응하는 값을 지정한다
    if root.exists() or root.is_symlink():  # 심볼릭 링크를 통한 경로 변경을 검사한다
        previous = root / "terraform.tfstate"  # 스택 등록의 이전을 정한다
        if (root.is_symlink() or previous.is_symlink() or not previous.is_file()  # 심볼릭 링크를 통한 경로 변경을 검사한다
                or json.loads(previous.read_bytes()) != state):  # 앞 조건이 거짓이면 이 조건도 검사한다
            raise registration_error(409, "STACK_STATE_EXISTS", "이 스택의 기존 Terraform 상태를 확인하세요.")  # 스택 등록 처리를 중단하고 STACK_STATE_EXISTS 오류를 알린다
        return  # 스택 등록 처리를 여기서 끝낸다
    with tempfile.TemporaryDirectory(dir=registry.parent, prefix=".new-stack-") as directory:  # 스택 등록 처리 후 자원을 정리할 수 있게 범위를 정한다
        staging = Path(directory) / "state"  # Path 호출 결과를 staging 값으로 사용한다
        staging.mkdir(mode=0o700)  # 스택 등록에서 mkdir을 호출한다
        write_runtime_json(staging / "terraform.tfstate", state)  # 스택 등록에서 write_runtime_json을 호출한다
        staging.rename(root)  # 스택 등록에서 rename를 호출한다


def register_stack(body: StackCreate, project_tag: str | None, vpc: dict | None = None) -> StackConfig:  # 스택 등록에서 스택을 등록한다
    with registry_lock() as registry:  # 같은 스택 등록 작업이 겹치지 않도록 잠금을 유지한다
        existing = current_stacks()  # current_stacks 호출 결과를 existing 값으로 사용한다
        if body.vpc_id and vpc_registered(existing, body.region, body.vpc_id, project_tag):  # 스택 등록의 VPC 식별자 조건을 검사한다
            raise registration_error(409, "VPC_ALREADY_REGISTERED", "이미 연결된 VPC입니다.")  # 스택 등록 처리를 중단하고 VPC_ALREADY_REGISTERED 오류를 알린다
        if body.configuration_id:  # body.configuration_id 조건에 따라 스택 등록 처리를 나눈다
            check_configuration(body.configuration_id, body.vpc_mode)  # 스택 등록에서 check_configuration을 호출한다
        stack_id = "stack-" + uuid4().hex[:12]  # 스택 등록의 스택 ID를 정한다
        stack = StackConfig(stack_id=stack_id, display_name=body.display_name, region=body.region, project=stack_id,  # StackConfig 호출 결과를 스택 값으로 사용한다
                            vpc_mode=body.vpc_mode, vpc_id=body.vpc_id, configuration_id=body.configuration_id,  # 스택 등록의 VPC 실행 모드를 정한다
                            terraform_lineage=uuid4(), **(vpc_metadata(vpc) if vpc else {}))  # 조건에 맞춰 terraform_lineage를 선택한다
        if vpc:  # VPC 조건에 따라 스택 등록 처리를 나눈다
            changes = choose_state(local_states(api_roots(registry)), registry, stack, existing, vpc)  # choose_state 호출 결과를 변경 목록 값으로 사용한다
            if changes:  # 변경 목록 조건에 따라 스택 등록 처리를 나눈다
                stack = StackConfig.model_validate({**stack.model_dump(), **changes})  # model_validate 호출 결과를 스택 값으로 사용한다
        if (stack.vpc_mode == "pending" or stack.configuration_id) and not stack.state_source:  # 선택할 폴더와 무관하게 스택별 빈 state는 한 번만 만든다
            initialize_state(registry, stack)  # 스택 등록에서 initialize_state를 호출한다
        web = load_web_stack_registry()  # load_web_stack_registry 호출 결과를 Web 값으로 사용한다
        web.stacks.append(stack)  # web.stacks에 항목을 추가한다
        write_runtime_json(registry, web.model_dump(mode="json", exclude_none=True))  # 스택 등록에서 write_runtime_json을 호출한다
    return stack  # 스택을 호출부에 반환한다


@contextmanager  # 실행 접수가 실패하면 등록부를 승인 전 상태로 되돌린다
def bind_first_configuration(target: TerraformTarget):  # 실행 잠금을 보유한 최초 승인 요청에서만 호출한다
    with registry_lock() as registry:  # 이름 변경과 다른 스택 등록이 동시에 들어와도 최신 목록을 기준으로 쓴다
        web = load_web_stack_registry()  # 다른 스택의 등록 정보와 기존 state는 변경하지 않는다
        for index, stack in enumerate(web.stacks):  # 표시 이름이 아니라 등록 ID로 찾는다
            if stack.stack_id != target.stack_id:  # 다른 스택의 폴더는 건드리지 않는다
                continue  # 다음 등록 항목을 확인한다
            if (stack.vpc_mode != "pending" or stack.configuration_id or stack.terraform_lineage != target.lineage  # 다른 요청이 먼저 연결하거나 state가 교체되면 중단한다
                    or stack.region != target.region or stack.project != target.project):  # 계획한 리전과 프로젝트가 그대로인지 확인한다
                break  # 오래된 승인으로 덮어쓰지 않는다
            mode = "terraform" if target.terraform_only else "new"  # 사용자가 선택한 폴더의 서버 측 판정을 사용한다
            check_configuration(target.configuration_id, mode)  # 승인 전에 폴더가 사라지거나 다른 유형으로 바뀌면 거부한다
            web.stacks[index] = stack.model_copy(update={"vpc_mode": mode, "configuration_id": target.configuration_id})  # ID와 lineage를 보존한다
            write_runtime_json(registry, web.model_dump(mode="json", exclude_none=True))  # 등록부만 원자적으로 교체한다
            try:  # 실행 이력이 저장될 때까지 등록부 쓰기 잠금을 유지한다
                yield  # 호출자가 작업을 접수한다
            except BaseException:  # 접수 실패로 실행되지 않은 스택의 폴더를 고정하지 않는다
                web.stacks[index] = stack  # 잠금을 획득할 때 읽은 이름과 상태 계보를 복원한다
                write_runtime_json(registry, web.model_dump(mode="json", exclude_none=True))  # 다른 스택 정보는 그대로 둔다
                raise  # 호출자에게 접수 실패를 전달한다
            return  # 초기화나 state 복사는 필요 없다
        raise registration_error(409, "STACK_CHANGED", "스택이 변경되었습니다. 새로고침 후 계획을 다시 확인하세요.")  # 오래된 화면에서의 승인을 거절한다


def update_stack(stack_id: str, body: StackUpdate) -> StackConfig:  # 스택 등록에서 스택을 갱신한다
    with registry_lock() as registry:  # 같은 스택 등록 작업이 겹치지 않도록 잠금을 유지한다
        current = next((stack for stack in current_stacks() if stack.stack_id == stack_id), None)  # 현재 값을 결정할 조건을 비교한다
        if current is None:  # 현재 값이 있는지 확인한다
            raise registration_error(404, "STACK_NOT_FOUND", "등록된 스택을 찾을 수 없습니다.")  # 스택 등록 처리를 중단하고 STACK_NOT_FOUND 오류를 알린다
        web = load_web_stack_registry()  # load_web_stack_registry 호출 결과를 Web 값으로 사용한다
        changes = {}  # 변경 목록 항목을 모을 빈 공간을 준비한다
        if body.display_name:  # body.display_name 조건에 따라 스택 등록 처리를 나눈다
            changes["display_name"] = body.display_name  # 변경 목록에 키별 값을 기록한다
        if body.configuration_id:  # body.configuration_id 조건에 따라 스택 등록 처리를 나눈다
            if current.vpc_mode != "existing" or current.configuration_id:  # current.vpc_mode 값이 비교 기준과 일치하는지 확인한다
                raise registration_error(409, "STACK_CONFIGURATION_LOCKED", "관측 전용 VPC에만 구성을 연결할 수 있습니다.")  # 스택 등록 처리를 중단하고 STACK_CONFIGURATION_LOCKED 오류를 알린다
            check_configuration(body.configuration_id, "existing")  # 스택 등록에서 check_configuration을 호출한다
            changes["configuration_id"] = body.configuration_id  # 변경 목록에 키별 값을 기록한다
            initialize_state(registry, current)  # 스택 등록에서 initialize_state를 호출한다
        updated = current.model_copy(update=changes)  # model_copy 호출 결과를 수정 값으로 사용한다
        index = next((stack_index for stack_index, item in enumerate(web.stacks) if item.stack_id == stack_id), None)  # 순번 값을 결정할 조건을 비교한다
        if index is not None:  # 순번 값이 있는지 확인한다
            web.stacks[index] = updated  # web.stacks에 키별 값을 기록한다
        else:  # 스택 등록에서 앞 조건에 해당하지 않는 경우를 처리한다
            web.display_names[stack_id] = updated.display_name  # web.display_names에 키별 값을 기록한다
        write_runtime_json(registry, web.model_dump(mode="json", exclude_none=True))  # 스택 등록에서 write_runtime_json을 호출한다
    return updated  # 수정을 호출부에 반환한다
