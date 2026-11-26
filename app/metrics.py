import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlencode
from urllib.request import urlopen

from pydantic import BaseModel, Field, TypeAdapter

HISTORY_SECONDS = 900
STEP_SECONDS = 30
MAX_SERIES = 200
MAX_HEALTH_AGE_SECONDS = 45
MetricPanel = Literal["trend", "usage", "samples"]
CheckKind = Literal["service", "collector"]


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


class MetricsSnapshot(BaseModel):
    source: str = "prometheus"
    collected_at: datetime
    series: list[MetricSeries]
    limited: bool = False


class ServiceObservation(BaseModel):
    node_id: str
    name: str
    state: Literal["healthy", "unhealthy", "unknown"]
    kind: CheckKind = "service"


class ServiceSnapshot(BaseModel):
    source: Literal["prometheus"] = "prometheus"
    collected_at: datetime
    services: list[ServiceObservation]


def query_prometheus(
    url: str, endpoint: str, result_type: str, params: dict[str, str | int],
) -> list[dict]:
    query = urlencode({**params, "timeout": "5s"})
    with urlopen(f"{url.rstrip('/')}/api/v1/{endpoint}?{query}", timeout=8) as response:
        payload = json.load(response)
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict) or payload.get("status") != "success" or data.get("resultType") != result_type:
        raise ValueError(f"Expected a Prometheus {result_type}")
    if not isinstance(data.get("result"), list):
        raise ValueError("Expected a Prometheus result list")
    return data["result"]


def node_metrics(
    url: str, node_label: str, node_id: str, project_label: str, project: str,
    display: tuple[MetricDisplay, ...] = (),
) -> MetricsSnapshot:
    # Quote values as PromQL string literals. Label keys come from validated server configuration.
    node_value = json.dumps(node_id, ensure_ascii=False)
    project_value = json.dumps(project, ensure_ascii=False)
    selector = f"{{{node_label}={node_value},{project_label}={project_value}}}"
    end = int(datetime.now(UTC).timestamp())
    results = query_prometheus(url, "query_range", "matrix", {
        "query": selector, "start": end - HISTORY_SECONDS, "end": end,
        "step": STEP_SECONDS, "limit": MAX_SERIES + 1,
    })
    snapshots: list[MetricSeries] = []
    for entry in results[:MAX_SERIES]:
        labels = entry["metric"]
        if labels.get(node_label) != node_id or labels.get(project_label) != project or not entry.get("values"):
            continue
        name = labels.get("__name__")
        if not name:
            continue
        description = next((item for item in display if all(labels.get(key) == value for key, value in item.match.items())), None)

        points = []
        for seconds, reading in entry["values"]:
            at = round(float(seconds) * 1000)
            if points and at - points[-1].at > STEP_SECONDS * 1000:
                points.append(Point(at=points[-1].at + STEP_SECONDS * 1000, value=None))
            value = float(reading)
            points.append(Point(at=at, value=value if math.isfinite(value) else None))
        last = points[-1]
        snapshots.append(MetricSeries(
            id=json.dumps(labels, sort_keys=True, separators=(",", ":")),
            name=labels.get("display_name") or (description.name if description else name),
            labels={key: value for key, value in labels.items() if key not in {node_label, project_label, "display_name", "unit"}},
            unit=labels.get("unit") or (description.unit if description else None),
            latest=last.value if end - last.at / 1000 <= 2 * STEP_SECONDS else None,
            points=points,
            panel=description.panel if description else None,
        ))

    return MetricsSnapshot(
        collected_at=datetime.fromtimestamp(end, UTC),
        series=sorted(snapshots, key=lambda item: (item.name, item.id)),
        limited=len(results) > MAX_SERIES,
    )


def service_observations(
    url: str, node_label: str, project_label: str, project: str, metric: str, service_label: str,
) -> ServiceSnapshot:
    collected_at = datetime.now(UTC)
    project_value = json.dumps(project, ensure_ascii=False)
    selector = f'{metric}{{{project_label}={project_value},{node_label}!="",{service_label}!=""}}'
    query = f"{selector} and (time() - timestamp({selector}) <= {MAX_HEALTH_AGE_SECONDS})"
    results = query_prometheus(url, "query", "vector", {
        "query": query, "time": int(collected_at.timestamp()), "limit": MAX_SERIES + 1,
    })
    if len(results) > MAX_SERIES:
        raise ValueError("Too many service checks in this project")
    readings: dict[tuple[str, str, CheckKind], set[float]] = {}
    for entry in results:
        labels = entry["metric"]
        node_id, name = labels.get(node_label), labels.get(service_label)
        if labels.get(project_label) != project or labels.get("__name__") != metric or not node_id or not name:
            continue
        kind: CheckKind = "collector" if labels.get("check_kind") == "collector" else "service"
        readings.setdefault((node_id, name, kind), set()).add(float(entry["value"][1]))

    services = [
        ServiceObservation(
            node_id=node_id, name=name,
            state="unhealthy" if 0 in values else "healthy" if values == {1} else "unknown",
            kind=kind,
        )
        for (node_id, name, kind), values in sorted(readings.items())
    ]
    return ServiceSnapshot(collected_at=collected_at, services=services)
