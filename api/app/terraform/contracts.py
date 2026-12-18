"""실행기와 계획 검증이 공유하는 대상, 오류 및 공개 변경 형식."""  # 공용 자료형 모듈의 책임을 문서화한다

import hashlib  # 공용 자료형에 필요한 hashlib 모듈을 불러온다
import json  # 공용 자료형에 필요한 json 모듈을 불러온다
import logging  # 공용 자료형에 필요한 logging 모듈을 불러온다
import os  # 공용 자료형에 필요한 os 모듈을 불러온다
import re  # 공용 자료형에 필요한 re 모듈을 불러온다
import tempfile  # 공용 자료형에 필요한 tempfile 모듈을 불러온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from typing import Literal  # typing에서 Literal을 가져온다
from uuid import UUID  # uuid에서 UUID를 가져온다
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator  # pydantic에서 AliasChoices 등 5개 이름을 가져온다
from ..stacks import StackId, VpcId  # stacks에서 StackId, VpcId를 가져온다
from ..terraform_configurations import BlockedAction, BlockedResourceChange  # terraform_configurations에서 BlockedAction, BlockedResourceChange를 가져온다


SOURCE = "dashboard"  # 공용 자료형의 원본을 정한다
Operation = Literal["apply", "destroy"]  # 지정한 위치에서 Operation을 읽는다
PERSISTENT_ERRORS = {
    "persistent_source_unavailable": "terraform/persistent/database-backup의 main.tf와 .terraform.lock.hcl을 확인하세요.",
    "persistent_source_invalid": "공통 백업 구성의 AWS 공급자와 S3 리소스 범위를 확인하세요.",
    "persistent_plan_changed": "공통 백업 구성이나 계획이 바뀌었습니다. 계획을 다시 확인하세요.",
}
BACKUP_REUSE_PLAN_ERRORS = {
    **PERSISTENT_ERRORS,
    "backup_reuse_history_unavailable": "이 스택의 DB 백업 보존 이력을 읽지 못했습니다.",  # backup_reuse_history_unavailable 값에 표시할 문구를 연결한다
    "backup_reuse_ambiguous": "이 스택에서 마지막으로 보존한 DB 백업 버킷을 한 개로 확인하지 못했습니다.",  # backup_reuse_ambiguous 값에 표시할 문구를 연결한다
    "backup_reuse_unavailable": "보존한 DB 백업 S3를 확인하지 못했습니다. 해당 버킷의 리전과 AWS 조회 권한을 확인하세요.",  # backup_reuse_unavailable 값에 표시할 문구를 연결한다
}  # 공용 자료형의 처리 범위를 닫는다
NONEMPTY_BUCKET = re.compile(r"deleting S3 Bucket \(([a-z0-9][a-z0-9.-]{1,61}[a-z0-9])\):.*\bBucketNotEmpty\b")  # NONEMPTY_BUCKET 검사에 쓸 정규식을 미리 컴파일한다


SAFE_RESOURCE_ADDRESS = re.compile(r"[\w.\[\]*-]{1,512}")  # SAFE_RESOURCE_ADDRESS 검사에 쓸 정규식을 미리 컴파일한다


def plan_address(address: str) -> str:  # 문자열 인덱스에 포함된 실제 값을 주소에서 숨긴다
    return re.sub(r'\["(?:[^"\\]|\\.)*"\]', "[*]", address)  # sub 호출 결과를 반환한다


def blocking_resource_action(item: dict) -> BlockedAction | None:  # 삭제나 교체 등 별도 검토가 필요한 작업을 판정한다
    change = item["change"]  # 지정한 위치에서 변경을 읽는다
    actions = change["actions"]  # 지정한 위치에서 작업 목록을 읽는다
    if "delete" in actions:  # 공용 자료형 조건에 따라 공용 자료형 처리를 나눈다
        return "replace" if "create" in actions else "delete"  # 공용 자료형 처리 결과를 호출부에 반환한다
    if item.get("previous_address"):  # 이전 주소 조건에 따라 공용 자료형 처리를 나눈다
        return "move"  # 공용 자료형 처리 결과를 호출부에 반환한다
    if change.get("importing"):  # importing 조건에 따라 공용 자료형 처리를 나눈다
        return "import"  # 공용 자료형 처리 결과를 호출부에 반환한다
    if not actions or set(actions) - {"create", "update", "read", "no-op"}:  # 작업 목록 조건이 성립하지 않는 경우를 처리한다
        return "unsupported"  # 공용 자료형 처리 결과를 호출부에 반환한다
    return None  # 공용 자료형 결과가 없음을 반환한다


def public_blocked_changes(plan: dict) -> list[BlockedResourceChange]:  # 승인을 막은 변경 중 화면에 표시할 수 있는 주소와 사유만 고른다
    blocked = []  # blocked 항목을 모을 빈 공간을 준비한다
    for item in plan.get("resource_changes", ()):  # 공용 자료형에서 항목을 하나씩 처리한다
        action = blocking_resource_action(item)  # blocking_resource_action 호출 결과를 작업 값으로 사용한다
        if action and isinstance(item.get("address"), str):  # 공용 자료형 값의 자료형을 검사한다
            address = plan_address(item["address"])  # plan_address 호출 결과를 주소 값으로 사용한다
            if SAFE_RESOURCE_ADDRESS.fullmatch(address):  # SAFE_RESOURCE_ADDRESS.fullmatch 조건에 따라 공용 자료형 처리를 나눈다
                blocked.append(BlockedResourceChange(address=address, action=action))  # blocked에 항목을 추가한다
    return blocked  # blocked를 호출부에 반환한다


class ExecutionError(Exception):  # 공용 자료형 관련 데이터와 동작을 ExecutionError 클래스에 모은다
    def __init__(self, code: str, aws_id: str | None = None):  # 공용 자료형 객체의 초기 상태와 사용할 자원을 설정한다
        self.code = code  # 공용 자료형의 코드를 정한다
        self.aws_id = aws_id  # 공용 자료형의 AWS ID를 정한다
        super().__init__(code)  # 공용 자료형에서 super을 호출한다


class TerraformTarget(BaseModel):  # 공용 자료형 요청이나 응답에서 TerraformTarget을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid", frozen=True)  # 모델에 정의하지 않은 필드를 거부한다
    stack_id: StackId  # 스택 ID 필드의 자료형을 지정한다
    project: str  # 프로젝트 필드의 자료형을 지정한다
    region: str  # 리전 필드의 자료형을 지정한다
    root: Path  # 루트 필드의 자료형을 지정한다
    lineage: UUID  # lineage 필드의 자료형을 지정한다
    workload_aws_account_id: str | None = Field(  # 워크로드 AWS 계정 ID 필드의 허용값과 기본 동작을 지정한다
        default=None, pattern=r"^[0-9]{12}$",  # 공용 자료형의 기본을 정한다
        validation_alias=AliasChoices("workload_aws_account_id", "aws_account_id"),  # AliasChoices 호출 결과를 validation_alias 값으로 사용한다
    )  # TerraformTarget의 인수 구성을 마친다
    variable_editing_enabled: bool = False  # variable_editing_enabled를 거짓으로 설정한다
    configuration_id: str | None = None  # 구성 ID 값이 아직 없음을 나타낸다
    vpc_id: VpcId | None = None  # VPC ID 값이 아직 없음을 나타낸다
    bound_vpc_id: VpcId | None = None  # bound_vpc_id 값이 아직 없음을 나타낸다
    web_managed: bool = False  # Web 관리 대상을 거짓으로 설정한다
    terraform_only: bool = False  # terraform_only를 거짓으로 설정한다

    @property  # 기존 수동 실행 대상과 웹에서 만든 빈 스택을 구별한다
    def pending(self) -> bool:  # 계획 전용 실행기에서만 구성 없는 웹 스택을 허용한다
        return self.web_managed and self.configuration_id is None  # 등록부 검증을 통과한 빈 스택에는 아직 폴더가 없다

    @model_validator(mode="before")  # 모델 검증 과정에서 아래 검사를 수행한다
    @classmethod  # 공용 자료형에 classmethod 데코레이터를 적용한다
    def read_legacy_registry(cls, values):  # 공용 자료형에서 legacy_registry를 읽는다
        if isinstance(values, dict):  # 공용 자료형 값의 자료형을 검사한다
            return {key: value for key, value in values.items()  # 공용 자료형 처리 결과를 호출부에 반환한다
                    if key not in {"configuration_sha256", "source_git_ref"}}  # 키 조건이 성립하지 않는 경우를 처리한다
        return values  # 값 목록을 호출부에 반환한다

def json_digest(value: object) -> str:  # 공용 자료형의 json_digest 결과를 str 형식으로 반환한다
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()  # sha256 호출 결과를 반환한다


def write_runtime_json(destination: Path, payload: dict):  # 공용 자료형에서 runtime_json을 기록한다
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as pending:  # 공용 자료형 처리 후 자원을 정리할 수 있게 범위를 정한다
        path = Path(pending.name)  # Path 호출 결과를 경로 값으로 사용한다
        try:  # 공용 자료형 작업 중 발생할 예외를 이 범위에서 처리한다
            pending.write(json.dumps(payload).encode())  # 대기 중인을 기록한다
            pending.flush()  # 공용 자료형에서 flush을 호출한다
            os.fsync(pending.fileno())  # 공용 자료형에서 fsync를 호출한다
            path.replace(destination)  # 공용 자료형에서 replace를 호출한다
        finally:  # 공용 자료형 성공 여부와 관계없이 마무리한다
            path.unlink(missing_ok=True)  # 처리에 사용한 경로 파일을 삭제한다


def error_code(exc: Exception) -> str:  # 공용 자료형의 error_code 결과를 str 형식으로 반환한다
    if isinstance(exc, ExecutionError):  # 공용 자료형 값의 자료형을 검사한다
        return exc.code  # exc.code를 호출부에 반환한다
    logging.getLogger(__name__).warning("Terraform execution error (%s)", type(exc).__name__)  # 공용 자료형에서 getLogger을 호출한다
    return "runner_error"  # 공용 자료형 처리 결과를 호출부에 반환한다
