"""Web-managed stack records and local Terraform state registration."""

import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_validator

from .stack_state import ACCOUNT, PROJECT, api_roots, local_states, matches_vpc, read_state
from .stacks import (
    StackConfig, StackId, StackRegistry, VpcId, VpcMode, load_stack_registry, load_web_stack_registry, web_registry_path,
)
from .terraform_configurations import CONFIGURATION_ID, WORKTREE, catalogue, configuration_modes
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
        if self.vpc_mode in ("new", "terraform") and (not self.configuration_id or self.vpc_id):
            raise ValueError("Choose a configuration without an existing VPC")
        if self.vpc_mode == "existing" and not self.vpc_id:
            raise ValueError("Select the VPC to connect")
        return self


class StackUpdate(StackFields):
    @model_validator(mode="after")
    def require_update(self):
        if not self.display_name and not self.configuration_id:
            raise ValueError("Provide a display name or configuration")
        return self


class StackVisibility(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    hidden: bool


VISIBILITY_FILE = "web-stack-visibility.json"
HIDDEN_STACK_IDS = TypeAdapter(set[StackId])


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


def hidden_stack_ids(registry: Path | None) -> set[str]:
    if registry is None:
        return set()
    try:
        saved = json.loads(registry.with_name(VISIBILITY_FILE).read_bytes())
        return HIDDEN_STACK_IDS.validate_python(saved["hidden"])
    except FileNotFoundError:
        return set()
    except (OSError, KeyError, ValueError, TypeError):
        raise registration_error(503, "STACK_VISIBILITY_UNAVAILABLE", "숨긴 VPC 목록을 읽지 못했습니다.") from None


def set_stack_hidden(stack_id: str, hidden: bool) -> None:
    with registry_lock() as registry:
        if not any(stack.stack_id == stack_id for stack in current_stacks()):
            raise registration_error(404, "STACK_NOT_FOUND", "등록된 스택을 찾지 못했습니다.")
        hidden_ids = hidden_stack_ids(registry)
        if (stack_id in hidden_ids) == hidden:
            return
        if hidden:
            hidden_ids.add(stack_id)
        else:
            hidden_ids.discard(stack_id)
        write_runtime_json(registry.with_name(VISIBILITY_FILE), {"hidden": sorted(hidden_ids)})


def check_configuration(configuration_id: str, mode: VpcMode):
    root = catalogue().get(configuration_id)
    if root is None or mode not in configuration_modes(root):
        raise registration_error(409, "STACK_CONFIGURATION_UNSUPPORTED", "스택 유형에 맞는 Terraform 구성을 선택하세요.")


def vpc_registered(stacks, region: str, vpc_id: str, project_tag: str | None) -> bool:
    return any(stack.vpc_mode != "terraform" and stack.region == region and (
        stack.vpc_id == vpc_id or (stack.vpc_id is None and stack.project == project_tag)
    ) for stack in stacks)


def vpc_metadata(vpc) -> dict:
    owner = vpc.get("OwnerId", "")
    project = next((tag["Value"] for tag in vpc.get("Tags", ()) if tag["Key"] == "Project"), "")
    return {"vpc_owner": owner if ACCOUNT.fullmatch(owner) else None,
            "vpc_project": project if PROJECT.fullmatch(project) else None}


def choose_state(candidates, registry: Path, stack: StackConfig, existing, vpc) -> dict:
    targets = Path(os.getenv("MGMT_TERRAFORM_TARGETS_FILE", "") or registry.with_name("targets.json"))
    try:
        claimed = {target["lineage"] for target in json.loads(targets.read_bytes())}
    except FileNotFoundError:
        claimed = set()
    except (OSError, KeyError, TypeError, ValueError):
        return {}
    others = [other for other in existing if other.stack_id != stack.stack_id]
    claimed.update(str(other.terraform_lineage) for other in others if other.terraform_lineage)
    projects = {other.project for other in others}
    matches = [(reference, scope) for reference, scope in candidates if matches_vpc(scope, stack.region, vpc)]
    if len(matches) != 1:
        return {}
    reference, scope = matches.pop()
    if scope.lineage in claimed or scope.project in projects:
        return {}
    return {"state_source": reference, "terraform_lineage": scope.lineage, "project": scope.project,
            "configuration_id": WORKTREE, **vpc_metadata(vpc)}


def empty_web_state(registry: Path, stack: StackConfig) -> bool:
    root = registry.parent / stack.stack_id
    if not root.exists() and not root.is_symlink():
        return not stack.configuration_id
    if root.resolve() != root or (root / ".terraform.tfstate.lock.info").exists():
        return False
    try:
        current = read_state(root)
        return (current["lineage"], current["serial"]) == (str(stack.terraform_lineage), 0) and not (
            current["resources"] or current["outputs"]
        )
    except (OSError, KeyError, TypeError, ValueError):
        return False


def link_existing_states(stacks, describe):
    """Update old web-only VPC cards when their original local workspace is found."""
    registry = web_registry_path()
    runtime = os.getenv("MGMT_TERRAFORM_RUN_DIR")
    pending = [registered_stack for registered_stack in stacks if registered_stack.vpc_mode == "existing" and not registered_stack.state_source]
    if not (registry and runtime and pending and Path(runtime).is_dir()):
        return stacks
    from .terraform_execution import TerraformExecutor, TerraformTarget, ExecutionError

    candidates = list(local_states(api_roots(registry)))
    actions = []
    for stack in pending:
        if not any(scope.vpc_id == stack.vpc_id and scope.region == stack.region for _, scope in candidates):
            continue
        if (vpc := describe(stack.region, stack.vpc_id)) is not None:
            actions.append((stack.stack_id, vpc))
    if not actions:
        return stacks

    changed = False
    with registry_lock():
        web = load_web_stack_registry()
        for stack_id, vpc in actions:
            for index, stack in enumerate(web.stacks):
                if stack.stack_id != stack_id or stack.state_source or not empty_web_state(registry, stack):
                    continue
                changes = choose_state(candidates, registry, stack, current_stacks(), vpc)
                if not changes:
                    break
                old = TerraformTarget(stack_id=stack_id, project=stack.project, region=stack.region,
                                      root=registry.parent / stack_id, lineage=stack.terraform_lineage)
                try:
                    with TerraformExecutor(old, Path(runtime), "").reserve():
                        if not empty_web_state(registry, stack):
                            break
                        web.stacks[index] = StackConfig.model_validate({**stack.model_dump(), **changes})
                        write_runtime_json(registry, web.model_dump(mode="json", exclude_none=True))
                        changed = True
                except (OSError, ExecutionError):
                    pass
                break
    return current_stacks() if changed else stacks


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


def register_stack(body: StackCreate, project_tag: str | None, vpc: dict | None = None) -> StackConfig:
    with registry_lock() as registry:
        existing = current_stacks()
        if body.vpc_id and vpc_registered(existing, body.region, body.vpc_id, project_tag):
            raise registration_error(409, "VPC_ALREADY_REGISTERED", "이미 연결된 VPC입니다.")
        if body.configuration_id:
            check_configuration(body.configuration_id, body.vpc_mode)
        stack_id = "stack-" + uuid4().hex[:12]
        stack = StackConfig(stack_id=stack_id, display_name=body.display_name, region=body.region, project=stack_id,
                            vpc_mode=body.vpc_mode, vpc_id=body.vpc_id, configuration_id=body.configuration_id,
                            terraform_lineage=uuid4(), **(vpc_metadata(vpc) if vpc else {}))
        if vpc:
            changes = choose_state(local_states(api_roots(registry)), registry, stack, existing, vpc)
            if changes:
                stack = StackConfig.model_validate({**stack.model_dump(), **changes})
        if stack.configuration_id and not stack.state_source:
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
        index = next((stack_index for stack_index, item in enumerate(web.stacks) if item.stack_id == stack_id), None)
        if index is not None:
            web.stacks[index] = updated
        else:
            web.display_names[stack_id] = updated.display_name
        write_runtime_json(registry, web.model_dump(mode="json", exclude_none=True))
    return updated
