import json
import logging
import math
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlencode
from urllib.request import urlopen

from pydantic import BaseModel, Field, TypeAdapter

from .prometheus_ssm import MonitoringStatus, NodeMonitoringStatus, UnixQuery

HISTORY_SECONDS = 900
STEP_SECONDS = 30
MAX_SERIES = 200
MAX_HEALTH_AGE_SECONDS = 45
MetricPanel = Literal["trend", "usage", "samples"]
CheckKind = Literal["service", "collector"]
OverviewKey = Literal["cpu", "memory", "rx", "tx"]
OVERVIEW_UNITS: dict[OverviewKey, str] = {"cpu": "%", "memory": "%", "rx": "B/s", "tx": "B/s"}
OVERVIEW_NAMES = {"cpu": "CPU 사용률", "memory": "메모리 사용률", "rx": "네트워크 수신 속도", "tx": "네트워크 송신 속도"}
PrometheusTarget = str | UnixQuery
logger = logging.getLogger(__name__)


class MetricDisplay(BaseModel):
    match: dict[str, str] = Field(min_length=1)
    name: str
    unit: str | None = None
    panel: MetricPanel | None = None


display_catalog = TypeAdapter(tuple[MetricDisplay, ...])


def read_metric_display(path: str) -> tuple[MetricDisplay, ...]:
    return display_catalog.validate_json(Path(path).read_bytes()) if path else ()


class Point(BaseModel):
    at: int
    value: float | None


class MetricSeries(BaseModel):
    id: str
    name: str
    labels: dict[str, str]
    unit: str | None
    latest: float | None
    points: list[Point]
    panel: MetricPanel | None = None


class OverviewSeries(BaseModel):
    unit: str
    status: Literal["observed", "missing", "unavailable"]
    latest: float | None
    points: list[Point]


class MetricsSnapshot(BaseModel):
    source: str = "prometheus"
    collected_at: datetime
    series: list[MetricSeries]
    limited: bool = False
    stack_id: str | None = None
    overview: dict[OverviewKey, OverviewSeries] = Field(default_factory=dict)
    monitoring: NodeMonitoringStatus | None = None
    process_series: list[MetricSeries] | None = None

    def for_stack(self, stack_id: str) -> "MetricsSnapshot":
        normalized = [MetricSeries(id=f"overview.{key}", name=OVERVIEW_NAMES[key], labels={}, unit=series.unit,
                                   latest=series.latest, points=series.points)
                      for key, series in self.overview.items()]
        return self.model_copy(update={"stack_id": stack_id, "series": [*self.series, *normalized]})


class ServiceObservation(BaseModel):
    node_id: str
    name: str
    state: Literal["healthy", "unhealthy", "unknown"]
    kind: CheckKind = "service"
    # Internal only. A Prometheus instant vector carries the query time, not the scrape time.
    sample_at: float | None = Field(default=None, exclude=True)


class ServiceSnapshot(BaseModel):
    source: Literal["prometheus"] = "prometheus"
    collected_at: datetime
    services: list[ServiceObservation]
    stack_id: str | None = None
    vpc_id: str | None = None
    az_status: dict[str, MonitoringStatus] | None = None
    node_status: dict[str, NodeMonitoringStatus] | None = None


def query_prometheus(
    url: PrometheusTarget, endpoint: str, result_type: str, params: dict[str, str | int],
) -> list[dict]:
    query = urlencode({**params, "timeout": "5s"})
    path = f"/api/v1/{endpoint}?{query}"
    if isinstance(url, UnixQuery):
        payload = url.get_json(path)
    else:
        with urlopen(f"{url.rstrip('/')}{path}", timeout=8) as response:
            payload = json.load(response)
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict) or payload.get("status") != "success" or data.get("resultType") != result_type:
        raise ValueError(f"Expected a Prometheus {result_type}")
    if not isinstance(data.get("result"), list):
        raise ValueError("Expected a Prometheus result list")
    return data["result"]


def fresh_metric(metric: str) -> str:
    return f"({metric} and (time() - timestamp({metric}) <= {MAX_HEALTH_AGE_SECONDS}))"


def local_labels(project_label: str, project: str, az: str) -> str:
    # Team HTTP SD does not add a project label; AWS VPC and SSM scope establish it.
    return f'job="telegraf",az={json.dumps(az)},{project_label}=~{json.dumps(re.escape(project) + "|")}'


def matches_labels(labels: dict, project_label: str, project: str, az: str | None) -> bool:
    if az is None:
        return labels.get(project_label) == project
    return labels.get("az") == az and labels.get("job") == "telegraf" and labels.get(project_label, "") in {"", project}


def node_overview(url: PrometheusTarget, node_label: str, node_id: str, project_label: str, project: str,
                  selector: str, interface_pattern: str, end: int,
                  availability_zone: str | None = None) -> dict[OverviewKey, OverviewSeries]:
    cpu_labels = f'{selector[:-1]},cpu="cpu-total"}}'
    active = f"cpu_usage_active{cpu_labels}"
    idle = f"cpu_usage_idle{cpu_labels}"
    # Arithmetic drops the metric name so history stays on one series if the input changes.
    cpu = f"(0 + {fresh_metric(active)}) or (100 - {fresh_metric(idle)})"
    memory = f"mem_used_percent{selector}"
    network = f'{selector[:-1]},interface=~{json.dumps(interface_pattern)},interface!="lo",interface!=""}}'

    def fresh(metric: str) -> str:
        return f"(time() - timestamp({metric}) <= {MAX_HEALTH_AGE_SECONDS})"

    def network_rate(metric: str) -> str:
        counter = f"{metric}{network}"
        labels = f"{node_label},{project_label}"
        if availability_zone:
            labels += ",az,job"
        by_interface = f"max by ({labels},interface) (rate({counter}[1m]) and {fresh(counter)})"
        return f"sum by ({labels}) ({by_interface})"

    expressions = {"cpu": cpu, "memory": f"{memory} and {fresh(memory)}",
                   "rx": network_rate("net_bytes_recv"), "tx": network_rate("net_bytes_sent")}
    query = " or ".join(f'label_replace(({expr}), "albatross_overview", "{key}", "__name__", ".*")'
                        for key, expr in expressions.items())
    start = end - HISTORY_SECONDS
    by_key: dict[str, list[dict]] = {key: [] for key in expressions}
    unavailable = False
    try:
        results = query_prometheus(url, "query_range", "matrix", {
            "query": query, "start": start, "end": end, "step": STEP_SECONDS, "limit": MAX_SERIES + 1,
        })
        for entry in results:
            labels = entry["metric"]
            key = labels.get("albatross_overview")
            if key in by_key and labels.get(node_label) == node_id and matches_labels(labels, project_label, project, availability_zone):
                by_key[key].append(entry)
    except (OSError, ValueError, TypeError, LookupError) as exc:
        if availability_zone:
            raise
        logger.warning("Prometheus overview query failed with %s", type(exc).__name__)
        unavailable = True

    overview = {}
    for key, unit in OVERVIEW_UNITS.items():
        candidates = by_key[key]
        values = {}
        if not unavailable and len(candidates) == 1:
            for sample_seconds, raw in candidates[0].get("values", []):
                value = float(raw)
                if math.isfinite(value) and value >= 0 and (unit != "%" or value <= 100):
                    values[round(float(sample_seconds) * 1000)] = value
        points = [Point(at=sample_seconds * 1000, value=values.get(sample_seconds * 1000)) for sample_seconds in range(start, end + 1, STEP_SECONDS)]
        latest = points[-1].value
        state = "unavailable" if unavailable or len(candidates) > 1 else "missing" if latest is None else "observed"
        overview[key] = OverviewSeries(unit=unit, status=state, latest=latest, points=points)
    return overview


def node_metrics(
    url: PrometheusTarget, node_label: str, node_id: str, project_label: str, project: str,
    display: tuple[MetricDisplay, ...] = (), *, interface_pattern: str = "eth.*|en.*", availability_zone: str | None = None,
    overview_only: bool = False,
) -> MetricsSnapshot:
    # Quote values as PromQL string literals. Label keys come from validated server configuration.
    node_value = json.dumps(node_id, ensure_ascii=False)
    scope = (local_labels(project_label, project, availability_zone) if availability_zone
             else f"{project_label}={json.dumps(project, ensure_ascii=False)}")
    selector = f"{{{node_label}={node_value},{scope}}}"
    end = int(datetime.now(UTC).timestamp())
    if overview_only:
        overview = node_overview(url, node_label, node_id, project_label, project, selector, interface_pattern, end,
                                 availability_zone)
        return MetricsSnapshot(collected_at=datetime.fromtimestamp(end, UTC), series=[], overview=overview)
    # A range function keeps metric names distinct when raw metrics share labels.
    query = f"last_over_time({selector}[{MAX_HEALTH_AGE_SECONDS}s])" if availability_zone else selector
    results = query_prometheus(url, "query_range", "matrix", {
        "query": query, "start": end - HISTORY_SECONDS, "end": end,
        "step": STEP_SECONDS, "limit": MAX_SERIES + 1,
    })
    snapshots: list[MetricSeries] = []
    for entry in results[:MAX_SERIES]:
        labels = entry["metric"]
        if labels.get(node_label) != node_id or not matches_labels(labels, project_label, project, availability_zone) or not entry.get("values"):
            continue
        name = labels.get("__name__")
        if not name:
            continue
        description = next((item for item in display if all(labels.get(key) == value for key, value in item.match.items())), None)

        points = []
        for seconds, reading in entry["values"]:
            timestamp_ms = round(float(seconds) * 1000)
            if points and timestamp_ms - points[-1].at > STEP_SECONDS * 1000:
                points.append(Point(at=points[-1].at + STEP_SECONDS * 1000, value=None))
            value = float(reading)
            points.append(Point(at=timestamp_ms, value=value if math.isfinite(value) else None))
        last = points[-1]
        latest_max_age = 0 if availability_zone else 2 * STEP_SECONDS
        snapshots.append(MetricSeries(
            id=json.dumps(labels, sort_keys=True, separators=(",", ":")),
            name=labels.get("display_name") or (description.name if description else name),
            labels={key: value for key, value in labels.items() if key not in {node_label, project_label, "display_name", "unit"}},
            unit=labels.get("unit") or (description.unit if description else None),
            latest=last.value if 0 <= end - last.at / 1000 <= latest_max_age else None,
            points=points,
            panel=description.panel if description else None,
        ))

    return MetricsSnapshot(
        collected_at=datetime.fromtimestamp(end, UTC),
        series=sorted(snapshots, key=lambda item: (item.name, item.id)),
        limited=len(results) > MAX_SERIES,
        overview=node_overview(url, node_label, node_id, project_label, project, selector, interface_pattern, end,
                               availability_zone),
    )


def _service_samples(url, selector, vector_query, with_sample_time, **params):
    # A short range selector returns raw samples in the same round trip.
    # Keep the ordinary dashboard on its smaller instant-vector response.
    query = f"{selector}[{MAX_HEALTH_AGE_SECONDS}s]" if with_sample_time else vector_query
    result_type = "matrix" if with_sample_time else "vector"
    rows = query_prometheus(url, "query", result_type, {"query": query, "limit": MAX_SERIES + 1, **params})
    if len(rows) > MAX_SERIES:
        raise ValueError("Too many service checks")
    for row in rows:
        if with_sample_time:
            if not row.get("values"):
                continue
            stamp, value = row["values"][-1]
            if not math.isfinite(stamp) or stamp <= 0:
                continue
        else:
            stamp, value = None, row["value"][1]
        yield row["metric"], float(value), stamp


def service_observations(
    url: str, node_label: str, project_label: str, project: str, metric: str, service_label: str,
    *, with_sample_time: bool = False,
) -> ServiceSnapshot:
    collected_at = datetime.now(UTC)
    project_value = json.dumps(project, ensure_ascii=False)
    selector = f'{metric}{{{project_label}={project_value},{node_label}!="",{service_label}!=""}}'
    query = f"{selector} and (time() - timestamp({selector}) <= {MAX_HEALTH_AGE_SECONDS})"
    readings: dict[tuple[str, str, CheckKind], set[float]] = {}
    stamps = {}
    for labels, value, stamp in _service_samples(url, selector, query, with_sample_time,
                                                  time=int(collected_at.timestamp())):
        node_id, name = labels.get(node_label), labels.get(service_label)
        if labels.get(project_label) != project or labels.get("__name__") != metric or not node_id or not name:
            continue
        kind: CheckKind = "collector" if labels.get("check_kind") == "collector" else "service"
        key = (node_id, name, kind)
        if with_sample_time:
            # Ambiguous series must not qualify as two consecutive scrapes.
            stamps[key] = stamp if key not in readings else None
        readings.setdefault(key, set()).add(value)

    services = [
        ServiceObservation(
            node_id=node_id, name=name,
            state="unhealthy" if 0 in values else "healthy" if values == {1} else "unknown",
            kind=kind, sample_at=stamps.get((node_id, name, kind)),
        )
        for (node_id, name, kind), values in sorted(readings.items())
    ]
    return ServiceSnapshot(collected_at=collected_at, services=services)


def local_service_observations(
    endpoint: UnixQuery, node_label: str, project_label: str, project: str, az: str, node_ids: set[str],
    *, with_sample_time: bool = False,
) -> list[ServiceObservation]:
    nodes = "|".join(re.escape(node_id) for node_id in sorted(node_ids))
    selector = f'{{{node_label}=~{json.dumps(nodes)},{local_labels(project_label, project, az)}}}'
    query = f"{fresh_metric('up' + selector)} or {fresh_metric('service_health' + selector)}"
    raw = '{__name__=~"up|service_health",' + selector[1:]
    readings: dict[tuple[str, str, CheckKind], set[float]] = {}
    stamps = {}
    for labels, value, stamp in _service_samples(endpoint, raw, query, with_sample_time):
        node_id = labels.get(node_label)
        if node_id not in node_ids or not matches_labels(labels, project_label, project, az):
            continue
        metric_name = labels.get("__name__")
        if metric_name == "up":
            name, kind = "Telegraf", "collector"
        elif metric_name == "service_health" and labels.get("service"):
            name, kind = labels["service"], "service"
        else:
            continue
        key = (node_id, name, kind)
        if with_sample_time:
            # Ambiguous series must not qualify as two consecutive scrapes.
            stamps[key] = stamp if key not in readings else None
        readings.setdefault(key, set()).add(value)

    services = [
        ServiceObservation(node_id=node, name=name, kind=kind, sample_at=stamps.get((node, name, kind)),
                           state="healthy" if readings == {1} else "unhealthy" if readings == {0} else "unknown")
        for (node, name, kind), readings in sorted(readings.items())
    ]
    healthy_collectors = {row.node_id for row in services if row.kind == "collector" and row.state == "healthy"}
    return [row for row in services if row.kind == "collector" or row.node_id in healthy_collectors]
