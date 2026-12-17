"""등록된 EC2의 수동 복구와 자동 재시작 정책을 처리한다."""

import json
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response

from .ansible_workflow import DB_ROLES, INSTANCE_ID, ROLE_ACTION, WorkflowError
from .auth import require_same_origin, require_session
from .recovery import service as recovery_service
from .failover_demo import (MANUAL_WAIT, DemoSelection, DemoUnavailable, client, database_ready,
                            resolve_selection, verify_observation_documents)
from .stacks import StackId
from .terraform_execution import ExecutionError, load_runner
from .recovery.service import (
    InstanceId, READ_ERRORS, RecoveryRequest, RecoveryPolicyRequest, ServerPolicyRequest, MANUAL_TAGS,
    server_target, manual_demo, db_pair, DrillRequest, public_drill, failure, public_run, visible_policy,
    recovery_context, recovery_blocker, registered_target, candidate, observe_service_recovery,
)


def make_router(ec2_client, read_health, read_traffic, fresh_catalog=None, elb=None):
    router = APIRouter(prefix="/api/stacks/{stack_id}/recovery", dependencies=[Depends(require_session)])

    @router.get("/targets")
    def target(stack_id: StackId, instance_id: Annotated[str, Query(pattern=f"^{INSTANCE_ID.pattern}$")],
               response: Response):
        response.headers["Cache-Control"] = "no-store"
        try:
            stack, store, registered = recovery_context(stack_id)
            runs = [public_run(row) for row in store.recent_recovery(stack_id, instance_id, vpc=stack.vpc_id)]
            reason = recovery_blocker(stack, store)
            active = manual_demo(stack, instance_id) if reason == "failover_demo_busy" else None
            if active:
                reason = recovery_blocker(stack, store, allow_manual=True)
            action = None
            mode = None
            if reason is None:
                runner, ec2 = load_runner(registered), ec2_client(stack.region)
                action, reason, *_, evidence = candidate(
                    stack, runner, instance_id, ec2, read_health, read_traffic)
                mode = evidence.get("server_mode")
                if active and action != "start_ec2":
                    action, reason = None, "failover_demo_busy"
            waiting = active if active and action == "start_ec2" and mode == "manual" else None
            return {"server_mode": mode, "instance_id": instance_id, "vpc": stack.vpc_id,
                    "manual_demo_id": str(waiting.run_id) if waiting else None,
                    "manual_until": (waiting.outage_at + MANUAL_WAIT).isoformat() if waiting else None,
                    "action": action, "reason": reason, "runs": runs,
                    "server_counts": store.server_counts(stack_id, stack.vpc_id, instance_id),
                    "counts": store.restart_counts(stack_id, stack.vpc_id, instance_id),
                    "policy": visible_policy(store, stack, instance_id)}
        except ExecutionError as exc:
            raise failure(exc.code) from None
        except READ_ERRORS:
            raise failure("observation_failed", 503) from None

    @router.put("/targets/{instance_id}/server-policy", dependencies=[Depends(require_same_origin)])
    def server_policy(stack_id: StackId, instance_id: InstanceId, body: ServerPolicyRequest):
        try:
            stack, store, registered = recovery_context(stack_id)
            if stack.vpc_id != body.vpc:
                raise failure("action_changed")
            runner, ec2 = load_runner(registered), ec2_client(stack.region)
            with runner.reserve():
                state, mode = server_target(stack, runner, instance_id, ec2)
                if state != "running" or recovery_blocker(stack, store) or store.recovery_busy(stack_id, waiting_vpc=body.vpc):
                    raise failure("action_changed")
                if mode != body.expected or body.automatic == (mode == "automatic"):
                    raise failure("server_tags_changed")
                mutate = ec2.delete_tags if body.automatic else ec2.create_tags
                mutate(Resources=[instance_id], Tags=[{"Key": tag_key, "Value": tag_value} for tag_key, tag_value in MANUAL_TAGS.items()])
                _, mode = server_target(stack, runner, instance_id, ec2)
                if mode != ("automatic" if body.automatic else "manual"):
                    raise failure("server_tags_failed")
                return {"server_mode": mode}
        except (ExecutionError, WorkflowError) as exc:
            raise failure(exc.code) from None
        except READ_ERRORS:
            raise failure("server_tags_failed", 503) from None

    @router.put("/targets/{instance_id}/policy", dependencies=[Depends(require_same_origin)])
    def set_policy(stack_id: StackId, instance_id: InstanceId, body: RecoveryPolicyRequest):
        try:
            stack, store, registered = recovery_context(stack_id)
            if body.vpc != stack.vpc_id:
                raise failure("action_changed")
            runner = load_runner(registered)
            with runner.reserve():
                _, role, *_ = registered_target(stack, runner, instance_id, ec2_client(stack.region))
                if role in DB_ROLES and not db_pair(stack, runner, instance_id):
                    raise failure("target_unregistered", 404)
                if role not in ROLE_ACTION:
                    raise failure("target_unregistered", 404)
                policy = store.recovery_policy(stack_id, body.vpc, instance_id)
                if policy["revision"] != body.revision:
                    raise failure("auto_policy_changed")
                store.set_recovery_policy(stack_id, body.vpc, instance_id, auto_restart=body.auto_restart,
                                          maintenance=body.maintenance)
                return visible_policy(store, stack, instance_id)
        except (ExecutionError, WorkflowError) as exc:
            raise failure(exc.code) from None
        except READ_ERRORS:
            raise failure("observation_failed", 503) from None

    @router.get("/drills")
    def drills(stack_id: StackId, response: Response, instance_id: str | None = None):
        response.headers["Cache-Control"] = "no-store"
        try:
            stack, store, _ = recovery_context(stack_id)
            rows, count = store.drill_history(stack_id, stack.vpc_id, instance_id)
            return {"vpc": stack.vpc_id, "items": [public_drill(row) for row in rows], "count": count}
        except READ_ERRORS:
            raise failure("observation_failed", 503) from None

    @router.post("/drills/{rid}/stop", dependencies=[Depends(require_same_origin)])
    def stop_drill(stack_id: StackId, rid: UUID):
        stack, store, _ = recovery_context(stack_id)
        if not store.cancel_drill(stack_id, stack.vpc_id, str(rid)):
            raise failure("action_changed")
        return {"requested": True}

    @router.post("/drills", status_code=202, dependencies=[Depends(require_same_origin)])
    def drill(stack_id: StackId, body: DrillRequest, request_id: Annotated[UUID, Header(alias="Idempotency-Key")]):
        settings = body.settings()
        try:
            stack, store, registered = recovery_context(stack_id)
            if body.vpc != stack.vpc_id:
                raise failure("action_changed")
            key = (stack_id, str(request_id), body.vpc, body.instance_id, settings)
            if prior := store.drill_replay(*key):
                return public_drill(prior)
            runner = load_runner(registered)
            with runner.reserve():
                if prior := store.drill_replay(*key):
                    return public_drill(prior)
                if blocked := recovery_blocker(stack, store):
                    raise failure(blocked)
                if body.role in DB_ROLES and not db_pair(stack, runner, body.instance_id):
                    raise failure("target_unregistered", 422)
                traffic = read_traffic(stack) if body.role not in DB_ROLES else None
                _, reason, account, role, digest, targets, evidence = candidate(
                    stack, runner, body.instance_id, ec2_client(stack.region), read_health, lambda _: traffic or read_traffic(stack))
                if role in DB_ROLES and role == body.role:
                    if (not fresh_catalog or reason != "already_healthy" or evidence.get("service_state") != "healthy"):
                        raise failure("db_not_ready")
                    try:
                        selection = DemoSelection(vpc_id=body.vpc, node_id=body.instance_id, workload="db")
                        route = resolve_selection(registered, None, selection, fresh_catalog, ec2_client, elb).route
                        ssm = client("ssm", stack.region)
                        verify_observation_documents(ssm, route)
                        if (not route.ready() or {route.node.id, route.standby.id} != {body.instance_id, targets[0]["id"]}
                                or not database_ready(ssm, route)):
                            raise failure("db_not_ready")
                        targets = [{"id": route.node.id, "arn": route.group_arn, "peer": route.standby.id}]
                        return public_drill(store.submit_drill(*key, account, role, digest, targets, evidence["server_name"]))
                    except DemoUnavailable:
                        raise failure("db_not_ready") from None
                if (role != body.role or reason != "already_healthy" or evidence.get("service_state") != "healthy"
                        or not targets or not all(item["state"] == "healthy" for item in targets)):
                    raise failure("drill_not_ready")
                for target in targets:
                    if not any(peer.node_id and peer.node_id != body.instance_id and peer.port == target["port"]
                               and peer.state == "healthy" for group in traffic.health if group.group_arn == target["arn"]
                               for peer in group.targets):
                        raise failure("drill_not_ready")
                return public_drill(store.submit_drill(*key, account, role, digest, targets, evidence["server_name"]))
        except (ExecutionError, WorkflowError) as exc:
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
                if prior and body.demo_id and json.loads(prior["evidence"]).get("drill_id") != str(body.demo_id):
                    raise failure("action_changed")
                if prior and prior["vpc"] != stack.vpc_id:
                    raise failure("action_changed")
                return public_run(prior) if prior else None

            if prior := replay():
                return prior
            runner = load_runner(registered)
            with runner.reserve():
                if prior := replay():
                    return prior
                active = (manual_demo(stack, body.instance_id)
                          if body.action == "start_ec2" and recovery_service.demo_active(stack_id) else None)
                if body.demo_id and (not active or active.run_id != body.demo_id):
                    raise failure("action_changed")
                if reason := recovery_blocker(stack, store, allow_manual=bool(active)):
                    raise failure(reason)
                action, reason, account, role, state_digest, targets, evidence = candidate(
                    stack, runner, body.instance_id, ec2_client(stack.region), read_health, read_traffic)
                if action != body.action:
                    raise failure(reason or "action_changed")
                if active:
                    if evidence.get("server_mode") != "manual" or datetime.now(UTC) >= active.outage_at + MANUAL_WAIT:
                        raise failure("action_changed")
                    evidence.update(origin="simulation", drill_id=str(active.run_id), incident_at=active.outage_at.isoformat())
                return public_run(store.submit_recovery(
                    stack_id, str(request_id), body.instance_id, action, account=account, vpc=stack.vpc_id,
                    role=role, state_digest=state_digest, targets=targets, evidence=evidence,
                ))
        except (ExecutionError, WorkflowError) as exc:
            raise failure(exc.code) from None
        except READ_ERRORS:
            raise failure("observation_failed", 503) from None

    return router
