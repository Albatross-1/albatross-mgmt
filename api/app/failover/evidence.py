"""중지와 대체 응답, 복구 근거를 시간순으로 대조한다."""  # 복구 근거 모듈의 책임을 문서화한다

import logging  # 복구 근거에 필요한 logging 모듈을 불러온다
import sqlite3  # 복구 근거에 필요한 sqlite3 모듈을 불러온다
from dataclasses import replace  # dataclasses에서 replace를 가져온다
from datetime import UTC, datetime  # datetime에서 UTC, datetime를 가져온다
from fastapi import HTTPException  # fastapi에서 HTTPException을 가져온다
from ..failover_demo_checks import database_ready, database_role, writer_result  # failover_demo_checks에서 database_ready 등 3개 이름을 가져온다
from ..failover_demo_routes import AppRoute, DatabaseRoute  # failover_demo_routes에서 AppRoute, DatabaseRoute를 가져온다
from ..failover_demo_state import ACTIVE, DemoRun  # failover_demo_state에서 ACTIVE, DemoRun을 가져온다
from ..service_lifecycle import service_store  # service_lifecycle에서 service_store를 가져온다
from ..stacks import selected_stack  # stacks에서 selected_stack을 가져온다
from ..terraform_execution import ExecutionError  # terraform_execution에서 ExecutionError을 가져온다
from .contracts import SSM_END, FIS_END, OBSERVATION_WINDOW, MANUAL_WAIT, WORKLOAD_NAMES, Route  # contracts에서 SSM_END 등 6개 이름을 가져온다


logger = logging.getLogger(__name__)  # 모듈 이름으로 복구 근거 로그를 구분한다


def matches_run(run: DemoRun, route: Route) -> bool:  # 로드 밸런서와 대상 그룹과 노드가 기존 실행과 일치하는지 확인한다
    return (run.edge_arn, run.group_arn, run.target.id) == (route.edge_arn, route.group_arn, route.node.id)  # 복구 근거의 조건 충족 여부를 반환한다


def outage_observed(run: DemoRun, route: Route, provider: str | None) -> bool:  # 복구 근거에서 outage_observed 조건을 판정한다
    if not run.provider_id:  # run.provider_id 조건이 성립하지 않는 경우를 처리한다
        return False  # 복구 근거 조건의 판정 결과를 거짓으로 반환한다
    if run.kind == "ec2":  # run.kind 값이 비교 기준과 일치하는지 확인한다
        return route.node.state == "stopped"  # 복구 근거의 조건 충족 여부를 반환한다
    if run.autonomous or provider != "Success" or route.node.state != "running":  # run.autonomous 값이 비교 기준과 일치하는지 확인한다
        return False  # 복구 근거 조건의 판정 결과를 거짓으로 반환한다
    if isinstance(route, DatabaseRoute):  # 복구 근거 값의 자료형을 검사한다
        return route.health.get(route.node.id) == "unhealthy"  # get 호출 결과를 반환한다
    # Compatibility only for experiments accepted by the earlier release.
    return bool(route.proxy or (route.target and route.target.state == "unhealthy"))  # bool 호출 결과를 반환한다


def application_evidence(run: DemoRun, route: AppRoute, update: dict, ended: bool, failed: bool):  # 실행, 경로를 받아 복구 근거의 application_evidence 작업을 처리한다
    # A load-balanced response alone does not imply failover. For a proxy we
    # have no target health, so only use a reply during the proven outage.
    if run.outage_at and not run.other_response and not run.recovered_response:  # run.outage_at 조건이 성립하지 않는 경우를 처리한다
        response = route.response(run.outage_at, original=False)  # response 호출 결과를 응답 값으로 사용한다
        if response:  # 응답 조건에 따라 복구 근거 처리를 나눈다
            unavailable = (route.node.state == "stopped" if run.kind == "ec2"  # unavailable 값을 결정할 조건을 비교한다
                           else (route.target is not None and route.target.state == "unhealthy"))  # 앞의 조건이 맞지 않을 때 적용할 값을 선택한다
            if route.proxy and run.kind == "service":  # route.proxy 값이 비교 기준과 일치하는지 확인한다
                unavailable = bool(run.systemd_restart_at and response.requested_at < run.systemd_restart_at)  # unavailable 값을 결정할 조건을 비교한다
            if unavailable:  # unavailable 조건에 따라 복구 근거 처리를 나눈다
                update["other_response"] = response  # 복구 근거 갱신할 행을 지정한다
    healthy = route.eligible(route.node.id)  # eligible 호출 결과를 정상 응답 값으로 사용한다
    after = run.systemd_restart_at or run.outage_at  # 변경 후 값을 결정할 조건을 비교한다
    if after and not run.recovered_response and healthy:  # 변경 후 조건이 성립하지 않는 경우를 처리한다
        if response := route.response(after, original=True):  # 응답 조건에 따라 복구 근거 처리를 나눈다
            update["recovered_response"] = response  # 복구 근거 갱신할 행을 지정한다
    restored = update.get("recovered_response") or run.recovered_response  # recovered_response 항목을 읽어 복구 값으로 사용한다
    alternate = update.get("other_response") or run.other_response  # other_response 항목을 읽어 대체 값으로 사용한다
    name = WORKLOAD_NAMES[run.workload]  # 지정한 위치에서 이름을 읽는다
    if ended and healthy and restored:  # ended 조건에 따라 복구 근거 처리를 나눈다
        if failed:  # 실패 조건에 따라 복구 근거 처리를 나눈다
            update["phase"], update["message"] = "failed", "AWS 실행이 실패로 종료됐습니다."  # 복구 근거 갱신할 행을 지정한다
        elif run.kind == "service" and run.autonomous and not run.systemd_restart_at:  # run.kind 값이 비교 기준과 일치하는지 확인한다
            update["phase"], update["message"] = "unverified", f"{name} 응답은 돌아왔지만 systemd 재시작을 확인하지 못했습니다."  # 복구 근거 갱신할 행을 지정한다
        elif not alternate:  # 대체 조건이 성립하지 않는 경우를 처리한다
            update["phase"], update["message"] = "unverified", f"원래 {name} 응답은 돌아왔지만 다른 AZ 응답은 관측하지 못했습니다."  # 복구 근거 갱신할 행을 지정한다
        else:  # 복구 근거에서 앞 조건에 해당하지 않는 경우를 처리한다
            update["phase"], update["message"] = "completed", None  # 복구 근거 갱신할 행을 지정한다
    elif run.outage_at or ended:  # run.outage_at 조건에 따라 복구 근거 처리를 나눈다
        update["phase"], update["message"] = "restoring", f"원래 {name} 대상의 정상 응답을 확인하는 중입니다."  # 복구 근거 갱신할 행을 지정한다


def database_evidence(run: DemoRun, route: DatabaseRoute, update: dict, ssm, ended: bool, failed: bool):  # 실행, 경로를 받아 복구 근거의 database_evidence 작업을 처리한다
    leader = route.primary  # 복구 근거의 leader을 정한다
    if run.replica_target:  # run.replica_target 조건에 따라 복구 근거 처리를 나눈다
        # The existing leader continues writing. Never record this as a promotion.
        if run.outage_at and leader == route.standby:  # run.outage_at 값이 비교 기준과 일치하는지 확인한다
            if not run.db_write and (write := writer_result(ssm, route, leader)):  # run.db_write 조건이 성립하지 않는 경우를 처리한다
                update["db_write"] = write  # 복구 근거 갱신할 행을 지정한다
            if (ended and not failed and run.db_write and route.node.state == "running"  # ended 값이 비교 기준과 일치하는지 확인한다
                    and database_ready(ssm, replace(route, node=leader, standby=route.node))):  # 데이터베이스 준비 여부 조건도 함께 만족해야 한다
                update.update(db_replica_rejoined_at=datetime.now(UTC), phase="completed", message=None)  # 갱신을 갱신한다
                return  # 복구 근거 처리를 여기서 끝낸다
        if run.outage_at:  # run.outage_at 조건에 따라 복구 근거 처리를 나눈다
            update.update(phase="restoring", message="기존 리더의 쓰기와 대기 DB 복제 재합류를 확인 중입니다.")  # 갱신을 갱신한다
        return  # 복구 근거 처리를 여기서 끝낸다
    if (run.outage_at and not run.db_promoted_at and ended and not failed and route.ready()  # run.outage_at 조건이 성립하지 않는 경우를 처리한다
            and database_ready(ssm, route)):  # 데이터베이스 준비 여부 조건도 함께 만족해야 한다
        update.update(db_primary_returned_at=datetime.now(UTC), phase="unverified",  # 갱신을 갱신한다
                      message="기존 Primary에서 Writer 쓰기와 복제가 정상입니다. 다른 DB로의 전환은 관측하지 못했습니다.")  # 복구 근거의 메시지를 정한다
        return  # 복구 근거 처리를 여기서 끝낸다
    if run.outage_at and leader == route.standby:  # run.outage_at 값이 비교 기준과 일치하는지 확인한다
        if not run.db_promoted_at and database_role(ssm, leader) == "primary":  # run.db_promoted_at 값이 비교 기준과 일치하는지 확인한다
            update["db_promoted_at"] = datetime.now(UTC)  # 복구 근거 갱신할 행을 지정한다
        if run.db_promoted_at and not run.db_write and route.writer_probe.state == "running":  # run.db_promoted_at 값이 비교 기준과 일치하는지 확인한다
            if evidence := writer_result(ssm, route, leader):  # 판정 근거 조건에 따라 복구 근거 처리를 나눈다
                update["db_write"] = evidence  # 복구 근거 갱신할 행을 지정한다
        if run.db_write and not run.db_replica_rejoined_at and route.node.state == "running":  # run.db_write 값이 비교 기준과 일치하는지 확인한다
            if database_role(ssm, route.node, upstream=leader) == "streaming":  # 데이터베이스 역할 값이 비교 기준과 일치하는지 확인한다
                update["db_replica_rejoined_at"] = datetime.now(UTC)  # 복구 근거 갱신할 행을 지정한다
        if ended and (run.db_replica_rejoined_at or update.get("db_replica_rejoined_at")):  # db_replica_rejoined_at 조건에 따라 복구 근거 처리를 나눈다
            update["phase"] = "failed" if failed else "completed"  # 복구 근거 갱신할 행을 지정한다
            update["message"] = "AWS 실행이 실패로 종료됐습니다." if failed else None  # 복구 근거 갱신할 행을 지정한다
            return  # 복구 근거 처리를 여기서 끝낸다
    if run.outage_at:  # run.outage_at 조건에 따라 복구 근거 처리를 나눈다
        update["phase"], update["message"] = "restoring", "현재 Primary의 쓰기와 복제 상태를 확인하는 중입니다."  # 복구 근거 갱신할 행을 지정한다


def observation_deadline(run: DemoRun) -> datetime:  # 중지 방식에 따라 복구 관측을 마칠 시각을 계산한다
    if run.kind != "ec2" or not run.manual_start or not run.outage_at:  # run.kind 값이 비교 기준과 일치하는지 확인한다
        return run.started_at + OBSERVATION_WINDOW  # 복구 근거 처리 결과를 호출부에 반환한다
    limit = run.outage_at + MANUAL_WAIT  # 복구 근거의 한도를 정한다
    if run.restore_requested_at and run.outage_at <= run.restore_requested_at <= limit:  # run.restore_requested_at 조건에 따라 복구 근거 처리를 나눈다
        return max(limit, run.restore_requested_at + OBSERVATION_WINDOW)  # max 호출 결과를 반환한다
    return limit  # 한도를 호출부에 반환한다


def with_manual_request(run: DemoRun) -> DemoRun:  # 복구 근거의 with_manual_request 결과를 DemoRun 형식으로 반환한다
    if run.kind != "ec2" or not run.manual_start or not run.outage_at or run.restore_requested_at:  # run.kind 값이 비교 기준과 일치하는지 확인한다
        return run  # 실행을 호출부에 반환한다
    try:  # 복구 근거 작업 중 발생할 예외를 이 범위에서 처리한다
        stack = selected_stack(run.stack_id)  # selected_stack 호출 결과를 스택 값으로 사용한다
        tasks = stack and service_store(run.stack_id, web_managed=bool(stack.terraform_lineage))  # tasks 값을 결정할 조건을 비교한다
        requested_at = tasks and tasks.manual_demo_request(run.stack_id, run.vpc_id, run.target.id, str(run.run_id))  # 요청 시각 값을 결정할 조건을 비교한다
        if requested_at and run.outage_at <= requested_at <= run.outage_at + MANUAL_WAIT:  # 요청 시각 조건에 따라 복구 근거 처리를 나눈다
            return run.model_copy(update={"restore_requested_at": requested_at})  # model_copy 호출 결과를 반환한다
    except (OSError, ValueError, sqlite3.Error, ExecutionError, HTTPException):  # 복구 근거에서 OSError, ValueError, Error을 받아 처리한다
        logger.warning("Cannot read manual start for demo %s", run.run_id)  # 복구 근거 처리 중 확인한 내용을 로그에 남긴다
    return run  # 실행을 호출부에 반환한다


def update_observation(run: DemoRun, route: Route, provider: str | None, now: datetime, ssm=None) -> DemoRun:  # 복구 근거에서 관측을 갱신한다
    if run.phase not in ACTIVE or not matches_run(run, route):  # run.phase 조건이 성립하지 않는 경우를 처리한다
        return run  # 실행을 호출부에 반환한다
    update = {}  # 갱신 항목을 모을 빈 공간을 준비한다
    if run.outage_at is None and outage_observed(run, route, provider):  # run.outage_at 값이 있는지 확인한다
        update["outage_at"] = now  # 복구 근거 갱신할 행을 지정한다
    ended = provider in (FIS_END if run.kind == "ec2" else SSM_END)  # ended 값을 결정할 조건을 비교한다
    failed = ended and provider not in {"completed", "Success"}  # 실패 값을 결정할 조건을 비교한다
    elapsed = now >= observation_deadline(run.model_copy(update=update))  # 경과 시간 값을 결정할 조건을 비교한다
    if isinstance(route, DatabaseRoute):  # 복구 근거 값의 자료형을 검사한다
        database_evidence(run, route, update, ssm, ended, failed)  # 복구 근거에서 database_evidence를 호출한다
    else:  # 복구 근거에서 앞 조건에 해당하지 않는 경우를 처리한다
        application_evidence(run, route, update, ended, failed)  # 복구 근거에서 application_evidence를 호출한다
    if failed and not (run.outage_at or update.get("outage_at")):  # outage_at 조건이 성립하지 않는 경우를 처리한다
        update["phase"] = "failed"  # 복구 근거 갱신할 행을 지정한다
        update["message"] = ("SSM이 서비스 장애를 확인하지 못했습니다. 실행 상태와 재시작 정책, DB는 Patroni의 Primary 상태를 확인하세요."  # 복구 근거 갱신할 행을 지정한다
                             if run.kind == "service" else "EC2 중지 관측 전에 FIS 실행이 실패하거나 취소됐습니다.")  # run.kind 값이 비교 기준과 일치하는지 확인한다
    elif run.kind == "service" and run.autonomous and ended and not run.outage_at:  # run.kind 값이 비교 기준과 일치하는지 확인한다
        update.update(phase="unverified", message="SSM 실행은 끝났지만 대상 프로세스의 종료를 확인하지 못했습니다.")  # 갱신을 갱신한다
    elif run.kind == "ec2" and not run.manual_start and run.autonomous and update.get("phase") == "completed" and not run.monitor_start_at:  # EC2 값이 비교 기준과 일치하는지 확인한다
        update.update(phase="restoring", message="서비스 응답이 돌아왔습니다. 모니터링 서버의 시작 요청을 확인하고 있습니다.")  # 갱신을 갱신한다
    if run.manual_start and route.node.state == "stopped" and (run.outage_at or update.get("outage_at")):  # stopped 값이 비교 기준과 일치하는지 확인한다
        if run.restore_requested_at:  # run.restore_requested_at 조건에 따라 복구 근거 처리를 나눈다
            update.update(phase="restoring", message="EC2 시작을 접수했습니다. 최근 작업과 서버 상태를 확인하세요.")  # 갱신을 갱신한다
        else:  # 복구 근거에서 앞 조건에 해당하지 않는 경우를 처리한다
            update.update(phase="restoring", message="수동 복구 대기 중입니다. 중지 관측 후 15분 이내에 EC2 시작을 누르세요.")  # 갱신을 갱신한다
    if elapsed and update.get("phase", run.phase) in ACTIVE:  # 단계 조건에 따라 복구 근거 처리를 나눈다
        update.update(phase="unverified", message=(  # 갱신을 갱신한다
            "시연 관측 시간이 지났습니다. EC2 전원과 서비스 상태를 확인하세요." if run.manual_start else  # ‘시연 관측 시간이 지났습니다’ 문구를 복구 근거에 포함한다
            "기존 EC2는 실행 중이지만 모니터링 서버가 시작했는지 확인할 수 없습니다."  # ‘기존’ 문구를 복구 근거에 포함한다
            if run.ec2_running_at and not run.monitor_start_at else  # run.ec2_running_at 조건이 성립하지 않는 경우를 처리한다
            "관측 시간 안에 중지와 자체 복구를 모두 확인하지 못했습니다. 서버와 서비스 상태를 확인하세요."  # ‘관측 시간 안에 중지와 자체 복구를 모두 확’ 문구를 복구 근거에 포함한다
        ))  # update_observation의 인수 구성을 마친다
    if "phase" not in update and provider and run.phase == "requested":  # 복구 근거 값이 비교 기준과 일치하는지 확인한다
        update["phase"] = "running"  # 복구 근거 갱신할 행을 지정한다
    if update.get("phase") in {"completed", "unverified", "failed"}:  # 단계 조건에 따라 복구 근거 처리를 나눈다
        update["finished_at"] = max(now, datetime.now(UTC))  # 복구 근거 갱신할 행을 지정한다
    return run.model_copy(update=update) if update else run  # model_copy 호출 결과를 반환한다
