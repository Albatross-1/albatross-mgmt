"""One-node failover demonstrations with AWS-managed recovery."""

import asyncio
import json
import logging
import os
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Annotated
from uuid import UUID

import boto3
import psycopg
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from .auth import require_same_origin, require_session
from .failover_demo_checks import database_ready, database_role, observe_proxy, proxy_ready, writer_result
from .failover_demo_routes import DOCUMENTS, AppRoute, DatabaseRoute, DemoConfig, DemoUnavailable, NodeId, app_route, database_route, demo_node
from .failover_demo_state import ACTIVE, CONFIG, WORKLOADS, DemoEvent, DemoKind, DemoNode, DemoRun, DemoStore, DemoWorkload, recent_events
from .inventory import tag
from .service_lifecycle import service_store
from .stacks import StackConfig, StackId, VpcId, selected_stack
from .terraform_execution import ExecutionError, load_runner

logger = logging.getLogger(__name__)
SSM_END = {"Success", "Cancelled", "Failed", "TimedOut"}
FIS_END = {"completed", "stopped", "failed", "cancelled"}
OBSERVATION_WINDOW = timedelta(minutes=5)
WORKLOAD_NAMES = {"web": "Web", "api": "FastAPI", "db": "PostgreSQL"}
Route = AppRoute | DatabaseRoute


class StartDemo(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: DemoKind
    workload: DemoWorkload = "web"
    vpc_id: VpcId
    node_id: NodeId
    standby_id: NodeId | None = None


class WorkloadView(BaseModel):
    edge_arn: str | None = None
    group_arn: str | None = None
    target: DemoNode | None = None
    standby: DemoNode | None = None
    service_enabled: bool = False
    ec2_enabled: bool = False
    ec2_message: str | None = None
    restore_allowed: bool = False
    run: DemoRun | None = None
    message: str | None = None


class DemoView(WorkloadView):
    stack_id: str
    vpc_id: str | None = None
    workloads: dict[DemoWorkload, WorkloadView] = Field(default_factory=dict)
    active_run: DemoRun | None = None


def demo_configurations() -> dict[str, DemoConfig]:
    try:
        settings = TypeAdapter(dict[StackId, DemoConfig]).validate_json(CONFIG.read_bytes())
    except FileNotFoundError:
        return {}
    if len({item.vpc_id for item in settings.values()}) != len(settings):
        raise DemoUnavailable("같은 VPC에 시연 대상을 중복 등록할 수 없습니다.")
    return settings


@lru_cache(maxsize=16)
def client(service: str, region: str):
    return boto3.client(service, region_name=region, config=Config(
        connect_timeout=3, read_timeout=6, retries={"total_max_attempts": 1},
    ))


def ssm_command(ssm, run: DemoRun, action: str, address: str | None = None) -> str:
    parameters = {"Action": [action]}
    if run.workload == "db" and action == "pause" and address:
        parameters["Address"] = [address]
    return ssm.send_command(
        InstanceIds=[run.target.id], DocumentName=DOCUMENTS[run.workload], DocumentVersion="1",
        Parameters=parameters, Comment=f"Albatross demo {run.run_id} {action}",
        TimeoutSeconds=30, MaxConcurrency="1", MaxErrors="0",
    )["Command"]["CommandId"]


def verify_ssm(ssm, node_id: str):
    managed = ssm.describe_instance_information(Filters=[{"Key": "InstanceIds", "Values": [node_id]}])
    if not any((node["InstanceId"], node.get("PingStatus"), node.get("PlatformType")) == (node_id, "Online", "Linux")
               for node in managed.get("InstanceInformationList", [])):
        raise DemoUnavailable("등록한 EC2의 Linux SSM Agent 연결을 확인하세요.")


def verify_fis_template(template: dict, target_arn: str):
    targets, actions = template.get("targets", {}), template.get("actions", {})
    if len(targets) == 1 and len(actions) == 1:
        target_name, target = next(iter(targets.items()))
        (action,) = actions.values()
        parameters = action.get("parameters", {})
        duration = parameters.get("startInstancesAfterDuration")
        if (target.get("resourceType") == "aws:ec2:instance" and target.get("selectionMode") == "ALL"
                and target.get("resourceArns") == [target_arn]
                and not any(target.get(key) for key in ("resourceTags", "filters", "parameters"))
                and action.get("actionId") == "aws:ec2:stop-instances"
                and action.get("targets") == {"Instances": target_name} and not action.get("startAfter")
                and duration in {"PT1M", "PT2M"}
                and set(parameters) <= {"startInstancesAfterDuration", "skipOsShutdown", "completeIfInstancesTerminated"}
                and parameters.get("skipOsShutdown", "false") == "false"
                and parameters.get("completeIfInstancesTerminated", "false") == "false"
                and template.get("experimentOptions", {}).get("accountTargeting", "single-account") == "single-account"):
            return
    raise DemoUnavailable("FIS 템플릿은 이 EC2 한 대의 중지와 1~2분 뒤 재기동만 실행하도록 등록하세요.")


def verify_ec2(ec2, vpc_id: str, route: Route, region: str) -> str:
    response = ec2.describe_instances(InstanceIds=[route.node.id])
    instances = [(reservation["OwnerId"], node) for reservation in response["Reservations"]
                 for node in reservation["Instances"]]
    if len(instances) != 1:
        raise DemoUnavailable("시연에 등록한 EC2 한 대를 확인할 수 없습니다.")
    (account, node), = instances
    identity = (node["InstanceId"], node.get("VpcId"), node.get("RootDeviceType"))
    if (identity != (route.node.id, vpc_id, "ebs") or node.get("State", {}).get("Name") != "running"
            or tag(node, "aws:autoscaling:groupName")):
        raise DemoUnavailable("EBS를 사용하고 실행 중인 독립 EC2만 중지할 수 있습니다.")
    partition = route.edge_arn.split(":")[1]
    return f"arn:{partition}:ec2:{region}:{account}:instance/{route.node.id}"


def provider_status(run: DemoRun, region: str) -> str | None:
    if not run.provider_id:
        return None
    if run.kind == "ec2":
        try:
            return client("fis", region).get_experiment(id=run.provider_id)["experiment"]["state"]["status"]
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "ResourceNotFoundException":
                raise
    else:
        try:
            return client("ssm", region).get_command_invocation(
                CommandId=run.provider_id, InstanceId=run.target.id,
            )["Status"]
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "InvocationDoesNotExist":
                raise
    return None


def find_provider_id(run: DemoRun, config: DemoConfig, region: str) -> str | None:
    if run.kind == "ec2" and (template_id := run.fis_template_id or config.template_for(run)):
        experiments = client("fis", region).list_experiments(experimentTemplateId=template_id, maxResults=25)
        return next((item["id"] for item in experiments.get("experiments", [])
                     if item.get("tags", {}).get("AlbatrossDemoRun") == str(run.run_id)), None)
    if run.kind == "service":
        results = client("ssm", region).list_commands(Filters=[
            {"key": "DocumentName", "value": DOCUMENTS[run.workload]},
            {"key": "InvokedAfter", "value": run.started_at.isoformat().replace("+00:00", "Z")},
        ], MaxResults=25)
        return next((item["CommandId"] for item in results.get("Commands", [])
                     if item.get("Comment") == f"Albatross demo {run.run_id} pause"
                     and item.get("InstanceIds") == [run.target.id]), None)
    return None


def matches_run(run: DemoRun, route: Route) -> bool:
    return (run.edge_arn, run.group_arn, run.target.id) == (route.edge_arn, route.group_arn, route.node.id)


def outage_observed(run: DemoRun, route: Route, provider: str | None) -> bool:
    if not run.provider_id:
        return False
    if run.kind == "ec2":
        return route.node.state == "stopped"
    if provider != "Success" or route.node.state != "running":
        return False
    if isinstance(route, DatabaseRoute):
        return route.health.get(route.node.id) == "unhealthy"
    # The proxy has no EC2 target health of its own. The pinned SSM command verifies the unit stopped.
    return bool(route.proxy or (route.target and route.target.state == "unhealthy"))


def application_evidence(run: DemoRun, route: AppRoute, update: dict, ended: bool, failed: bool, elapsed: bool, now: datetime):
    target_gone = route.proxy or not route.target or route.target.state != "healthy"
    if run.outage_at and not run.other_response and not run.recovered_response and target_gone:
        if response := route.response(run.outage_at, original=False):
            update["other_response"] = response
    healthy = route.eligible(route.node.id)
    if run.outage_at and not run.recovered_response and healthy:
        if response := route.response(run.outage_at, original=True):
            update["recovered_response"] = response
    restored = update.get("recovered_response") or run.recovered_response
    alternate = update.get("other_response") or run.other_response
    name = WORKLOAD_NAMES[run.workload]
    no_outage = not run.outage_at and "outage_at" not in update
    observation_finished = (run.kind == "ec2" and ended and no_outage) or (elapsed and (ended or not run.provider_id))
    if ended and healthy and restored:
        update["phase"] = "failed" if failed else "completed" if alternate else "unverified"
        update["message"] = ("AWS 실행이 실패로 종료됐습니다." if failed else None if alternate
                             else f"원래 {name} 응답은 돌아왔지만 다른 AZ 응답은 관측하지 못했습니다.")
    elif ended and failed and healthy and no_outage:
        update["phase"], update["message"] = "failed", "AWS 실행이 중지 관측 전에 실패했습니다."
    elif observation_finished and (route.response(now - timedelta(seconds=20), original=True) if route.proxy else route.ready()):
        update["phase"] = "failed" if failed or not run.provider_id else "unverified"
        update["message"] = f"정상 {name} 응답은 확인했지만 중지·전환·복구를 모두 관측하지 못했습니다."
    elif restored or (run.kind == "ec2" and ended) or (elapsed and ended):
        update["phase"], update["message"] = "restoring", f"원래 {name} 대상의 정상 응답을 확인하는 중입니다."


def database_evidence(run: DemoRun, route: DatabaseRoute, update: dict, ssm, ended: bool, failed: bool, elapsed: bool):
    leader = route.primary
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
    if not run.outage_at and "outage_at" not in update and ended and failed and route.ready():
        update["phase"], update["message"] = "failed", "AWS 실행이 DB 중지 관측 전에 실패했습니다."
    elif elapsed and (ended or not run.provider_id) and route.ready() and database_ready(ssm, route):
        update["phase"] = "failed" if failed or not run.provider_id else "unverified"
        update["message"] = "현재 DB 쓰기와 복제는 정상입니다. 이번 시연의 전환 증거를 모두 확인하지 못했습니다."
    elif run.outage_at or elapsed:
        update["phase"], update["message"] = "restoring", "새 Primary의 쓰기와 기존 DB의 복제 재합류를 확인하는 중입니다."


def update_observation(run: DemoRun, route: Route, provider: str | None, now: datetime, ssm=None) -> DemoRun:
    if run.phase not in ACTIVE or not matches_run(run, route):
        return run
    update = {}
    if run.outage_at is None and outage_observed(run, route, provider):
        update["outage_at"] = now
    if run.kind == "ec2" and run.outage_at and not run.ec2_running_at and route.node.state == "running":
        update["ec2_running_at"] = now
    ended = provider in (FIS_END if run.kind == "ec2" else SSM_END)
    failed = ended and provider not in {"completed", "Success", "stopped"}
    elapsed = now - run.started_at >= OBSERVATION_WINDOW
    if isinstance(route, DatabaseRoute):
        database_evidence(run, route, update, ssm, ended, failed, elapsed)
    else:
        application_evidence(run, route, update, ended, failed, elapsed, now)
    if "phase" not in update and provider and run.phase == "requested":
        update["phase"] = "running"
    if update.get("phase") in {"completed", "unverified", "failed"}:
        update["finished_at"] = max(now, datetime.now(UTC))
    return run.model_copy(update=update) if update else run


def can_restore(run: DemoRun, route: Route, provider: str | None) -> bool:
    if (run.phase not in ACTIVE or not run.provider_id or run.restore_requested_at or
            not matches_run(run, route)):
        return False
    return not (run.recovered_response or run.db_replica_rejoined_at) and outage_observed(run, route, provider)


@contextmanager
def mutation_errors():
    try:
        yield
    except DemoUnavailable as exc:
        raise HTTPException(409, detail={"message": str(exc)}) from None
    except (ExecutionError, psycopg.errors.UniqueViolation):
        raise HTTPException(409, detail={"message": "이 VPC에서 다른 작업이 진행 중입니다."}) from None
    except (OSError, ValueError, sqlite3.Error, psycopg.Error, BotoCoreError, ClientError):
        raise HTTPException(503, detail={"message": "시연 설정, AWS 실행 권한 또는 관리 작업 기록을 확인하세요."}) from None


@contextmanager
def reserve_stack(stack: StackConfig):
    try:
        runner = load_runner(stack)
    except ExecutionError as exc:
        if exc.code not in {"runner_disabled", "stack_observation_only", "target_unregistered"}:
            raise
        runner = None
    if runner:
        with runner.reserve():
            yield
    else:
        yield


def read_observations(stack, config, catalog):
    inventory, edges = catalog(stack)
    if not inventory.vpc or inventory.vpc.id != config.vpc_id:
        raise DemoUnavailable("현재 VPC가 시연에 등록한 VPC와 다릅니다.")
    return inventory, edges


def read_route(stack, config, inventory, edges, elb, workload, run=None, *, node_id=None) -> Route:
    target = config.db if workload == "db" else config.app_target(workload, run.target.id if run else node_id)
    if not target:
        raise DemoUnavailable(f"선택한 EC2를 실습용 {WORKLOAD_NAMES[workload]} 대상으로 등록하세요.")
    if workload == "db":
        return database_route(stack, inventory, elb, target, run)
    return app_route(stack, inventory, edges, elb, workload, target)


def observe_run(store: DemoStore, run: DemoRun, config: DemoConfig, route: Route, region: str):
    now = datetime.now(UTC)
    if not run.provider_id and now - run.started_at > timedelta(seconds=10):
        if provider_id := find_provider_id(run, config, region):
            run = store.update(run, run.model_copy(update={
                "provider_id": provider_id, "phase": "running", "accepted_at": now, "message": None,
            }))
    provider = provider_status(run, region)
    ssm = client("ssm", region) if isinstance(route, DatabaseRoute) or route.proxy else None
    if isinstance(route, AppRoute) and route.proxy and (
        run.outage_at or provider in (FIS_END if run.kind == "ec2" else SSM_END) or now - run.started_at >= OBSERVATION_WINDOW
    ):
        observe_proxy(ssm, route)
    updated = update_observation(run, route, provider, now, ssm)
    return store.update(run, updated), provider


def collect_running_demos(catalog, elb):
    settings = demo_configurations()
    if not settings:
        return
    store = DemoStore()
    for run in store.active():
        config = settings.get(run.stack_id)
        if not config or run.vpc_id != config.vpc_id or not config.includes(run):
            continue
        try:
            stack = selected_stack(run.stack_id)
            if stack:
                inventory, edges = read_observations(stack, config, catalog)
                route = read_route(stack, config, inventory, edges, elb(stack.region), run.workload, run)
                observe_run(store, run, config, route, stack.region)
        except (HTTPException, OSError, ValueError, psycopg.Error, BotoCoreError, ClientError):
            logger.debug("Failover demo observations unavailable for %s", run.stack_id)


async def observe_failover_demos(catalog, elb):
    while True:
        try:
            if CONFIG.is_file():
                await asyncio.to_thread(collect_running_demos, catalog, elb)
        except (OSError, ValueError, psycopg.Error):
            logger.debug("Cannot read failover demo configuration or history")
        await asyncio.sleep(5)


def make_router(catalog, fresh_catalog, ec2, elb):
    router = APIRouter(prefix="/api/stacks/{stack_id}/failover-demo")

    def context(stack_id: str):
        stack = selected_stack(stack_id)
        config = demo_configurations().get(stack_id) if stack and not stack.legacy and os.getenv("MGMT_ENV") == "prod" else None
        return stack, config, DemoStore() if config else None

    def resolve(stack, config, workload, run=None, *, node_id=None):
        inventory, edges = read_observations(stack, config, fresh_catalog)
        return read_route(stack, config, inventory, edges, elb(stack.region), workload, run, node_id=node_id)

    def workload_view(stack, config, inventory, edges, workload, previous, active, store, node_id):
        view = WorkloadView(run=previous)
        try:
            run = (active if active and active.workload == workload and active.stack_id == stack.stack_id
                   and (node_id is None or active.target.id == node_id) else None)
            if run and (run.vpc_id != config.vpc_id or not config.includes(run)):
                raise DemoUnavailable("진행 중인 시연의 실습 대상 등록을 확인하세요.")
            route = read_route(stack, config, inventory, edges, elb(stack.region), workload, run, node_id=node_id)
            if node_id is not None and route.node.id != node_id:
                raise DemoUnavailable("PostgreSQL 시연은 현재 Primary에서 시작할 수 있습니다.")
            view.target = demo_node(route.node)
            view.edge_arn, view.group_arn = route.edge_arn, route.group_arn
            if isinstance(route, DatabaseRoute):
                view.standby = demo_node(route.standby)
            if run and isinstance(route, AppRoute) and not route.proxy:
                view.run, provider = observe_run(store, run, config, route, stack.region)
                view.restore_allowed = can_restore(view.run, route, provider)
            elif run:
                view.run = run
                # DB and private API diagnostics are collected in the background.
                view.restore_allowed = bool(run.outage_at and can_restore(run, route, "Success"))
            if active:
                if not run:
                    view.message = "이 VPC의 다른 장애 시연이 진행 중입니다."
            elif route.ready():
                view.service_enabled = True
                view.ec2_enabled = bool(route.fis_template_id)
                if not view.ec2_enabled:
                    view.ec2_message = "이 EC2의 자동 재기동이 설정된 FIS 템플릿을 등록하세요."
            else:
                view.message = f"양쪽 {WORKLOAD_NAMES[workload]} 대상과 연결 경로가 정상일 때 시연할 수 있습니다."
        except DemoUnavailable as exc:
            view.message = str(exc)
        except (OSError, ValueError, psycopg.Error, BotoCoreError, ClientError):
            view.message = "AWS에서 시연 대상 상태를 읽지 못했습니다."
        return view

    @router.get("")
    def status(stack_id: StackId, response: Response, node_id: NodeId | None = None) -> DemoView:
        response.headers["Cache-Control"] = "no-store"
        view = DemoView(stack_id=stack_id, workloads={workload: WorkloadView() for workload in WORKLOADS})
        try:
            stack, config, store = context(stack_id)
            if not config:
                raise DemoUnavailable("장애 시연에 사용할 실습 VPC를 등록하세요.")
            view.vpc_id = config.vpc_id
            previous = store.latest(stack_id, config.vpc_id, node_id)
            active = store.active_for(stack_id, config.vpc_id)
            view.workloads = {workload: WorkloadView(run=previous.get(workload)) for workload in WORKLOADS}
            if active and (active.vpc_id != config.vpc_id or active.stack_id != stack_id):
                raise DemoUnavailable("같은 스택 또는 VPC의 이전 시연이 진행 중입니다.")
            inventory, edges = read_observations(stack, config, catalog)
            if node_id is None:
                workloads = WORKLOADS
            else:
                role = next((node.role for node in inventory.instances if node.id == node_id), None)
                workload = "db" if role == "db_standby" else role
                if workload not in WORKLOADS:
                    raise DemoUnavailable("이 VPC의 Web, FastAPI 또는 PostgreSQL 시연 대상을 선택하세요.")
                workloads = (workload,)
            for workload in workloads:
                view.workloads[workload] = workload_view(stack, config, inventory, edges, workload,
                                                        previous.get(workload), active, store, node_id)
            if active:
                current = view.workloads[active.workload].run
                if current is None or current.run_id != active.run_id:
                    current = active
                view.active_run = current if current.phase in ACTIVE else None
            return view.model_copy(update={key: getattr(view.workloads["web"], key) for key in WorkloadView.model_fields})
        except DemoUnavailable as exc:
            view.message = str(exc)
        except (OSError, ValueError, psycopg.Error, BotoCoreError, ClientError):
            view.message = "AWS 관측 또는 시연 기록을 읽지 못했습니다. 마지막으로 확인한 결과를 표시합니다."
        for item in view.workloads.values():
            item.message = view.message
        return view

    @router.get("/timeline")
    def timeline(stack_id: StackId, response: Response, vpc_id: VpcId | None = None) -> list[DemoEvent]:
        response.headers["Cache-Control"] = "no-store"
        if not selected_stack(stack_id) or os.getenv("MGMT_ENV") != "prod":
            return []
        try:
            return recent_events(stack_id, vpc_id)
        except (ValueError, psycopg.Error):
            raise HTTPException(503, detail={"message": "관리 PostgreSQL의 장애 타임라인을 읽지 못했습니다."}) from None

    @router.post("", status_code=202, dependencies=[Depends(require_same_origin), Depends(require_session)])
    def start(stack_id: StackId, body: StartDemo, request_id: Annotated[UUID, Header(alias="Idempotency-Key")]) -> DemoRun:
        with mutation_errors():
            stack, config, store = context(stack_id)
            if not config or not store or body.vpc_id != config.vpc_id:
                raise DemoUnavailable("선택한 시연 대상이 변경됐습니다. 대상을 다시 확인하세요.")

            def previous_request(prior):
                standby_id = prior.standby.id if prior.standby else None
                if (prior.vpc_id, prior.target.id, prior.kind, prior.workload, standby_id) == (
                    body.vpc_id, body.node_id, body.kind, body.workload, body.standby_id,
                ):
                    return prior
                raise DemoUnavailable("같은 요청 ID에 다른 시연이 등록되어 있습니다.")

            if prior := store.read(stack_id, request_id):
                return previous_request(prior)
            with reserve_stack(stack):
                if prior := store.read(stack_id, request_id):
                    return previous_request(prior)
                if store.active_for(stack_id, config.vpc_id):
                    raise DemoUnavailable("이 VPC에서 다른 장애 시연이 진행 중입니다.")
                tasks = service_store(stack_id, web_managed=bool(stack.terraform_lineage))
                if tasks and tasks.active(stack_id):
                    raise DemoUnavailable("서비스 가동 또는 중지가 진행 중입니다.")
                route = resolve(stack, config, body.workload, node_id=body.node_id)
                standby = demo_node(route.standby) if isinstance(route, DatabaseRoute) else None
                if (route.node.id, standby.id if standby else None) != (body.node_id, body.standby_id):
                    raise DemoUnavailable("시연 대상 또는 현재 DB Primary가 변경됐습니다. 대상을 다시 확인하세요.")
                if not route.ready():
                    raise DemoUnavailable(f"양쪽 {WORKLOAD_NAMES[body.workload]} 대상과 연결 경로를 다시 확인하세요.")
                ssm = client("ssm", stack.region) if body.kind == "service" or isinstance(route, DatabaseRoute) or route.proxy else None
                if isinstance(route, DatabaseRoute) and not database_ready(ssm, route):
                    raise DemoUnavailable("현재 Primary의 쓰기, Standby 스트리밍 복제, etcd 투표 노드 3대의 정상을 확인하세요.")
                if isinstance(route, AppRoute) and route.proxy and not proxy_ready(ssm, route):
                    raise DemoUnavailable("두 FastAPI EC2의 정상 응답과 내부 ALB의 실제 API 응답을 확인하세요.")
                if body.kind == "ec2":
                    if not route.fis_template_id:
                        raise DemoUnavailable("자동 재기동이 설정된 EC2 중지 FIS 템플릿을 등록하세요.")
                    fis = client("fis", stack.region)
                    arn = verify_ec2(ec2(stack.region), config.vpc_id, route, stack.region)
                    verify_fis_template(fis.get_experiment_template(id=route.fis_template_id)["experimentTemplate"], arn)
                    if isinstance(route, DatabaseRoute):
                        current = resolve(stack, config, "db")
                        if not current.ready() or current.node.id != route.node.id or current.group_arn != route.group_arn:
                            raise DemoUnavailable("현재 DB Primary나 Writer의 연결 상태가 변경됐습니다. 다시 확인하세요.")
                else:
                    verify_ssm(ssm, route.node.id)
                run = DemoRun(run_id=request_id, stack_id=stack_id, vpc_id=config.vpc_id, edge_arn=route.edge_arn,
                              group_arn=route.group_arn, target=demo_node(route.node), kind=body.kind,
                              workload=body.workload, standby=standby, started_at=datetime.now(UTC),
                              fis_template_id=route.fis_template_id if body.kind == "ec2" else None)
                try:
                    store.add(run)
                except psycopg.errors.UniqueViolation:
                    if prior := store.read(stack_id, request_id):
                        return previous_request(prior)
                    raise
                try:
                    if body.kind == "ec2":
                        started = fis.start_experiment(experimentTemplateId=run.fis_template_id, clientToken=str(run.run_id),
                                                       tags={"AlbatrossDemoRun": str(run.run_id)})
                        provider_id = started["experiment"]["id"]
                    else:
                        provider_id = ssm_command(ssm, run, "pause", route.node.private_ip)
                except ClientError as exc:
                    if exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0) in {400, 403, 404, 429}:
                        return store.update(run, run.model_copy(update={"phase": "failed",
                            "finished_at": datetime.now(UTC),
                            "message": "AWS가 시연 요청을 거절했습니다. 실행 권한과 SSM·FIS 등록을 확인하세요."}))
                    raise
                except (BotoCoreError, KeyError):
                    return store.update(run, run.model_copy(update={"message":
                        "AWS 요청 결과를 확인하지 못했습니다. 대상을 중복 실행하지 않고 관측합니다."}))
                return store.update(run, run.model_copy(update={
                    "provider_id": provider_id, "phase": "running", "accepted_at": datetime.now(UTC),
                }))

    @router.post("/{run_id}/restore", status_code=202, dependencies=[Depends(require_same_origin), Depends(require_session)])
    def restore(stack_id: StackId, run_id: UUID) -> DemoRun:
        with mutation_errors():
            stack, config, store = context(stack_id)
            run = store.read(stack_id, run_id) if store else None
            if not run or not config or run.vpc_id != config.vpc_id or not config.includes(run):
                raise DemoUnavailable("이 VPC의 시연 기록과 복구 대상을 확인하세요.")
            if run.restore_requested_at:
                return run
            route = resolve(stack, config, run.workload, run)
            if not can_restore(run, route, provider_status(run, stack.region)):
                raise DemoUnavailable("대상 중지가 확인된 뒤 조기 복구를 요청할 수 있습니다.")
            requested = run.model_copy(update={"phase": "restoring", "restore_requested_at": datetime.now(UTC)})
            if store.update(run, requested) != requested:
                raise DemoUnavailable("시연 상태가 변경되었습니다. 다시 확인하세요.")
            try:
                if run.kind == "ec2":
                    ec2(stack.region).start_instances(InstanceIds=[run.target.id])
                else:
                    ssm_command(client("ssm", stack.region), run, "restore")
            except (BotoCoreError, ClientError):
                store.update(requested, requested.model_copy(update={"restore_requested_at": None}))
                raise
            return requested

    return router
