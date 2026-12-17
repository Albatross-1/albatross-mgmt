"""Prometheus and Loki endpoints, plus the Nginx recovery observer."""  # 관측 요청의 용도와 사용 조건을 설명한다

import asyncio  # 관측 요청에 필요한 asyncio 모듈을 불러온다
import logging  # 관측 요청에 필요한 logging 모듈을 불러온다
import os  # 관측 요청에 필요한 os 모듈을 불러온다
from datetime import UTC, datetime  # datetime에서 UTC, datetime를 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from typing import Literal  # typing에서 Literal을 가져온다

import psycopg  # 관측 요청에 필요한 psycopg 모듈을 불러온다
from fastapi import APIRouter, HTTPException, Response  # fastapi에서 APIRouter 등 3개 이름을 가져온다

from ..az_monitoring import AzMonitoring  # az_monitoring에서 AzMonitoring을 가져온다
from ..compatibility.standalone import prometheus_scope, service_labels  # compatibility.standalone에서 prometheus_scope, service_labels을 가져온다
from ..core.http import error, mode, no_cache  # core.http에서 error 등 3개 이름을 가져온다
from ..database_settings import database_dsn  # database_settings에서 database_dsn을 가져온다
from ..inventory import Instance  # inventory에서 Instance를 가져온다
from ..loki_logs import NodeLogs, read_node_logs  # loki_logs에서 NodeLogs, read_node_logs을 가져온다
from ..metrics import MetricsSnapshot, ServiceSnapshot, node_metrics, read_metric_display, service_observations  # metrics에서 MetricsSnapshot 등 5개 이름을 가져온다
from ..nginx_recovery import Observation, RecoveryHistory, RecoveryStore, nginx_samples  # nginx_recovery에서 Observation 등 4개 이름을 가져온다
from ..prometheus_ssm import indexed_stacks  # prometheus_ssm에서 indexed_stacks을 가져온다
from ..request_activity import RequestActivity, read_activity  # request_activity에서 RequestActivity, read_activity를 가져온다
from ..stacks import (  # stacks 모듈에서 관측 요청에 필요한 이름을 가져온다
    StackConfig, StackConfigError, StackId, StackSelection, VpcId, load_stack_registry, selected_stack,  # 스택 설정을 관련 항목에 포함한다
)  # 관측 요청의 인수 구성을 마친다
from .az_scope import scoped_az_monitoring  # az_scope에서 scoped_az_monitoring을 가져온다
from .settings import monitoring_directory  # settings에서 monitoring_directory를 가져온다

logger = logging.getLogger(__name__)  # 모듈 이름으로 관측 요청 로그를 구분한다
router = APIRouter()  # 관측 요청 요청을 묶을 라우터를 만든다


def loki_scope(stack_id: StackId, response: Response) -> tuple[AzMonitoring | None, list[Instance]]:  # 관측 요청의 loki_scope 결과를 tuple[AzMonitoring | None, list[ 형식으로 반환한다
    if mode() != "prod":  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
        raise error(404, "SERVICE_LOGS_DISABLED", "운영 로그는 운영 환경에서 제공됩니다.")  # 관측 요청 처리를 중단하고 SERVICE_LOGS_DISABLED 오류를 알린다
    stack = selected_stack(stack_id)  # selected_stack 호출 결과를 스택 값으로 사용한다
    if stack is None or stack.legacy:  # 스택 값이 있는지 확인한다
        raise error(404, "STACK_NOT_FOUND", "등록된 스택을 찾을 수 없습니다.")  # 관측 요청 처리를 중단하고 STACK_NOT_FOUND 오류를 알린다
    directory = monitoring_directory()  # monitoring_directory 호출 결과를 디렉터리 값으로 사용한다
    if not directory:  # 디렉터리 조건이 성립하지 않는 경우를 처리한다
        raise error(503, "LOKI_CONFIG_MISSING", "운영 로그의 AZ 연결이 설정되지 않았습니다.")  # 관측 요청 처리를 중단하고 LOKI_CONFIG_MISSING 오류를 알린다
    no_cache(response)  # 관측 요청에서 no_cache를 호출한다
    return scoped_az_monitoring(directory, stack)  # scoped_az_monitoring 호출 결과를 반환한다


@router.get("/api/stacks/{stack_id}/request-activity", response_model=RequestActivity)  # 관측 요청의 GET 요청을 아래 함수에 연결한다
def request_activity(stack_id: StackId, response: Response) -> RequestActivity:  # 관측 요청에서 request-activity 경로의 GET 요청을 처리한다
    monitor, nodes = loki_scope(stack_id, response)  # monitor, 노드 목록을 결과에서 나누어 받는다
    if monitor is None:  # monitor 값이 있는지 확인한다
        return RequestActivity(stack_id=stack_id, vpc_id=None, collected_at=datetime.now(UTC), nodes=[])  # RequestActivity 호출 결과를 반환한다
    return read_activity(monitor, nodes)  # read_activity 호출 결과를 반환한다


@router.get("/api/stacks/{stack_id}/nodes/{node_id}/logs", response_model=NodeLogs)  # 관측 요청의 GET 요청을 아래 함수에 연결한다
def aws_node_logs(stack_id: StackId, node_id: str, response: Response, include_health: bool = True) -> NodeLogs:  # 관측 요청에서 logs 경로의 GET 요청을 처리한다
    monitor, nodes = loki_scope(stack_id, response)  # monitor, 노드 목록을 결과에서 나누어 받는다
    node = next((item for item in nodes if item.id == node_id), None)  # 노드 값을 결정할 조건을 비교한다
    if monitor is None or node is None:  # monitor 값이 있는지 확인한다
        raise error(404, "LOG_NODE_NOT_FOUND", "선택한 스택의 AWS 인벤토리에서 서버를 찾을 수 없습니다.")  # 관측 요청 처리를 중단하고 LOG_NODE_NOT_FOUND 오류를 알린다
    return read_node_logs(monitor, node, nodes, include_health=include_health)  # read_node_logs 호출 결과를 반환한다


@router.get("/api/metrics/nodes/{node_id}", response_model=MetricsSnapshot)  # 관측 요청의 GET 요청을 아래 함수에 연결한다
def metrics(node_id: str, response: Response, stack: StackSelection,  # 관측 요청에서 node_id 경로의 GET 요청을 처리한다
            view: Literal["full", "overview"] = "full") -> MetricsSnapshot:  # 화면 값을 결정할 조건을 비교한다
    if mode() != "prod":  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
        raise error(409, "METRICS_DISABLED", "운영 지표 API는 prod 환경에서 연결됩니다.")  # 관측 요청 처리를 중단하고 METRICS_DISABLED 오류를 알린다
    no_cache(response)  # 관측 요청에서 no_cache를 호출한다
    directory = monitoring_directory()  # monitoring_directory 호출 결과를 디렉터리 값으로 사용한다
    overview_only = bool(directory) and view == "overview"  # overview_only 값을 결정할 조건을 비교한다
    try:  # 관측 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        display = () if overview_only else read_metric_display(os.getenv("MGMT_METRICS_DISPLAY_FILE", ""))  # 표시를 MGMT_METRICS_DISPLAY_FILE에서 읽는다
    except (OSError, ValueError) as exc:  # 관측 요청에서 OSError, ValueError을 받아 처리한다
        logger.warning("Metric display file ignored due to %s", type(exc).__name__)  # 관측 요청 처리 중 확인한 내용을 로그에 남긴다
        display = ()  # 관측 요청의 표시를 정한다

    if directory:  # 디렉터리 조건에 따라 관측 요청 처리를 나눈다
        monitor, nodes = scoped_az_monitoring(directory, stack)  # monitor, 노드 목록을 결과에서 나누어 받는다
        node = next((item for item in nodes if item.id == node_id), None)  # 노드 값을 결정할 조건을 비교한다
        if monitor is None or node is None:  # monitor 값이 있는지 확인한다
            raise error(404, "METRICS_NODE_NOT_FOUND", "선택한 스택의 AWS 인벤토리에서 서버를 찾을 수 없습니다.")  # 관측 요청 처리를 중단하고 METRICS_NODE_NOT_FOUND 오류를 알린다
        return monitor.node(node, display, stack.network_interface_pattern, overview_only=overview_only)  # node 호출 결과를 반환한다

    url, node_label, project_label, project = prometheus_scope(stack)  # URL, 노드 라벨, 프로젝트 라벨을 결과에서 나누어 받는다
    try:  # 관측 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        snapshot = node_metrics(url, node_label, node_id, project_label, project, display,  # node_metrics 호출 결과를 스냅샷 값으로 사용한다
                                interface_pattern=stack.network_interface_pattern if stack else "eth.*|en.*")  # 조건에 맞춰 interface_pattern을 선택한다
    except (OSError, ValueError, TypeError, LookupError) as exc:  # 관측 요청에서 OSError, ValueError, TypeError을 받아 처리한다
        logger.warning("Prometheus query failed with %s", type(exc).__name__)  # 관측 요청 처리 중 확인한 내용을 로그에 남긴다
        raise error(502, "METRICS_QUERY_FAILED", "Prometheus에서 서버 지표를 불러오지 못했습니다.") from None  # 관측 요청 처리를 중단하고 METRICS_QUERY_FAILED 오류를 알린다

    return snapshot.for_stack(stack.stack_id) if stack else snapshot  # for_stack 호출 결과를 반환한다


@router.get("/api/metrics/service-health", response_model=ServiceSnapshot)  # 관측 요청의 GET 요청을 아래 함수에 연결한다
def service_health(response: Response, stack: StackSelection) -> ServiceSnapshot:  # 관측 요청에서 service-health 경로의 GET 요청을 처리한다
    no_cache(response)  # 관측 요청에서 no_cache를 호출한다
    return read_service_health(stack)  # read_service_health 호출 결과를 반환한다


def read_service_health(stack: StackConfig | None, *, with_sample_time: bool = False) -> ServiceSnapshot:  # 관측 요청에서 서비스 상태 검사를 읽는다
    if mode() != "prod":  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
        raise error(409, "METRICS_DISABLED", "서비스 헬스체크는 prod 환경에서 연결됩니다.")  # 관측 요청 처리를 중단하고 METRICS_DISABLED 오류를 알린다
    directory = monitoring_directory()  # monitoring_directory 호출 결과를 디렉터리 값으로 사용한다
    if directory:  # 디렉터리 조건에 따라 관측 요청 처리를 나눈다
        monitor, nodes = scoped_az_monitoring(directory, stack)  # monitor, 노드 목록을 결과에서 나누어 받는다
        if monitor is None:  # monitor 값이 있는지 확인한다
            return ServiceSnapshot(collected_at=datetime.now(UTC), services=[], stack_id=stack.stack_id,  # ServiceSnapshot 호출 결과를 반환한다
                                   az_status={}, node_status={})  # 관측 요청의 가용 영역 상태를 정한다
        if with_sample_time:  # with_sample_time 조건에 따라 관측 요청 처리를 나눈다
            # Recovery needs dated PostgreSQL samples for both Patroni members.
            nodes = [node for node in nodes if node.role in {"web", "api", "db", "db_standby"}]  # 노드 목록 값을 결정할 조건을 비교한다
        return monitor.services(nodes, with_sample_time=with_sample_time).model_copy(update={"vpc_id": monitor.routes.vpc_id})  # services 호출 결과를 반환한다

    url, node_label, project_label, project = prometheus_scope(stack)  # URL, 노드 라벨, 프로젝트 라벨을 결과에서 나누어 받는다
    metric, service_label = service_labels(node_label, project_label)  # 지표, 서비스 라벨을 결과에서 나누어 받는다
    try:  # 관측 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        snapshot = service_observations(url, node_label, project_label, project, metric, service_label,  # service_observations 호출 결과를 스냅샷 값으로 사용한다
                                        with_sample_time=with_sample_time)  # 관측 요청의 with_sample_time를 정한다
    except (OSError, ValueError, TypeError, LookupError) as exc:  # 관측 요청에서 OSError, ValueError, TypeError을 받아 처리한다
        logger.warning("Prometheus service query failed with %s", type(exc).__name__)  # 관측 요청 처리 중 확인한 내용을 로그에 남긴다
        raise error(502, "HEALTH_QUERY_FAILED", "Prometheus에서 서비스 상태를 불러오지 못했습니다.") from None  # 관측 요청 처리를 중단하고 HEALTH_QUERY_FAILED 오류를 알린다

    return snapshot.model_copy(update={"stack_id": stack.stack_id}) if stack else snapshot  # model_copy 호출 결과를 반환한다


@router.get("/api/metrics/nginx-recovery", response_model=RecoveryHistory)  # 관측 요청의 GET 요청을 아래 함수에 연결한다
def nginx_recovery_history(response: Response, stack: StackSelection, vpc_id: VpcId) -> RecoveryHistory:  # 관측 요청에서 nginx-recovery 경로의 GET 요청을 처리한다
    if mode() != "prod" or stack is None or stack.legacy or (stack.vpc_id and stack.vpc_id != vpc_id):  # 실행 모드 값이 있는지 확인한다
        raise error(404, "NGINX_RECOVERY_SCOPE", "이 스택과 VPC의 Nginx 복구 기록을 조회할 수 없습니다.")  # 관측 요청 처리를 중단하고 NGINX_RECOVERY_SCOPE 오류를 알린다
    no_cache(response)  # 관측 요청에서 no_cache를 호출한다
    try:  # 관측 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        return RecoveryStore(database_dsn()).history(stack.stack_id, vpc_id)  # RecoveryStore 호출 결과를 반환한다
    except (ValueError, psycopg.Error) as exc:  # 관측 요청에서 ValueError, Error을 받아 처리한다
        logger.warning("Nginx recovery history unavailable (%s)", type(exc).__name__)  # 관측 요청 처리 중 확인한 내용을 로그에 남긴다
        raise error(503, "NGINX_RECOVERY_UNAVAILABLE", "Nginx 복구 기록을 불러오지 못했습니다.") from None  # 관측 요청 처리를 중단하고 NGINX_RECOVERY_UNAVAILABLE 오류를 알린다


def collect_nginx_recovery(directory: str, stack: StackConfig):  # 관측 요청에서 Nginx 복구를 수집한다
    monitor, nodes = scoped_az_monitoring(directory, stack)  # monitor, 노드 목록을 결과에서 나누어 받는다
    if monitor is None:  # monitor 값이 있는지 확인한다
        return  # 관측 요청 처리를 여기서 끝낸다
    zones: dict[str, dict[str, Instance]] = {}  # 영역 목록 항목을 모을 빈 공간을 준비한다
    for node in nodes:  # 관측 요청에서 노드를 하나씩 처리한다
        if node.role == "web" and node.availability_zone and monitor.outside_scope(node) is None:  # node.role 값이 있는지 확인한다
            zones.setdefault(node.availability_zone, {})[node.id] = node  # 관측 요청에서 setdefault을 호출한다

    observations = []  # 관측 목록 항목을 모을 빈 공간을 준비한다
    for az, targets in zones.items():  # 관측 요청에서 az, targets을 하나씩 처리한다
        try:  # 관측 요청 작업 중 발생할 예외를 이 범위에서 처리한다
            _, endpoint = monitor.routes.zone(az, monitor_ids=monitor.monitor_ids(az))  # _, 엔드포인트를 결과에서 나누어 받는다
            if endpoint is None:  # 엔드포인트 값이 있는지 확인한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            samples = nginx_samples(endpoint, monitor.node_label, monitor.project_label, monitor.project, az, set(targets))  # nginx_samples 호출 결과를 측정값 목록 값으로 사용한다
            observations.extend(Observation(node_id=node, node_name=targets[node].name or node, sample=sample)  # 관측 목록에 항목을 추가한다
                                for node, sample in samples.items())  # 관측 요청에서 node, sample를 하나씩 처리한다
        except (OSError, ValueError, TypeError, LookupError) as exc:  # 관측 요청에서 OSError, ValueError, TypeError을 받아 처리한다
            logger.warning("Nginx recovery metrics unavailable in %s (%s)", az, type(exc).__name__)  # 관측 요청 처리 중 확인한 내용을 로그에 남긴다
    if observations:  # 관측 목록 조건에 따라 관측 요청 처리를 나눈다
        RecoveryStore(database_dsn()).record(stack.stack_id, monitor.routes.vpc_id, observations)  # 관측 요청에서 RecoveryStore를 호출한다


async def observe_nginx_recovery():  # 관측 요청에서 Nginx 복구를 관측한다
    while True:  # 관측 요청의 반복을 계속할 조건을 확인한다
        try:  # 관측 요청 작업 중 발생할 예외를 이 범위에서 처리한다
            directory = monitoring_directory()  # monitoring_directory 호출 결과를 디렉터리 값으로 사용한다
            registry = load_stack_registry()  # load_stack_registry 호출 결과를 등록 정보 값으로 사용한다
            published = indexed_stacks(Path(directory)) if directory and registry else None  # published 값을 결정할 조건을 비교한다
            if registry and published:  # 등록 정보 조건에 따라 관측 요청 처리를 나눈다
                for stack in registry.stacks:  # 관측 요청에서 스택을 하나씩 처리한다
                    if stack.stack_id not in published:  # 관측 요청의 스택 식별자 조건을 검사한다
                        continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                    try:  # 관측 요청 작업 중 발생할 예외를 이 범위에서 처리한다
                        await asyncio.to_thread(collect_nginx_recovery, directory, stack)  # 관측 요청에서 to_thread를 호출한다
                    except (HTTPException, OSError, ValueError, psycopg.Error) as exc:  # 관측 요청에서 HTTPException, OSError, ValueError을 받아 처리한다
                        logger.warning("Nginx recovery observation unavailable (%s)", type(exc).__name__)  # 관측 요청 처리 중 확인한 내용을 로그에 남긴다
        except StackConfigError as exc:  # 관측 요청에서 StackConfigError을 받아 처리한다
            logger.warning("Nginx recovery stacks unavailable (%s)", type(exc).__name__)  # 관측 요청 처리 중 확인한 내용을 로그에 남긴다
        await asyncio.sleep(5)  # 관측 요청에서 sleep을 호출한다
