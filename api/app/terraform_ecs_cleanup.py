"""Finish deleting the ECS revisions removed by approved Terraform runs."""

import asyncio
import hashlib
import json
import logging
import re
from pathlib import Path
from typing import Literal
from uuid import UUID

from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import BaseModel, TypeAdapter

from .deployment_console import dashboard_console
from .stacks import load_stack_registry
from .terraform_execution import ExecutionError, TerraformExecutor, load_runner, write_runtime_json

logger = logging.getLogger(__name__)
JOURNAL = "ecs-task-cleanup.json"
AWS_TIMEOUT = Config(connect_timeout=5, read_timeout=5, retries={"total_max_attempts": 2})


class CleanupReceipt(BaseModel):
    run_id: UUID
    phase: Literal["queued", "requested", "retry"] = "queued"


receipts = TypeAdapter(dict[str, CleanupReceipt])


def read_journal(path: Path) -> dict[str, CleanupReceipt]:
    try:
        return receipts.validate_json(path.read_bytes())
    except FileNotFoundError:
        return {}


def write_journal(path: Path, journal: dict[str, CleanupReceipt]):
    write_runtime_json(path, receipts.dump_python(journal, mode="json"))


def in_scope(runner: TerraformExecutor, arn: str) -> bool:
    target = runner.target
    prefix = f"arn:aws:ecs:{target.region}:{target.aws_account_id}:task-definition/{target.project}-ingress:"
    return bool(target.aws_account_id and re.fullmatch(re.escape(prefix) + "[1-9][0-9]*", arn))


def queue_task_definitions(runner: TerraformExecutor, run_id: UUID, approved_plan: dict) -> int:
    """Called under the Terraform execution lock before applying the approved destroy plan."""
    if not runner.target.aws_account_id:
        return 0
    candidates = set()
    for resource in approved_plan.get("resource_changes", []):
        if resource["mode"] != "managed" or resource["type"] != "aws_ecs_task_definition":
            continue
        change = resource["change"]
        before = change["before"] or {}
        if change["actions"] != ["delete"] or before.get("family") != f"{runner.target.project}-ingress":
            continue
        arn = before.get("arn", "")
        if not isinstance(arn, str) or not in_scope(runner, arn):
            raise ExecutionError("plan_unsupported")
        candidates.add(arn)
    if not candidates:
        return 0
    path = runner.runtime / JOURNAL
    journal = read_journal(path)
    added = candidates - journal.keys()
    if added:
        journal.update({arn: CleanupReceipt(run_id=run_id) for arn in sorted(added)})
        write_journal(path, journal)
    return len(added)


def protected_revisions(state: dict) -> set[str]:
    attribute_for = {"aws_ecs_task_definition": "arn", "aws_ecs_service": "task_definition"}
    protected = set()
    for resource in state["resources"]:
        if resource["mode"] != "managed" or resource["type"] not in attribute_for:
            continue
        for instance in resource["instances"]:
            attributes = instance.get("attributes") or {}
            if arn := attributes.get(attribute_for[resource["type"]]):
                protected.add(arn)
    return protected


def definition_status(ecs, arn: str) -> str | None:
    try:
        definition = ecs.describe_task_definition(taskDefinition=arn)["taskDefinition"]
    except ClientError as exc:
        error = exc.response["Error"]
        # ECS reports a missing exact revision as this ClientException. Other errors can be retried.
        if error.get("Code") == "ClientException" and error.get("Message") == "Unable to describe task definition.":
            return None
        raise
    if definition["taskDefinitionArn"] != arn:
        raise ValueError("ECS returned a different task definition")
    return definition["status"]


def log_cleanup(runner: TerraformExecutor, item: CleanupReceipt, arn: str, message: str, *, failed=False):
    if console := dashboard_console(runner.target.stack_id, str(item.run_id)):
        console.append("log", stream="stderr" if failed else "stdout",
                       text=f"ECS cleanup {arn.rsplit('/', 1)[-1]}: {message}")


def sweep_task_definitions(runner: TerraformExecutor):
    path = runner.runtime / JOURNAL
    if not runner.target.aws_account_id or not path.is_file():
        return
    with runner.reserve():
        journal = read_journal(path)
        if not journal:
            return
        state = runner.verified_state()
        payload = (runner.root / "terraform.tfstate").read_bytes()
        if hashlib.sha256(payload).hexdigest() != state.digest:
            return
        protected = protected_revisions(json.loads(payload))
        candidates = [arn for arn in journal if in_scope(runner, arn) and arn not in protected]
        if not candidates:
            return
        session = runner.verify_account()
        ecs = session.client("ecs", region_name=runner.target.region, config=AWS_TIMEOUT)
        for arn in candidates:
            item = journal[arn]
            try:
                status = definition_status(ecs, arn)
                if status is None:
                    del journal[arn]
                    write_journal(path, journal)
                    log_cleanup(runner, item, arn, "deletion verified in AWS.")
                    continue
                if status == "INACTIVE" and item.phase != "requested":
                    if runner.verified_state() != state or (runner.root / ".terraform.tfstate.lock.info").exists():
                        return
                    response = ecs.delete_task_definitions(taskDefinitions=[arn])
                    if response.get("failures") or not any(
                        d.get("taskDefinitionArn") == arn and d.get("status") == "DELETE_IN_PROGRESS"
                        for d in response.get("taskDefinitions", [])
                    ):
                        raise ValueError("ECS did not accept the deletion")
                    status = "DELETE_IN_PROGRESS"
                if status == "DELETE_IN_PROGRESS" and item.phase != "requested":
                    item.phase = "requested"
                    write_journal(path, journal)
                    log_cleanup(runner, item, arn, "AWS accepted deletion. Waiting for final removal.")
            except (BotoCoreError, ClientError, ValueError, KeyError) as exc:
                logger.warning("ECS cleanup for %s will retry (%s)", runner.target.stack_id, type(exc).__name__)
                if item.phase == "queued":
                    item.phase = "retry"
                    write_journal(path, journal)
                    log_cleanup(runner, item, arn, "AWS check or deletion failed. Will retry.", failed=True)


def sweep_registered_stacks():
    if registry := load_stack_registry():
        for stack in registry.stacks:
            try:
                sweep_task_definitions(load_runner(stack))
            except ExecutionError as exc:
                if exc.code not in {"state_busy", "runner_disabled", "target_unregistered"}:
                    logger.warning("ECS cleanup for %s is waiting (%s)", stack.stack_id, exc.code)
            except (OSError, ValueError, KeyError, BotoCoreError, ClientError) as exc:
                logger.warning("ECS cleanup for %s will retry (%s)", stack.stack_id, type(exc).__name__)


async def observe_ecs_cleanup():
    while True:
        try:
            await asyncio.to_thread(sweep_registered_stacks)
        except (OSError, ValueError) as exc:
            logger.warning("Could not read the Terraform cleanup configuration (%s)", type(exc).__name__)
        await asyncio.sleep(60)
