import json
import math
import re
from datetime import UTC, datetime
from ipaddress import IPv4Address

from .inventory import Instance
from .metrics import (
    HISTORY_SECONDS, MAX_HEALTH_AGE_SECONDS, STEP_SECONDS, MetricSeries,
    MetricsSnapshot, Point, ServiceObservation, fresh_metric, query_prometheus,
)
from .prometheus_ssm import UnixQuery

MONITOR_SERVICES = {
    "prometheus": ("Prometheus", 9090),
    "grafana": ("Grafana", 3000),
    "loki": ("Loki", 3100),
}
PROCESS_METRICS = {
    "process_resident_memory_bytes": ("상주 메모리", "bytes"),
    "scrape_samples_scraped": ("수집 표본", "개"),
}


def monitor_endpoints(node: Instance) -> dict[str, str]:
    address = IPv4Address(node.private_ip)
    return {job: f"{address}:{port}" for job, (_, port) in MONITOR_SERVICES.items()}


def monitor_selector(endpoints: dict[str, str]) -> str:
    jobs = json.dumps("|".join(endpoints))
    addresses = json.dumps("|".join(re.escape(address) for address in endpoints.values()))
    return f"job=~{jobs},instance=~{addresses}"


def monitor_service_health(endpoint: UnixQuery, node: Instance) -> list[ServiceObservation]:
    endpoints = monitor_endpoints(node)
    query = fresh_metric(f"up{{{monitor_selector(endpoints)}}}")
    results = query_prometheus(endpoint, "query", "vector", {"query": query, "limit": 20})
    states: dict[str, set[float]] = {}
    for entry in results:
        labels = entry["metric"]
        job = labels.get("job")
        if job in endpoints and endpoints[job] == labels.get("instance"):
            states.setdefault(job, set()).add(float(entry["value"][1]))
    if not states:
        return []
    return [
        ServiceObservation(node_id=node.id, name=name,
                           state="healthy" if states.get(job) == {1} else "unhealthy" if states.get(job) == {0} else "unknown")
        for job, (name, _) in MONITOR_SERVICES.items()
    ]


def monitor_process_metrics(endpoint: UnixQuery, node: Instance) -> MetricsSnapshot:
    endpoints = monitor_endpoints(node)
    end = int(datetime.now(UTC).timestamp())
    start = end - HISTORY_SECONDS
    names = json.dumps("|".join(PROCESS_METRICS))
    query = f'last_over_time({{__name__=~{names},{monitor_selector(endpoints)}}}[{MAX_HEALTH_AGE_SECONDS}s])'
    results = query_prometheus(endpoint, "query_range", "matrix", {
        "query": query, "start": start, "end": end, "step": STEP_SECONDS, "limit": 20,
    })
    readings: dict[tuple[str, str], list[dict]] = {}
    for entry in results:
        labels = entry["metric"]
        job, metric = labels.get("job"), labels.get("__name__")
        if job in endpoints and endpoints[job] == labels.get("instance") and metric in PROCESS_METRICS:
            readings.setdefault((job, metric), []).append(entry)
    series = []
    for (job, metric), entries in sorted(readings.items()):
        if len(entries) != 1:
            continue
        values = {}
        for seconds, raw in entries[0]["values"]:
            value = float(raw)
            if math.isfinite(value) and value >= 0:
                values[round(float(seconds) * 1000)] = value
        points = [Point(at=step * 1000, value=values.get(step * 1000)) for step in range(start, end + 1, STEP_SECONDS)]
        label, unit = PROCESS_METRICS[metric]
        series.append(MetricSeries(id=f"{job}.{metric}", name=f"{MONITOR_SERVICES[job][0]} · {label}",
                                   labels={"job": job, "__name__": metric}, unit=unit,
                                   latest=points[-1].value, points=points, panel="samples"))
    return MetricsSnapshot(collected_at=datetime.fromtimestamp(end, UTC), series=[], process_series=series)
