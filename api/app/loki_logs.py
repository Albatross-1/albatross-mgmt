import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import urlencode

from pydantic import BaseModel, Field

from .az_monitoring import AzMonitoring, QUERY_ERRORS, query_error
from .inventory import Instance
from .prometheus_ssm import MonitoringStatus, UnixQuery
from .service_logs import LogLine, LogSource

LOG_LIMIT = 200
LOOKBACK_SECONDS = 30 * 60
NANOSECONDS = 1_000_000_000
LogStatus = Literal["observed", "preparing", "unavailable", "permission_denied", "not_monitored"]

# Match the request field of Nginx combined and Uvicorn access logs, not referrers or tracebacks.
# These expressions also run in Loki (RE2), before its line limit.
ACCESS_PREFIX = r'^(message=")?(\S+ \S+ \S+ \[[^]]+\] |(INFO:\s+)?\S+ - )"'
SUCCESSFUL_CHECK = re.compile(
    ACCESS_PREFIX + r'(GET|HEAD) /(healthz|nginx_status|api/v1/utils/(health-check|db-readiness))/?'
    r'(\?[^ "\s]*)? HTTP/[0-9.]+" 2[0-9]{2}(\s|$)'
)


class NodeLogs(BaseModel):
    stack_id: str
    node_id: str
    availability_zone: str | None
    source: Literal["loki"] = "loki"
    status: LogStatus
    reason: str | None = None
    collected_at: datetime
    sources: list[LogSource] = Field(default_factory=list)


@dataclass(frozen=True)
class LokiEntry:
    node_id: str
    stream: str
    labels: dict
    ns: int
    raw: str

    @property
    def message(self) -> str:
        # Telegraf wraps its field in literal delimiters. Keep embedded quotes, backslashes and newlines.
        if self.labels.get("collector") == "albatross-telegraf" and self.raw.startswith('message="') and self.raw.endswith('" '):
            return self.raw[len('message="'):-2]
        return self.raw

    def log_line(self) -> LogLine:
        identity = json.dumps(self.labels, sort_keys=True, separators=(",", ":"))
        line_id = hashlib.sha256(json.dumps([identity, self.ns, self.raw], ensure_ascii=False).encode()).hexdigest()
        seconds, fraction = divmod(self.ns, NANOSECONDS)
        timestamp = f'{datetime.fromtimestamp(seconds, UTC):%Y-%m-%dT%H:%M:%S}.{fraction:09}Z'
        return LogLine(id=line_id, timestamp=timestamp, message=self.message[:16384])


def query_entries(endpoint: UnixQuery, nodes: list[Instance], project: str, end: datetime, *,
                  pipeline: str, seconds: int, limit: int) -> tuple[list[LokiEntry], bool]:
    expected = {node.id: node for node in nodes}
    if not expected or len({node.availability_zone for node in nodes}) != 1:
        raise ValueError("Expected nodes from one AZ")
    if len(expected) == 1:
        selector = '{instance_id=' + json.dumps(nodes[0].id) + '}'
    else:
        ids = "|".join(re.escape(node_id) for node_id in sorted(expected))
        selector = '{instance_id=~' + json.dumps(ids) + '}'
    end_ns = int(end.timestamp()) * NANOSECONDS + end.microsecond * 1000
    start_ns = end_ns - seconds * NANOSECONDS
    query = urlencode({"query": selector + pipeline, "start": start_ns, "end": end_ns,
                       "limit": limit, "direction": "backward"})
    response = endpoint.get_json(f"/loki/api/v1/query_range?{query}")
    data = response.get("data") if isinstance(response, dict) and response.get("status") == "success" else None
    if not isinstance(data, dict) or data.get("resultType") != "streams" or not isinstance(data.get("result"), list):
        raise ValueError("Expected Loki log streams")

    rows = []
    received = 0
    for item in data["result"]:
        labels, entries = item["stream"], item["values"]
        received += len(entries)
        if received > limit:
            raise ValueError("Loki response exceeds the query limit")
        # Older shippers may omit AZ or project. Reject explicit mismatches, even on the correct socket.
        node = expected.get(labels.get("instance_id"))
        if (node is None or labels.get("az") not in (None, "", node.availability_zone)
                or labels.get("project") not in (None, "", project)):
            continue
        stream = next((labels[key] for key in ("unit", "service", "job") if labels.get(key)), "Loki")
        if not isinstance(stream, str):
            raise ValueError("Unexpected Loki stream")
        stream = stream[:128]
        for raw_ns, message in entries:
            timestamp_ns = int(raw_ns)
            if not start_ns <= timestamp_ns <= end_ns:
                continue
            if not isinstance(message, str):
                raise ValueError("Unexpected Loki line")
            rows.append(LokiEntry(node.id, stream, labels, timestamp_ns, message))
    return rows, received == limit


def query_node_logs(endpoint: UnixQuery, node: Instance, project: str, end: datetime, *,
                    include_health: bool = True) -> list[LogSource]:
    hide = not include_health and node.role in {"web", "api"}
    pipeline = " !~ " + json.dumps(SUCCESSFUL_CHECK.pattern) if hide else ""
    entries, _ = query_entries(endpoint, [node], project, end, pipeline=pipeline, seconds=LOOKBACK_SECONDS, limit=LOG_LIMIT)
    grouped: dict[str, list[LogLine]] = {}
    for entry in sorted(entries, key=lambda item: item.ns):
        if hide and SUCCESSFUL_CHECK.match(entry.message):
            continue
        grouped.setdefault(entry.stream, []).append(entry.log_line())
    return [
        LogSource(node=node.name or node.id, node_id=node.id, stream=stream, status="ok", lines=lines)
        for stream, lines in sorted(grouped.items())
    ]


def loki_route(monitoring: AzMonitoring, az: str, nodes: list[Instance]) -> tuple[MonitoringStatus, UnixQuery | None]:
    monitor_ids = monitoring.monitor_ids(az)
    if monitor_ids is None:
        monitor_az = monitoring.routes.route_az(az)
        monitor_ids = {item.id for item in nodes if item.availability_zone == monitor_az
                       and item.role == "monitoring" and item.state == "running"}
    return monitoring.routes.zone(az, channel="loki", monitor_ids=monitor_ids)


def read_node_logs(monitoring: AzMonitoring, node: Instance, nodes: list[Instance], *,
                   include_health: bool = True) -> NodeLogs:
    az = node.availability_zone
    now = datetime.now(UTC)
    fields = dict(stack_id=monitoring.routes.stack_id, node_id=node.id, availability_zone=az, collected_at=now)
    outside = monitoring.outside_scope(node, require_running=False)
    if outside is not None:
        return NodeLogs(**fields, status=outside.status, reason=outside.reason)
    state, endpoint = loki_route(monitoring, az, nodes)
    if endpoint is None:
        return NodeLogs(**fields, status=state.status, reason=state.reason)
    try:
        sources = query_node_logs(endpoint, node, monitoring.project, now, include_health=include_health)
    except QUERY_ERRORS as exc:
        error = query_error(exc)
        return NodeLogs(**fields, status=error.status, reason=error.reason)
    return NodeLogs(**fields, status="observed", sources=sources)
