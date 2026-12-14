"""Manual recovery and monitored service restart for registered EC2 instances."""

import asyncio
import hashlib
import json
import logging
import os
import sqlite3
from datetime import UTC, datetime
from functools import cache
from itertools import groupby
from pathlib import Path
from time import monotonic
from typing import Annotated, Literal
from uuid import UUID, uuid4

import psycopg
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from .ansible_workflow import (
    INSTANCE_ID, ROLE_ACTION, SERVICE_LABEL, DeploymentStore, WorkflowError, ec2_checks_ok, now, operation_for,
    scoped_instance,
)
from .auth import require_same_origin, require_session
from .failover_demo_state import demo_active
from .service_lifecycle import service_store, terraform_state
from .stack_state import api_roots, web_state_scope
from .stacks import StackId, VpcId, selected_stack, web_registry_path
from .terraform_execution import ExecutionError, load_runner


InstanceId = Annotated[str, Field(pattern=f"^{INSTANCE_ID.pattern}$")]
Action = Literal["start_ec2", "restart_nginx", "restart_fastapi"]
MESSAGES = {
    "recovery_unavailable": "복구를 지원하는 등록 스택과 호스트 워커가 필요합니다.",
    "observation_failed": "AWS 또는 작업 상태를 확인하지 못했습니다.",
    "state_busy": "Terraform 작업이 진행 중입니다.",
    "deployment_busy": "서비스 가동·중지 또는 복구 작업이 진행 중입니다.",
    "failover_demo_busy": "장애 시연이 진행 중입니다.",
    "intent_stopped": "서비스 중지가 요청된 스택입니다.",
    "intent_unknown": "이 VPC의 서비스 가동 기록을 확인하지 못했습니다.",
    "target_unregistered": "복구 대상에 등록된 인스턴스를 확인하세요.",
    "manual_start_disabled": "자동 복구 대상이거나 수동 시작이 등록되지 않은 EC2입니다.",
    "ec2_state_changing": "EC2가 전환 중이거나 현재 상태에서 조치할 수 없습니다.",
    "ec2_already_running": "이미 실행 중인 EC2입니다.",
    "target_health_unavailable": "해당 노드의 ALB 대상 상태를 확인하지 못했습니다.",
    "ec2_checks_unhealthy": "EC2 상태 검사를 먼저 확인하세요.",
    "already_healthy": "서비스 장애가 관측되지 않았습니다.",
    "monitoring_unavailable": "최신 장애 근거를 확인하지 못했습니다.",
    "action_changed": "대상 상태가 바뀌었습니다. 새로고침한 뒤 다시 확인하세요.",
    "idempotency_conflict": "동일한 요청 키에 다른 대상 또는 작업이 등록되어 있습니다.",
    "recovery_not_found": "이 스택에서 복구 작업을 찾을 수 없습니다.",
    "auto_policy_changed": "자동 재시작 설정이 변경됐습니다. 다시 확인하세요.",
}
READ_ERRORS = (BotoCoreError, ClientError, OSError, ValueError, TypeError, KeyError, sqlite3.Error, psycopg.Error)
AUTO_POLL_SECONDS = 15
logger = logging.getLogger(__name__)


class RecoveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    instance_id: InstanceId
    action: Action


class RecoveryPolicyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    vpc: VpcId
    revision: int = Field(ge=0)
    auto_restart: bool
    maintenance: bool


def failure(code, status=409):
    return HTTPException(status, detail={"code": code, "message": MESSAGES.get(code, MESSAGES["observation_failed"])})


def public_run(run):
    fields = ("run_id", "instance_id", "role", "vpc", "action", "code", "created_at", "updated_at", "trigger_kind")
    status = "queued" if run["status"] == "auto_queued" else run["status"]
    return {**{field: run[field] for field in fields}, "status": status, "evidence": json.loads(run["evidence"])}


def visible_policy(store, stack, instance_id):
    policy = store.recovery_policy(stack.stack_id, stack.vpc_id, instance_id)
    return {"auto_restart": bool(policy["auto_restart"]), "maintenance": bool(policy["maintenance"]),
            "revision": policy["revision"], "automatic_available": store.recovery_available(stack.stack_id, automatic=True)}


def bound_state(runner, stack):
    fingerprint = terraform_state(runner)
    raw = (runner.root / "terraform.tfstate").read_bytes()
    if hashlib.sha256(raw).hexdigest() != fingerprint.digest:
        raise ExecutionError("state_changed")
    outputs = json.loads(raw)["outputs"]
    if outputs["vpc_id"]["value"] != stack.vpc_id:
        raise ExecutionError("configuration_scope")
    groups = outputs["deployment_inventory"]["value"]["all"]["children"]
    return fingerprint.digest, groups


def evidence_for(stack, instance_id, role, read_health, read_traffic):
    service, sample_at = "unknown", None
    try:
        health = read_health(stack)
    except HTTPException:
        pass
    else:
        if getattr(health, "vpc_id", None) not in (None, stack.vpc_id):
            return service, [], None
        readings = [row for row in health.services if row.node_id == instance_id and row.kind == "service"
                    and row.name.strip().lower() == SERVICE_LABEL[role]]
        if len(readings) == 1:
            service = readings[0].state
            sample_at = getattr(readings[0], "sample_at", None)
    try:
        traffic = read_traffic(stack)
    except (*READ_ERRORS, HTTPException):
        return service, [], None
    if traffic.vpc_id != stack.vpc_id:
        return service, [], None
    expected_port = 80 if role == "web" else 8000
    groups = {group.arn for edge in traffic.edges for group in edge.groups}
    targets = [
        {"arn": group.group_arn, "id": item.id, "port": item.port, "state": item.state}
        for group in traffic.health if group.group_arn in groups
        for item in group.targets if item.node_id == instance_id and item.port == expected_port
    ]
    return service, targets, sample_at


def recovery_context(stack_id):
    registered = selected_stack(stack_id)
    if os.getenv("MGMT_ENV") != "prod" or not registered or registered.legacy:
        raise failure("recovery_unavailable")
    stack = registered
    if not stack.vpc_id:
        registry = web_registry_path()
        if stack.vpc_mode != "new" or not stack.terraform_lineage or registry is None:
            raise failure("recovery_unavailable")
        try:
            scope = web_state_scope(stack.model_dump(mode="json"), api_roots(registry))
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            raise failure("recovery_unavailable") from None
        stack = stack.model_copy(update={"vpc_id": scope.vpc_id, "vpc_owner": scope.account})
    store = service_store(stack_id, web_managed=bool(stack.terraform_lineage))
    if store is None:
        raise failure("recovery_unavailable")
    return stack, store, registered


def recovery_blocker(stack, store):
    if not store.recovery_available(stack.stack_id):
        return "recovery_unavailable"
    if store.active(stack.stack_id) or store.recovery_busy(stack.stack_id):
        return "deployment_busy"
    if demo_active(stack.stack_id):
        return "failover_demo_busy"
    intent = store.recovery_intent(stack.stack_id, stack.vpc_id)
    return None if intent == "running" else f"intent_{intent}"


def registered_target(stack, runner, instance_id, ec2):
    state_digest, groups = bound_state(runner, stack)
    vpcs = ec2.describe_vpcs(VpcIds=[stack.vpc_id]).get("Vpcs", [])
    if len(vpcs) != 1 or vpcs[0]["VpcId"] != stack.vpc_id:
        raise failure("target_unregistered", 404)
    account = vpcs[0]["OwnerId"]
    configured_account = runner.target.workload_aws_account_id or stack.vpc_owner
    if configured_account and account != configured_account:
        raise failure("target_unregistered", 404)
    try:
        raw = ec2.describe_instances(InstanceIds=[instance_id])
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "InvalidInstanceID.NotFound":
            raise failure("target_unregistered", 404) from None
        raise
    scoped = scoped_instance(raw, instance_id, account, stack.vpc_id, stack.project)
    if not scoped:
        raise failure("target_unregistered", 404)
    state, role, tags = scoped
    host = groups.get(role, {}).get("hosts", {}).get(instance_id)
    if not host:
        raise failure("target_unregistered", 404)
    if not scoped_instance(raw, instance_id, account, stack.vpc_id, stack.project, private_ip=host["ansible_host"]):
        raise failure("target_unregistered", 404)
    return state, role, tags, account, state_digest


def candidate(stack, runner, instance_id, ec2, read_health, read_traffic):
    state, role, tags, account, state_digest = registered_target(stack, runner, instance_id, ec2)
    service, targets, sample_at = "unknown", [], None
    if state == "running" and role in ROLE_ACTION:
        if not ec2_checks_ok(ec2.describe_instance_status(InstanceIds=[instance_id]), instance_id):
            return None, "ec2_checks_unhealthy", account, role, state_digest, [], {}
        service, targets, sample_at = evidence_for(stack, instance_id, role, read_health, read_traffic)
    action, reason = operation_for(state, role, tags, service_state=service,
                                   target_states=[item["state"] for item in targets])
    # Only persist the display name. Never serialize unrelated AWS tags.
    evidence = {"ec2_state": state, "service_state": service, "target_states": [item["state"] for item in targets],
                "server_name": tags.get("Name", "").strip()[:128], "observed_at": now()}
    if sample_at is not None:
        evidence["service_sample_at"] = sample_at
    return action, reason, account, role, state_digest, targets, evidence


def repeated_failures(previous, samples, scope, targets, evidence):
    """Only count a newer Prometheus scrape and the exact same unhealthy ALB registration."""
    stamp = evidence.get("service_sample_at")
    if stamp is None:
        return []
    tick = monotonic()
    confirmed = []
    for target in targets:
        if target["state"] != "unhealthy":
            continue
        key = (*scope, target["arn"], target["id"], target["port"])
        prior = previous.get(key)
        if prior and stamp < prior[1]:
            continue
        if prior and stamp == prior[1]:
            samples[key] = prior
            continue
        samples[key] = (tick, stamp)
        if prior and tick - prior[0] <= 4 * AUTO_POLL_SECONDS:
            confirmed.append(target)
            evidence["first_observed_at"] = datetime.fromtimestamp(prior[1], UTC).isoformat()
            evidence["observed_at"] = datetime.fromtimestamp(stamp, UTC).isoformat()
    return confirmed


def poll_automatic_recovery(previous, ec2_client, read_health, read_traffic):
    directory = os.getenv("MGMT_ANSIBLE_WEB_STATE_DIR")
    if not directory or not (Path(directory) / "workspace.sqlite3").is_file():
        return {}
    samples = {}
    configured = DeploymentStore(directory).automatic_recovery_targets()
    for (stack_id, vpc), policies in groupby(configured, key=lambda row: (row["stack"], row["vpc"])):
        try:
            stack, store, registered = recovery_context(stack_id)
            if stack.vpc_id != vpc or not store.recovery_available(stack_id, automatic=True) or recovery_blocker(stack, store):
                continue
            runner = load_runner(registered)
            ec2 = ec2_client(stack.region)
            health = cache(lambda: read_health(stack))
            traffic = cache(lambda: read_traffic(stack))
            for policy in policies:
                instance_id, revision = policy["instance_id"], policy["revision"]
                try:
                    action, _, account, role, digest, targets, evidence = candidate(
                        stack, runner, instance_id, ec2, lambda _: health(), lambda _: traffic())
                except (*READ_ERRORS, ExecutionError, HTTPException):
                    continue
                if (action is None or action != ROLE_ACTION.get(role) or evidence["service_state"] != "unhealthy"
                        or "unhealthy" not in evidence["target_states"]):
                    continue
                scope = (stack_id, vpc, instance_id, revision, account, digest, action)
                targets = repeated_failures(previous, samples, scope, targets, evidence)
                if not targets:
                    continue
                with runner.reserve():
                    if recovery_blocker(stack, store) or not store.recovery_available(stack_id, automatic=True):
                        break
                    try:
                        store.submit_recovery(stack_id, str(uuid4()), instance_id, action, account=account, vpc=vpc,
                                              role=role, state_digest=digest, targets=targets, evidence=evidence,
                                              policy_revision=revision)
                    except WorkflowError as exc:
                        if exc.code in {"auto_cooldown", "auto_policy_changed"}:
                            continue
                        raise
                    break
        except (*READ_ERRORS, WorkflowError, ExecutionError, HTTPException):
            continue
    return samples


async def observe_service_recovery(ec2_client, read_health, read_traffic):
    previous = {}
    while True:
        try:
            previous = await asyncio.to_thread(poll_automatic_recovery, previous, ec2_client, read_health, read_traffic)
        except Exception as exc:
            # A transient provider or invalid stack must not end the background task.
            previous = {}
            logger.warning("Service recovery observation unavailable (%s)", type(exc).__name__)
        await asyncio.sleep(AUTO_POLL_SECONDS)


def make_router(ec2_client, read_health, read_traffic):
    router = APIRouter(prefix="/api/stacks/{stack_id}/recovery", dependencies=[Depends(require_session)])

    @router.get("/targets")
    def target(stack_id: StackId, instance_id: Annotated[str, Query(pattern=f"^{INSTANCE_ID.pattern}$")],
               response: Response):
        response.headers["Cache-Control"] = "no-store"
        try:
            stack, store, registered = recovery_context(stack_id)
            runs = [public_run(row) for row in store.recent_recovery(stack_id, instance_id, vpc=stack.vpc_id)]
            reason = recovery_blocker(stack, store)
            action = None
            if reason is None:
                action, reason, *_ = candidate(
                    stack, load_runner(registered), instance_id, ec2_client(stack.region), read_health, read_traffic)
            return {"instance_id": instance_id, "vpc": stack.vpc_id, "action": action, "reason": reason, "runs": runs,
                    "counts": store.restart_counts(stack_id, stack.vpc_id, instance_id),
                    "policy": visible_policy(store, stack, instance_id)}
        except ExecutionError as exc:
            raise failure(exc.code) from None
        except READ_ERRORS:
            raise failure("observation_failed", 503) from None

    @router.put("/targets/{instance_id}/policy", dependencies=[Depends(require_same_origin)])
    def set_policy(stack_id: StackId, instance_id: InstanceId, body: RecoveryPolicyRequest):
        try:
            stack, store, registered = recovery_context(stack_id)
            if body.vpc != stack.vpc_id:
                raise failure("action_changed")
            runner = load_runner(registered)
            with runner.reserve():
                _, role, *_ = registered_target(stack, runner, instance_id, ec2_client(stack.region))
                if role not in ROLE_ACTION:
                    raise failure("target_unregistered", 404)
                policy = store.recovery_policy(stack_id, body.vpc, instance_id)
                if policy["revision"] != body.revision:
                    raise failure("auto_policy_changed")
                store.set_recovery_policy(stack_id, body.vpc, instance_id, auto_restart=body.auto_restart,
                                          maintenance=body.maintenance)
                return visible_policy(store, stack, instance_id)
        except ExecutionError as exc:
            raise failure(exc.code) from None
        except READ_ERRORS:
            raise failure("observation_failed", 503) from None

    @router.get("/runs")
    def recent(stack_id: StackId, response: Response):
        response.headers["Cache-Control"] = "no-store"
        try:
            stack, store, _ = recovery_context(stack_id)
            rows = store.recent_recovery(stack_id, vpc=stack.vpc_id)
            return {"vpc": stack.vpc_id, "summary": store.recovery_summary(stack_id, stack.vpc_id),
                    "runs": [public_run(row) for row in rows],
                    "events": {row["run_id"]: store.recovery_events(row["run_id"]) for row in rows}}
        except (ExecutionError, *READ_ERRORS):
            raise failure("observation_failed", 503) from None

    @router.get("/runs/{run_id}")
    def read(stack_id: StackId, run_id: UUID, response: Response):
        response.headers["Cache-Control"] = "no-store"
        try:
            stack, store, _ = recovery_context(stack_id)
            run = store.recovery_run(stack_id, str(run_id))
        except (ExecutionError, *READ_ERRORS):
            raise failure("observation_failed", 503) from None
        if not run or run["vpc"] != stack.vpc_id:
            raise failure("recovery_not_found", 404)
        return public_run(run)

    @router.post("/runs", status_code=202, dependencies=[Depends(require_same_origin)])
    def submit(stack_id: StackId, body: RecoveryRequest, request_id: Annotated[UUID, Header(alias="Idempotency-Key")]):
        try:
            stack, store, registered = recovery_context(stack_id)
            def replay():
                prior = store.recovery_replay(stack_id, str(request_id), body.instance_id, body.action)
                if prior and prior["vpc"] != stack.vpc_id:
                    raise failure("action_changed")
                return public_run(prior) if prior else None

            if prior := replay():
                return prior
            runner = load_runner(registered)
            with runner.reserve():
                if prior := replay():
                    return prior
                if reason := recovery_blocker(stack, store):
                    raise failure(reason)
                action, reason, account, role, state_digest, targets, evidence = candidate(
                    stack, runner, body.instance_id, ec2_client(stack.region), read_health, read_traffic)
                if action != body.action:
                    raise failure(reason or "action_changed")
                return public_run(store.submit_recovery(
                    stack_id, str(request_id), body.instance_id, action, account=account, vpc=stack.vpc_id,
                    role=role, state_digest=state_digest, targets=targets, evidence=evidence,
                ))
        except (ExecutionError, WorkflowError) as exc:
            raise failure(exc.code) from None
        except READ_ERRORS:
            raise failure("observation_failed", 503) from None

    return router
