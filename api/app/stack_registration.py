"""Web-managed stack records and local Terraform state registration."""

import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .stacks import (
    StackConfig, StackRegistry, VpcId, VpcMode, load_stack_registry, load_web_stack_registry, web_registry_path,
)
from .terraform_configurations import CONFIGURATION_ID, catalogue, configuration_modes
from .terraform_execution import write_runtime_json


class StackFields(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    configuration_id: str | None = Field(default=None, pattern=CONFIGURATION_ID)

    @field_validator("display_name", mode="before")
    @classmethod
    def trim_name(cls, value):
        return value.strip() if isinstance(value, str) else value


class StackCreate(StackFields):
    display_name: str = Field(min_length=1, max_length=80)
    region: str = Field(pattern=r"^[a-z][a-z0-9-]{1,31}$")
    vpc_mode: VpcMode
    vpc_id: VpcId | None = None

    @model_validator(mode="after")
    def validate_choice(self):
        if self.vpc_mode == "new" and (not self.configuration_id or self.vpc_id):
            raise ValueError("Select a Terraform configuration for the new VPC")
        if self.vpc_mode == "existing" and not self.vpc_id:
            raise ValueError("Select the VPC to connect")
        return self


class StackUpdate(StackFields):
    @model_validator(mode="after")
    def require_update(self):
        if not self.display_name and not self.configuration_id:
            raise ValueError("Provide a display name or configuration")
        return self


def registration_error(status, code, message):
    return HTTPException(status, detail={"code": code, "message": message})


@contextmanager
def registry_lock():
    registry = web_registry_path()
    if registry is None or os.name != "posix" or not registry.parent.is_dir():
        raise registration_error(503, "STACK_REGISTRATION_DISABLED", "웹 스택을 저장할 관리 VM 경로를 확인하세요.")
    import fcntl

    try:
        descriptor = os.open(registry.with_suffix(".lock"), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "r+b") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield registry
    except OSError:
        raise registration_error(503, "STACK_REGISTRATION_UNAVAILABLE", "관리 VM에 스택을 저장하지 못했습니다.") from None


def current_stacks() -> list[StackConfig]:
    registry: StackRegistry | None = load_stack_registry()
    return registry.stacks if registry else []


def check_configuration(configuration_id: str, mode: VpcMode):
    root = catalogue().get(configuration_id)
    if root is None or mode not in configuration_modes(root):
        raise registration_error(409, "STACK_CONFIGURATION_UNSUPPORTED", "이 VPC에 맞는 Terraform 구성을 선택하세요.")


def vpc_registered(stacks, region: str, vpc_id: str, project_tag: str | None) -> bool:
    return any(stack.region == region and (
        stack.vpc_id == vpc_id or (stack.vpc_id is None and stack.project == project_tag)
    ) for stack in stacks)


def initialize_state(registry: Path, stack: StackConfig):
    root = registry.parent / stack.stack_id
    state = {"version": 4, "terraform_version": "1.17.2", "serial": 0, "lineage": str(stack.terraform_lineage),
             "outputs": {}, "resources": []}
    if root.exists() or root.is_symlink():
        previous = root / "terraform.tfstate"
        if (root.is_symlink() or previous.is_symlink() or not previous.is_file()
                or json.loads(previous.read_bytes()) != state):
            raise registration_error(409, "STACK_STATE_EXISTS", "이 스택의 기존 Terraform 상태를 확인하세요.")
        return
    with tempfile.TemporaryDirectory(dir=registry.parent, prefix=".new-stack-") as directory:
        staging = Path(directory) / "state"
        staging.mkdir(mode=0o700)
        write_runtime_json(staging / "terraform.tfstate", state)
        staging.rename(root)


def register_stack(body: StackCreate, project_tag: str | None) -> StackConfig:
    with registry_lock() as registry:
        if body.vpc_id and vpc_registered(current_stacks(), body.region, body.vpc_id, project_tag):
            raise registration_error(409, "VPC_ALREADY_REGISTERED", "이미 연결된 VPC입니다.")
        if body.configuration_id:
            check_configuration(body.configuration_id, body.vpc_mode)
        stack_id = "stack-" + uuid4().hex[:12]
        stack = StackConfig(stack_id=stack_id, display_name=body.display_name, region=body.region, project=stack_id,
                            vpc_mode=body.vpc_mode, vpc_id=body.vpc_id, configuration_id=body.configuration_id,
                            terraform_lineage=uuid4())
        if stack.configuration_id:
            initialize_state(registry, stack)
        web = load_web_stack_registry()
        web.stacks.append(stack)
        write_runtime_json(registry, web.model_dump(mode="json", exclude_none=True))
    return stack


def update_stack(stack_id: str, body: StackUpdate) -> StackConfig:
    with registry_lock() as registry:
        current = next((stack for stack in current_stacks() if stack.stack_id == stack_id), None)
        if current is None:
            raise registration_error(404, "STACK_NOT_FOUND", "등록된 스택을 찾을 수 없습니다.")
        web = load_web_stack_registry()
        changes = {}
        if body.display_name:
            changes["display_name"] = body.display_name
        if body.configuration_id:
            if current.vpc_mode != "existing" or current.configuration_id:
                raise registration_error(409, "STACK_CONFIGURATION_LOCKED", "관측 전용 VPC에만 구성을 연결할 수 있습니다.")
            check_configuration(body.configuration_id, "existing")
            changes["configuration_id"] = body.configuration_id
            initialize_state(registry, current)
        updated = current.model_copy(update=changes)
        index = next((i for i, item in enumerate(web.stacks) if item.stack_id == stack_id), None)
        if index is not None:
            web.stacks[index] = updated
        else:
            web.display_names[stack_id] = updated.display_name
        write_runtime_json(registry, web.model_dump(mode="json", exclude_none=True))
    return updated
