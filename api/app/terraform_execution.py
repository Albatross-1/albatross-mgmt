import hashlib  # Terraform 실행에 필요한 hashlib 모듈을 불러온다
import json  # Terraform 실행에 필요한 json 모듈을 불러온다
import logging  # Terraform 실행에 필요한 logging 모듈을 불러온다
import os  # Terraform 실행에 필요한 os 모듈을 불러온다
import re  # Terraform 실행에 필요한 re 모듈을 불러온다
import shutil  # Terraform 실행에 필요한 shutil 모듈을 불러온다
import subprocess  # Terraform 실행에 필요한 subprocess 모듈을 불러온다
import sys  # Terraform 실행에 필요한 sys 모듈을 불러온다
import tempfile  # Terraform 실행에 필요한 tempfile 모듈을 불러온다
from contextlib import ExitStack  # contextlib에서 ExitStack을 가져온다
from datetime import UTC, datetime, timedelta  # datetime에서 UTC 등 3개 이름을 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from typing import IO  # typing에서 IO를 가져온다
from uuid import UUID  # uuid에서 UUID를 가져온다

import boto3  # Terraform 실행에 필요한 boto3 모듈을 불러온다
from botocore.exceptions import BotoCoreError, ClientError  # botocore.exceptions에서 BotoCoreError, ClientError을 가져온다

from . import terraform_telegram  # Terraform 실행에 필요한 같은 패키지의 모듈을 불러온다
from .deployment_console import DashboardConsole, dashboard_console, relay_command  # deployment_console에서 DashboardConsole 등 3개 이름을 가져온다
from .stack_state import api_roots, matches_vpc, owned_scope, state_root  # stack_state에서 api_roots 등 4개 이름을 가져온다
from .core.origin import OriginConfigurationError, operation_origin  # core.origin에서 OriginConfigurationError 등 2개 이름을 가져온다
from .stacks import StackConfig, selected_stack, web_registry_path  # stacks에서 StackConfig 등 3개 이름을 가져온다
from .terraform_backup_retention import RETAINED_BUCKET_VARIABLE  # terraform_backup_retention에서 RETAINED_BUCKET_VARIABLE를 가져온다
from .terraform_configurations import initial_folders, ROOT_FILES, has_root_files, validate_backend, without_legacy_account_guard  # terraform_configurations에서 ROOT_FILES 등 4개 이름을 가져온다
from .terraform_runs import ACTIVE, RunStatus, TerraformEvent, TerraformRunDetail, TerraformRunStore  # terraform_runs에서 ACTIVE 등 5개 이름을 가져온다
from .terraform_sandbox import sandbox_socket  # terraform_sandbox에서 sandbox_socket을 가져온다
from .terraform_source_policy import EXTERNAL_VPC_RESOURCES, validate_local_files  # terraform_source_policy에서 EXTERNAL_VPC_RESOURCES을 가져온다
from .terraform_variables import APPROVED_PLAN_EVIDENCE, DESIRED_COUNT, StateFingerprint, VariablePlanPreview, VariableValues  # terraform_variables에서 APPROVED_PLAN_EVIDENCE 등 5개 이름을 가져온다

if sys.platform == "linux":  # sys.platform 값이 비교 기준과 일치하는지 확인한다
    import fcntl  # Terraform 실행에 필요한 fcntl 모듈을 불러온다

logger = logging.getLogger(__name__)  # 모듈 이름으로 Terraform 실행 로그를 구분한다
from .terraform.contracts import (  # terraform.contracts 모듈에서 Terraform 실행에 필요한 이름을 가져온다
    SOURCE,  # 원본을 관련 항목에 포함한다
    Operation,  # Operation을 관련 항목에 포함한다
    BACKUP_REUSE_PLAN_ERRORS,  # BACKUP_REUSE_PLAN_ERRORS을 관련 항목에 포함한다
    NONEMPTY_BUCKET,  # NONEMPTY_BUCKET을 관련 항목에 포함한다
    SAFE_RESOURCE_ADDRESS,  # SAFE_RESOURCE_ADDRESS을 관련 항목에 포함한다
    plan_address,  # 계획 주소를 관련 항목에 포함한다
    blocking_resource_action,  # blocking_resource_action을 관련 항목에 포함한다
    public_blocked_changes,  # public_blocked_changes을 관련 항목에 포함한다
    ExecutionError,  # ExecutionError을 관련 항목에 포함한다
    TerraformTarget,  # Terraform 대상을 관련 항목에 포함한다
    json_digest,  # json_digest을 관련 항목에 포함한다
    write_runtime_json,  # write_runtime_json을 관련 항목에 포함한다
    error_code,  # 오류 코드를 관련 항목에 포함한다
)  # Terraform 실행의 인수 구성을 마친다
from .terraform.local_exec_console import LocalExecConsole  # 하위 Ansible 출력의 공개 범위를 구분한다.
from .terraform.variables import VariablePlans  # terraform.variables에서 VariablePlans을 가져온다
from .terraform.configuration import ConfigurationSources  # terraform.configuration에서 ConfigurationSources을 가져온다
from .terraform.plans import ConfigurationPlans  # terraform.plans에서 ConfigurationPlans을 가져온다
from .terraform.destroy import DestroyService  # terraform.destroy에서 DestroyService를 가져온다
from .terraform.apply import ApplyService  # terraform.apply에서 ApplyService를 가져온다

PLAN_TTL = timedelta(minutes=5)  # timedelta 호출 결과를 PLAN_TTL 값으로 사용한다


def load_runner(stack: StackConfig, *, allow_pending: bool = False) -> "TerraformExecutor":  # 선택한 스택에 등록된 Terraform 실행기만 불러온다
    registry_file = os.getenv("MGMT_TERRAFORM_TARGETS_FILE")  # 등록 정보 파일을 MGMT_TERRAFORM_TARGETS_FILE에서 읽는다
    runtime_dir = os.getenv("MGMT_TERRAFORM_RUN_DIR")  # runtime_dir을 MGMT_TERRAFORM_RUN_DIR에서 읽는다
    executable = shutil.which("terraform")  # which 호출 결과를 executable 값으로 사용한다
    if stack.legacy or not runtime_dir or not executable or sys.platform != "linux":  # stack.legacy 값이 비교 기준과 일치하는지 확인한다
        raise ExecutionError("runner_disabled")  # Terraform 실행 처리를 중단하고 runner_disabled 오류를 알린다

    try:  # Terraform 실행 작업 중 발생할 예외를 이 범위에서 처리한다
        operation_origin()  # Terraform 실행에서 operation_origin을 호출한다
    except OriginConfigurationError as exc:  # Terraform 실행에서 OriginConfigurationError을 받아 처리한다
        raise ExecutionError(str(exc)) from None  # Terraform 실행의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    if stack.terraform_lineage:  # stack.terraform_lineage 조건에 따라 Terraform 실행 처리를 나눈다
        web_path = web_registry_path()  # web_registry_path 호출 결과를 Web 경로 값으로 사용한다
        pending = stack.vpc_mode == "pending"  # 아직 승인한 Terraform 폴더가 없는 스택이다
        if pending and not allow_pending:  # 직접 적용, 삭제, 소스 수정 등은 첫 승인 전까지 허용하지 않는다
            raise ExecutionError("configuration_required")  # 계획 경로에서만 폴더를 선택할 수 있다
        if not web_path or (not pending and not stack.configuration_id):  # 관측 전용 기존 VPC는 계속 보호한다
            raise ExecutionError("stack_observation_only")  # Terraform 실행 처리를 중단하고 stack_observation_only 오류를 알린다
        root = (state_root(api_roots(web_path), stack.state_source) if stack.state_source  # 조건에 맞춰 루트를 선택한다
                else web_path.parent / stack.stack_id)  # 앞의 조건이 맞지 않을 때 적용할 값을 선택한다
        target = TerraformTarget(stack_id=stack.stack_id, project=stack.project, region=stack.region,  # TerraformTarget 호출 결과를 대상 값으로 사용한다
                                 root=root, lineage=stack.terraform_lineage, web_managed=True,  # Terraform 실행의 루트를 정한다
                                 terraform_only=stack.vpc_mode == "terraform",  # terraform_only 값을 결정할 조건을 비교한다
                                 configuration_id=stack.configuration_id, vpc_id=None if stack.state_source else stack.vpc_id,  # 조건에 맞춰 구성 ID를 선택한다
                                 bound_vpc_id=stack.vpc_id if stack.state_source else None,  # 조건에 맞춰 bound_vpc_id를 선택한다
                                 workload_aws_account_id=stack.vpc_owner if stack.state_source else None)  # 조건에 맞춰 워크로드 AWS 계정 ID를 선택한다
        return TerraformExecutor(target, Path(runtime_dir), executable)  # TerraformExecutor 호출 결과를 반환한다
    if not registry_file:  # 등록 정보 파일 조건이 성립하지 않는 경우를 처리한다
        raise ExecutionError("runner_disabled")  # Terraform 실행 처리를 중단하고 runner_disabled 오류를 알린다
    targets = [TerraformTarget.model_validate(item) for item in json.loads(Path(registry_file).read_bytes())]  # JSON을 해석해 대상 목록을 얻는다
    for values in ([target.stack_id for target in targets], [target.lineage for target in targets],  # Terraform 실행에서 값 목록을 하나씩 처리한다
                   [target.root.resolve() for target in targets]):  # Terraform 실행의 각 항목을 조건에 맞춰 변환한다
        if len(set(values)) != len(targets):  # Terraform 실행에서 항목 수가 허용 범위에 있는지 확인한다
            raise ExecutionError("configuration_changed")  # Terraform 실행 처리를 중단하고 configuration_changed 오류를 알린다
    target = next((item for item in targets if item.stack_id == stack.stack_id), None)  # 대상 값을 결정할 조건을 비교한다
    if target is None:  # 대상 값이 있는지 확인한다
        raise ExecutionError("target_unregistered")  # Terraform 실행 처리를 중단하고 target_unregistered 오류를 알린다
    if (target.project, target.region) != (stack.project, stack.region):  # target.project 값이 비교 기준과 일치하는지 확인한다
        raise ExecutionError("configuration_changed")  # Terraform 실행 처리를 중단하고 configuration_changed 오류를 알린다
    return TerraformExecutor(target, Path(runtime_dir), executable)  # TerraformExecutor 호출 결과를 반환한다


class TerraformExecutor(VariablePlans, ConfigurationSources, ConfigurationPlans, DestroyService, ApplyService):  # Terraform 실행 관련 데이터와 동작을 TerraformExecutor 클래스에 모은다
    """실행 잠금과 프로세스 수명은 이 객체가 관리한다."""  # Terraform 실행 모듈의 책임을 문서화한다

    @staticmethod  # 객체 상태를 참조하지 않고 호출할 수 있게 한다
    def current_time() -> datetime:  # 계획의 유효 기간을 UTC로 계산할 기준 시각을 구한다
        return datetime.now(UTC)  # now 호출 결과를 반환한다

    def plan_expires_at(self) -> datetime:  # 관리자가 승인할 수 있는 계획의 만료 시각을 계산한다
        return self.current_time() + PLAN_TTL  # current_time 호출 결과를 반환한다

    def plan_console(self, plan_id: UUID):  # 계획 ID를 스택별 실행 콘솔에 연결한다
        return dashboard_console(self.target.stack_id, str(plan_id))  # dashboard_console 호출 결과를 반환한다

    def __init__(self, target: TerraformTarget, runtime: Path, executable: str):  # Terraform 실행 객체의 초기 상태와 사용할 자원을 설정한다
        self.target = target  # Terraform 실행의 대상을 정한다
        self.root = target.root  # Terraform 실행의 루트를 정한다
        self.runtime = runtime / str(target.lineage)  # Terraform 실행의 런타임을 정한다
        if not runtime.is_dir() or runtime.is_symlink():  # 심볼릭 링크를 통한 경로 변경을 검사한다
            raise ExecutionError("runner_disabled")  # Terraform 실행 처리를 중단하고 runner_disabled 오류를 알린다
        self.runtime.mkdir(mode=0o700, exist_ok=True)  # Terraform 실행에서 mkdir을 호출한다
        if self.runtime.is_symlink() or self.runtime.stat().st_mode & 0o077:  # 심볼릭 링크를 통한 경로 변경을 검사한다
            raise ExecutionError("runner_disabled")  # Terraform 실행 처리를 중단하고 runner_disabled 오류를 알린다
        self.executable = executable  # Terraform 실행의 executable를 정한다
        self.variable_preview_path = self.runtime / "variable-preview.json"  # Terraform 실행의 변수 미리보기 경로를 정한다
        self.variable_plan_path = self.runtime / "variable.tfplan"  # Terraform 실행의 변수 계획 경로를 정한다
        self.applied_variables_path = self.runtime / "applied-variables.json"  # Terraform 실행의 applied_variables_path을 정한다
        self.configuration_preview = self.runtime / "configuration-preview.json"  # Terraform 실행의 구성 미리보기를 정한다
        self.configuration_plan = self.runtime / "configuration.tfplan"  # Terraform 실행의 구성 계획을 정한다
        self.applied_configuration_path = self.runtime / "applied-configuration.json"  # Terraform 실행의 applied_configuration_path을 정한다
        self.configuration_apply_path = self.runtime / "configuration-apply.json"  # Terraform 실행의 configuration_apply_path을 정한다
        self.plugin_cache = self.runtime / "sandbox-plugin-cache"  # Terraform 실행의 plugin_cache를 정한다
        self.environment = {  # Terraform 실행의 실행 환경을 정한다
            "PATH": os.defpath,  # 경로 항목에 대응하는 값을 지정한다
            "HOME": os.environ["HOME"],  # HOME 항목에 대응하는 값을 지정한다
            "TF_IN_AUTOMATION": "1",  # TF_IN_AUTOMATION 항목에 대응하는 값을 지정한다
            "TF_INPUT": "0",  # TF_INPUT 항목에 대응하는 값을 지정한다
            "TF_DATA_DIR": str(self.root / ".terraform"),  # TF_DATA_DIR 항목에 대응하는 값을 지정한다
            "TF_CLI_CONFIG_FILE": os.devnull,  # TF_CLI_CONFIG_FILE 항목에 대응하는 값을 지정한다
            "TF_WORKSPACE": "default",  # TF_WORKSPACE 항목에 대응하는 값을 지정한다
            "AWS_EC2_METADATA_DISABLED": "true",  # AWS EC2 메타데이터 비활성 상태 항목에 대응하는 값을 지정한다
        }  # __init__의 처리 범위를 닫는다
        self.environment.update({  # self.environment을 갱신한다
            variable_name: os.environ[variable_name] for variable_name in (  # 변수 이름 필드의 자료형을 지정한다
                "AWS_PROFILE", "AWS_CONFIG_FILE", "AWS_SHARED_CREDENTIALS_FILE", "AWS_CA_BUNDLE",  # AWS 프로필을 __init__ 처리에 사용한다
            ) if variable_name in os.environ  # 변수 이름을 __init__ 처리에 사용한다
        })  # __init__의 처리 범위를 닫는다
        self.environment.update(AWS_REGION=target.region, AWS_DEFAULT_REGION=target.region)  # self.environment을 갱신한다

    def for_first_folder(self, name: str) -> "TerraformExecutor":  # 첫 Plan에 한정해 선택 폴더를 실행기에 연결한다
        mode = initial_folders().get(name)  # 서버의 허용 목록에서 유형을 확인한다
        if not self.target.pending or not mode:  # 기존 VPC 전용 폴더와 임의 경로는 제외한다
            raise ExecutionError("configuration_not_found")  # 존재하지 않는 폴더로 실행하지 않는다
        target = self.target.model_copy(update={"configuration_id": name, "terraform_only": mode == "terraform"})  # 스택 ID와 state 경로는 고정한다
        return TerraformExecutor(target, self.runtime.parent, self.executable)  # 같은 실행 잠금과 lineage를 공유하고 등록 정보는 그대로 둔다

    def verified_state(self) -> StateFingerprint:  # 계정과 VPC 소유권을 대조하고 현재 state의 일련번호와 해시를 계산한다
        if not self.root.is_absolute() or self.root.resolve(strict=True) != self.root:  # self.root.is_absolute 값이 비교 기준과 일치하는지 확인한다
            raise ExecutionError("configuration_changed")  # Terraform 실행 처리를 중단하고 configuration_changed 오류를 알린다
        data_dir = self.root / ".terraform"  # Terraform 실행의 data_dir을 정한다
        backend = data_dir / "terraform.tfstate"  # Terraform 실행의 backend를 정한다
        if data_dir.is_symlink() or backend.is_symlink() or backend.exists():  # 심볼릭 링크를 통한 경로 변경을 검사한다
            # The registered roots use Terraform's implicit local backend and default state file.
            raise ExecutionError("configuration_changed")  # Terraform 실행 처리를 중단하고 configuration_changed 오류를 알린다
        state_path = self.root / "terraform.tfstate"  # Terraform 실행의 상태 경로를 정한다
        if state_path.is_symlink() or not state_path.is_file() or state_path.stat().st_nlink != 1:  # 심볼릭 링크를 통한 경로 변경을 검사한다
            raise ExecutionError("state_changed")  # Terraform 실행 처리를 중단하고 state_changed 오류를 알린다
        state = state_path.read_bytes()  # read_bytes 호출 결과를 상태 값으로 사용한다
        try:  # Terraform 실행 작업 중 발생할 예외를 이 범위에서 처리한다
            version = json.loads(state)  # JSON을 해석해 버전을 얻는다
            serial = version["serial"]  # 지정한 위치에서 serial을 읽는다
            lineage = version["lineage"]  # 지정한 위치에서 lineage를 읽는다
            if self.target.pending and (serial != 0 or version.get("resources") != [] or version.get("outputs") != {}):  # 새 스택은 생성 당시의 빈 상태에서만 출발한다
                raise ExecutionError("state_changed")  # 외부에서 옮겨온 상태를 새 구성에 연결하지 않는다
            if self.target.bound_vpc_id:  # self.target.bound_vpc_id 조건에 따라 Terraform 실행 처리를 나눈다
                scope = owned_scope(version)  # owned_scope 호출 결과를 범위 값으로 사용한다
                if (scope.vpc_id, scope.region, scope.project, scope.account) != (  # Terraform 실행의 VPC 식별자 조건을 검사한다
                    self.target.bound_vpc_id, self.target.region, self.target.project, self.target.workload_aws_account_id,  # self을 verified_state 처리에 사용한다
                ):  # verified_state의 인수 구성을 마친다
                    raise ExecutionError("configuration_scope")  # Terraform 실행 처리를 중단하고 configuration_scope 오류를 알린다
        except (ValueError, KeyError, TypeError, AttributeError):  # Terraform 실행에서 ValueError, KeyError, TypeError을 받아 처리한다
            raise ExecutionError("state_changed") from None  # Terraform 실행 처리를 중단하고 state_changed 오류를 알린다
        if lineage != str(self.target.lineage) or type(serial) is not int or serial < 0:  # lineage 값이 비교 기준과 일치하는지 확인한다
            raise ExecutionError("state_changed")  # Terraform 실행 처리를 중단하고 state_changed 오류를 알린다
        return StateFingerprint(digest=hashlib.sha256(state).hexdigest(), serial=serial)  # StateFingerprint 호출 결과를 반환한다

    @staticmethod  # 객체 상태를 참조하지 않고 호출할 수 있게 한다
    def remove_legacy_account_guard(root: Path):  # Terraform 실행에서 legacy_account_guard를 제거한다
        # Team templates copied before this release contain this provider setting.
        # Preserve the variable because existing input files and custom code may still use it.
        path = root / "variables.tf"  # Terraform 실행의 경로를 정한다
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:  # 심볼릭 링크를 통한 경로 변경을 검사한다
            return  # Terraform 실행 처리를 여기서 끝낸다
        source = path.read_bytes()  # read_bytes 호출 결과를 원본 값으로 사용한다
        replacement = without_legacy_account_guard(source)  # without_legacy_account_guard 호출 결과를 replacement 값으로 사용한다
        if source == replacement:  # 원본 값이 비교 기준과 일치하는지 확인한다
            return  # Terraform 실행 처리를 여기서 끝낸다
        with tempfile.NamedTemporaryFile(dir=root, prefix=".albatross-source-", delete=False) as pending:  # Terraform 실행 처리 후 자원을 정리할 수 있게 범위를 정한다
            temporary = Path(pending.name)  # Path 호출 결과를 temporary 값으로 사용한다
            try:  # Terraform 실행 작업 중 발생할 예외를 이 범위에서 처리한다
                pending.write(replacement)  # 대기 중인을 기록한다
                pending.flush()  # Terraform 실행에서 flush을 호출한다
                temporary.chmod(path.stat().st_mode & 0o777)  # Terraform 실행에서 chmod를 호출한다
                temporary.replace(path)  # Terraform 실행에서 replace를 호출한다
            finally:  # Terraform 실행 성공 여부와 관계없이 마무리한다
                temporary.unlink(missing_ok=True)  # 처리에 사용한 temporary 파일을 삭제한다

    def validate_registered_root(self):  # Terraform 실행에서 등록된 루트를 검증한다
        # Legacy roots can still be used to destroy already-applied infrastructure.
        if not has_root_files(self.root):  # has_root_files 조건이 성립하지 않는 경우를 처리한다
            raise ExecutionError("configuration_unavailable")  # Terraform 실행 처리를 중단하고 configuration_unavailable 오류를 알린다
        for path in self.root.iterdir():  # Terraform 실행에서 경로를 하나씩 처리한다
            if path.name.endswith(ROOT_FILES):  # path.name.endswith 조건에 따라 Terraform 실행 처리를 나눈다
                if path.is_symlink() or not path.is_file():  # 심볼릭 링크를 통한 경로 변경을 검사한다
                    raise ExecutionError("configuration_unavailable")  # Terraform 실행 처리를 중단하고 configuration_unavailable 오류를 알린다
                try:  # Terraform 실행 작업 중 발생할 예외를 이 범위에서 처리한다
                    validate_backend(path.name, path.read_bytes())  # Terraform 실행에서 validate_backend를 호출한다
                except ValueError:  # Terraform 실행에서 ValueError을 받아 처리한다
                    raise ExecutionError("configuration_unavailable") from None  # Terraform 실행 처리를 중단하고 configuration_unavailable 오류를 알린다

    def aws_session(self):  # Terraform 실행에서 aws_session 작업을 처리한다
        return boto3.Session(profile_name=self.environment.get("AWS_PROFILE"))  # Session 호출 결과를 반환한다

    def reserve(self) -> IO[bytes]:  # Terraform 실행의 reserve 결과를 IO[bytes] 형식으로 반환한다
        lock = (self.runtime / "execution.lock").open("a+b")  # Terraform 실행의 잠금을 정한다
        try:  # Terraform 실행 작업 중 발생할 예외를 이 범위에서 처리한다
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # Terraform 실행에서 flock을 호출한다
            if (self.root / ".terraform.tfstate.lock.info").exists():  # self.root 조건에 따라 Terraform 실행 처리를 나눈다
                raise ExecutionError("state_busy")  # Terraform 실행 처리를 중단하고 state_busy 오류를 알린다
            if self.target.pending:  # 첫 승인을 기다리던 요청은 잠금을 얻은 뒤 등록 상태를 다시 본다
                registered = selected_stack(self.target.stack_id)  # 실행 잠금을 획득한 뒤 등록부를 다시 읽는다
                if (registered.terraform_lineage != self.target.lineage  # 다른 스택의 상태 파일을 쓰지 않는다
                        or registered.vpc_mode != "pending" or registered.region != self.target.region  # 대기 중 다른 요청이 연결한 스택을 덮어쓰지 않는다
                        or registered.project != self.target.project):  # 다른 프로젝트의 진행 요청도 거부한다
                    raise ExecutionError("state_changed")  # Terraform 실행 처리를 중단하고 state_changed 오류를 알린다
        except BlockingIOError:  # Terraform 실행에서 BlockingIOError을 받아 처리한다
            lock.close()  # 잠금을 닫는다
            raise ExecutionError("state_busy") from None  # Terraform 실행 처리를 중단하고 state_busy 오류를 알린다
        except BaseException:  # Terraform 실행에서 BaseException을 받아 처리한다
            lock.close()  # 잠금을 닫는다
            raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
        return lock  # 잠금을 호출부에 반환한다

    def check_bound_vpc(self):  # Terraform 실행에서 check_bound_vpc를 호출할 때 필요한 입력과 처리 순서를 정의한다
        if not self.target.bound_vpc_id:  # self.target.bound_vpc_id 조건이 성립하지 않는 경우를 처리한다
            return  # Terraform 실행 처리를 여기서 끝낸다
        from .inventory import describe_vpc  # inventory에서 describe_vpc를 가져온다

        self.verified_state()  # Terraform 실행에서 verified_state를 호출한다
        scope = owned_scope(json.loads((self.root / "terraform.tfstate").read_bytes()))  # JSON을 해석해 범위를 얻는다
        try:  # Terraform 실행 작업 중 발생할 예외를 이 범위에서 처리한다
            vpc = describe_vpc(self.aws_session().client("ec2", region_name=scope.region), scope.vpc_id)  # describe_vpc 호출 결과를 VPC 값으로 사용한다
        except (BotoCoreError, ClientError):  # Terraform 실행에서 BotoCoreError, ClientError을 받아 처리한다
            raise ExecutionError("sandbox_aws_unavailable") from None  # Terraform 실행 처리를 중단하고 sandbox_aws_unavailable 오류를 알린다
        if not vpc or not matches_vpc(scope, self.target.region, vpc):  # VPC 조건이 성립하지 않는 경우를 처리한다
            raise ExecutionError("configuration_scope")  # Terraform 실행 처리를 중단하고 configuration_scope 오류를 알린다

    def command(self, lock: IO[bytes], *args: str, failure: str, timeout: int | None = 300,  # 잠금, 실패를 받아 Terraform 실행의 command 작업을 처리한다
                console: DashboardConsole | None = None, configuration: Path | None = None,  # Terraform 실행의 console를 정한다
                data_directory: Path | None = None) -> bytes:  # 데이터 디렉터리 값을 결정할 조건을 비교한다
        with ExitStack() as context:  # Terraform 실행 처리 후 자원을 정리할 수 있게 범위를 정한다
            if configuration is None:  # 구성 값이 있는지 확인한다
                command = (self.executable, *args)  # Terraform 실행의 명령을 정한다
                environment = self.environment  # Terraform 실행의 실행 환경을 정한다
                if data_directory is not None:  # 데이터 디렉터리 값이 있는지 확인한다
                    environment = {**environment, "TF_DATA_DIR": str(data_directory),  # Terraform 실행의 실행 환경을 정한다
                                   "TF_PLUGIN_CACHE_DIR": str(self.plugin_cache)}  # TF_PLUGIN_CACHE_DIR 항목에 대응하는 값을 지정한다
                plan_output = None  # 계획 출력 값이 아직 없음을 나타낸다
            else:  # Terraform 실행에서 앞 조건에 해당하지 않는 경우를 처리한다
                command, environment, plan_output = self.sandbox_command(context, lock, args, configuration)  # 명령, 실행 환경, 계획 출력을 결과에서 나누어 받는다
            result = TerraformExecutor.run_command(lock, args[0], command, environment, configuration or self.root,  # 결과 값을 결정할 조건을 비교한다
                                                   isolated=configuration is not None,  # isolated 값을 결정할 조건을 비교한다
                                                   failure=failure, timeout=timeout, console=console)  # Terraform 실행의 실패를 정한다
            if plan_output:  # 계획 출력 조건에 따라 Terraform 실행 처리를 나눈다
                source, destination = plan_output  # 원본, destination을 결과에서 나누어 받는다
                source.replace(destination)  # Terraform 실행에서 replace를 호출한다
            return result  # 결과를 호출부에 반환한다

    def requires_aws(self, configuration: Path) -> bool:  # Terraform 실행에서 aws 조건을 확인한다
        if not self.target.terraform_only:  # self.target.terraform_only 조건이 성립하지 않는 경우를 처리한다
            return True  # Terraform 실행 조건의 판정 결과를 참으로 반환한다
        # init resolves providers for the root and local modules before Plan.
        providers = configuration / ".terraform.lock.hcl"  # Terraform 실행의 providers을 정한다
        if not providers.is_file():  # providers.is_file 조건이 성립하지 않는 경우를 처리한다
            return False  # Terraform 실행 조건의 판정 결과를 거짓으로 반환한다
        return re.search(rb'(?m)^[ \t]*provider\s+"registry\.terraform\.io/hashicorp/aws"\s*\{',  # search 호출 결과를 반환한다
                         providers.read_bytes()) is not None  # Terraform 실행에서 read_bytes을 호출한다

    def sandbox_command(self, context: ExitStack, lock: IO[bytes], args: tuple[str, ...], configuration: Path):  # 문맥, 잠금을 받아 Terraform 실행의 sandbox_command 작업을 처리한다
        if not Path(sandbox_socket()).is_socket():  # 경로 조건이 성립하지 않는 경우를 처리한다
            raise ExecutionError("sandbox_unavailable")  # Terraform 실행 처리를 중단하고 sandbox_unavailable 오류를 알린다
        exchange = Path(context.enter_context(tempfile.TemporaryDirectory(dir=self.runtime)))  # Path 호출 결과를 exchange 값으로 사용한다
        arguments = list(args)  # Terraform 실행의 인수를 정한다
        output = None  # 출력 값이 아직 없음을 나타낸다
        if args[0] == "plan":  # 계획 값이 비교 기준과 일치하는지 확인한다
            destination = Path(args[-1].removeprefix("-out="))  # Path 호출 결과를 destination 값으로 사용한다
            arguments[-1] = "-out=/exchange/plan"  # 인수에 키별 값을 기록한다
            output = (exchange / "plan", destination)  # Terraform 실행의 출력을 정한다
        elif args[0] in {"show", "apply"}:  # show 조건에 따라 Terraform 실행 처리를 나눈다
            shutil.copyfile(args[-1], exchange / "plan")  # Terraform 실행에서 copyfile를 호출한다
            arguments[-1] = "/exchange/plan"  # 인수에 키별 값을 기록한다
        arguments = ["-state=/state/terraform.tfstate" if item.startswith("-state=") else item for item in arguments]  # 인수 값을 결정할 조건을 비교한다
        environment = {"MGMT_TERRAFORM_SANDBOX_SOCKET": sandbox_socket(),  # Terraform 실행의 실행 환경을 정한다
                       "AWS_REGION": self.target.region, "AWS_DEFAULT_REGION": self.target.region}  # AWS 리전 항목에 대응하는 값을 지정한다
        if not self.target.terraform_only:  # self.target.terraform_only 조건이 성립하지 않는 경우를 처리한다
            environment.update(TF_VAR_project=self.target.project, TF_VAR_aws_region=self.target.region)  # 실행 환경을 갱신한다
        if self.target.workload_aws_account_id:  # self.target.workload_aws_account_id 조건에 따라 Terraform 실행 처리를 나눈다
            environment["TF_VAR_aws_account_id"] = self.target.workload_aws_account_id  # 실행 환경에 키별 값을 기록한다
        if args[0] in {"plan", "apply", "destroy"} and self.requires_aws(configuration):  # 계획 조건에 따라 Terraform 실행 처리를 나눈다
            try:  # Terraform 실행 작업 중 발생할 예외를 이 범위에서 처리한다
                credentials = self.aws_session().get_credentials()  # aws_session 호출 결과를 자격 증명 값으로 사용한다
                if self.target.terraform_only and credentials is None:  # self.target.terraform_only 값이 있는지 확인한다
                    raise ExecutionError("sandbox_aws_unavailable")  # Terraform 실행 처리를 중단하고 sandbox_aws_unavailable 오류를 알린다
                if credentials is not None:  # 자격 증명 값이 있는지 확인한다
                    resolved = credentials.get_frozen_credentials()  # get_frozen_credentials 호출 결과를 resolved 값으로 사용한다
                    environment.update(AWS_ACCESS_KEY_ID=resolved.access_key, AWS_SECRET_ACCESS_KEY=resolved.secret_key)  # 실행 환경을 갱신한다
                    if resolved.token:  # resolved.token 조건에 따라 Terraform 실행 처리를 나눈다
                        environment["AWS_SESSION_TOKEN"] = resolved.token  # 실행 환경에 키별 값을 기록한다
            except BotoCoreError:  # Terraform 실행에서 BotoCoreError을 받아 처리한다
                raise ExecutionError("sandbox_aws_unavailable") from None  # Terraform 실행 처리를 중단하고 sandbox_aws_unavailable 오류를 알린다
        command = (sys.executable, str(Path(__file__).with_name("terraform_sandbox.py")),  # Terraform 실행의 명령을 정한다
                   str(lock.fileno()), str(configuration), str(self.root), str(exchange), str(self.plugin_cache),  # Terraform 실행에서 str을 호출한다
                   *arguments)  # 인수를 sandbox_command 처리에 사용한다
        return command, environment, output  # Terraform 실행 처리 결과를 호출부에 반환한다

    @staticmethod  # 객체 상태를 참조하지 않고 호출할 수 있게 한다
    def run_command(lock, operation, command, environment, directory, *, isolated, failure, timeout, console) -> bytes:  # Terraform 실행에서 명령을 실행한다
        options = {"cwd": directory, "env": environment, "stdin": subprocess.DEVNULL,  # Terraform 실행의 옵션을 정한다
                   "pass_fds": (lock.fileno(),), "timeout": timeout}  # pass_fds 항목에 대응하는 값을 지정한다
        def publish_stderr(output):  # Terraform 실행에서 stderr을 게시한다
            if console and output:  # console 조건에 따라 Terraform 실행 처리를 나눈다
                for line in output.decode(errors="replace").splitlines():  # Terraform 실행에서 한 줄을 하나씩 처리한다
                    console.publish("stderr", line)  # Terraform 실행에서 publish을 호출한다

        try:  # Terraform 실행 작업 중 발생할 예외를 이 범위에서 처리한다
            if (console and operation in {"init", "plan", "apply", "destroy"}) or failure == "destroy_failed":  # console 값이 비교 기준과 일치하는지 확인한다
                bucket = None  # 버킷 값이 아직 없음을 나타낸다

                def publish(stream: str, line: str):  # 스트림, 한 줄을 받아 Terraform 실행의 publish 작업을 처리한다
                    nonlocal bucket  # nonlocal을 publish 처리에 사용한다
                    if failure == "destroy_failed" and stream == "stderr" and (match := NONEMPTY_BUCKET.search(line)):  # 실패 값이 비교 기준과 일치하는지 확인한다
                        bucket = match[1]  # 지정한 위치에서 버킷을 읽는다
                        if console:  # console 조건에 따라 Terraform 실행 처리를 나눈다
                            console.append("log", stream=stream, text=f"S3 {bucket}: BucketNotEmpty")  # console에 항목을 추가한다
                    elif console:  # console 조건에 따라 Terraform 실행 처리를 나눈다
                        console.publish(stream, line)  # Terraform 실행에서 publish을 호출한다

                publisher = publish if failure == "destroy_failed" else console.publish  # publisher 값을 결정할 조건을 비교한다
                if console and operation in {"apply", "destroy"}:  # Plan 본문과 show JSON은 기존 공개 제한을 지킨다.
                    publisher = LocalExecConsole(console, publisher).publish  # 이번 명령의 하위 플레이북만 추적한다.
                code = relay_command(command, publisher, **options)  # relay_command 호출 결과를 코드 값으로 사용한다
                if code:  # 코드 조건에 따라 Terraform 실행 처리를 나눈다
                    if isolated and code == 125:  # isolated 값이 비교 기준과 일치하는지 확인한다
                        raise ExecutionError("sandbox_unavailable")  # Terraform 실행 처리를 중단하고 sandbox_unavailable 오류를 알린다
                    if bucket:  # 버킷 조건에 따라 Terraform 실행 처리를 나눈다
                        raise ExecutionError("backup_bucket_not_empty", bucket)  # Terraform 실행 처리를 중단하고 backup_bucket_not_empty 오류를 알린다
                    raise ExecutionError(failure)  # Terraform 실행에서 ExecutionError을 호출부에 전달한다
                return b""  # Terraform 실행 처리 결과를 호출부에 반환한다
            result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE if console else subprocess.DEVNULL,  # 조건에 맞춰 결과를 선택한다
                                    check=True, **options)  # Terraform 실행의 검사를 정한다
            publish_stderr(result.stderr)  # Terraform 실행에서 publish_stderr을 호출한다
        except subprocess.CalledProcessError as exc:  # Terraform 실행에서 CalledProcessError을 받아 처리한다
            publish_stderr(exc.stderr)  # Terraform 실행에서 publish_stderr을 호출한다
            if isolated and exc.returncode == 125:  # isolated 값이 비교 기준과 일치하는지 확인한다
                raise ExecutionError("sandbox_unavailable") from None  # Terraform 실행 처리를 중단하고 sandbox_unavailable 오류를 알린다
            raise ExecutionError(failure) from None  # Terraform 실행의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
        except (OSError, subprocess.SubprocessError):  # Terraform 실행에서 OSError, SubprocessError을 받아 처리한다
            raise ExecutionError(failure) from None  # Terraform 실행의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
        return result.stdout  # result.stdout을 호출부에 반환한다

    def plan(self, lock: IO[bytes], path: Path, console: DashboardConsole | None = None,  # 잠금, 경로를 받아 Terraform 실행의 plan 작업을 처리한다
             *, values: VariableValues | None = None, configuration: Path | None = None,  # 값 목록을 plan 처리에 사용한다
             retained_backup_bucket: str | None = None) -> dict:  # retained_backup_bucket 값을 결정할 조건을 비교한다
        state = self.state_option(configuration)  # state_option 호출 결과를 상태 값으로 사용한다
        variables = (f"-var={DESIRED_COUNT}={values.ingress_desired_count}",) if values else ()  # 조건에 맞춰 변수 목록을 선택한다
        variables += self.scope_variables()  # 변수 목록을 plan 처리에 사용한다
        if retained_backup_bucket:  # retained_backup_bucket 조건에 따라 Terraform 실행 처리를 나눈다
            variables += (f"-var={RETAINED_BUCKET_VARIABLE}={retained_backup_bucket}",)  # 변수 목록을 plan 처리에 사용한다
        options = {"configuration": configuration} if configuration is not None else {}  # 옵션 값을 결정할 조건을 비교한다
        if configuration is None:  # 구성 값이 있는지 확인한다
            self.remove_legacy_account_guard(self.root)  # Terraform 실행에서 remove_legacy_account_guard를 호출한다
        self.command(lock, "plan", "-input=false", "-lock-timeout=0s", "-no-color", *state, *variables,  # Terraform 실행에서 command를 호출한다
                     f"-out={path}", failure="plan_failed", console=console, **options)  # out을 plan 처리에 사용한다
        data = json.loads(self.command(lock, "show", "-json", str(path), failure="plan_failed", console=console, **options))  # JSON을 해석해 데이터를 얻는다
        if (data.get("format_version", "").split(".")[0] != "1" or data.get("complete") is not True  # format_version 값이 비교 기준과 일치하는지 확인한다
                or data.get("errored") or data.get("action_invocations")):  # 앞 조건이 거짓이면 이 조건도 검사한다
            raise ExecutionError("plan_unsupported")  # Terraform 실행 처리를 중단하고 plan_unsupported 오류를 알린다
        return data  # 데이터를 호출부에 반환한다

    def scope_variables(self) -> tuple[str, ...]:  # Terraform 실행의 scope_variables 결과를 tuple[str, ...] 형식으로 반환한다
        if self.target.terraform_only or not self.target.configuration_id:  # self.target.terraform_only 조건이 성립하지 않는 경우를 처리한다
            return ()  # Terraform 실행 처리 결과를 호출부에 반환한다
        arguments = (f"-var=project={self.target.project}", f"-var=aws_region={self.target.region}")  # Terraform 실행의 인수를 정한다
        return arguments + (f"-var=existing_vpc_id={self.target.vpc_id}",) if self.target.vpc_id else arguments  # Terraform 실행 처리 결과를 호출부에 반환한다

    def state_option(self, configuration: Path | None) -> tuple[str, ...]:  # Terraform 실행의 state_option 결과를 tuple[str, ...] 형식으로 반환한다
        return (f"-state={self.root / 'terraform.tfstate'}",) if configuration is not None else ()  # Terraform 실행 처리 결과를 호출부에 반환한다

    def inspect_plan(self, plan: dict, *, configuration: Path | None = None):  # 계획을 받아 Terraform 실행의 inspect_plan 작업을 처리한다
        for item in plan.get("resource_changes", ()):  # Terraform 실행에서 항목을 하나씩 처리한다
            if blocking_resource_action(item):  # blocking_resource_action 조건에 따라 Terraform 실행 처리를 나눈다
                raise ExecutionError("apply_destructive")  # Terraform 실행 처리를 중단하고 apply_destructive 오류를 알린다
            actions = item["change"]["actions"]  # Terraform 실행의 작업 목록을 정한다
            if self.target.configuration_id and item.get("mode") == "managed":  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
                after = item["change"].get("after") or {}  # 변경 항목을 읽어 변경 후 값으로 사용한다
                if self.target.terraform_only:
                    # 변수로 받은 파일명도 실제 변경 내역이 준비되면 작업 사본 기준으로 확인한다.
                    root = configuration or self.root
                    try:
                        validate_local_files(item.get("type", ""), after, root, root)
                    except (OSError, RuntimeError, ValueError):
                        raise ExecutionError("folder_source_unsupported") from None
                aws_resource = item.get("provider_name") == "registry.terraform.io/hashicorp/aws" or (
                    not item.get("provider_name") and item.get("type", "").startswith("aws_")
                )
                if (not self.target.terraform_only or aws_resource) and after.get("region") not in (None, self.target.region):  # 리전 조건이 성립하지 않는 경우를 처리한다
                    raise ExecutionError("folder_region_mismatch" if self.target.terraform_only else "configuration_scope")  # Terraform 실행 처리를 중단하고 folder_region_mismatch 오류를 알린다
                if self.target.bound_vpc_id and (  # self.target.bound_vpc_id 조건에 따라 Terraform 실행 처리를 나눈다
                    after.get("vpc_id") not in (None, self.target.bound_vpc_id)  # Terraform 실행에서 get을 호출한다
                    or (item.get("type") == "aws_vpc" and  # 앞 조건이 거짓이면 이 조건도 검사한다
                        (actions == ["create"] or after.get("id") != self.target.bound_vpc_id))  # Terraform 실행 값과 기대값을 비교한다
                ):  # inspect_plan의 인수 구성을 마친다
                    raise ExecutionError("configuration_scope")  # Terraform 실행 처리를 중단하고 configuration_scope 오류를 알린다
                if self.target.vpc_id and (item.get("type") in EXTERNAL_VPC_RESOURCES  # Terraform 실행의 VPC 식별자 조건을 검사한다
                                           or after.get("vpc_id") not in (None, self.target.vpc_id)):  # 앞 조건이 거짓이면 이 조건도 검사한다
                    raise ExecutionError("external_vpc_protected")  # Terraform 실행 처리를 중단하고 external_vpc_protected 오류를 알린다
                if not self.target.terraform_only and item.get("type") == "aws_vpc":  # 자료형 값이 비교 기준과 일치하는지 확인한다
                    labels = after.get("tags_all") or after.get("tags") or {}  # tags_all 항목을 읽어 라벨 목록 값으로 사용한다
                    if labels.get("Project") != self.target.project:  # 프로젝트 값이 비교 기준과 일치하는지 확인한다
                        raise ExecutionError("configuration_scope")  # Terraform 실행 처리를 중단하고 configuration_scope 오류를 알린다
        if self.target.vpc_id and plan.get("variables", {}).get("existing_vpc_id", {}).get("value") != self.target.vpc_id:  # Terraform 실행의 VPC 식별자 조건을 검사한다
            raise ExecutionError("external_vpc_protected")  # Terraform 실행 처리를 중단하고 external_vpc_protected 오류를 알린다
        if self.target.bound_vpc_id and (  # self.target.bound_vpc_id 조건에 따라 Terraform 실행 처리를 나눈다
            plan.get("planned_values", {}).get("outputs", {}).get("vpc_id", {}).get("value") != self.target.bound_vpc_id  # Terraform 실행에서 get을 호출한다
        ):  # inspect_plan의 인수 구성을 마친다
            raise ExecutionError("configuration_scope")  # Terraform 실행 처리를 중단하고 configuration_scope 오류를 알린다

    @staticmethod  # 객체 상태를 참조하지 않고 호출할 수 있게 한다
    def update(store: TerraformRunStore, run: TerraformRunDetail, step: str, status: RunStatus,  # 저장소, 실행을 받아 Terraform 실행의 update 작업을 처리한다
               evidence: str | None = None, aws_id: str | None = None, *,  # Terraform 실행의 판정 근거를 정한다
               result_revision: str | None = None, event_status: RunStatus | None = None) -> TerraformRunDetail:  # 결과 리비전 값을 결정할 조건을 비교한다
        # Keep the event order if the VM clock is corrected during an execution.
        now = max(datetime.now(UTC), run.updated_at)  # 현재 시점을 now 값으로 기록한다
        event = TerraformEvent(  # TerraformEvent 호출 결과를 이벤트 값으로 사용한다
            seq=len(run.events) + 1, source=SOURCE, step=step, status=event_status or status,  # seq 값을 결정할 조건을 비교한다
            observed_at=now, evidence=evidence, aws_id=aws_id,  # Terraform 실행의 관측 시각을 정한다
        )  # update의 인수 구성을 마친다
        next_run = TerraformRunDetail.model_validate({  # model_validate 호출 결과를 다음 실행 값으로 사용한다
            **run.model_dump(exclude={"events"}), "status": status, "updated_at": now,  # 실행을 update 처리에 사용한다
            "result_revision": result_revision or run.result_revision,  # 결과 리비전 항목에 대응하는 값을 지정한다
            "started_at": run.started_at or (now if status == "running" else None),  # 시작 시각 항목에 대응하는 값을 지정한다
            "finished_at": now if status not in ACTIVE else None, "events": [*run.events, event],  # 종료 시각 항목에 대응하는 값을 지정한다
        })  # update의 처리 범위를 닫는다
        store.record(next_run)  # Terraform 실행에서 record를 호출한다
        return next_run  # 다음 실행을 호출부에 반환한다

    def reconcile(self, store: TerraformRunStore):  # 저장소를 받아 Terraform 실행의 reconcile 작업을 처리한다
        # A restarted API may inherit unfinished history. Holding the state lock
        # also proves that no Terraform child from the old process still runs.
        self.finish_configuration_apply()  # Terraform 실행에서 finish_configuration_apply를 호출한다
        for summary in store.list(self.target.stack_id, 100):  # Terraform 실행에서 요약을 하나씩 처리한다
            if summary.source == SOURCE and summary.status in ACTIVE:  # summary.source 값이 비교 기준과 일치하는지 확인한다
                run = store.detail(self.target.stack_id, summary.run_id)  # detail 호출 결과를 실행 값으로 사용한다
                if run is not None:  # 실행 값이 있는지 확인한다
                    recorded = (run.events[0].evidence == APPROVED_PLAN_EVIDENCE  # recorded 값을 결정할 조건을 비교한다
                                and self.applied_variables().plan_id == run.run_id)  # self.applied_variables 조건도 함께 만족해야 한다
                    self.update(store, run, run.events[0].step, "succeeded" if recorded else "failed",  # self을 갱신한다
                                "approved_values_recorded" if recorded else "execution_interrupted")  # approved_values_recorded를 reconcile 처리에 사용한다
        if stored := self.stored_variable_plan():  # 저장된 조건에 따라 Terraform 실행 처리를 나눈다
            if stored.preview.status == "planning":  # stored.preview.status 값이 비교 기준과 일치하는지 확인한다
                self.variable_plan_path.unlink(missing_ok=True)  # 처리에 사용한 변수 계획 경로 파일을 삭제한다
                stored.preview = VariablePlanPreview(plan_id=stored.preview.plan_id, status="failed",  # VariablePlanPreview 호출 결과를 stored.preview 값으로 사용한다
                                                     error="execution_interrupted")  # Terraform 실행의 오류를 정한다
                self.write_variable_plan(stored)  # Terraform 실행에서 write_variable_plan을 호출한다
            elif stored.preview.expires_at and stored.preview.expires_at <= datetime.now(UTC):  # stored.preview.expires_at 조건에 따라 Terraform 실행 처리를 나눈다
                self.variable_plan_path.unlink(missing_ok=True)  # 처리에 사용한 변수 계획 경로 파일을 삭제한다
        if plan := self.stored_configuration_plan():  # 계획 조건에 따라 Terraform 실행 처리를 나눈다
            interrupted = plan.preview.status == "planning"  # interrupted 값을 결정할 조건을 비교한다
            expired = plan.preview.expires_at and plan.preview.expires_at <= datetime.now(UTC)  # 현재 시점을 expired 값으로 기록한다
            if interrupted or expired:  # interrupted 조건에 따라 Terraform 실행 처리를 나눈다
                self.configuration_plan.unlink(missing_ok=True)  # 처리에 사용한 구성 계획 파일을 삭제한다
                active = self.applied_configuration()  # applied_configuration 호출 결과를 활성 값으로 사용한다
                if not active or active.plan_id != plan.preview.plan_id:  # 활성 값이 비교 기준과 일치하는지 확인한다
                    self.discard_configuration_root(plan.preview.plan_id)  # Terraform 실행에서 discard_configuration_root을 호출한다
            if interrupted:  # interrupted 조건에 따라 Terraform 실행 처리를 나눈다
                plan.preview.status = "failed"  # Terraform 실행의 plan.preview.status을 정한다
                plan.preview.error = "execution_interrupted"  # Terraform 실행의 plan.preview.error을 정한다
                self.write_configuration_plan(plan)  # Terraform 실행에서 write_configuration_plan을 호출한다

    def has_pending_work(self, store: TerraformRunStore) -> bool:  # Terraform 실행에서 pending_work 조건을 확인한다
        if self.configuration_apply_path.exists():  # self.configuration_apply_path.exists 조건에 따라 Terraform 실행 처리를 나눈다
            return True  # Terraform 실행 조건의 판정 결과를 참으로 반환한다
        if any(run.source == SOURCE and run.status in ACTIVE for run in store.list(self.target.stack_id, 100)):  # Terraform 실행에서 항목 중 하나라도 조건을 만족하는지 확인한다
            return True  # Terraform 실행 조건의 판정 결과를 참으로 반환한다
        if stored := self.stored_variable_plan():  # 저장된 조건에 따라 Terraform 실행 처리를 나눈다
            if stored.preview.status == "planning" or (stored.preview.expires_at  # stored.preview.status 값이 비교 기준과 일치하는지 확인한다
                    and stored.preview.expires_at <= datetime.now(UTC) and self.variable_plan_path.exists()):  # stored.preview.expires_at 조건도 함께 만족해야 한다
                return True  # Terraform 실행 조건의 판정 결과를 참으로 반환한다
        if plan := self.stored_configuration_plan():  # 계획 조건에 따라 Terraform 실행 처리를 나눈다
            if plan.preview.status == "planning" or (plan.preview.expires_at  # plan.preview.status 값이 비교 기준과 일치하는지 확인한다
                    and plan.preview.expires_at <= datetime.now(UTC) and self.configuration_plan.exists()):  # plan.preview.expires_at 조건도 함께 만족해야 한다
                return True  # Terraform 실행 조건의 판정 결과를 참으로 반환한다
        return False  # Terraform 실행 조건의 판정 결과를 거짓으로 반환한다

    def execute(self, lock: IO[bytes], store: TerraformRunStore, run: TerraformRunDetail, operation: Operation,  # 잠금, 저장소를 받아 Terraform 실행의 execute 작업을 처리한다
                approval: str | None = None):  # Terraform 실행의 approval을 정한다
        with lock, tempfile.TemporaryDirectory(dir=self.runtime) as directory:  # 같은 Terraform 실행 작업이 겹치지 않도록 잠금을 유지한다
            path = Path(directory) / "approved.tfplan"  # Path 호출 결과를 경로 값으로 사용한다
            console = dashboard_console(self.target.stack_id, str(run.run_id))  # dashboard_console 호출 결과를 console 값으로 사용한다
            if console:  # console 조건에 따라 Terraform 실행 처리를 나눈다
                console.append("run", status="running", exit_code=None)  # console에 항목을 추가한다
            succeeded = False  # succeeded를 거짓으로 설정한다
            try:  # Terraform 실행 작업 중 발생할 예외를 이 범위에서 처리한다
                run = self.update(store, run, "preflight", "running")  # update 호출 결과를 실행 값으로 사용한다
                state = self.verified_state()  # verified_state 호출 결과를 상태 값으로 사용한다
                if operation == "destroy":  # operation 값이 비교 기준과 일치하는지 확인한다
                    run = self.update(store, run, operation, "running")  # update 호출 결과를 실행 값으로 사용한다
                    run = self.destroy(lock, store, run, console, data_directory=path.parent / "terraform-data")  # destroy 호출 결과를 실행 값으로 사용한다
                else:  # Terraform 실행에서 앞 조건에 해당하지 않는 경우를 처리한다
                    run = self.apply_plan(lock, store, run, approval, state, path, console)  # apply_plan 호출 결과를 실행 값으로 사용한다
            except (ExecutionError, OSError, ValueError, KeyError, TypeError) as exc:  # Terraform 실행에서 ExecutionError, OSError, ValueError을 받아 처리한다
                failure = error_code(exc)  # error_code 호출 결과를 실패 값으로 사용한다
                if console:  # console 조건에 따라 Terraform 실행 처리를 나눈다
                    from .terraform_destroy_backup import MESSAGES as BACKUP_MESSAGES  # terraform_destroy_backup에서 MESSAGES as BACKUP_MESSAGES을 가져온다

                    message = ("Terraform 공급자나 모듈을 준비하지 못했습니다. 관리 VM의 레지스트리 연결과 .terraform.lock.hcl을 확인하세요."  # Terraform 실행의 메시지를 정한다
                               if failure == "configuration_init_failed" else f"Terraform run failed ({failure}).")  # 실패 값이 비교 기준과 일치하는지 확인한다
                    console.append("log", stream="stderr", text=terraform_telegram.MESSAGES.get(failure) or BACKUP_MESSAGES.get(failure, message))  # console에 항목을 추가한다
                # Read back steps written by apply_plan before appending a terminal event.
                run = store.detail(self.target.stack_id, run.run_id) or run  # 실행 값을 결정할 조건을 비교한다
                self.update(store, run, operation, "failed", failure,  # self을 갱신한다
                            exc.aws_id if isinstance(exc, ExecutionError) else None)  # exc를 execute 처리에 사용한다
            else:  # Terraform 실행에서 앞 조건에 해당하지 않는 경우를 처리한다
                result_revision = None  # 결과 리비전 값이 아직 없음을 나타낸다
                if operation == "apply":  # operation 값이 비교 기준과 일치하는지 확인한다
                    try:  # Terraform 실행 작업 중 발생할 예외를 이 범위에서 처리한다
                        result_revision = self.verified_state().digest  # verified_state 호출 결과를 결과 리비전 값으로 사용한다
                    except (ExecutionError, OSError):  # Terraform 실행에서 ExecutionError, OSError을 받아 처리한다
                        logger.warning("Terraform apply succeeded but its result state could not be read")  # Terraform 실행 처리 중 확인한 내용을 로그에 남긴다
                self.update(store, run, operation, "succeeded", result_revision=result_revision)  # self을 갱신한다
                succeeded = True  # succeeded를 참으로 설정한다
            finally:  # Terraform 실행 성공 여부와 관계없이 마무리한다
                if console:  # console 조건에 따라 Terraform 실행 처리를 나눈다
                    console.append("run", status="succeeded" if succeeded else "failed", exit_code=0 if succeeded else None)  # console에 항목을 추가한다


def main():  # Terraform 실행에서 명령행 인수를 받아 요청한 작업을 실행한다
    import argparse  # Terraform 실행에 필요한 argparse 모듈을 불러온다

    parser = argparse.ArgumentParser()  # ArgumentParser 호출 결과를 parser 값으로 사용한다
    parser.add_argument("command", choices=("check",))  # Terraform 실행에서 add_argument을 호출한다
    parser.add_argument("value")  # Terraform 실행에서 add_argument을 호출한다
    args = parser.parse_args()  # parse_args 호출 결과를 인수 값으로 사용한다
    try:  # Terraform 실행 작업 중 발생할 예외를 이 범위에서 처리한다
        executor = load_runner(selected_stack(args.value))  # load_runner 호출 결과를 executor 값으로 사용한다
        with executor.reserve() as lock:  # 같은 Terraform 실행 작업이 겹치지 않도록 잠금을 유지한다
            executor.verified_state()  # Terraform 실행에서 verified_state를 호출한다
            executor.validate_registered_root()  # Terraform 실행에서 validate_registered_root을 호출한다
            executor.command(lock, "validate", "-no-color", failure="validate_failed")  # Terraform 실행에서 command를 호출한다
        print(f"{args.value}: registered state and Terraform validate passed")  # Terraform 실행에서 print을 호출한다
    except (ExecutionError, OSError, ValueError) as exc:  # Terraform 실행에서 ExecutionError, OSError, ValueError을 받아 처리한다
        parser.exit(1, f"Terraform runner check: {error_code(exc)}\n")  # Terraform 실행에서 exit을 호출한다


if __name__ == "__main__":  # 이름 값이 비교 기준과 일치하는지 확인한다
    main()  # Terraform 실행에서 main을 호출한다
