"""Trusted Terraform roots placed in the operator's configuration directory."""

import hashlib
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

from .terraform_variables import PlannedResourceChange, SHA256_PATTERN, StateFingerprint


DEFAULT = "default"
WORKTREE = "worktree"
APPROVAL = "approved_configuration_plan"
CONFIGURATION_ID = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"
ROOT_FILES = (".tf", ".tf.json")


class ConfigurationChoice(BaseModel):
    id: str
    label: str


class ConfigurationPlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    configuration_id: str = Field(pattern=CONFIGURATION_ID)


class ConfigurationPlan(BaseModel):
    plan_id: UUID
    configuration_id: str = Field(pattern=CONFIGURATION_ID)
    status: Literal["planning", "ready", "no_changes", "failed"]
    changes: list[PlannedResourceChange] = Field(default_factory=list)
    expires_at: AwareDatetime | None = None
    error: str | None = None


class AppliedConfiguration(BaseModel):
    plan_id: UUID
    configuration_id: str = Field(pattern=CONFIGURATION_ID)


class SavedConfigurationPlan(BaseModel):
    preview: ConfigurationPlan
    state: StateFingerprint
    revision: str = Field(pattern=SHA256_PATTERN)
    source_digest: str | None = Field(default=None, pattern=SHA256_PATTERN)
    plan_digest: str | None = Field(default=None, pattern=SHA256_PATTERN)
    artifacts: dict[str, str] = Field(default_factory=dict)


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


def validate_backend(name: str, content: bytes):
    if not name.endswith(ROOT_FILES):
        return
    parsed = json.loads(content) if name.endswith(".json") else hcl2.loads(content.decode().replace("\r\n", "\n"))
    blocks = parsed.get("terraform", [])
    for block in blocks if isinstance(blocks, list) else [blocks]:
        if "backend" in block or "cloud" in block:
            raise ValueError("The stack uses its registered local state")


def source_digest(source: Path, destination: Path | None = None, *, worktree: bool = False) -> str:
    """Copy the source without state, installed dependencies, or external links."""
    if source.resolve(strict=True) != source or not has_root_files(source):
        raise ValueError("Invalid Terraform root")
    checksums = []
    total = 0

    def failed(error: OSError):
        raise error

    for directory, folders, files in os.walk(source, followlinks=False, onerror=failed):
        excluded = {".git", ".terraform", "terraform.tfstate.d"}
        if worktree:
            excluded.add(".pki")
        folders[:] = sorted(name for name in folders if name not in excluded)
        for name in folders:
            if (Path(directory) / name).is_symlink():
                raise ValueError("Symbolic link in Terraform root")
        for name in sorted(files):
            if name == ".git" or ".tfstate" in name or name.endswith((".tfplan", ".tfplan.json")):
                continue
            if worktree and name.endswith((".tfvars", ".tfvars.json")):
                continue
            path = Path(directory) / name
            relative = path.relative_to(source).as_posix()
            # O_NOFOLLOW checks the file we actually open, including an atomic rename by the host operator.
            descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
            with os.fdopen(descriptor, "rb") as reader:
                info = os.fstat(reader.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or path.is_symlink():
                    raise ValueError("Non-regular Terraform source file")
                remaining = 32 * 1024 * 1024 - total
                if len(checksums) >= 1024 or info.st_size > remaining:
                    raise ValueError("Terraform configuration is too large")
                content = reader.read(remaining + 1)
                total += len(content)
                if len(content) > remaining:
                    raise ValueError("Terraform configuration is too large")
            checksums.append((relative, hashlib.sha256(content).hexdigest()))
            if destination is not None:
                try:
                    validate_backend(relative, content)
                except (LarkError, UnicodeError, RecursionError, AttributeError, TypeError) as exc:
                    raise ValueError("Invalid Terraform source") from exc
                target = destination / relative
                target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                target.write_bytes(content)
                target.chmod(0o600)
    return hashlib.sha256(json.dumps(sorted(checksums), separators=(",", ":")).encode()).hexdigest()
