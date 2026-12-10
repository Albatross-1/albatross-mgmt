import re
from pathlib import Path

from ..az_monitoring import AzMonitoring
from ..inventory import Instance
from ..prometheus_ssm import PrometheusRoutes, indexed_stacks
from ..stacks import StackConfig


def bind_monitoring(directory: str, stack: StackConfig, vpc_id: str, nodes: list[Instance],
                    node_label: str, project_label: str, project: str) -> AzMonitoring:
    path = Path(directory)
    published = indexed_stacks(path)
    routes = PrometheusRoutes(path, stack.stack_id, stack.region, vpc_id, published)
    monitors = None
    if stack.vpc_mode:
        monitors = {}
        for node in nodes:
            if node.role == "monitoring" and node.availability_zone and node.state == "running":
                monitors.setdefault(node.availability_zone, set()).add(node.id)
        route = (published or {}).get(stack.stack_id)
        if (isinstance(route, dict) and route.get("vpc_id") == vpc_id and route.get("region") == stack.region
                and isinstance(reported := route.get("project"), str)
                and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}", reported)):
            project = reported
    return AzMonitoring(routes, node_label, project_label, project, monitors)
