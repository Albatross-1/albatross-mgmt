"""실행기와 계획 검증이 공유하는 대상, 오류 및 공개 변경 형식."""

import hashlib
import json
import logging
import os
import re
import tempfile
from pathlib import Path
from typing import Literal
from uuid import UUID
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator
from ..stacks import StackId, VpcId
from ..terraform_configurations import BlockedAction, BlockedResourceChange


SOURCE = "dashboard"
Operation = Literal["apply", "destroy"]
BACKUP_REUSE_PLAN_ERRORS = {
    "backup_reuse_history_unavailable": "이 스택의 DB 백업 보존 이력을 읽지 못했습니다.",
    "backup_reuse_ambiguous": "이 스택에서 마지막으로 보존한 DB 백업 버킷을 한 개로 확인하지 못했습니다.",
    "backup_reuse_unavailable": "보존한 DB 백업 S3를 확인하지 못했습니다. 해당 버킷의 리전과 AWS 조회 권한을 확인하세요.",
}
NONEMPTY_BUCKET = re.compile(r"deleting S3 Bucket \(([a-z0-9][a-z0-9.-]{1,61}[a-z0-9])\):.*\bBucketNotEmpty\b")


SAFE_RESOURCE_ADDRESS = re.compile(r"[\w.\[\]*-]{1,512}")


def plan_address(address: str) -> str:
    return re.sub(r'\["(?:[^"\\]|\\.)*"\]', "[*]", address)


def blocking_resource_action(item: dict) -> BlockedAction | None:
    change = item["change"]
    actions = change["actions"]
    if "delete" in actions:
        return "replace" if "create" in actions else "delete"
    if item.get("previous_address"):
        return "move"
    if change.get("importing"):
        return "import"
    if not actions or set(actions) - {"create", "update", "read", "no-op"}:
        return "unsupported"
    return None


def public_blocked_changes(plan: dict) -> list[BlockedResourceChange]:
    blocked = []
    for item in plan.get("resource_changes", ()):
        action = blocking_resource_action(item)
        if action and isinstance(item.get("address"), str):
            address = plan_address(item["address"])
            if SAFE_RESOURCE_ADDRESS.fullmatch(address):
                blocked.append(BlockedResourceChange(address=address, action=action))
    return blocked


class ExecutionError(Exception):
    def __init__(self, code: str, aws_id: str | None = None):
        self.code = code
        self.aws_id = aws_id
        super().__init__(code)


class TerraformTarget(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    stack_id: StackId
    project: str
    region: str
    root: Path
    lineage: UUID
    workload_aws_account_id: str | None = Field(
        default=None, pattern=r"^[0-9]{12}$",
        validation_alias=AliasChoices("workload_aws_account_id", "aws_account_id"),
    )
    variable_editing_enabled: bool = False
    configuration_id: str | None = None
    vpc_id: VpcId | None = None
    bound_vpc_id: VpcId | None = None
    web_managed: bool = False
    terraform_only: bool = False

    @model_validator(mode="before")
    @classmethod
    def read_legacy_registry(cls, values):
        if isinstance(values, dict):
            return {key: value for key, value in values.items()
                    if key not in {"configuration_sha256", "source_git_ref"}}
        return values

def json_digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def write_runtime_json(destination: Path, payload: dict):
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as pending:
        path = Path(pending.name)
        try:
            pending.write(json.dumps(payload).encode())
            pending.flush()
            os.fsync(pending.fileno())
            path.replace(destination)
        finally:
            path.unlink(missing_ok=True)


def error_code(exc: Exception) -> str:
    if isinstance(exc, ExecutionError):
        return exc.code
    logging.getLogger(__name__).warning("Terraform execution error (%s)", type(exc).__name__)
    return "runner_error"
