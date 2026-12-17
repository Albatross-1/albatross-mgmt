"""One-node failover demonstrations with independently observed system recovery."""

import asyncio
import json
import logging
import os
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

import psycopg
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from .auth import require_same_origin, require_session
from .aws_clients import aws_client
from .failover_demo_checks import database_ready, database_role, observe_proxy, proxy_ready, writer_result
from .failover_demo_policy import DOCUMENTS, FIS_APPROVAL_TAG, PROXY_DOCUMENT, DemoUnavailable, approved_fis_template, verify_fis_template
from .failover_demo_recovery import require_manual_monitors, monitor_ids, monitor_start, require_monitors, service_result
from .failover_demo_routes import AppRoute, DatabaseRoute, DemoConfig, NodeId, app_route, database_route, demo_node
from .failover_demo_selection import (
    DemoSelection, automatic_config, automatic_probe, managed_inventory, managed_vpc, verify_document,
)
from .failover_demo_state import ACTIVE, CONFIG, WORKLOADS, DemoEvent, DemoKind, DemoNode, DemoRun, DemoStore, DemoWorkload, recent_events
from .inventory import tag
from .service_lifecycle import service_store
from .stack_state import api_roots, web_state_scope
from .stacks import StackConfig, StackId, VpcId, selected_stack, web_registry_path
from .terraform_execution import ExecutionError, load_runner

logger = logging.getLogger(__name__)
SSM_END = {"Success", "Cancelled", "Failed", "TimedOut"}
FIS_END = {"completed", "stopped", "failed", "cancelled"}
OBSERVATION_WINDOW = timedelta(minutes=5)
MANUAL_WAIT = timedelta(minutes=15)
WORKLOAD_NAMES = {"web": "Web", "api": "FastAPI", "db": "PostgreSQL"}
Route = AppRoute | DatabaseRoute


class StartDemo(DemoSelection):
    model_config = ConfigDict(extra="forbid")
    kind: DemoKind
    manual_start: bool = Field(default=False, strict=True)
    replica_target: bool = Field(default=False, strict=True)
    workload: DemoWorkload = "web"
    standby_id: NodeId | None = None


class WorkloadView(BaseModel):
    edge_arn: str | None = None
    group_arn: str | None = None
    target: DemoNode | None = None
    standby: DemoNode | None = None
    primary: DemoNode | None = None
    service_enabled: bool = False
    ec2_enabled: bool = False
    manual_start: bool = False
    replica_target: bool = False
    ec2_message: str | None = None
    autonomous_recovery: bool = True
    run: DemoRun | None = None
    message: str | None = None


class DemoView(WorkloadView):
    stack_id: str
    vpc_id: str | None = None
    scope: DemoSelection | None = None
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


def client(service: str, region: str):
    return aws_client(service, region, demo=True)


def ssm_command(ssm, run: DemoRun, address: str | None = None) -> str:
    parameters = {"Action": ["pause"]}
    if run.workload == "db" and address:
        parameters["Address"] = [address]
    return ssm.send_command(
        InstanceIds=[run.target.id], DocumentName=DOCUMENTS[run.workload], DocumentVersion="1",
        Parameters=parameters, Comment=f"Albatross demo {run.run_id} pause",
        TimeoutSeconds=30, MaxConcurrency="1", MaxErrors="0",
    )["Command"]["CommandId"]


def verify_ssm(ssm, node_id: str):
    managed = ssm.describe_instance_information(Filters=[{"Key": "InstanceIds", "Values": [node_id]}])
    agent = next((node for node in managed.get("InstanceInformationList", [])
                  if (node["InstanceId"], node.get("PingStatus"), node.get("PlatformType"))
                  == (node_id, "Online", "Linux")), None)
    if not agent:
        raise DemoUnavailable("선택한 EC2의 Linux SSM Agent 연결을 확인하세요.")
    version = str(agent.get("AgentVersion", "")).split(".")
    if not all(part.isdecimal() for part in version) or tuple(map(int, version)) < (3, 3, 2746, 0):
        raise DemoUnavailable("고정된 SSM 문서를 실행할 수 있도록 SSM Agent 3.3.2746.0 이상을 준비하세요.")


def selected_fis_template(fis, target_arn: str, *, template_id: str | None = None, vpc_id: str | None = None) -> str:
    matches = []
    node_id = target_arn.rsplit("/", 1)[-1]
    try:
        # A state reference is only an index. Check the live target and stop-only policy again on POST.
        if template_id:
            current = fis.get_experiment_template(id=template_id)["experimentTemplate"]
            tags = current.get("tags", {})
            if (approved_fis_template(current, target_arn)
                    and tags.get("AlbatrossFailoverVpc") == vpc_id
                    and tags.get("AlbatrossFailoverNode") == node_id):
                return template_id
            raise DemoUnavailable("FIS 대상이 다르거나 재기동 예약이 남아 있습니다. 인프라 구성에서 중지 전용 템플릿을 확인하세요.")
        for page in fis.get_paginator("list_experiment_templates").paginate():
            for item in page.get("experimentTemplates", []):
                tags = item.get("tags", {})
                if (tags.get(FIS_APPROVAL_TAG) != "true"
                        or (vpc_id and tags.get("AlbatrossFailoverVpc", vpc_id) != vpc_id)
                        or tags.get("AlbatrossFailoverNode", node_id) != node_id):
                    continue
                try:
                    template = fis.get_experiment_template(id=item["id"])["experimentTemplate"]
                except ClientError as exc:
                    if exc.response.get("Error", {}).get("Code") != "ResourceNotFoundException":
                        raise
                    continue
                if not approved_fis_template(template, target_arn):
                    continue
                matches.append(item["id"])
                if len(matches) > 1:
                    raise DemoUnavailable("이 EC2의 중지 전용 FIS 템플릿이 여러 개입니다. 사용할 템플릿 하나만 승인하세요.")
    except (BotoCoreError, ClientError) as exc:
        if template_id and isinstance(exc, ClientError) and exc.response.get("Error", {}).get("Code") == "ResourceNotFoundException":
            raise DemoUnavailable("이 EC2의 중지 전용 템플릿이 AWS에서 사라졌습니다. 인프라 구성에서 새 계획을 확인하세요.") from None
        raise DemoUnavailable("FIS 템플릿을 조회하지 못했습니다. 이 리전의 FIS 조회 권한과 AWS 연결을 확인하세요.") from None
    if not matches:
        raise DemoUnavailable("이 EC2의 중지 전용 FIS 템플릿이 없습니다. 인프라 구성에서 선택한 스택의 시연 리소스를 확인하세요.")
    return matches[0]


def verify_ec2(ec2, vpc_id: str, route: Route, region: str, *, owner: str | None = None, manual=False) -> str:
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
    if manual:
        if tag(node, "AutoRecover") != "false" or tag(node, "AlbatrossManualRecovery") != "true":
            raise DemoUnavailable("서버 수동 복구 설정이 변경됐습니다. 다시 확인하세요.")
    elif (tag(node, "AutoRecover") or "").strip().lower() == "false":
        raise DemoUnavailable("이 EC2는 AutoRecover=false 태그로 자동 복구에서 제외돼 있습니다.")
    if owner is not None and owner != account:
        raise DemoUnavailable("선택한 EC2와 VPC의 AWS 소유 계정이 일치하지 않습니다.")
    partition = route.edge_arn.split(":")[1]
    return f"arn:{partition}:ec2:{region}:{account}:instance/{route.node.id}"


def provider_status(run: DemoRun, region: str, evidence: dict) -> str | None:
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
            invocation = client("ssm", region).get_command_invocation(
                CommandId=run.provider_id, InstanceId=run.target.id,
            )
            if run.autonomous and not run.outage_at:
                evidence.update(service_result(invocation, run, datetime.now(UTC)))
            return invocation["Status"]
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
def reserve_stack(stack: StackConfig, *, automatic: bool = False):
    try:
        runner = load_runner(stack)
    except ExecutionError as exc:
        if exc.code not in {"runner_disabled", "stack_observation_only", "target_unregistered"}:
            raise
        if automatic:
            raise DemoUnavailable("시연을 실행하려면 관리 VM의 Terraform 실행기와 작업 잠금이 필요합니다.") from None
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


def read_route(stack, config, inventory, edges, elb, workload, run=None, *, node_id=None, automatic=False) -> Route:
    target = config.db if workload == "db" else config.app_target(workload, run.target.id if run else node_id)
    if not target:
        raise DemoUnavailable(f"선택한 EC2를 실습용 {WORKLOAD_NAMES[workload]} 대상으로 등록하세요.")
    if workload == "db":
        return database_route(stack, inventory, elb, target, run)
    return app_route(stack, inventory, edges, elb, workload, target, automatic=automatic)


@dataclass
class ResolvedDemo:
    config: DemoConfig
    route: Route
    owner: str | None = None
    monitors: dict[str, str] = field(default_factory=dict)

    @property
    def automatic(self) -> bool:
        return self.owner is not None


def manual_target(config: DemoConfig | None, selection: DemoSelection) -> bool:
    if not config or selection.vpc_id != config.vpc_id:
        return False
    if selection.workload == "db":
        return bool(config.db and selection.node_id in config.db.members)
    return config.app_target(selection.workload, selection.node_id) is not None


def resolve_selection(stack, config, selection: DemoSelection, catalog, ec2, elb, run=None) -> ResolvedDemo:
    use_manual = not run.automatic if run else manual_target(config, selection)
    if use_manual:
        if not manual_target(config, selection) or (run and not config.includes(run)):
            raise DemoUnavailable("진행 중인 시연의 실습 대상 등록을 확인하세요.")
        inventory, edges = read_observations(stack, config, catalog)
        route = read_route(stack, config, inventory, edges, elb(stack.region), selection.workload, run,
                           node_id=selection.node_id)
        return ResolvedDemo(config, route, monitors=monitor_ids(inventory))

    managed = managed_vpc(stack, selection.vpc_id, ec2(stack.region), client("sts", stack.region))
    scoped_stack = stack.model_copy(update={"project": managed.ownership.project, "vpc_id": selection.vpc_id})
    inventory, edges = catalog(scoped_stack)
    if (not inventory.vpc or inventory.vpc.id != selection.vpc_id
            or inventory.region != managed.ownership.region):
        raise DemoUnavailable("현재 AWS 인벤토리와 선택한 VPC·리전이 일치하지 않습니다.")
    inventory = managed_inventory(inventory, managed)
    config = automatic_config(selection, inventory)
    if run and not config.includes(run):
        raise DemoUnavailable("기록에 저장된 시연 대상이 이 VPC의 현재 구성과 일치하지 않습니다.")
    if selection.workload != "db":
        scoped_stack = scoped_stack.model_copy(update={"alb_probe": automatic_probe(scoped_stack, managed, edges)})
    route = read_route(scoped_stack, config, inventory, edges, elb(stack.region), selection.workload, run,
                       node_id=selection.node_id, automatic=True)
    if any(arn.split(":")[3:5] != [stack.region, managed.ownership.account] for arn in (route.edge_arn, route.group_arn)):
        raise DemoUnavailable("연결 경로와 선택한 VPC의 AWS 계정·리전이 일치하지 않습니다.")
    route.fis_template_id = managed.templates.get(selection.node_id)
    return ResolvedDemo(config, route, managed.ownership.account, monitor_ids(inventory))


def unavailable_reason(route: Route, workload: DemoWorkload) -> str:
    if isinstance(route, DatabaseRoute):
        return "DB Primary와 대기 서버, etcd 투표 노드, 쓰기 확인용 FastAPI가 모두 실행 중인지 확인하세요."
    if route.node.state != "running":
        return "선택한 EC2가 실행 중일 때만 장애를 시연할 수 있습니다."
    name = WORKLOAD_NAMES[workload]
    if not route.eligible(route.node.id):
        return f"선택한 서버의 {name} 서비스가 ALB 상태 검사를 통과하지 못했습니다. 예시 서비스와 대상 그룹을 확인하세요."
    if not route.others():
        return f"요청을 대신 받을 다른 가용 영역의 정상 {name} 서버가 필요합니다."
    probe = next(iter(route.probes), None)
    if not probe or probe.outcome == "unreachable":
        return "관리 VM이 공개 ALB에 연결하지 못했습니다. HTTPS 인증서와 관리 VM의 공인 IP에 대한 443 허용 여부를 확인하세요."
    if probe.status_code and not 200 <= probe.status_code < 300:
        return f"{name} 상태 확인 요청에 HTTP {probe.status_code} 응답이 왔습니다. 예시 서비스 상태를 확인하세요."
    return f"{name} 응답에서 현재 대상 그룹의 EC2를 확인하지 못했습니다. 서비스 배포와 응답 헤더를 확인하세요."


def verify_observation_documents(ssm, route: Route):
    if isinstance(route, DatabaseRoute):
        verify_document(ssm, DOCUMENTS["db"])
        verify_document(ssm, DOCUMENTS["api"])
    elif route.proxy:
        verify_document(ssm, DOCUMENTS["api"])
        verify_document(ssm, PROXY_DOCUMENT)


def verify_service_recovery(ssm, route: Route, workload: DemoWorkload):
    if isinstance(route, AppRoute) and not route.proxy:
        verify_document(ssm, DOCUMENTS[workload])
    verify_ssm(ssm, route.node.id)


def run_selection(run: DemoRun) -> DemoSelection:
    return DemoSelection(vpc_id=run.vpc_id, node_id=run.target.id, workload=run.workload)


def observe_run(store: DemoStore, run: DemoRun, config: DemoConfig, route: Route, region: str):
    now = datetime.now(UTC)
    if not matches_run(run, route):
        raise DemoUnavailable("관측 대상이 시연을 시작한 서버와 다릅니다.")
    if not run.provider_id and now - run.started_at > timedelta(seconds=10):
        if provider_id := find_provider_id(run, config, region):
            run = store.update(run, run.model_copy(update={
                "provider_id": provider_id, "phase": "running", "accepted_at": now, "message": None,
            }))
    evidence = {}
    provider = provider_status(run, region, evidence)
    if run.kind == "ec2" and run.outage_at and not run.ec2_running_at and route.node.state == "running":
        evidence["ec2_running_at"] = now
    evidence.update(monitor_start(run.model_copy(update=evidence), region, now))
    observed = run.model_copy(update=evidence) if evidence else run
    ssm = client("ssm", region) if isinstance(route, DatabaseRoute) or route.proxy else None
    if ssm is not None and (run.automatic or run.autonomous):
        verify_observation_documents(ssm, route)
    if isinstance(route, AppRoute) and route.proxy and (
        run.outage_at or provider in (FIS_END if run.kind == "ec2" else SSM_END) or now >= observation_deadline(run)
    ):
        observe_proxy(ssm, route)
    updated = update_observation(with_manual_request(observed), route, provider, datetime.now(UTC), ssm)
    saved = store.update(run, updated)
    sync_server_recovery(saved)
    return saved, provider


def server_recovery_scope_matches(stack: StackConfig, run: DemoRun, region: str, account: str) -> bool:
    if stack.vpc_id:
        return stack.vpc_id == run.vpc_id
    # New VPCs can be replaced under the same stack ID. Bind the result to the live state.
    registry = web_registry_path()
    if stack.vpc_mode != "new" or not stack.terraform_lineage or not registry:
        return False
    try:
        scope = web_state_scope(stack.model_dump(mode="json"), api_roots(registry))
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return False
    return (scope.vpc_id, scope.region, scope.account) == (run.vpc_id, region, account)


def sync_server_recovery(run: DemoRun):
    """Keep recovery attribution independent of whether another AZ was sampled."""
    if run.manual_start or run.kind != "ec2" or run.workload not in ("web", "api", "db") or run.phase not in ("completed", "unverified"):
        return
    reply = run.recovered_response
    if (not run.outage_at or not run.monitor_start_at or not run.ec2_running_at or not run.finished_at
            or not run.started_at <= run.outage_at < run.monitor_start_at <= run.ec2_running_at <= run.finished_at):
        return
    if run.workload == "db":
        if (run.phase != "completed" or not run.db_write or not run.db_replica_rejoined_at
                or not run.standby or run.db_write.node.id != run.standby.id
                or not run.monitor_start_at <= run.db_replica_rejoined_at <= run.finished_at):
            return
    elif (not reply or reply.node.id != run.target.id or reply.http_status != 200
          or not run.monitor_start_at <= reply.requested_at <= run.finished_at):
        return
    try:
        stack = selected_stack(run.stack_id)
        arn = run.group_arn.split(":")
        if not stack or len(arn) < 6 or not arn[4].isdigit():
            return
        if not server_recovery_scope_matches(stack, run, arn[3], arn[4]):
            return
        tasks = service_store(run.stack_id, web_managed=bool(stack.terraform_lineage))
        if tasks:
            # HTTP can arrive slightly before the inventory poll sees the running state.
            tasks.record_monitored_start(
                stack=run.stack_id, vpc=run.vpc_id, account=arn[4],
                instance=run.target.id, role=run.workload, name=run.target.name, demo_id=str(run.run_id),
                outage=run.outage_at.isoformat(), requested=run.monitor_start_at.isoformat(),
                running=run.ec2_running_at.isoformat(), restored=run.finished_at.isoformat())
    except (OSError, ValueError, sqlite3.Error, HTTPException, ExecutionError):
        logger.warning("Could not sync server recovery %s", run.run_id, exc_info=True)


def optional_configurations() -> dict[str, DemoConfig]:
    try:
        return demo_configurations()
    except (OSError, ValueError):
        logger.debug("Cannot read the optional manual failover demo configuration")
        return {}


def collect_running_demos(catalog, elb, ec2):
    settings = optional_configurations()
    store = DemoStore()
    active = store.active()
    for run in active:
        config = settings.get(run.stack_id)
        try:
            stack = selected_stack(run.stack_id)
            if not stack:
                raise DemoUnavailable("등록한 스택을 찾을 수 없습니다.")
            resolved = resolve_selection(stack, config, run_selection(run), catalog, ec2, elb, run)
            if not matches_run(run, resolved.route):
                raise DemoUnavailable("기록에 저장된 시연 대상의 연결 경로가 변경되었습니다.")
            observe_run(store, run, resolved.config, resolved.route, stack.region)
        except (HTTPException, OSError, ValueError, BotoCoreError, ClientError):
            logger.debug("Failover demo observations unavailable for %s", run.stack_id)
            now = datetime.now(UTC)
            if now >= observation_deadline(with_manual_request(run)):
                # Keep the original target and the evidence already recorded.
                store.update(run, run.model_copy(update={
                    "phase": "unverified", "finished_at": now,
                    "message": "관측이 끊겨 자체 복구를 확인하지 못했습니다. 해당 VPC의 서버와 서비스를 확인하세요.",
                }))
    return bool(active)


async def observe_failover_demos(catalog, elb, ec2):
    while True:
        try:
            active = await asyncio.to_thread(collect_running_demos, catalog, elb, ec2)
        except (OSError, ValueError, psycopg.Error):
            active = False
            logger.debug("Cannot read failover demo configuration or history")
        await asyncio.sleep(2 if active else 5)


def replica_route(resolved, node_id):
    route = resolved.route
    if not isinstance(route, DatabaseRoute) or route.standby.id != node_id or not route.ready():
        raise DemoUnavailable("현재 대기 DB가 바뀌었습니다. 다시 확인하세요.")
    template = route.fis_template_id if resolved.automatic else resolved.config.db.members[node_id]
    return replace(route, node=route.standby, standby=route.node, fis_template_id=template)


def manual_ready(stack, resolved, route, tasks):
    from .recovery_api import recovery_context, server_target
    current, _, registered = recovery_context(stack.stack_id)
    if (not tasks or current.vpc_id != resolved.config.vpc_id or not tasks.recovery_available(stack.stack_id)
            or tasks.recovery_intent(stack.stack_id, current.vpc_id) != "running"):
        raise DemoUnavailable("수동 시작을 지원하는 호스트 워커와 서비스 가동 기록을 확인하세요.")
    ec2 = client("ec2", stack.region)
    if server_target(current, load_runner(registered), route.node.id, ec2) != ("running", "manual"):
        raise DemoUnavailable("수동 복구 대상이 변경됐습니다.")
    try:
        ec2.start_instances(InstanceIds=[route.node.id], DryRun=True)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") != "DryRunOperation":
            raise DemoUnavailable("EC2 시작 권한을 확인할 수 없어 중지하지 않습니다.") from None
    else:
        raise DemoUnavailable("EC2 시작 권한 확인 결과가 올바르지 않습니다.")
    require_manual_monitors(stack.stack_id, stack.region, current.vpc_id, route.node.id, resolved.monitors)


def make_router(catalog, fresh_catalog, ec2, elb):
    router = APIRouter(prefix="/api/stacks/{stack_id}/failover-demo")

    def context(stack_id: str, *, automatic: bool = False):
        stack = selected_stack(stack_id)
        if not stack or stack.legacy or os.getenv("MGMT_ENV") != "prod":
            return stack, None, None
        settings = optional_configurations() if automatic else demo_configurations()
        config = settings.get(stack_id)
        return stack, config, DemoStore() if config or automatic else None

    def recovery_options(stack, resolved, view, workload, *, unified=False):
        route = resolved.route
        if isinstance(route, DatabaseRoute) or route.proxy:
            try:
                verify_observation_documents(client("ssm", stack.region), route)
            except DemoUnavailable as exc:
                view.message = view.ec2_message = str(exc)
                return
        try:
            verify_service_recovery(client("ssm", stack.region), route, workload)
        except (BotoCoreError, ClientError):
            view.message = "선택한 EC2의 SSM 연결을 읽지 못했습니다. AWS 권한과 연결을 확인하세요."
        except DemoUnavailable as exc:
            view.message = str(exc)
        else:
            view.service_enabled = True
        try:
            if unified:
                data = ec2(stack.region).describe_instances(InstanceIds=[route.node.id])
                node = data["Reservations"][0]["Instances"][0]
                view.manual_start = (tag(node, "AutoRecover") == "false" and
                                     tag(node, "AlbatrossManualRecovery") == "true")
            arn = verify_ec2(ec2(stack.region), resolved.config.vpc_id, route, stack.region,
                             owner=resolved.owner, manual=view.manual_start)
            fis = client("fis", stack.region)
            if resolved.automatic:
                selected_fis_template(fis, arn, template_id=route.fis_template_id, vpc_id=resolved.config.vpc_id)
            elif route.fis_template_id:
                verify_fis_template(fis.get_experiment_template(id=route.fis_template_id)["experimentTemplate"], arn)
            else:
                raise DemoUnavailable("이 EC2의 중지 전용 FIS 템플릿을 등록하세요.")
            check = require_manual_monitors if view.manual_start else require_monitors
            check(stack.stack_id, stack.region, resolved.config.vpc_id, route.node.id, resolved.monitors)
        except (BotoCoreError, ClientError):
            view.ec2_message = "선택한 EC2에서 자동 재기동을 사용할 수 있는지 확인하지 못했습니다."
        except DemoUnavailable as exc:
            view.ec2_message = str(exc)
        else:
            view.ec2_enabled = True

    def workload_view(stack, workload, previous, active, store, node_id, resolve, unified=False):
        view = WorkloadView(run=previous)
        if previous and previous.stack_id == stack.stack_id and stack.vpc_id in (None, previous.vpc_id):
            sync_server_recovery(previous)
        try:
            run = (active if active and active.workload == workload and active.stack_id == stack.stack_id
                   and (node_id is None or active.target.id == node_id) else None)
            resolved = resolve(run)
            route = resolved.route
            # The current Writer can differ from the selected node or the
            # original target. Never turn a role observation into permission.
            if isinstance(route, DatabaseRoute) and (primary := route.primary):
                view.primary = demo_node(primary)
            replica = unified and not run and isinstance(route, DatabaseRoute) and route.standby.id == node_id
            if replica:
                resolved.route = route = replica_route(resolved, node_id)
                view.replica_target = True
            if node_id is not None and route.node.id != node_id:
                raise DemoUnavailable(f"대기 DB입니다. 현재 리더 {route.node.name or route.node.id}를 선택하세요.")
            view.target = demo_node(route.node)
            view.edge_arn, view.group_arn = route.edge_arn, route.group_arn
            if isinstance(route, DatabaseRoute):
                view.standby = demo_node(route.standby)
            if run and isinstance(route, AppRoute) and not route.proxy:
                view.run, _ = observe_run(store, run, resolved.config, route, stack.region)
            elif run:
                view.run = run
                # DB and private API diagnostics are collected in the background.
            if active:
                if not run:
                    view.message = "이 VPC에서 다른 모의 장애가 진행 중입니다."
            elif not replica and not route.ready():
                view.message = unavailable_reason(route, workload)
            else:
                recovery_options(stack, resolved, view, workload, unified=unified)
                if replica:
                    view.service_enabled = False
        except DemoUnavailable as exc:
            view.message = str(exc)
        except (OSError, ValueError, psycopg.Error, BotoCoreError, ClientError):
            view.message = "AWS에서 시연 대상 상태를 읽지 못했습니다."
        return view

    @router.get("")
    def status(stack_id: StackId, response: Response, node_id: NodeId | None = None,
               vpc_id: VpcId | None = None, workload: DemoWorkload | None = None, unified: bool = False) -> DemoView:
        response.headers["Cache-Control"] = "no-store"
        scoped = vpc_id is not None or workload is not None
        if scoped and not (node_id and vpc_id and workload):
            raise HTTPException(422, detail={"message": "VPC, EC2와 서비스 종류를 함께 선택하세요."})
        selection = DemoSelection(vpc_id=vpc_id, node_id=node_id, workload=workload) if scoped else None
        view = DemoView(stack_id=stack_id, vpc_id=vpc_id, scope=selection,
                        workloads={role: WorkloadView() for role in WORKLOADS})
        try:
            stack, config, store = context(stack_id, automatic=scoped)
            if not store:
                raise DemoUnavailable("모의 장애에 사용할 실습 VPC를 등록하세요.")
            vpc_id = selection.vpc_id if selection else config.vpc_id
            view.vpc_id = vpc_id
            previous = store.latest(stack_id, vpc_id, node_id)
            active = store.active_for(stack_id, vpc_id)
            view.workloads = {role: WorkloadView(run=previous.get(role)) for role in WORKLOADS}
            if active and (active.vpc_id != vpc_id or active.stack_id != stack_id):
                raise DemoUnavailable("같은 스택 또는 VPC의 이전 시연이 진행 중입니다.")
            if selection:
                view.workloads[workload] = workload_view(
                    stack, workload, previous.get(workload), active, store, node_id,
                    lambda run: resolve_selection(stack, config, selection, catalog, ec2, elb, run), unified,
                )
            else:
                inventory, edges = read_observations(stack, config, catalog)
                roles = WORKLOADS
                if node_id is not None:
                    role = next((node.role for node in inventory.instances if node.id == node_id), None)
                    role = "db" if role == "db_standby" else role
                    if role not in WORKLOADS:
                        raise DemoUnavailable("이 VPC의 Web, FastAPI 또는 PostgreSQL 시연 대상을 선택하세요.")
                    roles = (role,)

                def resolve_manual(role, run):
                    if run and run.automatic:
                        return resolve_selection(stack, config, run_selection(run), catalog, ec2, elb, run)
                    if run and (run.vpc_id != config.vpc_id or not config.includes(run)):
                        raise DemoUnavailable("진행 중인 시연의 실습 대상 등록을 확인하세요.")
                    return ResolvedDemo(config, read_route(stack, config, inventory, edges, elb(stack.region),
                                                           role, run, node_id=node_id), monitors=monitor_ids(inventory))

                for role in roles:
                    view.workloads[role] = workload_view(stack, role, previous.get(role), active, store, node_id,
                                                         lambda run: resolve_manual(role, run))
            if active:
                current = view.workloads[active.workload].run
                if current is None or current.run_id != active.run_id:
                    current = active
                view.active_run = current if current.phase in ACTIVE else None
            item = view.workloads[workload if scoped else "web"]
            return view.model_copy(update={key: getattr(item, key) for key in WorkloadView.model_fields})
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

    @router.get("/runs/{run_id}", response_model=DemoRun)
    def progress(stack_id: StackId, run_id: UUID, response: Response, vpc_id: VpcId, node_id: NodeId,
                 workload: DemoWorkload) -> DemoRun:
        response.headers["Cache-Control"] = "no-store"
        stack = selected_stack(stack_id)
        if stack and not stack.legacy and os.getenv("MGMT_ENV") == "prod" and stack.vpc_id in (None, vpc_id):
            try:
                run = DemoStore().read(stack_id, run_id)
            except (ValueError, psycopg.Error):
                raise HTTPException(503, detail={"message": "장애 시연 진행 기록을 읽지 못했습니다."}) from None
            if run and (run.vpc_id, run.target.id, run.workload) == (vpc_id, node_id, workload):
                return run
        raise HTTPException(404, detail={"message": "선택한 서버의 장애 시연 기록을 찾지 못했습니다."})

    @router.post("", status_code=202, dependencies=[Depends(require_same_origin), Depends(require_session)])
    def start(stack_id: StackId, body: StartDemo, request_id: Annotated[UUID, Header(alias="Idempotency-Key")]) -> DemoRun:
        with mutation_errors():
            stack, config, store = context(stack_id, automatic=True)
            if not store:
                raise DemoUnavailable("선택한 시연 대상이 변경됐습니다. 대상을 다시 확인하세요.")

            def previous_request(prior):
                standby_id = prior.standby.id if prior.standby else None
                if (prior.vpc_id, prior.target.id, prior.kind, prior.workload, standby_id, prior.manual_start, prior.replica_target) == (
                    body.vpc_id, body.node_id, body.kind, body.workload, body.standby_id, body.manual_start, body.replica_target,
                ):
                    return prior
                raise DemoUnavailable("같은 요청 ID에 다른 시연이 등록되어 있습니다.")

            if prior := store.read(stack_id, request_id):
                return previous_request(prior)
            with reserve_stack(stack, automatic=not manual_target(config, body)):
                if prior := store.read(stack_id, request_id):
                    return previous_request(prior)
                if store.active_for(stack_id, body.vpc_id):
                    raise DemoUnavailable("이 VPC에서 다른 장애 시연이 진행 중입니다.")
                tasks = service_store(stack_id, web_managed=bool(stack.terraform_lineage))
                if tasks and (tasks.active(stack_id) or tasks.recovery_busy(stack_id, waiting_vpc=body.vpc_id)):
                    raise DemoUnavailable("서비스 가동·중지 또는 복구 작업이 진행 중입니다.")
                resolved = resolve_selection(stack, config, body, fresh_catalog, ec2, elb)
                if (body.manual_start or body.replica_target) and body.kind != "ec2":
                    raise DemoUnavailable("서버 시연에서만 지원하는 옵션입니다.")
                primary_route = resolved.route
                route = replica_route(resolved, body.node_id) if body.replica_target else primary_route
                standby = demo_node(route.standby) if isinstance(route, DatabaseRoute) else None
                if (route.node.id, standby.id if standby else None) != (body.node_id, body.standby_id):
                    raise DemoUnavailable("시연 대상 또는 현재 DB Primary가 변경됐습니다. 대상을 다시 확인하세요.")
                if not primary_route.ready():
                    raise DemoUnavailable(unavailable_reason(route, body.workload))
                ssm = client("ssm", stack.region) if body.kind == "service" or isinstance(route, DatabaseRoute) or route.proxy else None
                if ssm is not None:
                    verify_observation_documents(ssm, route)
                if isinstance(route, DatabaseRoute) and not database_ready(ssm, primary_route):
                    raise DemoUnavailable("Patroni의 일시 중지와 승격 제외 설정, Primary 쓰기, Standby 스트리밍 복제, etcd 투표 노드 3대의 상태를 확인하세요.")
                if isinstance(route, AppRoute) and route.proxy and not proxy_ready(ssm, route):
                    raise DemoUnavailable("두 FastAPI EC2의 정상 응답과 내부 ALB의 실제 API 응답을 확인하세요.")
                fis_template_id = None
                if body.kind == "ec2":
                    if body.manual_start:
                        manual_ready(stack, resolved, route, tasks)
                    else:
                        require_monitors(stack_id, stack.region, body.vpc_id, route.node.id, resolved.monitors)
                    if isinstance(route, DatabaseRoute):
                        current = resolve_selection(stack, config, body, fresh_catalog, ec2, elb).route
                        if not current.ready() or current.node.id != primary_route.node.id or current.standby.id != primary_route.standby.id or current.group_arn != route.group_arn:
                            raise DemoUnavailable("현재 DB Primary나 Writer의 연결 상태가 변경됐습니다. 다시 확인하세요.")
                    fis = client("fis", stack.region)
                    arn = verify_ec2(ec2(stack.region), body.vpc_id, route, stack.region, owner=resolved.owner, manual=body.manual_start)
                    if resolved.automatic:
                        fis_template_id = selected_fis_template(fis, arn, template_id=route.fis_template_id,
                                                                vpc_id=body.vpc_id)
                    else:
                        fis_template_id = route.fis_template_id
                        if not fis_template_id:
                            raise DemoUnavailable("EC2 중지 전용 FIS 템플릿을 등록하세요.")
                        verify_fis_template(fis.get_experiment_template(id=fis_template_id)["experimentTemplate"], arn)
                else:
                    verify_service_recovery(ssm, route, body.workload)
                run = DemoRun(run_id=request_id, stack_id=stack_id, vpc_id=body.vpc_id, edge_arn=route.edge_arn,
                              group_arn=route.group_arn, target=demo_node(route.node), kind=body.kind, workload=body.workload,
                              standby=standby, started_at=datetime.now(UTC), automatic=resolved.automatic,
                              autonomous=True, manual_start=body.manual_start, replica_target=body.replica_target,
                              monitors=resolved.monitors if body.kind == "ec2" and not body.manual_start else {},
                              fis_template_id=fis_template_id)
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
                        provider_id = ssm_command(ssm, run, route.node.private_ip)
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

    return router
