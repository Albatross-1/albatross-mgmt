"""Shared interlocks for registered Terraform and Ansible operations."""

import json
import os
from datetime import UTC, datetime, timedelta
from sqlite3 import Error as SQLiteError

from .ansible_workflow import DeploymentStore
from .stack_state import deployment_binding
from .terraform_backup_retention import backup_retention
from .terraform_execution import ExecutionError, TerraformExecutor

OBSERVATION_AGE = timedelta(minutes=3)
STOPPED = {"absent", "not_deployed", "stopped"}
READY = {"not_deployed", "stopped", "running", "partial"}


def service_store(stack_id: str, *, web_managed: bool = False) -> DeploymentStore | None:
    directory = os.getenv("MGMT_ANSIBLE_WEB_STATE_DIR")
    # The team Compose emits an empty state directory when the host worker is disabled.
    registered = stack_id in os.getenv("MGMT_ANSIBLE_WEB_STACKS", "").split(",") or deployment_binding(directory, stack_id)
    if directory == "" or (not registered and not (web_managed and directory)):
        return None
    if directory is None:
        raise ExecutionError("service_state_unavailable")
    try:
        return DeploymentStore(directory)
    except (OSError, SQLiteError):
        raise ExecutionError("service_state_unavailable") from None


def terraform_state(runner: TerraformExecutor):
    if (runner.root / ".terraform.tfstate.lock.info").exists():
        raise ExecutionError("state_busy")
    return runner.verified_state()


def current_observation(store: DeploymentStore, stack_id: str, state_digest: str, vpc_id: str | None = None):
    observed = store.observation(stack_id)
    if observed and observed["state_digest"] == state_digest and (not vpc_id or observed["vpc"] == vpc_id):
        age = datetime.now(UTC) - datetime.fromisoformat(observed["observed_at"])
        if timedelta() <= age <= OBSERVATION_AGE:
            return observed
    return None


def guard_terraform(runner: TerraformExecutor, *, destroy: bool = False):
    """Call under execution.lock, including immediately before a destroy."""
    if destroy and runner.target.bound_vpc_id:
        raise ExecutionError("connected_vpc_destroy_protected")
    stack_id = runner.target.stack_id
    store = service_store(stack_id, web_managed=runner.target.web_managed)
    if store is None:
        return
    try:
        if store.active(stack_id):
            raise ExecutionError("service_busy")
        if destroy:
            observation = current_observation(store, stack_id, terraform_state(runner).digest)
            if not observation or observation["state"] == "unknown":
                # A retained backup by itself has no service nodes to observe.
                state = json.loads((runner.root / "terraform.tfstate").read_bytes())
                retention = backup_retention(state, runner.target.project, runner.target.region)
                if not retention.other_addresses:
                    return
                raise ExecutionError("service_state_unavailable")
            if observation["state"] not in STOPPED:
                raise ExecutionError("service_stop_required")
    except (OSError, SQLiteError):
        raise ExecutionError("service_state_unavailable") from None
