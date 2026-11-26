import logging
import os
import re
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from time import monotonic
from typing import Any, Literal
from urllib.parse import urlsplit

import boto3
import psycopg
from botocore.config import Config
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    NoCredentialsError,
    PartialCredentialsError,
    ProfileNotFound,
    UnauthorizedSSOTokenError,
)
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from .audit_api import router as audit_router
from .audit_runner import AuditUnavailable, vmware_nodes
from .demo_data import DemoDataUnavailable, read_demo_data
from .inventory import AwsInventory, MultipleProjectVpcs, query_inventory
from .metrics import MetricsSnapshot, ServiceSnapshot, node_metrics, read_metric_display, service_observations
from .recovery_status import WATCH_FILENAME, RecoveryStatus, RecoveryWatch, read_recovery_status, read_recovery_watch
from .traffic import Edge, TrafficSnapshot, discover_edges, snapshot
from .vmware import ScrapeTarget, VmwareInventory, inventory_from, scrape_targets

app = FastAPI(title="Albatross Management API")
logger = logging.getLogger(__name__)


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


@app.exception_handler(psycopg.Error)
async def audit_database_error(_: Request, exc: psycopg.Error):
    logger.warning("Audit database request failed with %s", type(exc).__name__)
    return JSONResponse(status_code=503, content={"detail": "점검 데이터베이스 연결과 초기화를 확인하세요."})


app.include_router(audit_router, dependencies=[Depends(require_prod_audits)])


@lru_cache(maxsize=1)
def ec2_client(region: str):
    return boto3.client("ec2", region_name=region, config=Config(
        connect_timeout=3, read_timeout=8, retries={"mode": "standard", "total_max_attempts": 2},
    ))


@lru_cache(maxsize=1)
def elb_client(region: str):
    return boto3.client("elbv2", region_name=region, config=Config(
        connect_timeout=3, read_timeout=8, retries={"mode": "standard", "total_max_attempts": 2},
    ))


@lru_cache(maxsize=4)
def traffic_catalog(region: str, project: str, refresh_slot: int) -> tuple[AwsInventory, list[Edge]]:
    inventory = query_inventory(ec2_client(region), project)
    return inventory, discover_edges(elb_client(region), inventory.vpc.id) if inventory.vpc else []


@lru_cache(maxsize=8)
def traffic_state(region: str, project: str, slot: int, origin: str, paths: str, name: str) -> TrafficSnapshot:
    inventory, edges = traffic_catalog(region, project, slot // 12)
    return snapshot(elb_client(region), inventory, edges, origin, paths, name)


@app.get("/api/health")
def health():
    return {"status": "ok", "environment": mode()}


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
def vmware_inventory(response: Response) -> VmwareInventory:
    if mode() != "prod":
        raise error(409, "VMWARE_INVENTORY_DISABLED", "VMware 운영 인벤토리는 prod 환경에서 연결됩니다.")
    response.headers["Cache-Control"] = "no-store"
    return inventory_from(vmware_nodes())


@app.get("/api/metrics/vmware-targets", response_model=list[ScrapeTarget])
def vmware_targets() -> list[ScrapeTarget]:
    project = os.getenv("MGMT_AWS_PROJECT", "").strip()
    if mode() != "prod" or not project:
        return []
    return scrape_targets(vmware_nodes(), project)

def valid_label(value: str) -> bool:
    return not value.startswith("__") and bool(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value))


def prometheus_scope() -> tuple[str, str, str, str]:
    url = os.getenv("MGMT_PROMETHEUS_URL", "").strip()
    node_label = os.getenv("MGMT_PROMETHEUS_NODE_LABEL", "").strip()
    project_label = os.getenv("MGMT_PROMETHEUS_PROJECT_LABEL", "").strip()
    project = os.getenv("MGMT_AWS_PROJECT", "")
    try:
        endpoint = urlsplit(url)
    except ValueError:
        raise error(503, "METRICS_CONFIG_MISSING", "Prometheus 주소와 노드·프로젝트 라벨을 설정하세요.") from None
    valid_labels = valid_label(node_label) and valid_label(project_label)
    if endpoint.scheme not in {"http", "https"} or not endpoint.netloc or not project.strip() or not valid_labels or node_label == project_label:
        raise error(503, "METRICS_CONFIG_MISSING", "Prometheus 주소와 노드·프로젝트 라벨을 설정하세요.")
    return url, node_label, project_label, project


@app.get("/api/metrics/nodes/{node_id}", response_model=MetricsSnapshot)
def metrics(node_id: str, response: Response) -> MetricsSnapshot:
    if mode() != "prod":
        raise error(409, "METRICS_DISABLED", "운영 지표 API는 prod 환경에서 연결됩니다.")
    url, node_label, project_label, project = prometheus_scope()

    try:
        display = read_metric_display(os.getenv("MGMT_METRICS_DISPLAY_FILE", ""))
    except (OSError, ValueError) as exc:
        logger.warning("Metric display file ignored due to %s", type(exc).__name__)
        display = ()

    try:
        snapshot = node_metrics(url, node_label, node_id, project_label, project, display)
    except (OSError, ValueError, TypeError, LookupError) as exc:
        logger.warning("Prometheus query failed with %s", type(exc).__name__)
        raise error(502, "METRICS_QUERY_FAILED", "Prometheus에서 서버 지표를 불러오지 못했습니다.") from None

    response.headers["Cache-Control"] = "no-store"
    return snapshot


@app.get("/api/metrics/service-health", response_model=ServiceSnapshot)
def service_health(response: Response) -> ServiceSnapshot:
    if mode() != "prod":
        raise error(409, "METRICS_DISABLED", "서비스 헬스체크는 prod 환경에서 연결됩니다.")
    url, node_label, project_label, project = prometheus_scope()
    metric = os.getenv("MGMT_PROMETHEUS_HEALTH_METRIC", "").strip()
    service_label = os.getenv("MGMT_PROMETHEUS_SERVICE_LABEL", "").strip()
    if not re.fullmatch(r"[A-Za-z_:][A-Za-z0-9_:]*", metric) or not valid_label(service_label) or service_label in {node_label, project_label}:
        raise error(503, "HEALTH_CONFIG_MISSING", "Prometheus 서비스 상태 지표와 서비스 라벨을 설정하세요.")
    try:
        snapshot = service_observations(url, node_label, project_label, project, metric, service_label)
    except (OSError, ValueError, TypeError, LookupError) as exc:
        logger.warning("Prometheus service query failed with %s", type(exc).__name__)
        raise error(502, "HEALTH_QUERY_FAILED", "Prometheus에서 서비스 상태를 불러오지 못했습니다.") from None

    response.headers["Cache-Control"] = "no-store"
    return snapshot


def aws_scope() -> tuple[str, str]:
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
    project = os.getenv("MGMT_AWS_PROJECT")
    if not region or not project or not project.strip():
        raise error(503, "AWS_SCOPE_MISSING", "Terraform과 같은 AWS 리전과 MGMT_AWS_PROJECT를 설정하세요.")
    return region, project


@app.get("/api/database/recovery", response_model=RecoveryStatus | None)
def database_recovery(response: Response) -> RecoveryStatus | None:
    if mode() != "prod":
        raise error(409, "RECOVERY_DISABLED", "운영 DB 복구 상태는 prod 환경에서 연결됩니다.")
    region, project = aws_scope()
    response.headers["Cache-Control"] = "no-store"
    location = os.getenv("MGMT_DB_RECOVERY_STATUS_FILE")
    if not location:
        return None
    try:
        status = read_recovery_status(Path(location))
    except (OSError, ValueError):
        raise error(503, "RECOVERY_STATUS_UNAVAILABLE", "DB 복구 실행 기록을 읽지 못했습니다.") from None
    return status if status and (status.region, status.project) == (region, project) else None


@app.get("/api/database/recovery-watch", response_model=RecoveryWatch | None)
def database_recovery_watch(response: Response) -> RecoveryWatch | None:
    if mode() != "prod":
        raise error(409, "RECOVERY_DISABLED", "운영 DB 복구 감시 상태는 prod 환경에서 연결됩니다.")
    region, project = aws_scope()
    response.headers["Cache-Control"] = "no-store"
    location = os.getenv("MGMT_DB_RECOVERY_STATUS_FILE")
    if not location:
        return None
    try:
        watch = read_recovery_watch(Path(location).with_name(WATCH_FILENAME))
    except (OSError, ValueError):
        raise error(503, "RECOVERY_WATCH_UNAVAILABLE", "DB 복구 감시 기록을 읽지 못했습니다.") from None
    return watch if watch and (watch.region, watch.project) == (region, project) else None


@contextmanager
def aws_read_errors(describe_access: str, operation: str):
    auth_message = "관리 백엔드의 AWS 프로필 또는 IAM 역할 인증을 확인하세요."
    try:
        yield
    except MultipleProjectVpcs:
        raise error(409, "AWS_VPC_AMBIGUOUS", "같은 Project 태그를 가진 VPC가 둘 이상 있어 대상을 선택할 수 없습니다.") from None
    except (NoCredentialsError, PartialCredentialsError, ProfileNotFound, UnauthorizedSSOTokenError):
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
def aws_inventory(response: Response) -> AwsInventory:
    if mode() != "prod":
        raise error(409, "AWS_INVENTORY_DISABLED", "실제 인벤토리를 조회하려면 백엔드의 MGMT_ENV를 prod로 설정하세요.")
    region, project = aws_scope()
    with aws_read_errors("관리 백엔드의 IAM 역할에 EC2 인벤토리 조회 권한이 필요합니다.", "인벤토리"):
        inventory = query_inventory(ec2_client(region), project)
    response.headers["Cache-Control"] = "no-store"
    return inventory


@app.get("/api/traffic/alb", response_model=TrafficSnapshot)
def traffic(response: Response) -> TrafficSnapshot:
    if mode() != "prod":
        raise error(409, "AWS_TRAFFIC_DISABLED", "운영 ALB 조회는 prod 환경에서 연결됩니다.")
    region, project = aws_scope()
    origin = os.getenv("MGMT_ALB_PROBE_ORIGIN", "")
    paths = os.getenv("MGMT_ALB_PROBE_PATHS", "")
    name = os.getenv("MGMT_ALB_PROBE_NAME", "")
    with aws_read_errors("관리 백엔드의 IAM 역할에 ALB 리스너와 대상 상태 조회 권한이 필요합니다.", "ALB 대상"):
        traffic = traffic_state(region, project, int(monotonic() // 5), origin, paths, name)
    response.headers["Cache-Control"] = "no-store"
    return traffic
