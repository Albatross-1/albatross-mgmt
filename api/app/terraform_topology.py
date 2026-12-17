import hashlib  # Terraform 구성도에 필요한 hashlib 모듈을 불러온다
import json  # Terraform 구성도에 필요한 json 모듈을 불러온다
import re  # Terraform 구성도에 필요한 re 모듈을 불러온다

from .nginx_access import nginx_access  # nginx_access에서 nginx_access을 가져온다
from .stacks import ExpectedLink, ExpectedResource, ExpectedTopology, StackConfig  # stacks에서 ExpectedLink 등 4개 이름을 가져온다
from .terraform_execution import ExecutionError, load_runner  # terraform_execution에서 ExecutionError, load_runner을 가져온다

OBSERVABLE_IDS = {  # Terraform 구성도의 OBSERVABLE_IDS을 정한다
    "aws_vpc": r"vpc-[0-9a-f]+",  # AWS VPC 항목에 대응하는 값을 지정한다
    "aws_subnet": r"subnet-[0-9a-f]+",  # AWS 서브넷 항목에 대응하는 값을 지정한다
    "aws_route_table": r"rtb-[0-9a-f]+",  # AWS 경로 표 항목에 대응하는 값을 지정한다
    "aws_nat_gateway": r"nat-[0-9a-f]+",  # aws_nat_gateway 항목에 대응하는 값을 지정한다
    "aws_instance": r"i-[0-9a-f]+",  # AWS 인스턴스 항목에 대응하는 값을 지정한다
    "aws_lb": r"arn:[a-z0-9-]+:elasticloadbalancing:[a-z0-9-]+:[0-9]+:loadbalancer/(?P<lb_type>app|net|gwy)/[A-Za-z0-9/-]+",  # aws_lb 항목에 대응하는 값을 지정한다
    "aws_lb_target_group": r"arn:[a-z0-9-]+:elasticloadbalancing:[a-z0-9-]+:[0-9]+:targetgroup/[A-Za-z0-9/-]+",  # aws_lb_target_group 항목에 대응하는 값을 지정한다
}  # Terraform 구성도의 처리 범위를 닫는다


def topology_from_state(stack_id: str, revision: str, state: dict, *, terraform_only: bool = False) -> ExpectedTopology:  # Terraform 구성도의 topology_from_state 결과를 ExpectedTopology 형식으로 반환한다
    resources: dict[str, ExpectedResource] = {}  # 리소스 목록 항목을 모을 빈 공간을 준비한다
    associations = set()  # associations 항목을 모을 빈 공간을 준비한다
    registrations = set()  # registrations 항목을 모을 빈 공간을 준비한다
    routing = {"aws_route53_record": [], "aws_lb": [], "aws_lb_listener": []}  # Terraform 구성도의 routing을 정한다
    for resource in state["resources"]:  # Terraform 구성도에서 리소스를 하나씩 처리한다
        if resource["mode"] != "managed":  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        kind = resource["type"]  # 지정한 위치에서 유형을 읽는다
        for instance in resource["instances"]:  # Terraform 구성도에서 인스턴스를 하나씩 처리한다
            if instance.get("deposed"):  # deposed 조건에 따라 Terraform 구성도 처리를 나눈다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            attributes = instance["attributes"]  # 지정한 위치에서 attributes을 읽는다
            if kind in routing:  # 유형 조건에 따라 Terraform 구성도 처리를 나눈다
                routing[kind].append(attributes)  # routing을 topology_from_state 처리에 사용한다
            if kind == "aws_route_table_association":  # 유형 값이 비교 기준과 일치하는지 확인한다
                if attributes.get("subnet_id") and attributes.get("route_table_id"):  # 서브넷 ID 조건에 따라 Terraform 구성도 처리를 나눈다
                    associations.add((attributes["subnet_id"], attributes["route_table_id"]))  # associations에 항목을 추가한다
            elif kind == "aws_lb_target_group_attachment":  # 유형 값이 비교 기준과 일치하는지 확인한다
                group, target = attributes.get("target_group_arn"), attributes.get("target_id")  # 그룹, 대상을 결과에서 나누어 받는다
                if isinstance(group, str) and isinstance(target, str):  # Terraform 구성도 값의 자료형을 검사한다
                    registrations.add((group, target))  # registrations에 항목을 추가한다
            elif kind in OBSERVABLE_IDS:  # 유형 조건에 따라 Terraform 구성도 처리를 나눈다
                aws_id = attributes.get("id")  # ID 항목을 읽어 AWS ID 값으로 사용한다
                match = re.fullmatch(OBSERVABLE_IDS[kind], aws_id) if isinstance(aws_id, str) else None  # 조건에 맞춰 일치 결과를 선택한다
                if match is None:  # 일치 결과 값이 있는지 확인한다
                    raise ValueError("Unrecognized managed resource ID")  # Terraform 구성도에서 ValueError을 호출부에 전달한다
                # The progress check reads application load balancers and their target groups from /api/traffic/alb.
                if kind == "aws_lb" and match["lb_type"] != "app":  # aws_lb 값이 비교 기준과 일치하는지 확인한다
                    continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                if kind == "aws_lb_target_group" and attributes.get("protocol") not in (None, "", "HTTP", "HTTPS"):  # aws_lb_target_group 값이 비교 기준과 일치하는지 확인한다
                    continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                resources[aws_id] = ExpectedResource(key=aws_id, kind=kind, enabled=True, aws_id=aws_id)  # 리소스 목록에 키별 값을 기록한다
    links = [  # Terraform 구성도의 연결 목록을 정한다
        ExpectedLink(from_key=subnet, to_key=table, kind="subnet_route_table")  # Terraform 구성도에서 ExpectedLink을 호출한다
        for subnet, table in sorted(associations)  # Terraform 구성도에서 subnet, table를 하나씩 처리한다
        if subnet in resources and table in resources  # 서브넷 조건에 따라 Terraform 구성도 처리를 나눈다
    ]  # topology_from_state의 값 구성을 마친다
    alb_registrations = [  # Terraform 구성도의 alb_registrations을 정한다
        (group, target) for group, target in sorted(registrations)  # Terraform 구성도의 각 항목을 조건에 맞춰 변환한다
        if group in resources and resources[group].kind == "aws_lb_target_group"  # aws_lb_target_group 값이 비교 기준과 일치하는지 확인한다
        and target in resources and resources[target].kind == "aws_instance"  # AWS 인스턴스 조건도 함께 만족해야 한다
    ]  # topology_from_state의 값 구성을 마친다
    links.extend(ExpectedLink(from_key=group, to_key=target, kind="alb_target_registration")  # 연결 목록에 항목을 추가한다
                 for group, target in alb_registrations)  # Terraform 구성도에서 group, target을 하나씩 처리한다
    nodes = {key for key, item in resources.items() if item.kind == "aws_instance"}  # 노드 목록 값을 결정할 조건을 비교한다
    try:  # Terraform 구성도 작업 중 발생할 예외를 이 범위에서 처리한다
        access = nginx_access(state.get("outputs"), nodes, alb_registrations, routing, terraform_only=terraform_only)  # 출력값 항목을 읽어 접속 값으로 사용한다
    except (AttributeError, ValueError, KeyError, TypeError):  # Terraform 구성도에서 AttributeError, ValueError, KeyError을 받아 처리한다
        # A malformed optional link must not take down the infrastructure progress display.
        access = {}  # 접속 항목을 모을 빈 공간을 준비한다
    return ExpectedTopology(source="terraform-state", stack_id=stack_id, revision=revision,  # ExpectedTopology 호출 결과를 반환한다
                            resources=list(resources.values()), links=links, nginx_access=access)  # Terraform 구성도의 리소스 목록을 정한다


def verified_dashboard_state(stack: StackConfig) -> tuple[str, dict] | None:  # Terraform 구성도의 verified_dashboard_state 결과를 tuple[str, dict] | None 형식으로 반환한다
    try:  # Terraform 구성도 작업 중 발생할 예외를 이 범위에서 처리한다
        runner = load_runner(stack)  # load_runner 호출 결과를 실행기 값으로 사용한다
        digest = runner.verified_state().digest  # verified_state 호출 결과를 해시 값 값으로 사용한다
        snapshot = (runner.root / "terraform.tfstate").read_bytes()  # Terraform 구성도의 스냅샷을 정한다
        if hashlib.sha256(snapshot).hexdigest() != digest:  # hashlib.sha256 값이 비교 기준과 일치하는지 확인한다
            return None  # Terraform 구성도 결과가 없음을 반환한다
        return digest, json.loads(snapshot)  # Terraform 구성도 처리 결과를 호출부에 반환한다
    except (ExecutionError, OSError, ValueError, KeyError, TypeError):  # Terraform 구성도에서 ExecutionError, OSError, ValueError을 받아 처리한다
        return None  # Terraform 구성도 결과가 없음을 반환한다


def dashboard_topology(stack: StackConfig) -> ExpectedTopology | None:  # Terraform 구성도의 dashboard_topology 결과를 ExpectedTopology | None 형식으로 반환한다
    verified = verified_dashboard_state(stack)  # verified_dashboard_state 호출 결과를 verified 값으로 사용한다
    if verified is None:  # verified 값이 있는지 확인한다
        return None  # Terraform 구성도 결과가 없음을 반환한다
    revision, state = verified  # 리비전, 상태를 결과에서 나누어 받는다
    try:  # Terraform 구성도 작업 중 발생할 예외를 이 범위에서 처리한다
        return topology_from_state(stack.stack_id, revision, state, terraform_only=stack.vpc_mode == "terraform")  # topology_from_state 호출 결과를 반환한다
    except (AttributeError, ValueError, KeyError, TypeError):  # Terraform 구성도에서 AttributeError, ValueError, KeyError을 받아 처리한다
        return None  # Terraform 구성도 결과가 없음을 반환한다
