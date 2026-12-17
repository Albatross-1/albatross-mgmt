"""복구 대상을 검증하고 관측 이력에 따라 작업을 접수한다."""

import asyncio
import hashlib
import json
import logging
import os
import sqlite3
import psycopg
from datetime import UTC, datetime
from functools import cache
from itertools import groupby
from pathlib import Path
from time import monotonic
from typing import Annotated, Literal
from uuid import UUID, uuid4
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from ..ansible_workflow import (
    DB_ROLES,
    INSTANCE_ID,
    ROLE_ACTION,
    SERVICE_LABEL,
    DeploymentStore,
    WorkflowError,
    ec2_checks_ok,
    now,
    operation_for,
    scoped_instance,
)
from ..failover_demo_state import DemoStore, demo_active
from ..failover.contracts import MANUAL_WAIT
from ..service_lifecycle import service_store, terraform_state
from ..stack_state import api_roots, web_state_scope
from ..stacks import VpcId, selected_stack, web_registry_path
from ..terraform_execution import ExecutionError, load_runner


InstanceId = Annotated[str, Field(pattern=f"^{INSTANCE_ID.pattern}$")]
Action = Literal["start_ec2", "restart_nginx", "restart_fastapi", "start_patroni"]
MESSAGES = {
    "db_not_ready": "DB 두 대의 복제, Writer 쓰기, etcd 3대와 DB·API 시연용 SSM 문서를 확인하세요.",
    "server_tags_changed": "서버 복구 태그가 바뀌었거나 별도 운영 정책이 있습니다. 다시 확인하세요.",
    "server_tags_failed": "태그 변경을 확인하지 못했습니다. AWS 권한과 실제 태그를 다시 확인하세요.",
    "drill_busy": "진행 중인 점검이나 복구 대기 중인 시연을 먼저 확인하세요.",
    "drill_worker_missing": "시연과 부하 점검을 지원하는 호스트 워커가 필요합니다.",
    "drill_not_ready": "대상 서비스와 ALB가 정상이고 같은 그룹에 정상인 예비 서버가 있어야 합니다.",
    "auto_cooldown": "자동 재시작 대기 시간 또는 시간당 한도를 확인하세요.",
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
    demo_id: UUID | None = None


class RecoveryPolicyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    vpc: VpcId
    revision: int = Field(ge=0)
    auto_restart: bool
    maintenance: bool


class ServerPolicyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    vpc: VpcId
    automatic: bool
    expected: Literal["automatic", "manual"]


MANUAL_TAGS = {"AutoRecover": "false", "AlbatrossManualRecovery": "true"}


def server_mode(tags):
    # Only modify the default pair or the exact manual pair. Preserve team overrides.
    actual = {tag_key: tags[tag_key] for tag_key in MANUAL_TAGS if tag_key in tags}
    if not actual:
        return "automatic"
    return "manual" if actual == MANUAL_TAGS else "custom"


def server_target(stack, runner, instance, ec2):
    state, role, tags, account, _ = registered_target(stack, runner, instance, ec2)
    if role in DB_ROLES and not db_pair(stack, runner, instance):
        raise failure("target_unregistered", 404)
    raw = ec2.describe_instances(InstanceIds=[instance])
    if scoped_instance(raw, instance, account, stack.vpc_id, stack.project) != (state, role, tags):
        raise failure("action_changed")
    node = raw["Reservations"][0]["Instances"][0]
    if (node.get("InstanceId") != instance or node.get("RootDeviceType") != "ebs"
            or "aws:autoscaling:groupName" in tags):
        raise failure("target_unregistered")
    return state, server_mode(tags)


def manual_demo(stack, instance):
    try:
        run = DemoStore().active_for(stack.stack_id, stack.vpc_id)
    except (*READ_ERRORS, RuntimeError, HTTPException):
        return None
    if (run and run.manual_start and run.stack_id == stack.stack_id and run.vpc_id == stack.vpc_id
            and run.kind == "ec2" and run.target.id == instance and run.outage_at and run.provider_id
            and run.outage_at <= datetime.now(UTC) < run.outage_at + MANUAL_WAIT):
        return run
    return None


def db_pair(stack, runner, instance):
    digest, groups = bound_state(runner, stack)
    data = (runner.root / "terraform.tfstate").read_bytes()
    if (hashlib.sha256(data).hexdigest() != digest or
            not json.loads(data)["outputs"].get("target_architecture", {}).get("value", {}).get("etcd_witness_id")):
        return None
    ids = [node for role in DB_ROLES for node in groups.get(role, {}).get("hosts", {})]
    if (len(set(ids)) != 2 or instance not in ids or
            any(len(groups.get(role, {}).get("hosts", {})) != 1 for role in DB_ROLES)):
        raise failure("target_unregistered", 404)
    return next(node for node in ids if node != instance)


class DrillRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    instance_id: InstanceId
    vpc: VpcId
    revision: int = Field(ge=0)
    role: Literal["web", "api", "db", "db_standby"]
    kind: Literal["fault", "cpu", "memory", "combined"]
    cpu: int = Field(default=0, ge=0, le=70)
    memory: int = Field(default=0, ge=0, le=65)
    seconds: int = Field(default=0, ge=0, le=180)

    def settings(self):
        if ((self.cpu >= 10 if self.kind in ("cpu", "combined") else self.cpu == 0)
                and (self.memory >= 10 if self.kind in ("memory", "combined") else self.memory == 0)
                and (self.seconds == 0 if self.kind == "fault" else self.seconds >= 30)):
            return self.model_dump(exclude={"instance_id", "vpc"})
        raise HTTPException(422, "점검 유형과 목표값, 시간을 확인하세요.")


def public_drill(row):
    keys = ("run_id", "instance_id", "vpc", "role", "name", "kind", "created_at", "updated_at",
            "incident_at", "recovery_id", "status", "stop", "code")
    return {**{key: row[key] for key in keys}, "settings": json.loads(row["settings"]),
            "samples": json.loads(row["samples"])}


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
    if role in DB_ROLES:
        # A replica is intentionally unhealthy on the Writer NLB. Never use that as a failure.
        return service, [], sample_at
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


def recovery_blocker(stack, store, *, allow_manual=False):
    if not store.recovery_available(stack.stack_id):
        return "recovery_unavailable"
    if store.active(stack.stack_id) or store.recovery_busy(stack.stack_id):
        return "deployment_busy"
    if not allow_manual and demo_active(stack.stack_id):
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
    peer = db_pair(stack, runner, instance_id) if role in DB_ROLES and state == "running" else None
    if state == "running" and role in DB_ROLES and not peer:
        return None, "ec2_already_running", account, role, state_digest, [], {"server_mode": server_mode(tags)}
    if state == "running" and role in ROLE_ACTION:
        if not ec2_checks_ok(ec2.describe_instance_status(InstanceIds=[instance_id]), instance_id):
            return None, "ec2_checks_unhealthy", account, role, state_digest, [], {}
        service, targets, sample_at = evidence_for(stack, instance_id, role, read_health, read_traffic)
        if role in DB_ROLES:
            targets = [{"id": peer, "arn": "patroni", "port": 8008, "state": service}]
    action, reason = operation_for(state, role, tags, service_state=service,
                                   target_states=[item["state"] for item in targets])
    # Only persist the display name. Never serialize unrelated AWS tags.
    evidence = {"ec2_state": state, "service_state": service, "target_states": [item["state"] for item in targets],
                "server_name": tags.get("Name", "").strip()[:128], "observed_at": now()}
    if role in DB_ROLES:
        evidence["target_states"] = []
    if sample_at is not None:
        evidence["service_sample_at"] = sample_at
    evidence["server_mode"] = server_mode(tags)
    return action, reason, account, role, state_digest, targets, evidence


def repeated_failures(previous, samples, scope, targets, evidence):
    """Require a newer scrape and the same ALB registration or Patroni peer."""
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
    workspace = DeploymentStore(directory)
    # An operator may restore the unit independently. Never attach a later incident to it.
    for item in workspace.waiting_drills():
        try:
            stack, store, registered = recovery_context(item["stack"])
            if stack.vpc_id != item["vpc"] or store.recovery_busy(item["stack"]):
                continue
            service, targets, stamp = evidence_for(stack, item["instance_id"], item["role"], read_health, read_traffic)
            if (service == "healthy" and (item["role"] in DB_ROLES or
                    (targets and all(target["state"] == "healthy" for target in targets)))
                    and stamp and stamp > datetime.fromisoformat(item["incident_at"]).timestamp() + 10):
                store.close_external_drill(item["run_id"])
        except (*READ_ERRORS, WorkflowError, ExecutionError, HTTPException):
            continue
    configured = workspace.automatic_recovery_targets()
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
                        or (role not in DB_ROLES and "unhealthy" not in evidence["target_states"])):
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
