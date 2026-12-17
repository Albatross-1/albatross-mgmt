import hashlib  # ALB 경로에 필요한 hashlib 모듈을 불러온다
import http.client  # ALB 경로에 필요한 http.client 모듈을 불러온다
import json  # ALB 경로에 필요한 json 모듈을 불러온다
import re  # ALB 경로에 필요한 re 모듈을 불러온다
import socket  # ALB 경로에 필요한 socket 모듈을 불러온다
import ssl  # ALB 경로에 필요한 ssl 모듈을 불러온다
from concurrent.futures import ThreadPoolExecutor  # concurrent.futures에서 ThreadPoolExecutor을 가져온다
from datetime import UTC, datetime  # datetime에서 UTC, datetime를 가져온다
from typing import Literal  # typing에서 Literal을 가져온다
from urllib.parse import urlsplit  # urllib.parse에서 urlsplit을 가져온다

from botocore.exceptions import BotoCoreError, ClientError
from botocore.client import BaseClient  # botocore.client에서 BaseClient을 가져온다
from pydantic import BaseModel, Field  # pydantic에서 BaseModel, Field를 가져온다

from .observations.cache import ObservationCache
from .inventory import AwsInventory  # inventory에서 AwsInventory를 가져온다

NODE_HEADER = "X-Albatross-Node"  # ALB 경로의 노드 헤더를 정한다
DATABASE_HEADER = "X-Albatross-Database"  # ALB 경로의 데이터베이스 헤더를 정한다
PROBE_TIMEOUT_SECONDS = 5  # Allow the app's DB connect and statement timeouts to return their result.  # 응답 검사 제한 시간 초 값을 결정할 조건을 비교한다


class Forward(BaseModel):  # ALB 경로 요청이나 응답에서 Forward를 검증할 기준을 정한다
    group_arn: str  # 그룹 ARN 필드의 자료형을 지정한다
    weight: int | None = None  # weight 값이 아직 없음을 나타낸다


class Route(BaseModel):  # ALB 경로 요청이나 응답에서 Route를 검증할 기준을 정한다
    id: str  # ID 필드의 자료형을 지정한다
    priority: int | None = None  # priority 값이 아직 없음을 나타낸다
    paths: list[str]  # 경로 목록 필드의 자료형을 지정한다
    hosts: list[str]  # 호스트 목록 필드의 자료형을 지정한다
    other_conditions: list[str]  # other_conditions 필드의 자료형을 지정한다
    default: bool  # 기본 필드의 자료형을 지정한다
    forward: list[Forward]  # forward 필드의 자료형을 지정한다


class Listener(BaseModel):  # ALB 경로 요청이나 응답에서 Listener을 검증할 기준을 정한다
    protocol: str  # protocol 필드의 자료형을 지정한다
    port: int  # 포트 필드의 자료형을 지정한다
    routes: list[Route]  # 경로 목록 필드의 자료형을 지정한다
    arn: str | None = None  # ARN 값이 아직 없음을 나타낸다


class Group(BaseModel):  # ALB 경로 요청이나 응답에서 Group을 검증할 기준을 정한다
    arn: str  # ARN 필드의 자료형을 지정한다
    name: str  # 이름 필드의 자료형을 지정한다
    port: int  # 포트 필드의 자료형을 지정한다
    load_balancing_algorithm: str | None = None  # 조회하지 못한 대상 그룹은 분산 방식을 추정하지 않는다.
    target_type: str  # 대상 자료형 필드의 자료형을 지정한다


class Target(BaseModel):  # ALB 경로 요청이나 응답에서 Target을 검증할 기준을 정한다
    id: str  # ID 필드의 자료형을 지정한다
    port: int | None  # 포트 필드의 자료형을 지정한다
    node_id: str | None  # 노드 ID 필드의 자료형을 지정한다
    zone: str | None  # 영역 필드의 자료형을 지정한다
    state: str  # 상태 필드의 자료형을 지정한다
    reason: str | None = None  # 사유 값이 아직 없음을 나타낸다


class GroupHealth(BaseModel):  # ALB 경로 요청이나 응답에서 GroupHealth을 검증할 기준을 정한다
    group_arn: str  # 그룹 ARN 필드의 자료형을 지정한다
    targets: list[Target]  # 대상 목록 필드의 자료형을 지정한다


class Edge(BaseModel):  # ALB 경로 요청이나 응답에서 Edge를 검증할 기준을 정한다
    arn: str  # ARN 필드의 자료형을 지정한다
    name: str  # 이름 필드의 자료형을 지정한다
    listeners: list[Listener]  # listeners 필드의 자료형을 지정한다
    groups: list[Group]  # 그룹 목록 필드의 자료형을 지정한다
    subnet_ids: list[str] = Field(default_factory=list)  # 서브넷 ID 목록 필드의 허용값과 기본 동작을 지정한다
    scheme: str | None = None  # scheme 값이 아직 없음을 나타낸다
    state: str | None = None  # 상태 값이 아직 없음을 나타낸다
    dns_name: str | None = Field(default=None, exclude=True)  # DNS 이름 필드의 허용값과 기본 동작을 지정한다


class Probe(BaseModel):  # ALB 경로 요청이나 응답에서 Probe를 검증할 기준을 정한다
    path: str  # 경로 필드의 자료형을 지정한다
    outcome: Literal["observed", "unidentified", "unreachable"]  # outcome 필드의 자료형을 지정한다
    started_at: datetime | None = None  # 시작 시각 값이 아직 없음을 나타낸다
    finished_at: datetime | None = None  # 종료 시각 값이 아직 없음을 나타낸다
    status_code: int | None = None  # 상태 코드 값이 아직 없음을 나타낸다
    node_id: str | None = None  # 노드 ID 값이 아직 없음을 나타낸다
    edge_arn: str  # 외부 진입점 ARN 필드의 자료형을 지정한다
    database_state: Literal["connected", "unidentified", "unavailable"] | None = None  # 데이터베이스 상태 값이 아직 없음을 나타낸다
    database_node_id: str | None = None  # 데이터베이스 노드 ID 값이 아직 없음을 나타낸다


class TrafficSnapshot(BaseModel):  # ALB 경로 요청이나 응답에서 TrafficSnapshot을 검증할 기준을 정한다
    source: Literal["aws-elbv2"] = "aws-elbv2"  # ALB 경로의 원본을 정한다
    vpc_id: str | None  # VPC ID 필드의 자료형을 지정한다
    collected_at: datetime  # 수집 시각 필드의 자료형을 지정한다
    edges: list[Edge]  # edges 필드의 자료형을 지정한다
    health: list[GroupHealth]  # 상태 검사 필드의 자료형을 지정한다
    probes: list[Probe]  # 응답 검사 목록 필드의 자료형을 지정한다
    probe_error: str | None = None  # 응답 검사 오류 값이 아직 없음을 나타낸다
    stack_id: str | None = None  # 스택 ID 값이 아직 없음을 나타낸다
    example_origin: str | None = None  # example_origin 값이 아직 없음을 나타낸다


# 대상 상태를 갱신하는 5초마다 속성까지 읽지 않도록 클라이언트와 대상 그룹별로 보관한다.
_algorithm_cache = ObservationCache[tuple[BaseClient, str], str | None](capacity=128, ttl=60)


def _group_algorithm(elb: BaseClient, arn: str) -> str | None:
    try:
        response = elb.describe_target_group_attributes(TargetGroupArn=arn)
    except (BotoCoreError, ClientError):
        # 속성 조회 권한이 없어도 기존 리스너와 대상 상태를 보여준다.
        return None
    return next((attr.get("Value") for attr in response.get("Attributes", [])
                 if attr.get("Key") == "load_balancing.algorithm.type"), None)


def with_routing_algorithms(elb: BaseClient, traffic: TrafficSnapshot, selected_arn: str) -> TrafficSnapshot:
    """선택한 ALB의 실측 대상 그룹에만 분산 방식을 붙이고 공용 관측 결과는 보존한다."""
    def enrich(group: Group) -> Group:
        if group.target_type not in ("instance", "ip"):
            return group
        algorithm = _algorithm_cache.read((elb, group.arn), lambda: _group_algorithm(elb, group.arn))
        return group.model_copy(update={"load_balancing_algorithm": algorithm})

    edges = [
        edge.model_copy(update={"groups": [enrich(group) for group in edge.groups]})
        if edge.arn == selected_arn else edge
        for edge in traffic.edges
    ]
    return traffic.model_copy(update={"edges": edges})


def forward_groups(actions: list[dict]) -> list[Forward]:  # ALB 경로의 forward_groups 결과를 list[Forward] 형식으로 반환한다
    forwards = []  # forwards 항목을 모을 빈 공간을 준비한다
    for action in actions:  # ALB 경로에서 작업을 하나씩 처리한다
        if action["Type"] != "forward":  # 자료형 값이 비교 기준과 일치하는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        weighted = action.get("ForwardConfig", {}).get("TargetGroups", [])  # ForwardConfig 항목을 읽어 weighted 값으로 사용한다
        if weighted:  # weighted 조건에 따라 ALB 경로 처리를 나눈다
            forwards.extend(Forward(group_arn=item["TargetGroupArn"], weight=item.get("Weight")) for item in weighted)  # forwards에 항목을 추가한다
        elif action.get("TargetGroupArn"):  # 대상 그룹 ARN 조건에 따라 ALB 경로 처리를 나눈다
            forwards.append(Forward(group_arn=action["TargetGroupArn"]))  # forwards에 항목을 추가한다
    return forwards  # forwards을 호출부에 반환한다


def read_route(rule: dict) -> Route:  # ALB 경로에서 경로를 읽는다
    paths, hosts, other = [], [], []  # 경로 목록, 호스트 목록, other을 결과에서 나누어 받는다
    for condition in rule.get("Conditions", []):  # ALB 경로에서 condition을 하나씩 처리한다
        field = condition.get("Field", "")  # Field 항목을 읽어 field 값으로 사용한다
        if field == "path-pattern":  # field 값이 비교 기준과 일치하는지 확인한다
            options = condition.get("PathPatternConfig") or condition  # 경로 패턴 설정 항목을 읽어 옵션 값으로 사용한다
            paths.extend([*options.get("Values", []), *options.get("RegexValues", [])])  # 경로 목록에 항목을 추가한다
        elif field == "host-header":  # field 값이 비교 기준과 일치하는지 확인한다
            options = condition.get("HostHeaderConfig") or condition  # 호스트 헤더 설정 항목을 읽어 옵션 값으로 사용한다
            hosts.extend([*options.get("Values", []), *options.get("RegexValues", [])])  # 호스트 목록에 항목을 추가한다
        elif field:  # field 조건에 따라 ALB 경로 처리를 나눈다
            other.append(field)  # other에 항목을 추가한다
    return Route(  # Route 호출 결과를 반환한다
        id=rule["RuleArn"], paths=paths, hosts=hosts, other_conditions=other,  # ALB 경로의 ID를 정한다
        priority=int(rule["Priority"]) if str(rule.get("Priority", "")).isdigit() else None,  # Priority 항목을 읽어 priority 값으로 사용한다
        default=rule.get("IsDefault", False), forward=forward_groups(rule.get("Actions", [])),  # IsDefault 항목을 읽어 기본 값으로 사용한다
    )  # read_route의 인수 구성을 마친다


def discover_edges(elb: BaseClient, vpc_id: str) -> list[Edge]:  # ALB 경로의 discover_edges 결과를 list[Edge] 형식으로 반환한다
    edges = []  # edges 항목을 모을 빈 공간을 준비한다
    balancers = elb.get_paginator("describe_load_balancers").paginate()  # get_paginator 호출 결과를 balancers 값으로 사용한다
    for page in balancers:  # ALB 경로에서 페이지를 하나씩 처리한다
        for balancer in page["LoadBalancers"]:  # ALB 경로에서 balancer을 하나씩 처리한다
            if balancer["Type"] != "application" or balancer["VpcId"] != vpc_id:  # ALB 경로의 VPC 식별자 조건을 검사한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            arn = balancer["LoadBalancerArn"]  # 지정한 위치에서 ARN을 읽는다
            listeners = []  # listeners 항목을 모을 빈 공간을 준비한다
            for listing in elb.get_paginator("describe_listeners").paginate(LoadBalancerArn=arn):  # ALB 경로에서 listing을 하나씩 처리한다
                for listener in listing["Listeners"]:  # ALB 경로에서 리스너를 하나씩 처리한다
                    rules = elb.get_paginator("describe_rules").paginate(ListenerArn=listener["ListenerArn"])  # get_paginator 호출 결과를 rules 값으로 사용한다
                    listeners.append(Listener(  # listeners에 항목을 추가한다
                        protocol=listener["Protocol"], port=listener["Port"],  # ALB 경로의 protocol을 정한다
                        routes=[read_route(rule) for result in rules for rule in result["Rules"]],  # 경로 목록 값을 결정할 조건을 비교한다
                        arn=listener["ListenerArn"],  # 지정한 위치에서 ARN을 읽는다
                    ))  # discover_edges의 인수 구성을 마친다
            groups = [  # ALB 경로의 그룹 목록을 정한다
                Group(arn=group["TargetGroupArn"], name=group["TargetGroupName"],  # ALB 경로에서 Group을 호출한다
                      port=group.get("Port", 0), target_type=group["TargetType"])  # 포트를 읽고 키가 없을 때의 처리를 정한다
                for listing in elb.get_paginator("describe_target_groups").paginate(LoadBalancerArn=arn)  # ALB 경로에서 listing을 하나씩 처리한다
                for group in listing["TargetGroups"]  # ALB 경로에서 그룹을 하나씩 처리한다
                if group.get("VpcId") == vpc_id  # ALB 경로의 VPC 식별자 조건을 검사한다
            ]  # discover_edges의 값 구성을 마친다
            edges.append(Edge(arn=arn, name=balancer["LoadBalancerName"], listeners=listeners, groups=groups,  # edges에 항목을 추가한다
                              subnet_ids=sorted({zone["SubnetId"] for zone in balancer.get("AvailabilityZones", [])  # 서브넷 ID 항목을 읽어 서브넷 ID 목록 값으로 사용한다
                                                 if zone.get("SubnetId")}),  # 서브넷 ID 조건에 따라 ALB 경로 처리를 나눈다
                              scheme=balancer.get("Scheme"), state=balancer.get("State", {}).get("Code"),  # Scheme 항목을 읽어 scheme 값으로 사용한다
                              dns_name=balancer.get("DNSName")))  # DNSName 항목을 읽어 DNS 이름 값으로 사용한다
    return sorted(edges, key=lambda edge: edge.name)  # sorted 호출 결과를 반환한다


def target_health(elb: BaseClient, edges: list[Edge], inventory: AwsInventory) -> list[GroupHealth]:  # ALB 경로의 target_health 결과를 list[GroupHealth] 형식으로 반환한다
    by_id = {node.id: node for node in inventory.instances}  # by_id 값을 결정할 조건을 비교한다
    by_ip = {node.private_ip: node for node in inventory.instances if node.private_ip}  # by_ip 값을 결정할 조건을 비교한다
    groups = {group.arn: group for edge in edges for group in edge.groups}  # 그룹 목록 값을 결정할 조건을 비교한다
    health = []  # 상태 검사 항목을 모을 빈 공간을 준비한다
    for arn, group in groups.items():  # ALB 경로에서 arn, group을 하나씩 처리한다
        targets = []  # 대상 목록 항목을 모을 빈 공간을 준비한다
        result = elb.describe_target_health(TargetGroupArn=arn)  # describe_target_health 호출 결과를 결과 값으로 사용한다
        for item in result["TargetHealthDescriptions"]:  # ALB 경로에서 항목을 하나씩 처리한다
            target = item["Target"]  # 지정한 위치에서 대상을 읽는다
            condition = item.get("TargetHealth", {})  # 대상 상태 검사 항목을 읽어 condition 값으로 사용한다
            target_id = target["Id"]  # 지정한 위치에서 대상 ID를 읽는다
            node = by_id.get(target_id) if group.target_type == "instance" else by_ip.get(target_id) if group.target_type == "ip" else None  # 인스턴스 항목을 읽어 노드 값으로 사용한다
            targets.append(Target(  # 대상 목록에 항목을 추가한다
                id=target_id, port=target.get("Port"), node_id=node.id if node else None,  # 포트 항목을 읽어 ID 값으로 사용한다
                zone=node.availability_zone if node else target.get("AvailabilityZone"),  # 가용 영역 항목을 읽어 영역 값으로 사용한다
                state=condition.get("State", "unavailable"), reason=condition.get("Reason"),  # 상태를 읽고 키가 없을 때의 처리를 정한다
            ))  # target_health의 인수 구성을 마친다
        health.append(GroupHealth(group_arn=arn, targets=targets))  # 상태 검사에 항목을 추가한다
    return health  # 상태 검사를 호출부에 반환한다


def node_token(node_id: str) -> str:  # ALB 경로의 node_token 결과를 str 형식으로 반환한다
    return hashlib.sha256(node_id.encode()).hexdigest()[:24]  # sha256 호출 결과를 반환한다


def probe_paths(value: str) -> list[str]:  # ALB 경로의 probe_paths 결과를 list[str] 형식으로 반환한다
    paths = json.loads(value)  # JSON을 해석해 경로 목록을 얻는다
    if not isinstance(paths, list) or not 1 <= len(paths) <= 4:  # ALB 경로에서 예상한 자료형과 다른지 확인한다
        raise ValueError("Request between one and four paths")  # ALB 경로에서 ValueError을 호출부에 전달한다
    for path in paths:  # ALB 경로에서 경로를 하나씩 처리한다
        if not isinstance(path, str) or not re.fullmatch(r"/[A-Za-z0-9/._~-]{0,254}", path):  # ALB 경로에서 예상한 자료형과 다른지 확인한다
            raise ValueError("Expected a fixed HTTP path")  # ALB 경로에서 ValueError을 호출부에 전달한다
        if path.startswith("//") or any(part in {".", ".."} for part in path.split("/")):  # path.startswith 조건에 따라 ALB 경로 처리를 나눈다
            raise ValueError("Invalid path")  # ALB 경로에서 ValueError을 호출부에 전달한다
    return list(dict.fromkeys(paths))  # list 호출 결과를 반환한다


class TlsAlbConnection(http.client.HTTPSConnection):  # ALB 경로 관련 데이터와 동작을 TlsAlbConnection 클래스에 모은다
    def __init__(self, alb_host: str, tls_name: str, port: int | None, context: ssl.SSLContext):  # ALB 경로 객체의 초기 상태와 사용할 자원을 설정한다
        super().__init__(alb_host, port, timeout=PROBE_TIMEOUT_SECONDS, context=context)  # ALB 경로에서 super을 호출한다
        self.tls_name = tls_name  # ALB 경로의 tls_name를 정한다
        self.ssl_context = context  # ALB 경로의 SSL 문맥을 정한다

    def connect(self):  # ALB 경로에서 저장소에 접속할 연결을 준비한다
        with socket.create_connection((self.host, self.port), timeout=self.timeout) as connection:  # ALB 경로 처리 후 자원을 정리할 수 있게 범위를 정한다
            self.sock = self.ssl_context.wrap_socket(connection, server_hostname=self.tls_name)  # wrap_socket 호출 결과를 sock 값으로 사용한다


def observe_traffic(  # ALB 경로에서 traffic를 관측한다
    origin: str, configured_paths: str, edge_name: str, edges: list[Edge], health: list[GroupHealth],  # 출처 필드의 자료형을 지정한다
    database_nodes: dict[str, str] | None = None, *, api_nodes: set[str] | None = None,  # ALB 경로의 데이터베이스 노드 목록을 정한다
    ca_file: str | None = None, bind_alb: bool = False, lab_certificate: str | None = None,  # ALB 경로의 ca_file를 정한다
) -> list[Probe]:  # observe_traffic 호출부에서 받을 반환 형식을 지정한다
    url = urlsplit(origin)  # urlsplit 호출 결과를 URL 값으로 사용한다
    if (  # ALB 경로 조건에 따라 ALB 경로 처리를 나눈다
        not url.hostname or url.scheme not in {"https", "http"} or url.username is not None  # ALB 경로 값의 목록 포함 여부를 검사한다
        or url.path not in {"", "/"} or url.query or url.fragment  # 앞 조건이 거짓이면 이 조건도 검사한다
    ):  # observe_traffic의 인수 구성을 마친다
        raise ValueError("Expected a fixed edge origin")  # ALB 경로에서 ValueError을 호출부에 전달한다
    selected = next((edge for edge in edges if edge.name == edge_name), None)  # 선택한 값을 결정할 조건을 비교한다
    if selected is None:  # 선택한 값이 있는지 확인한다
        raise ValueError("The configured ALB is missing from this VPC")  # ALB 경로에서 ValueError을 호출부에 전달한다
    allowed_groups = {group.arn for group in selected.groups}  # 허용된 그룹 목록 값을 결정할 조건을 비교한다
    nodes = {  # ALB 경로의 노드 목록을 정한다
        node_token(target.node_id): target.node_id  # ALB 경로에서 node_token을 호출한다
        for group in health if group.group_arn in allowed_groups for target in group.targets if target.node_id  # ALB 경로에서 그룹을 하나씩 처리한다
    }  # observe_traffic의 처리 범위를 닫는다
    connection_type = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection  # 연결 자료형 값을 결정할 조건을 비교한다
    paths = probe_paths(configured_paths)  # probe_paths 호출 결과를 경로 목록 값으로 사용한다
    context = None  # 문맥 값이 아직 없음을 나타낸다
    if lab_certificate is not None and (  # lab_certificate 값이 있는지 확인한다
        not bind_alb or ca_file or url.hostname != "albatross.lab" or not isinstance(lab_certificate, str)  # ALB 경로 값과 기대값을 비교한다
        or not lab_certificate.startswith("-----BEGIN CERTIFICATE-----")  # 앞 조건이 거짓이면 이 조건도 검사한다
        or lab_certificate.count("-----BEGIN") != 1 or not lab_certificate.rstrip().endswith("-----END CERTIFICATE-----")  # 앞 조건이 거짓이면 이 조건도 검사한다
    ):  # observe_traffic의 인수 구성을 마친다
        raise ValueError("Invalid lab ALB certificate")  # ALB 경로에서 ValueError을 호출부에 전달한다
    if ca_file or bind_alb:  # ca_file 조건에 따라 ALB 경로 처리를 나눈다
        if url.scheme != "https" or not selected.dns_name:  # url.scheme 값이 비교 기준과 일치하는지 확인한다
            raise ValueError("An ALB-bound probe needs HTTPS and an AWS-discovered ALB DNS name")  # ALB 경로에서 ValueError을 호출부에 전달한다
        try:  # ALB 경로 작업 중 발생할 예외를 이 범위에서 처리한다
            context = (ssl.create_default_context(cadata=lab_certificate) if lab_certificate  # 조건에 맞춰 문맥을 선택한다
                       else ssl.create_default_context(cafile=ca_file))  # 앞의 조건이 맞지 않을 때 적용할 값을 선택한다
        except OSError as exc:  # ALB 경로에서 OSError을 받아 처리한다
            raise ValueError("Unable to load the configured probe CA") from exc  # ALB 경로에서 ValueError을 호출부에 전달한다

    def check(path: str) -> Probe:  # ALB 경로에서 check을 호출할 때 필요한 입력과 처리 순서를 정의한다
        started_at = datetime.now(UTC)  # 현재 시점을 시작 시각 값으로 기록한다
        headers = {"Cache-Control": "no-cache"}  # ALB 경로의 헤더를 정한다
        if context:  # 문맥 조건에 따라 ALB 경로 처리를 나눈다
            connection = TlsAlbConnection(selected.dns_name, url.hostname, url.port, context)  # TlsAlbConnection 호출 결과를 연결 값으로 사용한다
            headers["Host"] = url.netloc  # 헤더에 키별 값을 기록한다
        else:  # ALB 경로에서 앞 조건에 해당하지 않는 경우를 처리한다
            connection = connection_type(url.hostname, url.port, timeout=PROBE_TIMEOUT_SECONDS)  # connection_type 호출 결과를 연결 값으로 사용한다
        try:  # ALB 경로 작업 중 발생할 예외를 이 범위에서 처리한다
            connection.request("GET", path, headers=headers)  # ALB 경로에서 request을 호출한다
            response = connection.getresponse()  # getresponse 호출 결과를 응답 값으로 사용한다
            node_id = nodes.get(response.getheader(NODE_HEADER, ""))  # get 호출 결과를 노드 ID 값으로 사용한다
            database_token = response.getheader(DATABASE_HEADER, "")  # getheader 호출 결과를 데이터베이스 토큰 값으로 사용한다
            database_node_id, database_state = None, None  # 데이터베이스 노드 ID, 데이터베이스 상태를 결과에서 나누어 받는다
            if node_id and database_token and (api_nodes is None or node_id in api_nodes):  # 노드 ID 값이 있는지 확인한다
                if database_token == "unavailable":  # 데이터베이스 토큰 값이 비교 기준과 일치하는지 확인한다
                    database_state = "unavailable"  # ALB 경로의 데이터베이스 상태를 정한다
                elif response.status == 200:  # response.status 값이 비교 기준과 일치하는지 확인한다
                    database_node_id = (database_nodes or {}).get(database_token)  # 데이터베이스 노드 ID 값을 결정할 조건을 비교한다
                    database_state = "connected" if database_node_id else "unidentified"  # 조건에 맞춰 데이터베이스 상태를 선택한다
            return Probe(  # Probe 호출 결과를 반환한다
                path=path, outcome="observed" if node_id else "unidentified", status_code=response.status,  # 조건에 맞춰 경로를 선택한다
                node_id=node_id, edge_arn=selected.arn, started_at=started_at, finished_at=datetime.now(UTC),  # 현재 시점을 노드 ID 값으로 기록한다
                database_state=database_state, database_node_id=database_node_id,  # ALB 경로의 데이터베이스 상태를 정한다
            )  # check의 인수 구성을 마친다
        except (OSError, http.client.HTTPException):  # ALB 경로에서 OSError, HTTPException을 받아 처리한다
            return Probe(path=path, outcome="unreachable", edge_arn=selected.arn, started_at=started_at)  # Probe 호출 결과를 반환한다
        finally:  # ALB 경로 성공 여부와 관계없이 마무리한다
            connection.close()  # 연결을 닫는다

    with ThreadPoolExecutor(max_workers=len(paths)) as executor:  # ALB 경로 처리 후 자원을 정리할 수 있게 범위를 정한다
        return list(executor.map(check, paths))  # list 호출 결과를 반환한다


def snapshot(  # ALB 경로에서 snapshot 작업을 처리한다
    elb: BaseClient, inventory: AwsInventory, edges: list[Edge],  # elb 필드의 자료형을 지정한다
    probe_origin: str, paths: str, edge_name: str, ca_file: str | None = None,  # 응답 검사 출처 값이 아직 없음을 나타낸다
) -> TrafficSnapshot:  # snapshot 호출부에서 받을 반환 형식을 지정한다
    health = target_health(elb, edges, inventory)  # target_health 호출 결과를 상태 검사 값으로 사용한다
    probes, probe_error = [], None  # 응답 검사 목록, 응답 검사 오류를 결과에서 나누어 받는다
    if probe_origin and edges:  # 응답 검사 출처 조건에 따라 ALB 경로 처리를 나눈다
        database_nodes = {  # ALB 경로의 데이터베이스 노드 목록을 정한다
            node_token(node.private_ip): node.id  # ALB 경로에서 node_token을 호출한다
            for node in inventory.instances if node.private_ip and node.role in {"db", "db_restore"}  # ALB 경로에서 노드를 하나씩 처리한다
        }  # snapshot의 처리 범위를 닫는다
        api_nodes = {node.id for node in inventory.instances if node.role == "api"}  # API 노드 목록 값을 결정할 조건을 비교한다
        try:  # ALB 경로 작업 중 발생할 예외를 이 범위에서 처리한다
            probes = observe_traffic(probe_origin, paths, edge_name, edges, health, database_nodes,  # observe_traffic 호출 결과를 응답 검사 목록 값으로 사용한다
                                     api_nodes=api_nodes, ca_file=ca_file)  # ALB 경로의 API 노드 목록을 정한다
        except ValueError:  # ALB 경로에서 ValueError을 받아 처리한다
            probe_error = "응답 확인용 URL과 ALB 이름, 경로 설정을 확인하세요."  # ALB 경로의 응답 검사 오류를 정한다
    web_edge = example_edge(edges, edge_name)  # example_edge 호출 결과를 Web 외부 진입점 값으로 사용한다
    web_nodes = {node.id for node in inventory.instances if node.role == "web" and node.state == "running"}  # Web 노드 목록 값을 결정할 조건을 비교한다
    web_ready = web_edge and any(  # Web 준비 여부 값을 결정할 조건을 비교한다
        probe.edge_arn == web_edge.arn and probe.path == "/healthz" and probe.outcome == "observed"  # ALB 경로 값과 기대값을 비교한다
        and probe.status_code == 200 and probe.node_id in web_nodes for probe in probes  # probe.status_code 조건도 함께 만족해야 한다
    )  # snapshot의 인수 구성을 마친다
    return TrafficSnapshot(  # TrafficSnapshot 호출 결과를 반환한다
        vpc_id=inventory.vpc.id if inventory.vpc else None, collected_at=datetime.now(UTC),  # 현재 시점을 VPC ID 값으로 기록한다
        edges=edges, health=health, probes=probes, probe_error=probe_error,  # ALB 경로의 edges을 정한다
        example_origin=probe_origin.rstrip("/") if web_ready else None,  # 조건에 맞춰 example_origin을 선택한다
    )  # snapshot의 인수 구성을 마친다


def example_edge(edges: list[Edge], name: str) -> Edge | None:  # ALB 경로의 example_edge 결과를 Edge | None 형식으로 반환한다
    return next((edge for edge in edges if edge.name == name and edge.scheme == "internet-facing"  # next 호출 결과를 반환한다
                 and edge.state == "active" and edge.dns_name), None)  # edge.state 조건도 함께 만족해야 한다
