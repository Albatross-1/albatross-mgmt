"""중지와 대체 응답, 복구 근거를 시간순으로 대조한다."""

import logging
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime
from fastapi import HTTPException
from ..failover_demo_checks import database_ready, database_role, writer_result
from ..failover_demo_routes import AppRoute, DatabaseRoute
from ..failover_demo_state import ACTIVE, DemoRun
from ..service_lifecycle import service_store
from ..stacks import selected_stack
from ..terraform_execution import ExecutionError
from .contracts import SSM_END, FIS_END, OBSERVATION_WINDOW, MANUAL_WAIT, WORKLOAD_NAMES, Route


logger = logging.getLogger(__name__)


def matches_run(run: DemoRun, route: Route) -> bool:
    return (run.edge_arn, run.group_arn, run.target.id) == (route.edge_arn, route.group_arn, route.node.id)


def outage_observed(run: DemoRun, route: Route, provider: str | None) -> bool:
    if not run.provider_id:
        return False
    if run.kind == "ec2":
        return route.node.state == "stopped"
    if run.autonomous or provider != "Success" or route.node.state != "running":
        return False
    if isinstance(route, DatabaseRoute):
        return route.health.get(route.node.id) == "unhealthy"
    # Compatibility only for experiments accepted by the earlier release.
    return bool(route.proxy or (route.target and route.target.state == "unhealthy"))


def application_evidence(run: DemoRun, route: AppRoute, update: dict, ended: bool, failed: bool):
    # A load-balanced response alone does not imply failover. For a proxy we
    # have no target health, so only use a reply during the proven outage.
    if run.outage_at and not run.other_response and not run.recovered_response:
        response = route.response(run.outage_at, original=False)
        if response:
            unavailable = (route.node.state == "stopped" if run.kind == "ec2"
                           else (route.target is not None and route.target.state == "unhealthy"))
            if route.proxy and run.kind == "service":
                unavailable = bool(run.systemd_restart_at and response.requested_at < run.systemd_restart_at)
            if unavailable:
                update["other_response"] = response
    healthy = route.eligible(route.node.id)
    after = run.systemd_restart_at or run.outage_at
    if after and not run.recovered_response and healthy:
        if response := route.response(after, original=True):
            update["recovered_response"] = response
    restored = update.get("recovered_response") or run.recovered_response
    alternate = update.get("other_response") or run.other_response
    name = WORKLOAD_NAMES[run.workload]
    if ended and healthy and restored:
        if failed:
            update["phase"], update["message"] = "failed", "AWS 실행이 실패로 종료됐습니다."
        elif run.kind == "service" and run.autonomous and not run.systemd_restart_at:
            update["phase"], update["message"] = "unverified", f"{name} 응답은 돌아왔지만 systemd 재시작을 확인하지 못했습니다."
        elif not alternate:
            update["phase"], update["message"] = "unverified", f"원래 {name} 응답은 돌아왔지만 다른 AZ 응답은 관측하지 못했습니다."
        else:
            update["phase"], update["message"] = "completed", None
    elif run.outage_at or ended:
        update["phase"], update["message"] = "restoring", f"원래 {name} 대상의 정상 응답을 확인하는 중입니다."


def database_evidence(run: DemoRun, route: DatabaseRoute, update: dict, ssm, ended: bool, failed: bool):
    leader = route.primary
    if run.replica_target:
        # The existing leader continues writing. Never record this as a promotion.
        if run.outage_at and leader == route.standby:
            if not run.db_write and (write := writer_result(ssm, route, leader)):
                update["db_write"] = write
            if (ended and not failed and run.db_write and route.node.state == "running"
                    and database_ready(ssm, replace(route, node=leader, standby=route.node))):
                update.update(db_replica_rejoined_at=datetime.now(UTC), phase="completed", message=None)
                return
        if run.outage_at:
            update.update(phase="restoring", message="기존 리더의 쓰기와 대기 DB 복제 재합류를 확인 중입니다.")
        return
    if (run.outage_at and not run.db_promoted_at and ended and not failed and route.ready()
            and database_ready(ssm, route)):
        update.update(db_primary_returned_at=datetime.now(UTC), phase="unverified",
                      message="기존 Primary에서 Writer 쓰기와 복제가 정상입니다. 다른 DB로의 전환은 관측하지 못했습니다.")
        return
    if run.outage_at and leader == route.standby:
        if not run.db_promoted_at and database_role(ssm, leader) == "primary":
            update["db_promoted_at"] = datetime.now(UTC)
        if run.db_promoted_at and not run.db_write and route.writer_probe.state == "running":
            if evidence := writer_result(ssm, route, leader):
                update["db_write"] = evidence
        if run.db_write and not run.db_replica_rejoined_at and route.node.state == "running":
            if database_role(ssm, route.node, upstream=leader) == "streaming":
                update["db_replica_rejoined_at"] = datetime.now(UTC)
        if ended and (run.db_replica_rejoined_at or update.get("db_replica_rejoined_at")):
            update["phase"] = "failed" if failed else "completed"
            update["message"] = "AWS 실행이 실패로 종료됐습니다." if failed else None
            return
    if run.outage_at:
        update["phase"], update["message"] = "restoring", "현재 Primary의 쓰기와 복제 상태를 확인하는 중입니다."


def observation_deadline(run: DemoRun) -> datetime:
    if run.kind != "ec2" or not run.manual_start or not run.outage_at:
        return run.started_at + OBSERVATION_WINDOW
    limit = run.outage_at + MANUAL_WAIT
    if run.restore_requested_at and run.outage_at <= run.restore_requested_at <= limit:
        return max(limit, run.restore_requested_at + OBSERVATION_WINDOW)
    return limit


def with_manual_request(run: DemoRun) -> DemoRun:
    if run.kind != "ec2" or not run.manual_start or not run.outage_at or run.restore_requested_at:
        return run
    try:
        stack = selected_stack(run.stack_id)
        tasks = stack and service_store(run.stack_id, web_managed=bool(stack.terraform_lineage))
        requested_at = tasks and tasks.manual_demo_request(run.stack_id, run.vpc_id, run.target.id, str(run.run_id))
        if requested_at and run.outage_at <= requested_at <= run.outage_at + MANUAL_WAIT:
            return run.model_copy(update={"restore_requested_at": requested_at})
    except (OSError, ValueError, sqlite3.Error, ExecutionError, HTTPException):
        logger.warning("Cannot read manual start for demo %s", run.run_id)
    return run


def update_observation(run: DemoRun, route: Route, provider: str | None, now: datetime, ssm=None) -> DemoRun:
    if run.phase not in ACTIVE or not matches_run(run, route):
        return run
    update = {}
    if run.outage_at is None and outage_observed(run, route, provider):
        update["outage_at"] = now
    ended = provider in (FIS_END if run.kind == "ec2" else SSM_END)
    failed = ended and provider not in {"completed", "Success"}
    elapsed = now >= observation_deadline(run.model_copy(update=update))
    if isinstance(route, DatabaseRoute):
        database_evidence(run, route, update, ssm, ended, failed)
    else:
        application_evidence(run, route, update, ended, failed)
    if failed and not (run.outage_at or update.get("outage_at")):
        update["phase"] = "failed"
        update["message"] = ("SSM이 서비스 장애를 확인하지 못했습니다. 실행 상태와 재시작 정책, DB는 Patroni의 Primary 상태를 확인하세요."
                             if run.kind == "service" else "EC2 중지 관측 전에 FIS 실행이 실패하거나 취소됐습니다.")
    elif run.kind == "service" and run.autonomous and ended and not run.outage_at:
        update.update(phase="unverified", message="SSM 실행은 끝났지만 대상 프로세스의 종료를 확인하지 못했습니다.")
    elif run.kind == "ec2" and not run.manual_start and run.autonomous and update.get("phase") == "completed" and not run.monitor_start_at:
        update.update(phase="restoring", message="서비스 응답이 돌아왔습니다. 모니터링 서버의 시작 요청을 확인하고 있습니다.")
    if run.manual_start and route.node.state == "stopped" and (run.outage_at or update.get("outage_at")):
        if run.restore_requested_at:
            update.update(phase="restoring", message="EC2 시작을 접수했습니다. 최근 작업과 서버 상태를 확인하세요.")
        else:
            update.update(phase="restoring", message="수동 복구 대기 중입니다. 중지 관측 후 15분 이내에 EC2 시작을 누르세요.")
    if elapsed and update.get("phase", run.phase) in ACTIVE:
        update.update(phase="unverified", message=(
            "시연 관측 시간이 지났습니다. EC2 전원과 서비스 상태를 확인하세요." if run.manual_start else
            "기존 EC2는 실행 중이지만 모니터링 서버가 시작했는지 확인할 수 없습니다."
            if run.ec2_running_at and not run.monitor_start_at else
            "관측 시간 안에 중지와 자체 복구를 모두 확인하지 못했습니다. 서버와 서비스 상태를 확인하세요."
        ))
    if "phase" not in update and provider and run.phase == "requested":
        update["phase"] = "running"
    if update.get("phase") in {"completed", "unverified", "failed"}:
        update["finished_at"] = max(now, datetime.now(UTC))
    return run.model_copy(update=update) if update else run
