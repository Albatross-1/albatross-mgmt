import json
import os
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, StringConstraints, model_validator

from .stack_state import REFERENCE

StackId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")]
VpcId = Annotated[str, StringConstraints(pattern=r"^vpc-[0-9a-f]{8}(?:[0-9a-f]{9})?$")]
VpcMode = Literal["new", "existing", "terraform"]


class DatabaseEndpoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hostname: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}$")
    port: int = Field(default=5432, ge=1, le=65535)


class AlbProbeSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    origin: str
    name: str
    paths: list[str] = Field(min_length=1, max_length=4)
    ca_file: Path | None = None
    _lab_certificate: str | None = PrivateAttr(default=None)

    def arguments(self) -> tuple[str, str, str]:
        return self.origin, json.dumps(self.paths), self.name


class StackConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    stack_id: StackId
    display_name: str = Field(min_length=1)
    os: str | None = None
    project: str = Field(min_length=1, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")
    region: str = Field(pattern=r"^[a-z][a-z0-9-]+$")
    audit_nodes_file: Path | None = None
    recovery_status_file: Path | None = None
    expected_topology_file: Path | None = None
    database_backup_schedule_file: Path | None = None
    database_endpoint: DatabaseEndpoint | None = None
    alb_probe: AlbProbeSettings | None = None
    network_interface_pattern: str = Field(default="eth.*|en.*", min_length=1, max_length=256)
    vpc_mode: VpcMode | None = None
    vpc_id: VpcId | None = None
    configuration_id: str | None = None
    terraform_lineage: UUID | None = None
    state_source: str | None = Field(default=None, pattern=REFERENCE)
    vpc_owner: str | None = Field(default=None, pattern=r"^[0-9]{12}$")
    vpc_project: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")
    _legacy: bool = PrivateAttr(default=False)
    _includes_vmware: bool = PrivateAttr(default=False)

    @property
    def legacy(self) -> bool:
        return self._legacy

    @property
    def includes_vmware(self) -> bool:
        return self._includes_vmware


class StackRegistry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    default_stack_id: StackId | None
    stacks: list[StackConfig]

    @property
    def default(self) -> StackConfig | None:
        return next((stack for stack in self.stacks if stack.stack_id == self.default_stack_id), None)

    @model_validator(mode="after")
    def validate_scopes(self):
        ids = {stack.stack_id for stack in self.stacks}
        projects = {stack.project for stack in self.stacks}
        if (len(ids) != len(self.stacks) or len(projects) != len(self.stacks)
                or (self.default_stack_id not in ids and (self.default_stack_id is not None or bool(ids)))):
            raise ValueError("Stack IDs and project labels must be unique and the default must be registered")
        return self


class StackSummary(BaseModel):
    stack_id: str
    display_name: str
    os: str | None
    project: str
    region: str
    vpc_id: str | None = None
    vpc_status: Literal["not_checked", "observed", "not_created", "unavailable"] = "not_checked"
    alb_probes_configured: bool | None = None
    vpc_mode: VpcMode | None = None
    terraform_available: bool | None = None
    configuration_id: str | None = None


class WebStackRegistry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stacks: list[StackConfig] = Field(default_factory=list)
    display_names: dict[StackId, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_web_stacks(self):
        claims = set()
        for item in self.stacks:
            if (not item.vpc_mode or not item.terraform_lineage
                    or (item.vpc_mode == "existing" and not item.vpc_id)
                    or (item.vpc_mode in ("new", "terraform") and (item.vpc_id or not item.configuration_id))
                    or (item.state_source and (item.vpc_mode != "existing" or not item.vpc_owner
                                               or item.configuration_id != "worktree"))):
                raise ValueError("Incomplete web stack registration")
            if item.vpc_id:
                claim = (item.region, item.vpc_id)
                if claim in claims:
                    raise ValueError("Duplicate attached VPC")
                claims.add(claim)
        return self


class StackList(BaseModel):
    stacks: list[StackSummary]
    default_stack_id: str | None
    hidden_stacks: list[StackSummary] = Field(default_factory=list, exclude_if=lambda stacks: not stacks)


class ExpectedResource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    enabled: bool
    aws_id: str | None = None
    availability_zone: str | None = None
    cidrs: list[str] = Field(default_factory=list)
    role: str | None = None


class ExpectedLink(BaseModel):
    model_config = ConfigDict(extra="forbid")
    from_key: str
    to_key: str
    kind: str


class NginxAccess(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str
    edge_arn: str | None = None
    group_arn: str | None = None
    vpc_id: VpcId | None = None


class ExpectedTopology(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Literal["terraform-expected", "terraform-state"] = "terraform-expected"
    stack_id: StackId
    revision: str = Field(min_length=1)
    resources: list[ExpectedResource]
    links: list[ExpectedLink]
    nginx_access: dict[str, NginxAccess] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_links(self):
        keys = {resource.key for resource in self.resources}
        if len(keys) != len(self.resources) or any(link.from_key not in keys or link.to_key not in keys for link in self.links):
            raise ValueError("Expected topology contains duplicate keys or unregistered link endpoints")
        return self


class StackConfigError(ValueError):
    pass


def web_registry_path() -> Path | None:
    value = os.getenv("MGMT_WEB_STACKS_FILE", "").strip()
    return Path(value) if value else None


def load_web_stack_registry() -> WebStackRegistry:
    path = web_registry_path()
    if path is None:
        return WebStackRegistry()
    try:
        return WebStackRegistry.model_validate_json(path.read_bytes())
    except FileNotFoundError:
        return WebStackRegistry()
    except (OSError, ValueError):
        raise StackConfigError("웹에서 등록한 스택 설정 파일을 확인하세요.") from None


def load_stack_registry() -> StackRegistry | None:
    location = os.getenv("MGMT_STACKS_FILE", "").strip()
    web = load_web_stack_registry()
    if not location and not web.stacks and not web.display_names:
        return None
    try:
        seed = StackRegistry.model_validate_json(Path(location).read_bytes()) if location else StackRegistry(
            default_stack_id=None, stacks=[],
        )
        stacks = []
        for stack in seed.stacks:
            paths = {field: Path(location).parent / value
                     for field in ("audit_nodes_file", "recovery_status_file", "expected_topology_file",
                                   "database_backup_schedule_file")
                     if (value := getattr(stack, field)) is not None}
            if stack.stack_id in web.display_names:
                paths["display_name"] = web.display_names[stack.stack_id]
            resolved = stack.model_copy(update=paths)
            resolved._includes_vmware = resolved.stack_id == seed.default_stack_id
            stacks.append(resolved)
        stacks.extend(web.stacks)
        default = seed.default_stack_id or (stacks[0].stack_id if stacks else None)
        registry = StackRegistry(default_stack_id=default, stacks=stacks)
        recovery_dirs = [stack.recovery_status_file.parent.resolve() for stack in stacks if stack.recovery_status_file]
        if len(set(recovery_dirs)) != len(recovery_dirs):
            raise ValueError("Recovery watchers need separate state directories")
        return registry
    except (OSError, ValueError):
        raise StackConfigError("등록된 스택 설정 파일을 확인하세요.") from None


def legacy_stack() -> StackConfig | None:
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
    project = os.getenv("MGMT_AWS_PROJECT")
    if not region or not project or not project.strip():
        return None
    # Existing standalone deployments may use tags outside the registered stack ID format.
    stack = StackConfig.model_construct(stack_id=project, display_name=project, os=os.getenv("MGMT_AWS_OS"),
                                        project=project, region=region)
    stack._legacy = True
    stack._includes_vmware = True
    return stack


def selected_stack(stack_id: Annotated[str | None, Query(min_length=1, max_length=128)] = None) -> StackConfig | None:
    registry = load_stack_registry()
    if registry is None:
        if stack_id is None:
            return None
        legacy = legacy_stack()
        if legacy and legacy.stack_id == stack_id:
            return legacy
    else:
        requested = registry.default_stack_id if stack_id is None else stack_id
        if requested is None:
            return None
        for stack in registry.stacks:
            if stack.stack_id == requested:
                return stack
    raise HTTPException(status_code=404, detail={"code": "STACK_NOT_FOUND", "message": "등록된 스택을 찾지 못했습니다."})


StackSelection = Annotated[StackConfig | None, Depends(selected_stack)]
