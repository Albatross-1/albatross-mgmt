"""Trusted Terraform roots placed in the operator's configuration directory."""

import json
import os
import re
import stat
from pathlib import Path
from typing import Literal
from uuid import UUID

import hcl2
from lark.exceptions import LarkError
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from .terraform_source_policy import GENERATED_DIRS, validate_execution_source
from .terraform_variables import PlannedResourceChange, StateFingerprint


DEFAULT = "default"
WORKTREE = "worktree"
APPROVAL = "approved_configuration_plan"
CONFIGURATION_ID = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"
ROOT_FILES = (".tf", ".tf.json")
TEAM_DEFAULTS_FILE = "team.auto.tfvars"
LEGACY_ACCOUNT_GUARD = b"  allowed_account_ids = var.aws_account_id == null ? null : [var.aws_account_id]"


class ConfigurationChoice(BaseModel):
    id: str
    label: str


class ConfigurationPlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    configuration_id: str = Field(pattern=CONFIGURATION_ID)


BlockedAction = Literal["delete", "replace", "move", "import", "unsupported"]


class BlockedResourceChange(BaseModel):
    address: str = Field(min_length=1, max_length=512)
    action: BlockedAction


class ConfigurationPlan(BaseModel):
    plan_id: UUID
    configuration_id: str = Field(pattern=CONFIGURATION_ID)
    status: Literal["planning", "ready", "no_changes", "failed"]
    changes: list[PlannedResourceChange] = Field(default_factory=list)
    blocked_changes: list[BlockedResourceChange] = Field(default_factory=list)
    output_change_count: int = Field(default=0, ge=0)
    telegram_sync: bool = False
    expires_at: AwareDatetime | None = None
    error: str | None = None


class AppliedConfiguration(BaseModel):
    plan_id: UUID
    configuration_id: str = Field(pattern=CONFIGURATION_ID)
    retained_backup_bucket: str | None = None


class SavedConfigurationPlan(BaseModel):
    preview: ConfigurationPlan
    state: StateFingerprint
    isolated: bool = False
    telegram_generation: UUID | None = None
    retained_backup_bucket: str | None = None


class ConfigurationApplyAttempt(BaseModel):
    configuration: AppliedConfiguration
    before: StateFingerprint


def catalog_source() -> Path | None:
    path = os.getenv("MGMT_TERRAFORM_CONFIGURATIONS_DIR")
    if not path:
        return None
    root = Path(path)
    if root.is_absolute() and root.is_dir() and root.resolve() == root:
        return root
    return None


def has_root_files(root: Path) -> bool:
    return any(file.name.endswith(ROOT_FILES) and file.is_file() and not file.is_symlink()
               for file in root.iterdir())


def catalogue() -> dict[str, Path]:
    root = catalog_source()
    if root is None:
        return {}
    return {path.name: path for path in sorted(root.iterdir())
            if path.name not in {DEFAULT, WORKTREE} and re.fullmatch(CONFIGURATION_ID, path.name)
            and not path.is_symlink() and path.is_dir() and has_root_files(path)}


def configuration_modes(root: Path) -> list[str]:
    descriptor = root / "albatross-stack.json"
    if descriptor.is_symlink():
        return []
    try:
        modes = json.loads(descriptor.read_bytes())["vpc_modes"]
    except FileNotFoundError:
        # A plain root module does not promise a VPC, service roles or Albatross inputs.
        return ["terraform"]
    except (OSError, ValueError, TypeError, KeyError):
        return []
    if not isinstance(modes, list) or any(mode not in ("new", "existing") for mode in modes):
        return []
    return [mode for mode in ("new", "existing") if mode in modes]


def parse_configuration(content: bytes, *, json_format: bool):
    return json.loads(content) if json_format else hcl2.loads(content.decode().replace("\r\n", "\n"))


def without_legacy_account_guard(content: bytes) -> bytes:
    return b"".join(line for line in content.splitlines(keepends=True) if line.rstrip(b"\r\n") != LEGACY_ACCOUNT_GUARD)


class ExternalBackend(ValueError):
    pass


def validate_backend(name: str, content: bytes):
    if not name.endswith(ROOT_FILES):
        return
    try:
        parsed = parse_configuration(content, json_format=name.endswith(".json"))
        blocks = parsed.get("terraform", [])
        for block in blocks if isinstance(blocks, list) else [blocks]:
            if "backend" in block or "cloud" in block:
                raise ExternalBackend("The stack uses its registered local state")
    except (LarkError, UnicodeError, RecursionError, AttributeError, TypeError) as exc:
        raise ValueError("Invalid Terraform source") from exc


def validate_sandbox_root(root: Path, *, protect_vpc: bool = False, terraform_only: bool = False):
    for directory, folders, names in os.walk(root, followlinks=False):
        current = Path(directory)
        folders[:] = [folder for folder in folders if folder not in GENERATED_DIRS]
        for name in names:
            if name.endswith(ROOT_FILES):
                content = (current / name).read_bytes()
                if not terraform_only and current == root and name == "variables.tf":
                    content = without_legacy_account_guard(content)
                parsed = parse_configuration(content, json_format=name.endswith(".json"))
                validate_execution_source(parsed, current, root, protect_vpc=protect_vpc, terraform_only=terraform_only)


def snapshot_source(source: Path, destination: Path, *, worktree: bool = False):
    """Copy the source without state, installed dependencies, or external links."""
    if source.resolve(strict=True) != source or not has_root_files(source):
        raise ValueError("Invalid Terraform root")
    copied = 0
    total = 0

    def failed(error: OSError):
        raise error

    for directory, folders, files in os.walk(source, followlinks=False, onerror=failed):
        excluded = set(GENERATED_DIRS)
        if worktree:
            excluded.add(".pki")
        folders[:] = sorted(name for name in folders if name not in excluded)
        for name in folders:
            if (Path(directory) / name).is_symlink():
                raise ValueError("Symbolic link in Terraform root")
        for name in sorted(files):
            if name.startswith(".albatross-source-") or name == ".git" or ".tfstate" in name or name.endswith((".tfplan", ".tfplan.json")):
                continue
            path = Path(directory) / name
            relative = path.relative_to(source).as_posix()
            if worktree and relative != TEAM_DEFAULTS_FILE and name.endswith((".tfvars", ".tfvars.json")):
                continue
            # O_NOFOLLOW checks the file we actually open, including an atomic rename by the host operator.
            descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
            with os.fdopen(descriptor, "rb") as reader:
                info = os.fstat(reader.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or path.is_symlink():
                    raise ValueError("Non-regular Terraform source file")
                remaining = 32 * 1024 * 1024 - total
                if copied >= 1024 or info.st_size > remaining:
                    raise ValueError("Terraform configuration is too large")
                content = reader.read(remaining + 1)
                total += len(content)
                if len(content) > remaining:
                    raise ValueError("Terraform configuration is too large")
            validate_backend(relative, content)
            target = destination / relative
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            target.write_bytes(content)
            target.chmod(0o600)
            copied += 1
