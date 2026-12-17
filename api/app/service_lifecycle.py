"""Shared interlocks for registered Terraform and Ansible operations."""

from datetime import UTC, datetime, timedelta
from sqlite3 import Error as SQLiteError

import psycopg

from .ansible_workflow import DeploymentStore
from .failover_demo_state import demo_active
from .deployments.context import DeploymentUnavailable, interlock_store
from .terraform_execution import ExecutionError, TerraformExecutor

OBSERVATION_AGE = timedelta(minutes=3)
READY = {"not_deployed", "stopped", "running", "partial"}


def service_store(stack_id: str, *, web_managed: bool = False) -> DeploymentStore | None:
    try:
        return interlock_store(stack_id, web_managed)
    except DeploymentUnavailable:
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
    if runner.target.terraform_only:
        # The per-stack Terraform lock and state checks are still mandatory.
        return
    stack_id = runner.target.stack_id
    store = service_store(stack_id, web_managed=runner.target.web_managed)
    try:
        if demo_active(stack_id):
            raise ExecutionError("failover_demo_busy")
        if store is not None and (store.active(stack_id) or store.recovery_busy(stack_id)):
            raise ExecutionError("service_busy")
    except (OSError, SQLiteError, ValueError, psycopg.Error):
        raise ExecutionError("service_state_unavailable") from None
    if destroy and runner.target.bound_vpc_id:
        raise ExecutionError("connected_vpc_destroy_protected")
