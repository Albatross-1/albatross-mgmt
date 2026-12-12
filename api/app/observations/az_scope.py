import re
from pathlib import Path

from ..aws_clients import aws_client
from ..az_monitoring import AzMonitoring
from ..core.aws_errors import aws_read_errors
from ..core.http import error
from ..inventory import Instance
from ..prometheus_ssm import PrometheusRoutes, indexed_stacks
from ..stacks import StackConfig
from .aws_inventory import observe_vpc_inventory
from .settings import prometheus_labels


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


def monitoring_inventory(client, project: str, vpc_id: str | None = None) -> tuple[str | None, list[Instance]]:
    observed = observe_vpc_inventory(client, project, vpc_id)
    return (observed.vpc.id, list(observed.instances)) if observed.vpc else (None, [])


def scoped_az_monitoring(directory: str, stack: StackConfig | None) -> tuple[AzMonitoring | None, list[Instance]]:
    if stack is None or stack.legacy:
        raise error(503, "METRICS_CONFIG_MISSING", "AZ 지표를 조회할 등록 스택이 필요합니다.")
    node_label, project_label, project = prometheus_labels(stack)
    if {node_label, project_label} & {"az", "job"}:
        raise error(503, "METRICS_CONFIG_MISSING", "AZ 지표의 노드·프로젝트 라벨이 수집기 라벨과 중복됩니다.")
    with aws_read_errors("관리 백엔드의 IAM 역할에 EC2 인벤토리 조회 권한이 필요합니다.", "지표 대상 인벤토리"):
        vpc_id, nodes = monitoring_inventory(aws_client("ec2", stack.region), project, stack.vpc_id)
    if vpc_id is None:
        return None, []
    monitor = bind_monitoring(directory, stack, vpc_id, nodes, node_label, project_label, project)
    return monitor, nodes
