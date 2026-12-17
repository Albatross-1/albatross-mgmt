from typing import Literal  # typing에서 Literal을 가져온다
from uuid import UUID  # uuid에서 UUID를 가져온다

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field  # pydantic에서 AwareDatetime 등 4개 이름을 가져온다


APPROVED_PLAN_EVIDENCE = "approved_variable_plan"  # Terraform 입력값의 APPROVED_PLAN_EVIDENCE를 정한다
DESIRED_COUNT = "ingress_desired_count"  # Terraform 입력값의 DESIRED_COUNT을 정한다
DEFAULT_DESIRED_COUNT = 2  # Terraform 입력값의 DEFAULT_DESIRED_COUNT을 정한다
MIN_DESIRED_COUNT = 2  # Terraform 입력값의 MIN_DESIRED_COUNT을 정한다
MAX_DESIRED_COUNT = 4  # Terraform 입력값의 MAX_DESIRED_COUNT을 정한다
SHA256_PATTERN = r"^[0-9a-f]{64}$"  # Terraform 입력값의 SHA256_PATTERN을 정한다


class VariableValues(BaseModel):  # Terraform 입력값 요청이나 응답에서 VariableValues을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid", frozen=True)  # 모델에 정의하지 않은 필드를 거부한다
    ingress_desired_count: int = Field(strict=True, ge=MIN_DESIRED_COUNT, le=MAX_DESIRED_COUNT)  # ingress_desired_count 필드의 허용값과 기본 동작을 지정한다


class VariablePlanRequest(BaseModel):  # Terraform 입력값 요청이나 응답에서 VariablePlanRequest을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid", frozen=True)  # 모델에 정의하지 않은 필드를 거부한다
    revision: str = Field(pattern=SHA256_PATTERN)  # Terraform 입력값에서 허용하는 입력 형식을 정규식으로 제한한다
    values: VariableValues  # 값 목록 필드의 자료형을 지정한다


class EditableVariable(BaseModel):  # Terraform 입력값 요청이나 응답에서 EditableVariable를 검증할 기준을 정한다
    name: Literal["ingress_desired_count"] = DESIRED_COUNT  # Terraform 입력값의 이름을 정한다
    label: str = "HAProxy 태스크 수"  # Terraform 입력값의 라벨을 정한다
    type: Literal["integer"] = "integer"  # Terraform 입력값의 자료형을 정한다
    value: int  # 값 필드의 자료형을 지정한다
    minimum: int = MIN_DESIRED_COUNT  # Terraform 입력값의 minimum을 정한다
    maximum: int = MAX_DESIRED_COUNT  # Terraform 입력값의 maximum을 정한다


class EditableVariables(BaseModel):  # Terraform 입력값 요청이나 응답에서 EditableVariables을 검증할 기준을 정한다
    revision: str  # 리비전 필드의 자료형을 지정한다
    variables: list[EditableVariable]  # 변수 목록 필드의 자료형을 지정한다


class PlannedResourceChange(BaseModel):  # Terraform 입력값 요청이나 응답에서 PlannedResourceChange를 검증할 기준을 정한다
    address: str = Field(min_length=1, max_length=512)  # 주소 필드의 허용값과 기본 동작을 지정한다
    actions: list[Literal["create", "read", "update"]]  # 작업 목록 필드의 자료형을 지정한다


class VariablePlanPreview(BaseModel):  # Terraform 입력값 요청이나 응답에서 VariablePlanPreview를 검증할 기준을 정한다
    plan_id: UUID  # 계획 ID 필드의 자료형을 지정한다
    status: Literal["planning", "ready", "failed"]  # 상태 필드의 자료형을 지정한다
    changes: list[PlannedResourceChange] = Field(default_factory=list)  # 변경 목록 필드의 허용값과 기본 동작을 지정한다
    expires_at: AwareDatetime | None = None  # 만료 시각 값이 아직 없음을 나타낸다
    error: str | None = None  # 오류 값이 아직 없음을 나타낸다


class StateFingerprint(BaseModel):  # Terraform 입력값 요청이나 응답에서 StateFingerprint을 검증할 기준을 정한다
    digest: str = Field(pattern=SHA256_PATTERN)  # Terraform 입력값에서 허용하는 입력 형식을 정규식으로 제한한다
    serial: int = Field(strict=True, ge=0)  # serial 필드의 허용값과 기본 동작을 지정한다


class SavedVariablePlan(BaseModel):  # Terraform 입력값 요청이나 응답에서 SavedVariablePlan을 검증할 기준을 정한다
    preview: VariablePlanPreview  # 미리보기 필드의 자료형을 지정한다
    draft: VariablePlanRequest  # draft 필드의 자료형을 지정한다
    state: StateFingerprint  # 상태 필드의 자료형을 지정한다
    plan_digest: str | None = Field(default=None, pattern=SHA256_PATTERN)  # Terraform 입력값에서 허용하는 입력 형식을 정규식으로 제한한다


class AppliedVariables(BaseModel):  # Terraform 입력값 요청이나 응답에서 AppliedVariables을 검증할 기준을 정한다
    plan_id: UUID | None = None  # 계획 ID 값이 아직 없음을 나타낸다
    values: VariableValues = Field(default_factory=lambda: VariableValues(ingress_desired_count=DEFAULT_DESIRED_COUNT))  # 값 목록 필드의 허용값과 기본 동작을 지정한다
