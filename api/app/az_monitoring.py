from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime

from .inventory import Instance
from .metrics import MetricDisplay, MetricsSnapshot, ServiceObservation, ServiceSnapshot, local_service_observations, node_metrics
from .prometheus_ssm import MonitoringStatus, NodeMonitoringStatus, PrometheusPermissionDenied, PrometheusRoutes

QUERY_ERRORS = (OSError, ValueError, TypeError, LookupError, AttributeError)
OBSERVED = MonitoringStatus(status="observed")
AWAITING = MonitoringStatus(status="awaiting_samples", reason="no_samples")
SCRAPE_FAILED = MonitoringStatus(status="unavailable", reason="scrape_failed")


def with_zone(az: str | None, status: MonitoringStatus) -> NodeMonitoringStatus:
    return NodeMonitoringStatus(availability_zone=az, status=status.status, reason=status.reason)


def query_error(exc: Exception) -> MonitoringStatus:
    if isinstance(exc, (PermissionError, PrometheusPermissionDenied)):
        return MonitoringStatus(status="permission_denied", reason="access_denied")
    return MonitoringStatus(status="unavailable", reason="query_failed")


@dataclass(frozen=True)
class AzMonitoring:
    routes: PrometheusRoutes
    node_label: str
    project_label: str
    project: str

    def outside_scope(self, node: Instance) -> MonitoringStatus | None:
        az = node.availability_zone
        if node.role == "etcd" or (az and az not in {self.routes.region + "a", self.routes.region + "c"}):
            return MonitoringStatus(status="not_monitored", reason="outside_scope")
        if not az:
            return MonitoringStatus(status="unavailable", reason="missing_az")
        if node.state != "running":
            return MonitoringStatus(status="not_monitored", reason="not_running")
        return None

    def node(self, node: Instance, display: tuple[MetricDisplay, ...], interface_pattern: str) -> MetricsSnapshot:
        az = node.availability_zone
        status = self.outside_scope(node)
        if status is None and az is not None:
            status, endpoint = self.routes.zone(az)
            if endpoint is not None:
                try:
                    snapshot = node_metrics(endpoint, self.node_label, node.id, self.project_label, self.project, display,
                                            interface_pattern=interface_pattern, availability_zone=az)
                    if any(metric.latest is not None for metric in snapshot.overview.values()):
                        snapshot.monitoring = with_zone(az, OBSERVED)
                        return snapshot.for_stack(self.routes.stack_id)
                    rows = local_service_observations(endpoint, self.node_label, self.project_label, self.project, az, {node.id})
                    if any(row.kind == "collector" and row.state == "unhealthy" for row in rows):
                        status = SCRAPE_FAILED
                except QUERY_ERRORS as exc:
                    status = query_error(exc)
        return MetricsSnapshot(collected_at=datetime.now(UTC), series=[], stack_id=self.routes.stack_id,
                               monitoring=with_zone(az, status or AWAITING))

    def services_for_zone(self, az: str, node_ids: set[str]) -> tuple[MonitoringStatus, list[ServiceObservation]]:
        status, endpoint = self.routes.zone(az)
        if endpoint is None:
            return status, []
        if not node_ids:
            return AWAITING, []
        try:
            rows = local_service_observations(endpoint, self.node_label, self.project_label, self.project, az, node_ids)
        except QUERY_ERRORS as exc:
            return query_error(exc), []
        if any(row.state != "unknown" for row in rows):
            return OBSERVED, rows
        return AWAITING, rows

    def services(self, instances: list[Instance]) -> ServiceSnapshot:
        zones: dict[str, set[str]] = {}
        az_status: dict[str, MonitoringStatus] = {}
        node_status: dict[str, NodeMonitoringStatus] = {}
        for node in instances:
            az = node.availability_zone
            outside = self.outside_scope(node)
            if outside:
                node_status[node.id] = with_zone(az, outside)
            if az not in {self.routes.region + "a", self.routes.region + "c"}:
                if az:
                    az_status[az] = MonitoringStatus(status="not_monitored", reason="outside_scope")
                continue
            ids = zones.setdefault(az, set())
            if outside is None:
                ids.add(node.id)

        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = {az: pool.submit(self.services_for_zone, az, ids) for az, ids in zones.items()}
            services = []
            for az, job in jobs.items():
                status, rows = job.result()
                az_status[az] = status
                services.extend(rows)
                down = {row.node_id for row in rows if row.kind == "collector" and row.state == "unhealthy"}
                observed = {row.node_id for row in rows if row.kind == "service" and row.state != "unknown"}
                for node_id in zones[az]:
                    state = SCRAPE_FAILED if node_id in down else OBSERVED if node_id in observed else status
                    if state == OBSERVED and node_id not in observed:
                        state = AWAITING
                    node_status[node_id] = with_zone(az, state)
        services.sort(key=lambda row: (row.node_id, row.name, row.kind))
        return ServiceSnapshot(collected_at=datetime.now(UTC), services=services, stack_id=self.routes.stack_id,
                               az_status=az_status, node_status=node_status)
