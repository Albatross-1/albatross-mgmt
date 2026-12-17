from concurrent.futures import ThreadPoolExecutor  # concurrent.futures에서 ThreadPoolExecutor을 가져온다
from dataclasses import dataclass  # dataclasses에서 dataclass을 가져온다
from datetime import UTC, datetime  # datetime에서 UTC, datetime를 가져온다

from .inventory import Instance  # inventory에서 Instance를 가져온다
from .metrics import MetricDisplay, MetricsSnapshot, ServiceObservation, ServiceSnapshot, local_service_observations, node_metrics  # metrics에서 MetricDisplay 등 6개 이름을 가져온다
from .monitoring_metrics import monitor_process_metrics, monitor_service_health  # monitoring_metrics에서 monitor_process_metrics 등 2개 이름을 가져온다
from .prometheus_ssm import MonitoringStatus, NodeMonitoringStatus, PrometheusRoutes  # prometheus_ssm에서 MonitoringStatus 등 3개 이름을 가져온다

QUERY_ERRORS = (OSError, ValueError, TypeError, LookupError, AttributeError)  # 가용 영역별 모니터링의 조회 오류 목록을 정한다
OBSERVED = MonitoringStatus(status="observed")  # MonitoringStatus 호출 결과를 관측 값으로 사용한다
AWAITING = MonitoringStatus(status="awaiting_samples", reason="no_samples")  # MonitoringStatus 호출 결과를 AWAITING 값으로 사용한다
SCRAPE_FAILED = MonitoringStatus(status="unavailable", reason="scrape_failed")  # MonitoringStatus 호출 결과를 SCRAPE_FAILED 값으로 사용한다


def with_zone(az: str | None, status: MonitoringStatus) -> NodeMonitoringStatus:  # 가용 영역별 모니터링의 with_zone 결과를 NodeMonitoringStatus 형식으로 반환한다
    return NodeMonitoringStatus(availability_zone=az, status=status.status, reason=status.reason)  # NodeMonitoringStatus 호출 결과를 반환한다


def query_error(exc: Exception) -> MonitoringStatus:  # 가용 영역별 모니터링의 query_error 결과를 MonitoringStatus 형식으로 반환한다
    if isinstance(exc, PermissionError):  # 가용 영역별 모니터링 값의 자료형을 검사한다
        return MonitoringStatus(status="permission_denied", reason="access_denied")  # MonitoringStatus 호출 결과를 반환한다
    return MonitoringStatus(status="unavailable", reason="query_failed")  # MonitoringStatus 호출 결과를 반환한다


@dataclass(frozen=True)  # 선언한 필드를 기준으로 데이터 객체의 생성자를 만든다
class AzMonitoring:  # 가용 영역별 모니터링 관련 데이터와 동작을 AzMonitoring 클래스에 모은다
    routes: PrometheusRoutes  # 경로 목록 필드의 자료형을 지정한다
    node_label: str  # 노드 라벨 필드의 자료형을 지정한다
    project_label: str  # 프로젝트 라벨 필드의 자료형을 지정한다
    project: str  # 프로젝트 필드의 자료형을 지정한다
    monitors: dict[str, set[str]] | None = None  # monitors 값이 아직 없음을 나타낸다

    def monitor_ids(self, az: str) -> set[str] | None:  # 가용 영역별 모니터링의 monitor_ids 결과를 set[str] | None 형식으로 반환한다
        return self.monitors.get(self.routes.route_az(az), set()) if self.monitors is not None else None  # get 호출 결과를 반환한다

    def outside_scope(self, node: Instance, *, require_running: bool = True) -> MonitoringStatus | None:  # 가용 영역별 모니터링의 outside_scope 결과를 MonitoringStatus | None 형식으로 반환한다
        az = node.availability_zone  # 가용 영역별 모니터링의 가용 영역을 정한다
        if node.role == "etcd" or (az and not self.routes.monitors_az(az)):  # node.role 값이 비교 기준과 일치하는지 확인한다
            return MonitoringStatus(status="not_monitored", reason="outside_scope")  # MonitoringStatus 호출 결과를 반환한다
        if not az:  # 가용 영역 조건이 성립하지 않는 경우를 처리한다
            return MonitoringStatus(status="unavailable", reason="missing_az")  # MonitoringStatus 호출 결과를 반환한다
        if require_running and node.state != "running":  # require_running 값이 비교 기준과 일치하는지 확인한다
            return MonitoringStatus(status="not_monitored", reason="not_running")  # MonitoringStatus 호출 결과를 반환한다
        return None  # 가용 영역별 모니터링 결과가 없음을 반환한다

    def node(self, node: Instance, display: tuple[MetricDisplay, ...], interface_pattern: str, *,  # 노드, 표시를 받아 가용 영역별 모니터링의 node 작업을 처리한다
             overview_only: bool = False) -> MetricsSnapshot:  # overview_only 값을 결정할 조건을 비교한다
        az = node.availability_zone  # 가용 영역별 모니터링의 가용 영역을 정한다
        status = self.outside_scope(node)  # outside_scope 호출 결과를 상태 값으로 사용한다
        if status is None and az is not None:  # 상태 값이 있는지 확인한다
            status, endpoint = self.routes.zone(  # 상태, 엔드포인트를 결과에서 나누어 받는다
                az, monitor_ids={node.id} if node.role == "monitoring" else self.monitor_ids(az),  # 가용 영역, monitor_ids을 결과에서 나누어 받는다
            )  # node의 인수 구성을 마친다
            if endpoint is not None:  # 엔드포인트 값이 있는지 확인한다
                try:  # 가용 영역별 모니터링 작업 중 발생할 예외를 이 범위에서 처리한다
                    if node.role == "monitoring":  # node.role 값이 비교 기준과 일치하는지 확인한다
                        snapshot = monitor_process_metrics(endpoint, node)  # monitor_process_metrics 호출 결과를 스냅샷 값으로 사용한다
                        snapshot.monitoring = with_zone(az, MonitoringStatus(status="not_monitored", reason="no_host_exporter"))  # with_zone 호출 결과를 snapshot.monitoring 값으로 사용한다
                        return snapshot.for_stack(self.routes.stack_id)  # for_stack 호출 결과를 반환한다
                    snapshot = node_metrics(endpoint, self.node_label, node.id, self.project_label, self.project, display,  # node_metrics 호출 결과를 스냅샷 값으로 사용한다
                                            interface_pattern=interface_pattern, availability_zone=az,  # 가용 영역별 모니터링의 interface_pattern을 정한다
                                            overview_only=overview_only)  # 가용 영역별 모니터링의 overview_only를 정한다
                    if any(metric.latest is not None for metric in snapshot.overview.values()):  # 가용 영역별 모니터링에서 항목 중 하나라도 조건을 만족하는지 확인한다
                        snapshot.monitoring = with_zone(az, OBSERVED)  # with_zone 호출 결과를 snapshot.monitoring 값으로 사용한다
                        return snapshot.for_stack(self.routes.stack_id)  # for_stack 호출 결과를 반환한다
                    rows = local_service_observations(endpoint, self.node_label, self.project_label, self.project, az, {node.id})  # local_service_observations 호출 결과를 조회한 행 값으로 사용한다
                    if any(row.kind == "collector" and row.state == "unhealthy" for row in rows):  # 가용 영역별 모니터링에서 항목 중 하나라도 조건을 만족하는지 확인한다
                        status = SCRAPE_FAILED  # 가용 영역별 모니터링의 상태를 정한다
                except QUERY_ERRORS as exc:  # 가용 영역별 모니터링에서 처리 중 발생한 오류를 받아 처리한다
                    status = query_error(exc)  # query_error 호출 결과를 상태 값으로 사용한다
        return MetricsSnapshot(collected_at=datetime.now(UTC), series=[], stack_id=self.routes.stack_id,  # MetricsSnapshot 호출 결과를 반환한다
                               monitoring=with_zone(az, status or AWAITING))  # 모니터링 값을 결정할 조건을 비교한다

    def services_for_zone(self, az: str, node_ids: set[str], *, with_sample_time: bool = False) -> tuple[MonitoringStatus, list[ServiceObservation]]:  # 가용 영역별 모니터링의 services_for_zone 결과를 tuple[MonitoringStatus, list[Ser 형식으로 반환한다
        status, endpoint = self.routes.zone(az, monitor_ids=self.monitor_ids(az))  # 상태, 엔드포인트를 결과에서 나누어 받는다
        if endpoint is None:  # 엔드포인트 값이 있는지 확인한다
            return status, []  # 가용 영역별 모니터링 처리 결과를 호출부에 반환한다
        if not node_ids:  # 노드 ID 목록 조건이 성립하지 않는 경우를 처리한다
            return AWAITING, []  # 가용 영역별 모니터링 처리 결과를 호출부에 반환한다
        try:  # 가용 영역별 모니터링 작업 중 발생할 예외를 이 범위에서 처리한다
            rows = local_service_observations(endpoint, self.node_label, self.project_label, self.project, az, node_ids,  # local_service_observations 호출 결과를 조회한 행 값으로 사용한다
                                              with_sample_time=with_sample_time)  # 가용 영역별 모니터링의 with_sample_time를 정한다
        except QUERY_ERRORS as exc:  # 가용 영역별 모니터링에서 처리 중 발생한 오류를 받아 처리한다
            return query_error(exc), []  # query_error 호출 결과를 반환한다
        if any(row.state != "unknown" for row in rows):  # 가용 영역별 모니터링에서 항목 중 하나라도 조건을 만족하는지 확인한다
            return OBSERVED, rows  # 가용 영역별 모니터링 처리 결과를 호출부에 반환한다
        return AWAITING, rows  # 가용 영역별 모니터링 처리 결과를 호출부에 반환한다

    def monitor_for_zone(self, node: Instance) -> tuple[MonitoringStatus, list[ServiceObservation]]:  # 가용 영역별 모니터링의 monitor_for_zone 결과를 tuple[MonitoringStatus, list[Ser 형식으로 반환한다
        status, endpoint = self.routes.zone(node.availability_zone, monitor_ids={node.id})  # 상태, 엔드포인트를 결과에서 나누어 받는다
        if endpoint is None:  # 엔드포인트 값이 있는지 확인한다
            return status, []  # 가용 영역별 모니터링 처리 결과를 호출부에 반환한다
        try:  # 가용 영역별 모니터링 작업 중 발생할 예외를 이 범위에서 처리한다
            rows = monitor_service_health(endpoint, node)  # monitor_service_health 호출 결과를 조회한 행 값으로 사용한다
        except QUERY_ERRORS as exc:  # 가용 영역별 모니터링에서 처리 중 발생한 오류를 받아 처리한다
            return query_error(exc), []  # query_error 호출 결과를 반환한다
        return (OBSERVED if any(row.state != "unknown" for row in rows) else AWAITING), rows  # 가용 영역별 모니터링의 조건 충족 여부를 반환한다

    def services(self, instances: list[Instance], *, with_sample_time: bool = False) -> ServiceSnapshot:  # 가용 영역별 모니터링의 services 결과를 ServiceSnapshot 형식으로 반환한다
        zones: dict[str, set[str]] = {}  # 영역 목록 항목을 모을 빈 공간을 준비한다
        az_status: dict[str, MonitoringStatus] = {}  # 가용 영역 상태 항목을 모을 빈 공간을 준비한다
        node_status: dict[str, NodeMonitoringStatus] = {}  # 노드 상태 항목을 모을 빈 공간을 준비한다
        monitors: list[Instance] = []  # monitors 항목을 모을 빈 공간을 준비한다
        for node in instances:  # 가용 영역별 모니터링에서 노드를 하나씩 처리한다
            az = node.availability_zone  # 가용 영역별 모니터링의 가용 영역을 정한다
            outside = self.outside_scope(node)  # outside_scope 호출 결과를 outside 값으로 사용한다
            if outside:  # outside 조건에 따라 가용 영역별 모니터링 처리를 나눈다
                node_status[node.id] = with_zone(az, outside)  # 노드 상태에 키별 값을 기록한다
            if not az or not self.routes.monitors_az(az):  # 가용 영역 조건이 성립하지 않는 경우를 처리한다
                if az:  # 가용 영역 조건에 따라 가용 영역별 모니터링 처리를 나눈다
                    az_status[az] = MonitoringStatus(status="not_monitored", reason="outside_scope")  # 가용 영역 상태에 키별 값을 기록한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            ids = zones.setdefault(az, set())  # setdefault 호출 결과를 ID 목록 값으로 사용한다
            if outside is None:  # outside 값이 있는지 확인한다
                if node.role == "monitoring":  # node.role 값이 비교 기준과 일치하는지 확인한다
                    monitors.append(node)  # monitors에 항목을 추가한다
                else:  # 가용 영역별 모니터링에서 앞 조건에 해당하지 않는 경우를 처리한다
                    ids.add(node.id)  # ID 목록에 항목을 추가한다

        with ThreadPoolExecutor(max_workers=4) as pool:  # 가용 영역별 모니터링 처리 후 자원을 정리할 수 있게 범위를 정한다
            jobs = {az: pool.submit(self.services_for_zone, az, ids, with_sample_time=with_sample_time)  # 가용 영역별 모니터링의 작업 목록을 정한다
                    for az, ids in zones.items()}  # 가용 영역별 모니터링에서 az, ids을 하나씩 처리한다
            monitor_jobs = [(node, pool.submit(self.monitor_for_zone, node)) for node in monitors]  # monitor_jobs 값을 결정할 조건을 비교한다
            services = []  # 서비스 목록 항목을 모을 빈 공간을 준비한다
            for az, job in jobs.items():  # 가용 영역별 모니터링에서 az, job를 하나씩 처리한다
                status, rows = job.result()  # 상태, 조회한 행을 결과에서 나누어 받는다
                az_status[az] = status  # 가용 영역 상태에 키별 값을 기록한다
                services.extend(rows)  # 서비스 목록에 항목을 추가한다
                down = {row.node_id for row in rows if row.kind == "collector" and row.state == "unhealthy"}  # down 값을 결정할 조건을 비교한다
                observed = {row.node_id for row in rows if row.kind == "service" and row.state != "unknown"}  # 관측 값을 결정할 조건을 비교한다
                for node_id in zones[az]:  # 가용 영역별 모니터링에서 노드 ID를 하나씩 처리한다
                    state = SCRAPE_FAILED if node_id in down else OBSERVED if node_id in observed else status  # 상태 값을 결정할 조건을 비교한다
                    if state == OBSERVED and node_id not in observed:  # 상태 값이 비교 기준과 일치하는지 확인한다
                        state = AWAITING  # 가용 영역별 모니터링의 상태를 정한다
                    node_status[node_id] = with_zone(az, state)  # 노드 상태에 키별 값을 기록한다
            for node, job in monitor_jobs:  # 가용 영역별 모니터링에서 node, job를 하나씩 처리한다
                status, rows = job.result()  # 상태, 조회한 행을 결과에서 나누어 받는다
                az = node.availability_zone  # 가용 영역별 모니터링의 가용 영역을 정한다
                node_status[node.id] = with_zone(az, status)  # 노드 상태에 키별 값을 기록한다
                if status == OBSERVED:  # 상태 값이 비교 기준과 일치하는지 확인한다
                    az_status[az] = OBSERVED  # 가용 영역 상태에 키별 값을 기록한다
                services.extend(rows)  # 서비스 목록에 항목을 추가한다
        services.sort(key=lambda row: (row.node_id, row.name, row.kind))  # 가용 영역별 모니터링에서 sort을 호출한다
        return ServiceSnapshot(collected_at=datetime.now(UTC), services=services, stack_id=self.routes.stack_id,  # ServiceSnapshot 호출 결과를 반환한다
                               az_status=az_status, node_status=node_status)  # 가용 영역별 모니터링의 가용 영역 상태를 정한다
