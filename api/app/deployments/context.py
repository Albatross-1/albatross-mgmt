"""Read one worker snapshot per lookup. A submission checks it again under the stack lock."""

import json
import math
import os
from dataclasses import dataclass
from pathlib import Path
from sqlite3 import Error as SQLiteError
from time import time

from ..ansible_workflow import REVISION, DeploymentStore
from ..stack_state import VPC, WORKER_INDEX
from ..stacks import StackConfig


class DeploymentUnavailable(Exception):
    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True)
class DeploymentSource:
    revision: str
    directory: str | None
    vpc_id: str | None = None
    can_start: bool = True


@dataclass(frozen=True)
class DeploymentContext:
    store: DeploymentStore
    source: DeploymentSource


def _worker_entry(directory: str, stack_id: str) -> dict:
    try:
        document = json.loads((Path(directory) / WORKER_INDEX).read_bytes())
        age = time() - document["observed_at"]
        if document["version"] != 1 or not math.isfinite(age) or age < 0:
            raise DeploymentUnavailable("worker_index_invalid")
        if age > 60:
            raise DeploymentUnavailable("worker_stale")
        row = document["stacks"].get(stack_id)
        if row is None:
            raise DeploymentUnavailable("worker_unregistered")
        if (not isinstance(row, dict) or not REVISION.fullmatch(row.get("revision", ""))
                or not VPC.fullmatch(row.get("vpc_id", ""))):
            raise DeploymentUnavailable("worker_index_invalid")
        return row
    except FileNotFoundError:
        raise DeploymentUnavailable("worker_index_missing") from None
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        raise DeploymentUnavailable("worker_index_invalid") from None


def _configured(stack_id: str) -> bool:
    return stack_id in os.getenv("MGMT_ANSIBLE_WEB_STACKS", "").split(",")


def resolve_source(stack: StackConfig | None) -> DeploymentSource:
    if not stack or stack.legacy or stack.vpc_mode == "terraform" or os.getenv("MGMT_ENV") != "prod":
        raise DeploymentUnavailable("workflow_disabled")
    directory = os.getenv("MGMT_ANSIBLE_WEB_STATE_DIR")
    if not directory:
        raise DeploymentUnavailable("worker_disabled")
    worktree = os.getenv("MGMT_ANSIBLE_WORKTREE_DIR")
    manual = _configured(stack.stack_id)
    if stack.terraform_lineage:
        try:
            entry = _worker_entry(directory, stack.stack_id)
        except DeploymentUnavailable as exc:
            # A manually configured stack is omitted from the worker's web index.
            # Never fall back for a web stack or when there is conflicting evidence.
            if (not manual or stack.vpc_mode
                    or exc.reason not in {"worker_index_missing", "worker_unregistered"}):
                raise
        else:
            if (entry.get("lineage") != str(stack.terraform_lineage)
                    or (stack.vpc_id and entry["vpc_id"] != stack.vpc_id)):
                raise DeploymentUnavailable("worker_scope_changed")
            source = (worktree or "/opt/albatross/team-ansible-source") if entry.get("worktree") else None
            return DeploymentSource(entry["revision"], source, entry["vpc_id"], entry.get("can_start") is True)
    elif not manual:
        _worker_entry(directory, stack.stack_id)

    # Old manually registered stacks use a pinned revision or checkout.
    revision = os.getenv("MGMT_ANSIBLE_DEPLOY_REVISION", "")
    if not worktree and not REVISION.fullmatch(revision):
        raise DeploymentUnavailable("source_unavailable")
    return DeploymentSource(revision, worktree)


def _open_store(directory: str | None) -> DeploymentStore:
    if not directory:
        raise DeploymentUnavailable("worker_disabled")
    try:
        return DeploymentStore(directory)
    except (OSError, SQLiteError):
        raise DeploymentUnavailable("service_state_unavailable") from None


def deployment_context(stack: StackConfig | None) -> DeploymentContext:
    source = resolve_source(stack)
    return DeploymentContext(_open_store(os.getenv("MGMT_ANSIBLE_WEB_STATE_DIR")), source)


def interlock_store(stack_id: str, web_managed: bool) -> DeploymentStore | None:
    """The shared queue must still block concurrent work if a worker stops publishing."""
    directory = os.getenv("MGMT_ANSIBLE_WEB_STATE_DIR")
    if directory == "":
        return None
    if not _configured(stack_id) and not (web_managed and directory):
        if not directory:
            return None
        try:
            _worker_entry(directory, stack_id)
        except DeploymentUnavailable:
            return None
    return _open_store(directory)
