from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


APPROVED_PLAN_EVIDENCE = "approved_variable_plan"
DESIRED_COUNT = "ingress_desired_count"
DEFAULT_DESIRED_COUNT = 2
MIN_DESIRED_COUNT = 2
MAX_DESIRED_COUNT = 4
SHA256_PATTERN = r"^[0-9a-f]{64}$"


class VariableValues(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    ingress_desired_count: int = Field(strict=True, ge=MIN_DESIRED_COUNT, le=MAX_DESIRED_COUNT)


class VariablePlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    revision: str = Field(pattern=SHA256_PATTERN)
    values: VariableValues


class EditableVariable(BaseModel):
    name: Literal["ingress_desired_count"] = DESIRED_COUNT
    label: str = "HAProxy 태스크 수"
    type: Literal["integer"] = "integer"
    value: int
    minimum: int = MIN_DESIRED_COUNT
    maximum: int = MAX_DESIRED_COUNT


class EditableVariables(BaseModel):
    revision: str
    variables: list[EditableVariable]


class PlannedResourceChange(BaseModel):
    address: str = Field(min_length=1, max_length=512)
    actions: list[Literal["create", "read", "update"]]


class VariablePlanPreview(BaseModel):
    plan_id: UUID
    status: Literal["planning", "ready", "failed"]
    changes: list[PlannedResourceChange] = Field(default_factory=list)
    expires_at: AwareDatetime | None = None
    error: str | None = None


class StateFingerprint(BaseModel):
    digest: str = Field(pattern=SHA256_PATTERN)
    serial: int = Field(strict=True, ge=0)


class SavedVariablePlan(BaseModel):
    preview: VariablePlanPreview
    draft: VariablePlanRequest
    draft_digest: str = Field(pattern=SHA256_PATTERN)
    state: StateFingerprint
    plan_digest: str | None = Field(default=None, pattern=SHA256_PATTERN)
    artifacts: dict[str, str] = Field(default_factory=dict)


class AppliedVariables(BaseModel):
    plan_id: UUID | None = None
    values: VariableValues = Field(default_factory=lambda: VariableValues(ingress_desired_count=DEFAULT_DESIRED_COUNT))
