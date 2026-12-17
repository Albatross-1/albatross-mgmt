"""Read recent page/API requests without returning URLs, identities, or request payloads."""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from pydantic import BaseModel

from .az_monitoring import AzMonitoring, QUERY_ERRORS, query_error
from .inventory import Instance
from .loki_logs import ACCESS_PREFIX, NANOSECONDS, LogStatus, loki_route, query_entries

WINDOW_SECONDS = 300
ZONE_LIMIT = 1000

# Only the example application's page and business routes. An HTTP request is not a unique user action.
PAGE = r'GET /((login|items|admin|signup|settings|recover-password|reset-password)/?)?'
ITEM_ID = r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}'
BUSINESS = (r'(POST /api/v1/(login/access-token|users/signup|items)|GET /api/v1/items'
            r'|(GET|PUT|DELETE) /api/v1/items/' + ITEM_ID + r')/?')
RESULT = r'(\?[^ "\s]*)? HTTP/[0-9.]+" (?P<status>[1-5][0-9]{2})(\s|$)'
REQUESTS = {
    ("web", "nginx.access"): re.compile(ACCESS_PREFIX + PAGE + RESULT),
    ("api", "fastapi.service"): re.compile(ACCESS_PREFIX + BUSINESS + RESULT),
}
# Filter before the Loki limit so frequent checks and static assets cannot crowd out business requests.
# An ALB can also probe a page such as "/" if its health path has been customized.
PROBE_AGENT = re.compile(r' "(ELB-HealthChecker|Amazon-Route53-Health-Check-Service|kube-probe)/[^"]*"(" )?$')
ACTIVITY_FILTER = (" |~ " + json.dumps(ACCESS_PREFIX + "(" + PAGE + "|" + BUSINESS + ")" + RESULT)
                   + " !~ " + json.dumps(PROBE_AGENT.pattern))


class NodeActivity(BaseModel):
    node_id: str
    availability_zone: str | None
    status: LogStatus
    total: int | None = None
    succeeded: int | None = None
    last_request_at: datetime | None = None
    last_status: int | None = None
    truncated: bool = False


class RequestActivity(BaseModel):
    stack_id: str
    vpc_id: str | None
    collected_at: datetime
    window_seconds: int = WINDOW_SECONDS
    nodes: list[NodeActivity]


def no_data(node: Instance, status: LogStatus) -> NodeActivity:
    return NodeActivity(node_id=node.id, availability_zone=node.availability_zone, status=status)


def read_activity(monitoring: AzMonitoring, nodes: list[Instance]) -> RequestActivity:
    now = datetime.now(UTC)
    by_id = {node.id: node for node in nodes if node.role in ("web", "api")}
    groups: dict[str, list[Instance]] = {}
    result: dict[str, NodeActivity] = {}
    for node in by_id.values():
        # A stopped instance can still have traffic earlier in the observation window.
        outside = monitoring.outside_scope(node, require_running=False)
        if outside:
            result[node.id] = no_data(node, outside.status)
        else:
            groups.setdefault(node.availability_zone, []).append(node)

    def read_zone(az: str) -> list[NodeActivity]:
        group = groups[az]
        try:
            state, endpoint = loki_route(monitoring, az, nodes)
            if endpoint is None:
                return [no_data(node, state.status) for node in group]
            rows, limited = query_entries(endpoint, group, monitoring.project, now, pipeline=ACTIVITY_FILTER,
                                          seconds=WINDOW_SECONDS, limit=ZONE_LIMIT)
            # A single truncated zone query can omit earlier events for any node in this AZ.
            counts = {instance.id: NodeActivity(node_id=instance.id, availability_zone=az, status="observed", total=0,
                                         succeeded=0, truncated=limited) for instance in group}
            newest: dict[str, int] = {}
            for row in rows:
                pattern = REQUESTS.get((by_id[row.node_id].role, row.stream))
                if pattern is None or not (match := pattern.match(row.message)) or PROBE_AGENT.search(row.raw):
                    continue
                status = int(match["status"])
                item = counts[row.node_id]
                item.total += 1
                if 200 <= status < 300 or status == 304:
                    item.succeeded += 1
                if row.ns > newest.get(row.node_id, 0):
                    newest[row.node_id] = row.ns
                    seconds, nanos = divmod(row.ns, NANOSECONDS)
                    item.last_request_at = datetime.fromtimestamp(seconds, UTC).replace(microsecond=nanos // 1000)
                    item.last_status = status
            return list(counts.values())
        except QUERY_ERRORS as exc:
            error = query_error(exc)
            return [no_data(node, error.status) for node in group]

    if groups:
        with ThreadPoolExecutor(max_workers=min(len(groups), 4)) as pool:
            for rows in pool.map(read_zone, groups):
                result.update((item.node_id, item) for item in rows)
    return RequestActivity(stack_id=monitoring.routes.stack_id, vpc_id=monitoring.routes.vpc_id,
                           collected_at=now, nodes=[result[node_id] for node_id in by_id])
