import re  # 가용 영역에 필요한 re 모듈을 불러온다
from pathlib import Path  # pathlib에서 Path을 가져온다

from ..aws_clients import aws_client  # aws_clients에서 aws_client을 가져온다
from ..az_monitoring import AzMonitoring  # az_monitoring에서 AzMonitoring을 가져온다
from ..core.aws_errors import aws_read_errors  # core.aws_errors에서 aws_read_errors을 가져온다
from ..core.http import error  # core.http에서 error을 가져온다
from ..inventory import Instance  # inventory에서 Instance를 가져온다
from ..prometheus_ssm import PrometheusRoutes, indexed_stacks  # prometheus_ssm에서 PrometheusRoutes, indexed_stacks을 가져온다
from ..stacks import StackConfig  # stacks에서 StackConfig을 가져온다
from .aws_inventory import observe_vpc_inventory  # aws_inventory에서 observe_vpc_inventory를 가져온다
from .settings import prometheus_labels  # settings에서 prometheus_labels을 가져온다


def bind_monitoring(directory: str, stack: StackConfig, vpc_id: str, nodes: list[Instance],  # 가용 영역에서 모니터링을 연결한다
                    node_label: str, project_label: str, project: str) -> AzMonitoring:  # 노드 라벨 필드의 자료형을 지정한다
    path = Path(directory)  # Path 호출 결과를 경로 값으로 사용한다
    published = indexed_stacks(path)  # indexed_stacks 호출 결과를 published 값으로 사용한다
    routes = PrometheusRoutes(path, stack.stack_id, stack.region, vpc_id, published)  # PrometheusRoutes 호출 결과를 경로 목록 값으로 사용한다
    monitors = None  # monitors 값이 아직 없음을 나타낸다
    if stack.vpc_mode:  # stack.vpc_mode 조건에 따라 가용 영역 처리를 나눈다
        monitors = {}  # monitors 항목을 모을 빈 공간을 준비한다
        for node in nodes:  # 가용 영역에서 노드를 하나씩 처리한다
            if node.role == "monitoring" and node.availability_zone and node.state == "running":  # node.role 값이 비교 기준과 일치하는지 확인한다
                monitors.setdefault(node.availability_zone, set()).add(node.id)  # 가용 영역에서 setdefault을 호출한다
        route = (published or {}).get(stack.stack_id)  # 경로 값을 결정할 조건을 비교한다
        if (isinstance(route, dict) and route.get("vpc_id") == vpc_id and route.get("region") == stack.region  # 가용 영역 값의 자료형을 검사한다
                and isinstance(reported := route.get("project"), str)  # 프로젝트 조건도 함께 만족해야 한다
                and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}", reported)):  # re.fullmatch 조건도 함께 만족해야 한다
            project = reported  # 가용 영역의 프로젝트를 정한다
    return AzMonitoring(routes, node_label, project_label, project, monitors)  # AzMonitoring 호출 결과를 반환한다


def monitoring_inventory(client, project: str, vpc_id: str | None = None) -> tuple[str | None, list[Instance]]:  # 가용 영역의 monitoring_inventory 결과를 tuple[str | None, list[Instance] 형식으로 반환한다
    observed = observe_vpc_inventory(client, project, vpc_id)  # observe_vpc_inventory 호출 결과를 관측 값으로 사용한다
    return (observed.vpc.id, list(observed.instances)) if observed.vpc else (None, [])  # 가용 영역 처리 결과를 호출부에 반환한다


def scoped_az_monitoring(directory: str, stack: StackConfig | None) -> tuple[AzMonitoring | None, list[Instance]]:  # 가용 영역의 scoped_az_monitoring 결과를 tuple[AzMonitoring | None, list[ 형식으로 반환한다
    if stack is None or stack.legacy:  # 스택 값이 있는지 확인한다
        raise error(503, "METRICS_CONFIG_MISSING", "AZ 지표를 조회할 등록 스택이 필요합니다.")  # 가용 영역 처리를 중단하고 METRICS_CONFIG_MISSING 오류를 알린다
    node_label, project_label, project = prometheus_labels(stack)  # 노드 라벨, 프로젝트 라벨, 프로젝트를 결과에서 나누어 받는다
    if {node_label, project_label} & {"az", "job"}:  # 가용 영역 조건에 따라 가용 영역 처리를 나눈다
        raise error(503, "METRICS_CONFIG_MISSING", "AZ 지표의 노드·프로젝트 라벨이 수집기 라벨과 중복됩니다.")  # 가용 영역 처리를 중단하고 METRICS_CONFIG_MISSING 오류를 알린다
    with aws_read_errors("관리 백엔드의 IAM 역할에 EC2 인벤토리 조회 권한이 필요합니다.", "지표 대상 인벤토리"):  # 가용 영역 처리 후 자원을 정리할 수 있게 범위를 정한다
        vpc_id, nodes = monitoring_inventory(aws_client("ec2", stack.region), project, stack.vpc_id)  # VPC ID, 노드 목록을 결과에서 나누어 받는다
    if vpc_id is None:  # VPC ID 값이 있는지 확인한다
        return None, []  # 가용 영역 처리 결과를 호출부에 반환한다
    monitor = bind_monitoring(directory, stack, vpc_id, nodes, node_label, project_label, project)  # bind_monitoring 호출 결과를 monitor 값으로 사용한다
    return monitor, nodes  # 가용 영역 처리 결과를 호출부에 반환한다
