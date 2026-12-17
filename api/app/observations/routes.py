"""Prometheus and Loki endpoints, plus the Nginx recovery observer."""

import asyncio
import logging
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import psycopg
from fastapi import APIRouter, HTTPException, Response

from ..az_monitoring import AzMonitoring
from ..compatibility.standalone import prometheus_scope, service_labels
from ..core.http import error, mode, no_cache
from ..database_settings import database_dsn
from ..inventory import Instance
from ..loki_logs import NodeLogs, read_node_logs
from ..metrics import MetricsSnapshot, ServiceSnapshot, node_metrics, read_metric_display, service_observations
from ..nginx_recovery import Observation, RecoveryHistory, RecoveryStore, nginx_samples
from ..prometheus_ssm import indexed_stacks
from ..request_activity import RequestActivity, read_activity
from ..stacks import (
    StackConfig, StackConfigError, StackId, StackSelection, VpcId, load_stack_registry, selected_stack,
)
from .az_scope import scoped_az_monitoring
from .settings import monitoring_directory

logger = logging.getLogger(__name__)
router = APIRouter()


def loki_scope(stack_id: StackId, response: Response) -> tuple[AzMonitoring | None, list[Instance]]:
    if mode() != "prod":
        raise error(404, "SERVICE_LOGS_DISABLED", "운영 로그는 운영 환경에서 제공됩니다.")
    stack = selected_stack(stack_id)
    if stack is None or stack.legacy:
        raise error(404, "STACK_NOT_FOUND", "등록된 스택을 찾을 수 없습니다.")
    directory = monitoring_directory()
    if not directory:
        raise error(503, "LOKI_CONFIG_MISSING", "운영 로그의 AZ 연결이 설정되지 않았습니다.")
    no_cache(response)
    return scoped_az_monitoring(directory, stack)


@router.get("/api/stacks/{stack_id}/request-activity", response_model=RequestActivity)
def request_activity(stack_id: StackId, response: Response) -> RequestActivity:
    monitor, nodes = loki_scope(stack_id, response)
    if monitor is None:
        return RequestActivity(stack_id=stack_id, vpc_id=None, collected_at=datetime.now(UTC), nodes=[])
    return read_activity(monitor, nodes)


@router.get("/api/stacks/{stack_id}/nodes/{node_id}/logs", response_model=NodeLogs)
def aws_node_logs(stack_id: StackId, node_id: str, response: Response, include_health: bool = True) -> NodeLogs:
    monitor, nodes = loki_scope(stack_id, response)
    node = next((item for item in nodes if item.id == node_id), None)
    if monitor is None or node is None:
        raise error(404, "LOG_NODE_NOT_FOUND", "선택한 스택의 AWS 인벤토리에서 서버를 찾을 수 없습니다.")
    return read_node_logs(monitor, node, nodes, include_health=include_health)


@router.get("/api/metrics/nodes/{node_id}", response_model=MetricsSnapshot)
def metrics(node_id: str, response: Response, stack: StackSelection,
            view: Literal["full", "overview"] = "full") -> MetricsSnapshot:
    if mode() != "prod":
        raise error(409, "METRICS_DISABLED", "운영 지표 API는 prod 환경에서 연결됩니다.")
    no_cache(response)
    directory = monitoring_directory()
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


@router.get("/api/metrics/service-health", response_model=ServiceSnapshot)
def service_health(response: Response, stack: StackSelection) -> ServiceSnapshot:
    no_cache(response)
    return read_service_health(stack)


def read_service_health(stack: StackConfig | None, *, with_sample_time: bool = False) -> ServiceSnapshot:
    if mode() != "prod":
        raise error(409, "METRICS_DISABLED", "서비스 헬스체크는 prod 환경에서 연결됩니다.")
    directory = monitoring_directory()
    if directory:
        monitor, nodes = scoped_az_monitoring(directory, stack)
        if monitor is None:
            return ServiceSnapshot(collected_at=datetime.now(UTC), services=[], stack_id=stack.stack_id,
                                   az_status={}, node_status={})
        if with_sample_time:
            # Recovery needs dated PostgreSQL samples for both Patroni members.
            nodes = [node for node in nodes if node.role in {"web", "api", "db", "db_standby"}]
        return monitor.services(nodes, with_sample_time=with_sample_time).model_copy(update={"vpc_id": monitor.routes.vpc_id})

    url, node_label, project_label, project = prometheus_scope(stack)
    metric, service_label = service_labels(node_label, project_label)
    try:
        snapshot = service_observations(url, node_label, project_label, project, metric, service_label,
                                        with_sample_time=with_sample_time)
    except (OSError, ValueError, TypeError, LookupError) as exc:
        logger.warning("Prometheus service query failed with %s", type(exc).__name__)
        raise error(502, "HEALTH_QUERY_FAILED", "Prometheus에서 서비스 상태를 불러오지 못했습니다.") from None

    return snapshot.model_copy(update={"stack_id": stack.stack_id}) if stack else snapshot


@router.get("/api/metrics/nginx-recovery", response_model=RecoveryHistory)
def nginx_recovery_history(response: Response, stack: StackSelection, vpc_id: VpcId) -> RecoveryHistory:
    if mode() != "prod" or stack is None or stack.legacy or (stack.vpc_id and stack.vpc_id != vpc_id):
        raise error(404, "NGINX_RECOVERY_SCOPE", "이 스택과 VPC의 Nginx 복구 기록을 조회할 수 없습니다.")
    no_cache(response)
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
            directory = monitoring_directory()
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
