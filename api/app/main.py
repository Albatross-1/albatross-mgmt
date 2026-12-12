import asyncio
import http.client
import json
import logging
import os
import re
import sqlite3
from collections import Counter
from contextlib import asynccontextmanager, contextmanager, suppress
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import Any, Literal
from urllib.parse import urlsplit
from uuid import UUID

import boto3
import psycopg
from botocore.config import Config
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    CredentialRetrievalError,
    NoCredentialsError,
    PartialCredentialsError,
    ProfileNotFound,
    SSOTokenLoadError,
    UnauthorizedSSOTokenError,
)
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

from .audit_api import router as audit_router
from .audit_runner import AuditUnavailable, load_settings, vmware_nodes
from .audit_source import seed_bundled_source
from .audit_store import AuditStore
from .auth import (
    BOOTSTRAP_FILE_VAR, initialize_console_auth, require_management_access, require_same_origin, router as auth_router,
    session_is_active,
)
from .aws_free_tier import router as free_tier_router
from .aws_resource_summary import ResourceSummary, region_summary, resource_regions
from .az_monitoring import AzMonitoring
from .database_backup import DatabaseBackup, read_database_backup
from .database_settings import database_dsn
from .demo_data import DemoDataUnavailable, read_demo_data
from .deployment_console import MAX_CURSOR, ConsoleSpool, console_directory, spool_path
from .example_web import example_path, read_example_page
from .failover_demo import make_router as make_failover_demo_router, observe_failover_demos
from .incidents import Incident, IncidentCce, IncidentDetail, IncidentStore, Scope
from .inventory import (
    AwsInventory, Instance, MultipleProjectVpcs, describe_vpc, find_vpc, instances_in_vpc, query_inventory, tag,
)
from .loki_logs import NodeLogs, read_node_logs
from .request_activity import RequestActivity, read_activity
from .management_host import ManagementHostMetrics, ManagementHostSampler
from .metrics import MetricsSnapshot, ServiceSnapshot, node_metrics, read_metric_display, service_observations
from .nginx_recovery import Observation, RecoveryHistory, RecoveryStore, nginx_samples
from .observations.aws_inventory import observe_vpc_inventory
from .observations.az_scope import bind_monitoring
from .operations import OperationRuns, read_operation_runs
from .prometheus_ssm import indexed_stacks
from .recovery_status import WATCH_FILENAME, RecoveryStatus, RecoveryWatch, read_recovery_status, read_recovery_watch
from .service_logs import router as service_logs_router
from .stack_registration import (
    StackCreate, StackUpdate, StackVisibility, current_stacks, hidden_stack_ids, link_existing_states, register_stack,
    set_stack_hidden, update_stack, vpc_registered,
)
from .stacks import (
    ExpectedTopology, StackConfig, StackConfigError, StackId, StackList, StackSelection, StackSummary, VpcId, legacy_stack,
    load_stack_registry, selected_stack, web_registry_path,
)
from .terraform_configurations import catalogue, configuration_modes
from .terraform_runs import TerraformRunDetail, TerraformRunStore, TerraformRuns
from .terraform_api import router as terraform_router
from .terraform_ecs_cleanup import observe_ecs_cleanup
from .terraform_source_api import router as terraform_source_router
from .ansible_api import router as ansible_router
from .terraform_topology import dashboard_topology
from .traffic import Edge, TrafficSnapshot, discover_edges, example_edge, snapshot
from .vmware import ScrapeTarget, VmwareInventory, inventory_from, scrape_targets

logger = logging.getLogger(__name__)
management_host_sampler = ManagementHostSampler()


@asynccontextmanager
async def lifespan(app: FastAPI):
    if os.getenv(BOOTSTRAP_FILE_VAR):
        try:
            await asyncio.to_thread(initialize_console_auth)
        except HTTPException:
            raise RuntimeError("관리 콘솔 인증 초기화에 실패했습니다. 비밀번호 파일과 관리 DB를 확인하세요.") from None
    if os.getenv("MGMT_ENV") == "prod":
        app.state.audit_branch_index = {}
        try:
            await asyncio.to_thread(seed_bundled_source)
        except AuditUnavailable:
            logger.warning("CCE release scripts could not be prepared")
    if os.getenv("MGMT_ENV") != "prod":
        yield
        return
    observers = [asyncio.create_task(observe_failover_demos(demo_catalog, elb_client, ec2_client))]
    if os.getenv("MGMT_PROMETHEUS_SSM_DIR", "").strip():
        observers.append(asyncio.create_task(observe_nginx_recovery()))
    if os.getenv("MGMT_STACKS_FILE") or all(traffic_probe_settings()):
        observers.append(asyncio.create_task(observe_recovery()))
        if os.getenv("MGMT_TERRAFORM_TARGETS_FILE"):
            observers.append(asyncio.create_task(observe_ecs_cleanup()))
    try:
        yield
    finally:
        for observer in observers:
            observer.cancel()
        for observer in observers:
            with suppress(asyncio.CancelledError):
                await observer


app = FastAPI(title="Albatross Management API", lifespan=lifespan, dependencies=[Depends(require_management_access)])


def error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def mode() -> Literal["dev", "prod"]:
    value = os.getenv("MGMT_ENV")
    if value == "dev" or value == "prod":
        return value
    raise error(503, "MGMT_ENV_INVALID", "백엔드의 MGMT_ENV를 dev 또는 prod로 설정하세요.")


def require_prod_audits():
    if mode() != "prod":
        raise error(409, "AUDIT_DISABLED", "운영 점검 API는 prod 환경에서 연결됩니다.")


def require_dev_demo():
    if mode() != "dev":
        raise error(409, "DEMO_DISABLED", "데모 데이터는 dev 환경에서 사용할 수 있습니다.")


@app.exception_handler(DemoDataUnavailable)
async def demo_data_unavailable(_: Request, _error: DemoDataUnavailable):
    return JSONResponse(
        status_code=503,
        content={"detail": {
            "code": "DEMO_DATA_UNAVAILABLE",
            "message": "데모 PostgreSQL 연결과 mgmt-db 시드 상태를 확인하세요.",
        }},
        headers={"Cache-Control": "no-store"},
    )


@app.exception_handler(AuditUnavailable)
async def audit_unavailable(_: Request, exc: AuditUnavailable):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.exception_handler(StackConfigError)
async def stack_configuration_error(_: Request, exc: StackConfigError):
    return JSONResponse(status_code=503, content={"detail": {"code": "STACK_CONFIG_INVALID", "message": str(exc)}})


@app.exception_handler(psycopg.Error)
async def audit_database_error(_: Request, exc: psycopg.Error):
    logger.warning("Management database request failed with %s", type(exc).__name__)
    return JSONResponse(status_code=503, content={"detail": "관리 데이터베이스 연결과 초기화를 확인하세요."})


app.include_router(auth_router)
app.include_router(free_tier_router)
app.include_router(audit_router, dependencies=[Depends(require_prod_audits)])
app.include_router(terraform_router)
app.include_router(terraform_source_router)
app.include_router(ansible_router)
app.include_router(service_logs_router)


aws_client_lock = Lock()


@lru_cache(maxsize=16)
def create_aws_client(service: str, region: str):
    return boto3.client(service, region_name=region, config=Config(
        connect_timeout=3, read_timeout=8, retries={"mode": "standard", "total_max_attempts": 2},
    ))


def ec2_client(region: str):
    with aws_client_lock:
        return create_aws_client("ec2", region)


def elb_client(region: str):
    with aws_client_lock:
        return create_aws_client("elbv2", region)


@lru_cache(maxsize=4)
def traffic_catalog(region: str, project: str, refresh_slot: int, vpc_id: str | None = None) -> tuple[AwsInventory, list[Edge]]:
    if vpc_id is None:
        inventory = query_inventory(ec2_client(region), project)
    else:
        observed = observe_vpc_inventory(ec2_client(region), project, vpc_id)
        inventory = AwsInventory(region=region, project=project, collected_at=datetime.now(UTC),
                                 vpc=observed.vpc, subnets=[], instances=list(observed.instances))
    return inventory, discover_edges(elb_client(region), inventory.vpc.id) if inventory.vpc else []


def demo_catalog(stack: StackConfig) -> tuple[AwsInventory, list[Edge]]:
    return traffic_catalog(stack.region, stack.project, int(monotonic() // 5), stack.vpc_id)


def fresh_demo_catalog(stack: StackConfig) -> tuple[AwsInventory, list[Edge]]:
    client = ec2_client(stack.region)
    vpc = find_vpc(client, stack.project, stack.vpc_id)
    instances = instances_in_vpc(client, vpc.id) if vpc else []
    inventory = AwsInventory(region=stack.region, project=stack.project, collected_at=datetime.now(UTC),
                             vpc=vpc, subnets=[], instances=instances)
    return inventory, discover_edges(elb_client(stack.region), vpc.id) if vpc else []


app.include_router(make_failover_demo_router(demo_catalog, fresh_demo_catalog, ec2_client, elb_client))


@lru_cache(maxsize=8)
def traffic_state(region: str, project: str, slot: int, origin: str, paths: str, name: str,
                  *, refresh_topology: bool = False, ca_file: str | None = None,
                  vpc_id: str | None = None) -> TrafficSnapshot:
    catalog_slot = slot if refresh_topology else slot - slot % 12
    inventory, edges = traffic_catalog(region, project, catalog_slot, vpc_id)
    return snapshot(elb_client(region), inventory, edges, origin, paths, name, ca_file)


@app.get("/api/health")
def health():
    return {"status": "ok", "environment": mode()}


@app.get("/api/metrics/management-host", response_model=ManagementHostMetrics)
def management_host_metrics(response: Response) -> ManagementHostMetrics:
    response.headers["Cache-Control"] = "no-store"
    return management_host_sampler.sample(os.getenv("MGMT_HOST_PROC_DIR", ""))


@app.get("/api/aws/resources/summary", response_model=ResourceSummary)
def aws_resources(response: Response):
    response.headers["Cache-Control"] = "no-store"
    if mode() != "prod":
        return ResourceSummary()
    return ResourceSummary(regions=[region_summary(region, ec2_client, elb_client) for region in resource_regions()])


@lru_cache(maxsize=16)
def stack_vpc(region: str, project: str, refresh_slot: int, vpc_id: str | None = None) -> str | None:
    vpc = find_vpc(ec2_client(region), project, vpc_id)
    return vpc.id if vpc else None


def stack_summary(stack: StackConfig, *, observe: bool) -> StackSummary:
    summary = StackSummary(
        stack_id=stack.stack_id, display_name=stack.display_name, os=stack.os, project=stack.project,
        region=stack.region, vpc_id=stack.vpc_id, vpc_mode=stack.vpc_mode, configuration_id=stack.configuration_id,
        terraform_available=bool(stack.configuration_id) if stack.vpc_mode else None,
        alb_probes_configured=bool(stack.alb_probe) if not stack.legacy else None,
    )
    if observe:
        try:
            with aws_read_errors("관리 백엔드의 IAM 역할에 VPC 조회 권한이 필요합니다.", "스택 VPC"):
                observed = stack_vpc(stack.region, stack.project, int(monotonic() // 15), stack.vpc_id)
                summary.vpc_id = observed or stack.vpc_id
                summary.vpc_status = "observed" if observed else "unavailable" if stack.vpc_id else "not_created"
        except HTTPException:
            summary.vpc_status = "unavailable"
    return summary


@app.get("/api/stacks", response_model=StackList)
def stacks(response: Response) -> StackList:
    environment = mode()
    registry = load_stack_registry()
    legacy = legacy_stack() if registry is None else None
    configured = registry.stacks if registry else [legacy] if legacy else []
    default_id = registry.default_stack_id if registry else legacy.stack_id if legacy else None
    hidden_ids = set()
    linked = configured
    if environment == "prod" and registry:
        location = web_registry_path()
        if location:
            response.headers["X-Albatross-Stack-Visibility"] = "1"
            hidden_ids = hidden_stack_ids(location)
        linked = link_existing_states([stack for stack in configured if stack.stack_id not in hidden_ids], binding_vpc)
    ordered = sorted(linked, key=lambda stack: stack.stack_id != default_id)
    visible = [stack_summary(stack, observe=environment == "prod") for stack in ordered if stack.stack_id not in hidden_ids]
    hidden = [stack_summary(stack, observe=False) for stack in configured if stack.stack_id in hidden_ids]
    # Keep the registry default when it is visible and select another card when it is hidden.
    response.headers["Cache-Control"] = "no-store"
    return StackList(stacks=visible, hidden_stacks=hidden, default_stack_id=visible[0].stack_id if visible else None)


def binding_vpc(region: str, vpc_id: str):
    try:
        with aws_read_errors("관리 AWS 자격 증명의 VPC 조회 권한을 확인하세요.", "VPC"):
            return describe_vpc(ec2_client(region), vpc_id)
    except HTTPException:
        # The existing card stays visible while AWS login or discovery is unavailable.
        return None


def require_stack_registration(response: Response):
    response.headers["Cache-Control"] = "no-store"
    if mode() != "prod" or web_registry_path() is None:
        raise error(503, "STACK_REGISTRATION_DISABLED", "이 관리 VM의 웹 스택 등록 설정을 확인하세요.")
    if not os.getenv("MGMT_STACKS_FILE", "").strip() and legacy_stack():
        raise error(409, "STACK_REGISTRY_REQUIRED", "기존 단일 환경을 스택 목록에 등록한 뒤 VPC를 추가하세요.")


@lru_cache(maxsize=8)
def available_vpc_regions(lookup_region: str, slot: int) -> tuple[str, ...]:
    with aws_read_errors("관리 AWS 자격 증명의 리전 조회 권한을 확인하세요.", "리전"):
        regions = ec2_client(lookup_region).describe_regions(AllRegions=False)["Regions"]
    names = {item["RegionName"] for item in regions}
    return tuple(sorted(names, key=lambda name: (name != lookup_region, name)))


def vpc_regions() -> tuple[str, ...]:
    return available_vpc_regions(os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "ap-northeast-2",
                                 int(monotonic() // 60))


@app.get("/api/stacks/vpc-regions", dependencies=[Depends(require_stack_registration)])
def stack_regions():
    return {"regions": vpc_regions()}


@app.get("/api/stacks/vpcs", dependencies=[Depends(require_stack_registration)])
def stack_vpcs(region: str = Query(pattern=r"^[a-z][a-z0-9-]{1,31}$")):
    if region not in vpc_regions():
        raise error(422, "REGION_UNAVAILABLE", "이 계정에서 사용할 수 있는 리전을 선택하세요.")
    registered = current_stacks()
    with aws_read_errors("관리 AWS 자격 증명의 VPC 조회 권한을 확인하세요.", "VPC 목록"):
        pages = ec2_client(region).get_paginator("describe_vpcs").paginate(
            Filters=[{"Name": "state", "Values": ["available"]}],
        )
        choices = [{
            "vpc_id": item["VpcId"], "name": tag(item, "Name"), "cidr_block": item.get("CidrBlock"),
            "already_registered": vpc_registered(registered, region, item["VpcId"], tag(item, "Project")),
        } for page in pages for item in page["Vpcs"] if item["State"] == "available"]
    return {"vpcs": sorted(choices, key=lambda item: (item["name"] or "", item["vpc_id"]))}


@app.get("/api/stacks/templates", dependencies=[Depends(require_stack_registration)])
def stack_templates():
    return {"configurations": [
        {"id": name, "label": name, "vpc_modes": modes}
        for name, root in catalogue().items() if (modes := configuration_modes(root))
    ]}


@app.post("/api/stacks", status_code=201, response_model=StackSummary,
          dependencies=[Depends(require_stack_registration), Depends(require_same_origin)])
def create_stack(body: StackCreate) -> StackSummary:
    if body.region not in vpc_regions():
        raise error(422, "REGION_UNAVAILABLE", "이 계정에서 사용할 수 있는 리전을 선택하세요.")
    project, resource = None, None
    if body.vpc_id:
        with aws_read_errors("관리 AWS 자격 증명의 VPC 조회 권한을 확인하세요.", "VPC"):
            resource = describe_vpc(ec2_client(body.region), body.vpc_id)
        if not resource or resource["State"] != "available":
            raise error(404, "VPC_NOT_FOUND", "선택한 리전에 연결할 수 있는 VPC가 없습니다.")
        project = tag(resource, "Project")
    summary = stack_summary(register_stack(body, project, resource), observe=False)
    summary.vpc_status = "observed" if body.vpc_id else "not_created"
    return summary


@app.patch("/api/stacks/{stack_id}", response_model=StackSummary,
           dependencies=[Depends(require_stack_registration), Depends(require_same_origin)])
def patch_stack(stack_id: StackId, body: StackUpdate) -> StackSummary:
    return stack_summary(update_stack(stack_id, body), observe=False)


@app.patch("/api/stacks/{stack_id}/visibility", response_model=StackVisibility,
           dependencies=[Depends(require_stack_registration), Depends(require_same_origin)])
def patch_stack_visibility(stack_id: StackId, body: StackVisibility) -> StackVisibility:
    set_stack_hidden(stack_id, body.hidden)
    return body


@app.get("/api/stacks/{stack_id}/console/stream")
async def deployment_console(stack_id: str, request: Request,
                             last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
                             after: int | None = Query(default=None, ge=0, le=MAX_CURSOR)):
    if mode() != "prod":
        raise error(409, "DEPLOY_CONSOLE_DISABLED", "운영 배포 콘솔은 prod 환경에서 연결됩니다.")
    await asyncio.to_thread(selected_stack, stack_id)
    if (directory := console_directory()) is None:
        raise error(503, "DEPLOY_CONSOLE_UNCONFIGURED", "배포 콘솔 기록 디렉터리를 설정하세요.")
    if last_event_id and (not re.fullmatch(r"[0-9]{1,19}", last_event_id) or int(last_event_id) > MAX_CURSOR):
        raise error(400, "DEPLOY_CONSOLE_CURSOR_INVALID", "배포 콘솔 이벤트 ID를 확인하세요.")
    spool = ConsoleSpool(spool_path(directory, stack_id))
    cursor = int(last_event_id) if last_event_id else after
    session_digest = getattr(request.state, "console_session_digest", None)

    async def stream():
        position = cursor
        heartbeat = monotonic()
        check_session_at = heartbeat + 5
        yield f"retry: 1000\nevent: ready\ndata: {json.dumps({'stack_id': stack_id})}\n\n"
        while not await request.is_disconnected():
            if session_digest is not None and monotonic() >= check_session_at:
                try:
                    if not await asyncio.to_thread(session_is_active, session_digest):
                        return
                except HTTPException:
                    return
                check_session_at = monotonic() + 5
            try:
                reset, rows = await asyncio.to_thread(spool.read, position)
            except sqlite3.Error as exc:
                logger.warning("Deployment console read failed with %s", type(exc).__name__)
                return
            if reset:
                yield 'event: reset\ndata: {"reason":"history_unavailable"}\n\n'
            if rows:
                for position, kind, payload in rows:
                    yield f"id: {position}\nevent: {kind}\ndata: {payload}\n\n"
                heartbeat = monotonic()
                continue
            if monotonic() - heartbeat >= 10:
                yield ": keepalive\n\n"
                heartbeat = monotonic()
            await asyncio.sleep(0.35)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={
        "Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no",
    })


@app.get("/api/stacks/{stack_id}/expected-topology", response_model=ExpectedTopology | None)
def expected_topology(stack_id: str, response: Response) -> ExpectedTopology | None:
    stack = selected_stack(stack_id)
    response.headers["Cache-Control"] = "no-store"
    if stack is None:
        return None
    if stack.expected_topology_file is None:
        return dashboard_topology(stack)
    try:
        topology = ExpectedTopology.model_validate_json(stack.expected_topology_file.read_bytes())
        if topology.stack_id != stack_id:
            raise ValueError("Expected topology belongs to another stack")
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise error(503, "EXPECTED_TOPOLOGY_UNAVAILABLE", "스택의 Terraform 기대 구성 파일을 확인하세요.") from None
    return topology


@app.get("/api/stacks/{stack_id}/database-backup", response_model=DatabaseBackup)
def database_backup(stack_id: str, response: Response) -> DatabaseBackup:
    stack = selected_stack(stack_id)
    if mode() != "prod" or stack is None or stack.legacy:
        raise error(404, "DATABASE_BACKUP_NOT_FOUND", "이 환경의 DB 백업 정보를 확인할 수 없습니다.")
    response.headers["Cache-Control"] = "no-store"
    return read_database_backup(stack)


@app.get("/api/demo/environment", dependencies=[Depends(require_dev_demo)])
def demo_environment(response: Response) -> dict[str, Any]:
    data = read_demo_data("environment")
    if data is None:
        raise DemoDataUnavailable
    response.headers["Cache-Control"] = "no-store"
    return data


@app.get("/api/demo/metrics/{node_id}", dependencies=[Depends(require_dev_demo)])
def demo_metrics(node_id: str, response: Response) -> dict[str, Any]:
    data = read_demo_data("metrics", node_id=node_id)
    if data is None:
        raise error(404, "DEMO_NODE_NOT_FOUND", "이 노드의 데모 지표가 없습니다.")
    response.headers["Cache-Control"] = "no-store"
    return data


@app.get("/api/inventory/vmware", response_model=VmwareInventory)
def vmware_inventory(response: Response, stack: StackSelection) -> VmwareInventory:
    if mode() != "prod":
        raise error(409, "VMWARE_INVENTORY_DISABLED", "VMware 운영 인벤토리는 prod 환경에서 연결됩니다.")
    response.headers["Cache-Control"] = "no-store"
    return inventory_from(vmware_nodes() if stack is None or stack.includes_vmware else {})


@app.get("/api/metrics/vmware-targets", response_model=list[ScrapeTarget])
def vmware_targets() -> list[ScrapeTarget]:
    if mode() != "prod":
        return []
    registry = load_stack_registry()
    default = registry.default if registry else None
    project = default.project if default and default.includes_vmware else os.getenv("MGMT_AWS_PROJECT", "").strip()
    if not project:
        return []
    return scrape_targets(vmware_nodes(), project)

def valid_label(value: str) -> bool:
    return not value.startswith("__") and bool(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value))


def prometheus_labels(stack: StackConfig | None) -> tuple[str, str, str]:
    node_label = os.getenv("MGMT_PROMETHEUS_NODE_LABEL", "").strip()
    project_label = os.getenv("MGMT_PROMETHEUS_PROJECT_LABEL", "").strip()
    project = (stack.vpc_project or stack.project) if stack else os.getenv("MGMT_AWS_PROJECT", "")
    if not project.strip() or not valid_label(node_label) or not valid_label(project_label) or node_label == project_label:
        raise error(503, "METRICS_CONFIG_MISSING", "Prometheus 노드·프로젝트 라벨을 설정하세요.")
    return node_label, project_label, project


def prometheus_scope(stack: StackConfig | None = None) -> tuple[str, str, str, str]:
    url = os.getenv("MGMT_PROMETHEUS_URL", "").strip()
    try:
        endpoint = urlsplit(url)
    except ValueError:
        raise error(503, "METRICS_CONFIG_MISSING", "Prometheus 주소와 노드·프로젝트 라벨을 설정하세요.") from None
    if endpoint.scheme not in {"http", "https"} or not endpoint.netloc:
        raise error(503, "METRICS_CONFIG_MISSING", "Prometheus 주소와 노드·프로젝트 라벨을 설정하세요.")
    return url, *prometheus_labels(stack)


def monitoring_inventory(client, project: str, vpc_id: str | None = None) -> tuple[str | None, list[Instance]]:
    observed = observe_vpc_inventory(client, project, vpc_id)
    return (observed.vpc.id, list(observed.instances)) if observed.vpc else (None, [])


def scoped_az_monitoring(directory: str, stack: StackConfig | None) -> tuple[AzMonitoring | None, list[Instance]]:
    if stack is None or stack.legacy:
        raise error(503, "METRICS_CONFIG_MISSING", "AZ 지표를 조회할 등록 스택이 필요합니다.")
    node_label, project_label, project = prometheus_labels(stack)
    if {node_label, project_label} & {"az", "job"}:
        raise error(503, "METRICS_CONFIG_MISSING", "AZ 지표의 노드·프로젝트 라벨이 수집기 라벨과 중복됩니다.")
    with aws_read_errors("관리 백엔드의 IAM 역할에 EC2 인벤토리 조회 권한이 필요합니다.", "지표 대상 인벤토리"):
        vpc_id, nodes = monitoring_inventory(ec2_client(stack.region), project, stack.vpc_id)
    if vpc_id is None:
        return None, []
    monitor = bind_monitoring(directory, stack, vpc_id, nodes, node_label, project_label, project)
    return monitor, nodes


def loki_scope(stack_id: StackId, response: Response) -> tuple[AzMonitoring | None, list[Instance]]:
    if mode() != "prod":
        raise error(404, "SERVICE_LOGS_DISABLED", "운영 로그는 운영 환경에서 제공됩니다.")
    stack = selected_stack(stack_id)
    if stack is None or stack.legacy:
        raise error(404, "STACK_NOT_FOUND", "등록된 스택을 찾을 수 없습니다.")
    directory = os.getenv("MGMT_PROMETHEUS_SSM_DIR", "").strip()
    if not directory:
        raise error(503, "LOKI_CONFIG_MISSING", "운영 로그의 AZ 연결이 설정되지 않았습니다.")
    response.headers["Cache-Control"] = "no-store"
    return scoped_az_monitoring(directory, stack)


@app.get("/api/stacks/{stack_id}/request-activity", response_model=RequestActivity)
def request_activity(stack_id: StackId, response: Response) -> RequestActivity:
    monitor, nodes = loki_scope(stack_id, response)
    if monitor is None:
        return RequestActivity(stack_id=stack_id, vpc_id=None, collected_at=datetime.now(UTC), nodes=[])
    return read_activity(monitor, nodes)


@app.get("/api/stacks/{stack_id}/nodes/{node_id}/logs", response_model=NodeLogs)
def aws_node_logs(stack_id: StackId, node_id: str, response: Response, include_health: bool = True) -> NodeLogs:
    monitor, nodes = loki_scope(stack_id, response)
    node = next((item for item in nodes if item.id == node_id), None)
    if monitor is None or node is None:
        raise error(404, "LOG_NODE_NOT_FOUND", "선택한 스택의 AWS 인벤토리에서 서버를 찾을 수 없습니다.")
    return read_node_logs(monitor, node, nodes, include_health=include_health)


@app.get("/api/metrics/nodes/{node_id}", response_model=MetricsSnapshot)
def metrics(node_id: str, response: Response, stack: StackSelection,
            view: Literal["full", "overview"] = "full") -> MetricsSnapshot:
    if mode() != "prod":
        raise error(409, "METRICS_DISABLED", "운영 지표 API는 prod 환경에서 연결됩니다.")
    response.headers["Cache-Control"] = "no-store"
    directory = os.getenv("MGMT_PROMETHEUS_SSM_DIR", "").strip()
    overview_only = bool(directory) and view == "overview"
    try:
        display = () if overview_only else read_metric_display(os.getenv("MGMT_METRICS_DISPLAY_FILE", ""))
    except (OSError, ValueError) as exc:
        logger.warning("Metric display file ignored due to %s", type(exc).__name__)
        display = ()

    if directory:
        monitor, nodes = scoped_az_monitoring(directory, stack)
        node = next((item for item in nodes if item.id == node_id), None)
        if monitor is None or node is None:
            raise error(404, "METRICS_NODE_NOT_FOUND", "선택한 스택의 AWS 인벤토리에서 서버를 찾을 수 없습니다.")
        return monitor.node(node, display, stack.network_interface_pattern, overview_only=overview_only)

    url, node_label, project_label, project = prometheus_scope(stack)
    try:
        snapshot = node_metrics(url, node_label, node_id, project_label, project, display,
                                interface_pattern=stack.network_interface_pattern if stack else "eth.*|en.*")
    except (OSError, ValueError, TypeError, LookupError) as exc:
        logger.warning("Prometheus query failed with %s", type(exc).__name__)
        raise error(502, "METRICS_QUERY_FAILED", "Prometheus에서 서버 지표를 불러오지 못했습니다.") from None

    return snapshot.for_stack(stack.stack_id) if stack else snapshot


@app.get("/api/metrics/service-health", response_model=ServiceSnapshot)
def service_health(response: Response, stack: StackSelection) -> ServiceSnapshot:
    if mode() != "prod":
        raise error(409, "METRICS_DISABLED", "서비스 헬스체크는 prod 환경에서 연결됩니다.")
    response.headers["Cache-Control"] = "no-store"
    directory = os.getenv("MGMT_PROMETHEUS_SSM_DIR", "").strip()
    if directory:
        monitor, nodes = scoped_az_monitoring(directory, stack)
        if monitor is None:
            return ServiceSnapshot(collected_at=datetime.now(UTC), services=[], stack_id=stack.stack_id,
                                   az_status={}, node_status={})
        return monitor.services(nodes).model_copy(update={"vpc_id": monitor.routes.vpc_id})

    url, node_label, project_label, project = prometheus_scope(stack)
    metric = os.getenv("MGMT_PROMETHEUS_HEALTH_METRIC", "").strip()
    service_label = os.getenv("MGMT_PROMETHEUS_SERVICE_LABEL", "").strip()
    if not re.fullmatch(r"[A-Za-z_:][A-Za-z0-9_:]*", metric) or not valid_label(service_label) or service_label in {node_label, project_label}:
        raise error(503, "HEALTH_CONFIG_MISSING", "Prometheus 서비스 상태 지표와 서비스 라벨을 설정하세요.")
    try:
        snapshot = service_observations(url, node_label, project_label, project, metric, service_label)
    except (OSError, ValueError, TypeError, LookupError) as exc:
        logger.warning("Prometheus service query failed with %s", type(exc).__name__)
        raise error(502, "HEALTH_QUERY_FAILED", "Prometheus에서 서비스 상태를 불러오지 못했습니다.") from None

    return snapshot.model_copy(update={"stack_id": stack.stack_id}) if stack else snapshot


@app.get("/api/metrics/nginx-recovery", response_model=RecoveryHistory)
def nginx_recovery_history(response: Response, stack: StackSelection, vpc_id: VpcId) -> RecoveryHistory:
    if mode() != "prod" or stack is None or stack.legacy or (stack.vpc_id and stack.vpc_id != vpc_id):
        raise error(404, "NGINX_RECOVERY_SCOPE", "이 스택과 VPC의 Nginx 복구 기록을 조회할 수 없습니다.")
    response.headers["Cache-Control"] = "no-store"
    try:
        return RecoveryStore(database_dsn()).history(stack.stack_id, vpc_id)
    except (ValueError, psycopg.Error) as exc:
        logger.warning("Nginx recovery history unavailable (%s)", type(exc).__name__)
        raise error(503, "NGINX_RECOVERY_UNAVAILABLE", "Nginx 복구 기록을 불러오지 못했습니다.") from None


def collect_nginx_recovery(directory: str, stack: StackConfig):
    monitor, nodes = scoped_az_monitoring(directory, stack)
    if monitor is None:
        return
    zones: dict[str, dict[str, Instance]] = {}
    for node in nodes:
        if node.role == "web" and node.availability_zone and monitor.outside_scope(node) is None:
            zones.setdefault(node.availability_zone, {})[node.id] = node

    observations = []
    for az, targets in zones.items():
        try:
            _, endpoint = monitor.routes.zone(az, monitor_ids=monitor.monitor_ids(az))
            if endpoint is None:
                continue
            samples = nginx_samples(endpoint, monitor.node_label, monitor.project_label, monitor.project, az, set(targets))
            observations.extend(Observation(node_id=node, node_name=targets[node].name or node, sample=sample)
                                for node, sample in samples.items())
        except (OSError, ValueError, TypeError, LookupError) as exc:
            logger.warning("Nginx recovery metrics unavailable in %s (%s)", az, type(exc).__name__)
    if observations:
        RecoveryStore(database_dsn()).record(stack.stack_id, monitor.routes.vpc_id, observations)


async def observe_nginx_recovery():
    while True:
        try:
            directory = os.getenv("MGMT_PROMETHEUS_SSM_DIR", "").strip()
            registry = load_stack_registry()
            published = indexed_stacks(Path(directory)) if directory and registry else None
            if registry and published:
                for stack in registry.stacks:
                    if stack.stack_id not in published:
                        continue
                    try:
                        await asyncio.to_thread(collect_nginx_recovery, directory, stack)
                    except (HTTPException, OSError, ValueError, psycopg.Error) as exc:
                        logger.warning("Nginx recovery observation unavailable (%s)", type(exc).__name__)
        except StackConfigError as exc:
            logger.warning("Nginx recovery stacks unavailable (%s)", type(exc).__name__)
        await asyncio.sleep(5)


def aws_scope(stack: StackConfig | None = None) -> tuple[str, str]:
    if stack:
        return stack.region, stack.project
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
    project = os.getenv("MGMT_AWS_PROJECT")
    if not region or not project or not project.strip():
        raise error(503, "AWS_SCOPE_MISSING", "Terraform과 같은 AWS 리전과 MGMT_AWS_PROJECT를 설정하세요.")
    return region, project


def incident_scope(stack: StackConfig | None = None) -> Scope:
    if mode() == "dev":
        return ("dev", stack.region, stack.project) if stack else ("dev", "", "")
    return ("prod", *aws_scope(stack))


def incident_store() -> IncidentStore:
    try:
        return IncidentStore(database_dsn())
    except ValueError as exc:
        raise error(503, "INCIDENT_DB_UNAVAILABLE", str(exc)) from None


@app.get("/api/incidents", response_model=list[Incident])
def incidents(response: Response, stack: StackSelection, vpc_id: str | None = None) -> list[Incident]:
    scope = incident_scope(stack)
    response.headers["Cache-Control"] = "no-store"
    return incident_store().list_incidents(scope, vpc_id=vpc_id)


@app.get("/api/incidents/{incident_id}", response_model=IncidentDetail)
def incident_detail(incident_id: UUID, response: Response, stack: StackSelection, vpc_id: str | None = None) -> IncidentDetail:
    scope = incident_scope(stack)
    store = incident_store()
    result = store.detail(scope, incident_id, vpc_id=vpc_id)
    if result is None:
        raise error(404, "INCIDENT_NOT_FOUND", "이 환경에서 사고 기록을 찾지 못했습니다.")
    response.headers["Cache-Control"] = "no-store"
    node_id = result.incident.target_id
    if scope[0] == "dev":
        result.cce = store.demo_cce(node_id)
        return result
    try:
        node = (load_settings(stack) if stack else load_settings()).nodes.get(node_id)
        audit = AuditStore(store.dsn).current_detail(node_id, node) if node else None
    except (AuditUnavailable, psycopg.Error) as exc:
        logger.warning("Incident CCE query failed with %s", type(exc).__name__)
        result.cce_unavailable = True
        return result
    if audit and audit.report and audit.finished_at:
        counts = Counter(finding.status for finding in audit.report.findings if finding.assessment != 'not_applicable')
        result.cce = IncidentCce(node_id=node_id, checked_at=audit.finished_at, passed=counts['pass'],
                                 failed=counts['fail'], unknown=counts['unknown'])
    return result


@app.get("/api/operations/runs", response_model=OperationRuns)
def operation_runs(response: Response, vpc_id: str = Query(min_length=1)) -> OperationRuns:
    response.headers["Cache-Control"] = "no-store"
    location = os.getenv("MGMT_ANSIBLE_PROGRESS_DIR", "").strip()
    try:
        runs = read_operation_runs(Path(location), vpc_id) if location else []
    except OSError:
        raise error(503, "OPERATION_RUNS_UNAVAILABLE", "Ansible 실행 진행 기록을 읽지 못했습니다.") from None
    return OperationRuns(runs=runs)


def terraform_history(stack_id: str) -> TerraformRunStore:
    if mode() != "prod":
        raise error(409, "TERRAFORM_HISTORY_DISABLED", "운영 Terraform 이력은 prod 환경에서 연결됩니다.")
    selected_stack(stack_id)
    try:
        return TerraformRunStore(database_dsn())
    except ValueError as exc:
        raise error(503, "TERRAFORM_HISTORY_UNAVAILABLE", str(exc)) from None


@app.get("/api/stacks/{stack_id}/terraform/runs", response_model=TerraformRuns)
def terraform_runs(stack_id: str, response: Response, limit: int = Query(default=25, ge=1, le=100)) -> TerraformRuns:
    response.headers["Cache-Control"] = "no-store"
    return TerraformRuns(runs=terraform_history(stack_id).list(stack_id, limit))


@app.get("/api/stacks/{stack_id}/terraform/runs/{run_id}", response_model=TerraformRunDetail)
def terraform_run(stack_id: str, run_id: UUID, response: Response) -> TerraformRunDetail:
    run = terraform_history(stack_id).detail(stack_id, run_id)
    if run is None:
        raise error(404, "TERRAFORM_RUN_NOT_FOUND", "이 스택에서 Terraform 실행을 찾지 못했습니다.")
    response.headers["Cache-Control"] = "no-store"
    return run


@app.get("/api/database/recovery", response_model=RecoveryStatus | None)
def database_recovery(response: Response, stack: StackSelection, vpc_id: str | None = None) -> RecoveryStatus | None:
    if mode() != "prod":
        raise error(409, "RECOVERY_DISABLED", "운영 DB 복구 상태는 prod 환경에서 연결됩니다.")
    region, project = aws_scope(stack)
    response.headers["Cache-Control"] = "no-store"
    location = recovery_status_location(stack)
    if not location:
        return None
    try:
        status = read_recovery_status(location)
    except (OSError, ValueError):
        raise error(503, "RECOVERY_STATUS_UNAVAILABLE", "DB 복구 실행 기록을 읽지 못했습니다.") from None
    return status if status and (status.region, status.project) == (region, project) and (vpc_id is None or status.vpc_id == vpc_id) else None


@app.get("/api/database/recovery-watch", response_model=RecoveryWatch | None)
def database_recovery_watch(response: Response, stack: StackSelection, vpc_id: str | None = None) -> RecoveryWatch | None:
    if mode() != "prod":
        raise error(409, "RECOVERY_DISABLED", "운영 DB 복구 감시 상태는 prod 환경에서 연결됩니다.")
    region, project = aws_scope(stack)
    response.headers["Cache-Control"] = "no-store"
    location = recovery_status_location(stack)
    if not location:
        return None
    try:
        watch = read_recovery_watch(location.with_name(WATCH_FILENAME))
    except (OSError, ValueError):
        raise error(503, "RECOVERY_WATCH_UNAVAILABLE", "DB 복구 감시 기록을 읽지 못했습니다.") from None
    return watch if watch and (watch.region, watch.project) == (region, project) and (vpc_id is None or watch.vpc_id == vpc_id) else None


def recovery_status_location(stack: StackConfig | None) -> Path | None:
    if stack and not stack.legacy:
        return stack.recovery_status_file
    location = os.getenv("MGMT_DB_RECOVERY_STATUS_FILE")
    return Path(location) if location else None


@contextmanager
def aws_read_errors(describe_access: str, operation: str):
    auth_message = "관리 백엔드의 AWS 프로필 또는 IAM 역할 인증을 확인하세요."
    try:
        yield
    except MultipleProjectVpcs:
        raise error(409, "AWS_VPC_AMBIGUOUS", "같은 Project 태그를 가진 VPC가 둘 이상 있어 대상을 선택할 수 없습니다.") from None
    except ProfileNotFound:
        raise error(503, "AWS_CREDENTIALS", "관리 VM에 설정된 AWS 프로필을 찾을 수 없습니다. VM의 AWS_PROFILE과 AWS 설정을 확인하세요.") from None
    except (CredentialRetrievalError, SSOTokenLoadError, UnauthorizedSSOTokenError):
        raise error(503, "AWS_CREDENTIALS", "AWS 자격 증명을 불러오지 못했습니다. 팀 웹 로그인을 다시 하거나 VM의 AWS 프로필을 확인하세요.") from None
    except (NoCredentialsError, PartialCredentialsError):
        raise error(503, "AWS_CREDENTIALS", auth_message) from None
    except ClientError as exc:
        code = exc.response["Error"]["Code"]
        logger.warning("AWS %s call failed with %s", operation, code)
        if code in {"ExpiredToken", "ExpiredTokenException", "AuthFailure", "InvalidClientTokenId", "UnrecognizedClientException", "RequestExpired"}:
            raise error(503, "AWS_CREDENTIALS", auth_message) from None
        if code in {"UnauthorizedOperation", "AccessDenied", "AccessDeniedException"}:
            raise error(503, "AWS_DESCRIBE_FORBIDDEN", describe_access) from None
        raise error(502, "AWS_QUERY_FAILED", "AWS " + operation + " 조회에 실패했습니다. 잠시 후 다시 조회하세요.") from None
    except BotoCoreError as exc:
        logger.warning("AWS %s connection failed with %s", operation, type(exc).__name__)
        raise error(502, "AWS_CONNECTION_FAILED", "관리 백엔드의 AWS API 연결과 리전 설정을 확인하세요.") from None


@app.get("/api/inventory/aws", response_model=AwsInventory)
def aws_inventory(response: Response, stack: StackSelection) -> AwsInventory:
    if mode() != "prod":
        raise error(409, "AWS_INVENTORY_DISABLED", "실제 인벤토리를 조회하려면 백엔드의 MGMT_ENV를 prod로 설정하세요.")
    region, project = aws_scope(stack)
    with aws_read_errors("관리 백엔드의 IAM 역할에 EC2 인벤토리 조회 권한이 필요합니다.", "인벤토리"):
        client = ec2_client(region)
        vpc_id = stack.vpc_id if stack else None
        observed = observe_vpc_inventory(client, project, vpc_id) if stack and not stack.legacy else None
        inventory = query_inventory(client, project, include_gateways=stack is not None,
                                    include_status_checks=True, vpc_id=vpc_id, observed=observed)
    response.headers["Cache-Control"] = "no-store"
    if stack:
        inventory.stack_id = stack.stack_id
        inventory.database_endpoint = stack.database_endpoint
    return inventory


@app.get("/api/traffic/alb", response_model=TrafficSnapshot)
def traffic(response: Response, stack: StackSelection, include_probes: bool = True) -> TrafficSnapshot:
    if mode() != "prod":
        raise error(409, "AWS_TRAFFIC_DISABLED", "운영 ALB 조회는 prod 환경에서 연결됩니다.")
    region, project = aws_scope(stack)
    origin, paths, name = traffic_probe_settings(stack) if include_probes else ("", "", "")
    with aws_read_errors("관리 백엔드의 IAM 역할에 ALB 리스너와 대상 상태 조회 권한이 필요합니다.", "ALB 대상"):
        traffic = traffic_state(region, project, int(monotonic() // 5), origin, paths, name,
                                refresh_topology=stack is not None, ca_file=traffic_probe_ca(stack) if include_probes else None,
                                vpc_id=stack.vpc_id if stack else None)
    response.headers["Cache-Control"] = "no-store"
    return traffic.model_copy(update={"stack_id": stack.stack_id}) if stack else traffic


def traffic_probe_settings(stack: StackConfig | None = None) -> tuple[str, str, str]:
    if stack and not stack.legacy:
        return stack.alb_probe.arguments() if stack.alb_probe else ("", "", "")
    return (os.getenv("MGMT_ALB_PROBE_ORIGIN", ""), os.getenv("MGMT_ALB_PROBE_PATHS", ""),
            os.getenv("MGMT_ALB_PROBE_NAME", ""))


def traffic_probe_ca(stack: StackConfig | None) -> str | None:
    return str(stack.alb_probe.ca_file) if stack and stack.alb_probe and stack.alb_probe.ca_file else None


@app.get("/api/stacks/{stack_id}/example/nginx/{resource:path}")
def nginx_example(stack_id: str, resource: str, request: Request) -> Response:
    # The gateway serves examples from isolated loopback hostnames, separate from the management UI.
    if mode() != "prod" or request.url.hostname != f"{stack_id}.albatross.localhost":
        raise error(404, "EXAMPLE_NOT_FOUND", "예시 페이지를 찾을 수 없습니다.")
    stack = selected_stack(stack_id)
    path = example_path(resource)
    if not stack or not path:
        raise error(404, "EXAMPLE_NOT_FOUND", "예시 페이지를 찾을 수 없습니다.")
    origin, paths, edge_name = traffic_probe_settings(stack)
    if not origin:
        raise error(404, "EXAMPLE_NOT_CONFIGURED", "예시 NGINX 주소를 등록한 뒤 열 수 있습니다.")
    region, project = aws_scope(stack)
    ca_file = traffic_probe_ca(stack)
    slot = int(monotonic() // 5)
    with aws_read_errors("ALB 조회 권한을 확인하세요.", "예시 NGINX"):
        _, edges = traffic_catalog(region, project, slot)
        observed = traffic_state(region, project, slot, origin, paths, edge_name, refresh_topology=True, ca_file=ca_file)
    edge = example_edge(edges, edge_name)
    if not edge or not observed.example_origin:
        raise error(404, "EXAMPLE_NOT_READY", "예시 NGINX를 연결할 ALB가 아직 준비되지 않았습니다.")
    try:
        upstream = read_example_page(edge, observed.example_origin, ca_file, path)
    except (OSError, http.client.HTTPException, ValueError):
        raise error(502, "EXAMPLE_UNAVAILABLE", "예시 NGINX 페이지가 응답하지 않습니다.") from None
    if upstream is None:
        raise error(404, "EXAMPLE_NOT_FOUND", "예시 페이지를 찾을 수 없습니다.")
    body, kind = upstream
    return Response(body, media_type=kind, headers={
        "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                                   "connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'none'",
    })


def verify_pending_incidents(stack: StackConfig | None = None):
    region, project = aws_scope(stack)
    store = incident_store()
    pending = store.awaiting_verification(region, project)
    if not pending:
        return
    observed = traffic_state(region, project, int(monotonic() // 5), *traffic_probe_settings(stack),
                             refresh_topology=stack is not None, ca_file=traffic_probe_ca(stack))
    for incident in pending:
        if incident.vpc_id != observed.vpc_id or incident.dns_ready_at is None:
            continue
        proof = min((probe for probe in observed.probes if (
            probe.outcome == "observed" and probe.status_code == 200 and probe.node_id
            and probe.database_state == "connected" and probe.database_node_id == incident.target_id
            and probe.started_at and probe.finished_at and incident.dns_ready_at <= probe.started_at <= probe.finished_at
        )), key=lambda probe: probe.finished_at, default=None)
        if proof:
            store.record(incident.id, 'app_verified', proof.finished_at, 'ALB · FastAPI', proof.node_id,
                         f'HTTP 200 · {proof.path} · {incident.target_id}', probe_started_at=proof.started_at)


async def observe_recovery():
    while True:
        try:
            registry = load_stack_registry()
            configured = [stack for stack in registry.stacks if stack.alb_probe] if registry else [None]
            results = await asyncio.gather(*(asyncio.to_thread(verify_pending_incidents, stack) for stack in configured),
                                           return_exceptions=True)
            for result in results:
                if isinstance(result, Exception):
                    logger.warning("Incident recovery verification failed with %s", type(result).__name__)
        except StackConfigError as exc:
            logger.warning("Incident recovery stacks unavailable (%s)", type(exc).__name__)
        await asyncio.sleep(5)
