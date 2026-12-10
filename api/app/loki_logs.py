import hashlib
import json
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import urlencode

from pydantic import BaseModel, Field

from .az_monitoring import AzMonitoring, QUERY_ERRORS, query_error
from .inventory import Instance
from .prometheus_ssm import UnixQuery
from .service_logs import LogLine, LogSource

LOG_LIMIT = 200
LOOKBACK_SECONDS = 30 * 60
NANOSECONDS = 1_000_000_000


class NodeLogs(BaseModel):
    stack_id: str
    node_id: str
    availability_zone: str | None
    source: Literal["loki"] = "loki"
    status: Literal["observed", "preparing", "unavailable", "permission_denied", "not_monitored"]
    reason: str | None = None
    collected_at: datetime
    sources: list[LogSource] = Field(default_factory=list)


def query_node_logs(endpoint: UnixQuery, node: Instance, project: str, end: datetime) -> list[LogSource]:
    node_label = json.dumps(node.id)
    selector = f'{{instance_id={node_label}}}'
    end_ns = int(end.timestamp() * NANOSECONDS)
    query = urlencode({"query": selector, "start": end_ns - LOOKBACK_SECONDS * NANOSECONDS,
                       "end": end_ns, "limit": LOG_LIMIT, "direction": "backward"})
    response = endpoint.get_json(f"/loki/api/v1/query_range?{query}")
    data = response.get("data") if isinstance(response, dict) and response.get("status") == "success" else None
    if not isinstance(data, dict) or data.get("resultType") != "streams" or not isinstance(data.get("result"), list):
        raise ValueError("Expected Loki log streams")

    # A deployment may omit AZ or Project on a stream. The SSM route and EC2 ID still pin its source.
    # Reject conflicting metadata if the shipper includes it.
    grouped: dict[str, list[tuple[int, LogLine]]] = {}
    accepted = 0
    for item in data["result"]:
        labels, entries = item["stream"], item["values"]
        if (labels.get("instance_id") != node.id
                or labels.get("az") not in (None, "", node.availability_zone)
                or labels.get("project") not in (None, "", project)):
            continue
        stream = next((labels[key] for key in ("unit", "service", "job") if labels.get(key)), "Loki")[:128]
        identity = json.dumps(labels, sort_keys=True, separators=(",", ":"))
        for raw_ns, message in entries:
            ns = int(raw_ns)
            if not end_ns - LOOKBACK_SECONDS * NANOSECONDS <= ns <= end_ns:
                continue
            if not isinstance(message, str):
                raise ValueError("Unexpected Loki line")
            accepted += 1
            if accepted > LOG_LIMIT:
                raise ValueError("Loki response exceeds the query limit")
            seconds, fraction = divmod(ns, NANOSECONDS)
            timestamp = f'{datetime.fromtimestamp(seconds, UTC):%Y-%m-%dT%H:%M:%S}.{fraction:09}Z'
            line_id = hashlib.sha256(json.dumps([identity, ns, message], ensure_ascii=False).encode()).hexdigest()
            # Telegraf's Loki output wraps our one field with literal delimiters.
            # The content between them can itself contain quotes, backslashes and newlines.
            if labels.get("collector") == "albatross-telegraf" and message.startswith('message="') and message.endswith('" '):
                message = message[len('message="'):-2]
            grouped.setdefault(stream, []).append((ns, LogLine(id=line_id, timestamp=timestamp, message=message[:16384])))
    return [
        LogSource(node=node.name or node.id, node_id=node.id, stream=stream, status="ok",
                  lines=[line for _, line in sorted(entries, key=lambda item: item[0])])
        for stream, entries in sorted(grouped.items())
    ]


def read_node_logs(monitoring: AzMonitoring, node: Instance, nodes: list[Instance]) -> NodeLogs:
    az = node.availability_zone
    now = datetime.now(UTC)
    fields = dict(stack_id=monitoring.routes.stack_id, node_id=node.id, availability_zone=az, collected_at=now)
    outside = monitoring.outside_scope(node, require_running=False)
    if outside is not None:
        return NodeLogs(**fields, status=outside.status, reason=outside.reason)
    monitor_ids = monitoring.monitor_ids(az)
    if monitor_ids is None:
        monitor_ids = {item.id for item in nodes if item.availability_zone == az
                       and item.role == "monitoring" and item.state == "running"}
    state, endpoint = monitoring.routes.zone(az, channel="loki", monitor_ids=monitor_ids)
    if endpoint is None:
        return NodeLogs(**fields, status=state.status, reason=state.reason)
    try:
        sources = query_node_logs(endpoint, node, monitoring.project, now)
    except QUERY_ERRORS as exc:
        error = query_error(exc)
        return NodeLogs(**fields, status=error.status, reason=error.reason)
    return NodeLogs(**fields, status="observed", sources=sources)
