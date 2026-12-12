import hashlib
import http.client
import json
import re
import socket
import ssl
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import urlsplit

from botocore.client import BaseClient
from pydantic import BaseModel, Field

from .inventory import AwsInventory

NODE_HEADER = "X-Albatross-Node"
DATABASE_HEADER = "X-Albatross-Database"
PROBE_TIMEOUT_SECONDS = 5  # Allow the app's DB connect and statement timeouts to return their result.


class Forward(BaseModel):
    group_arn: str
    weight: int | None = None


class Route(BaseModel):
    id: str
    priority: int | None = None
    paths: list[str]
    hosts: list[str]
    other_conditions: list[str]
    default: bool
    forward: list[Forward]


class Listener(BaseModel):
    protocol: str
    port: int
    routes: list[Route]
    arn: str | None = None


class Group(BaseModel):
    arn: str
    name: str
    port: int
    target_type: str


class Target(BaseModel):
    id: str
    port: int | None
    node_id: str | None
    zone: str | None
    state: str
    reason: str | None = None


class GroupHealth(BaseModel):
    group_arn: str
    targets: list[Target]


class Edge(BaseModel):
    arn: str
    name: str
    listeners: list[Listener]
    groups: list[Group]
    subnet_ids: list[str] = Field(default_factory=list)
    scheme: str | None = None
    state: str | None = None
    dns_name: str | None = Field(default=None, exclude=True)


class Probe(BaseModel):
    path: str
    outcome: Literal["observed", "unidentified", "unreachable"]
    started_at: datetime | None = None
    finished_at: datetime | None = None
    status_code: int | None = None
    node_id: str | None = None
    edge_arn: str
    database_state: Literal["connected", "unidentified", "unavailable"] | None = None
    database_node_id: str | None = None


class TrafficSnapshot(BaseModel):
    source: Literal["aws-elbv2"] = "aws-elbv2"
    vpc_id: str | None
    collected_at: datetime
    edges: list[Edge]
    health: list[GroupHealth]
    probes: list[Probe]
    probe_error: str | None = None
    stack_id: str | None = None
    example_origin: str | None = None


def forward_groups(actions: list[dict]) -> list[Forward]:
    forwards = []
    for action in actions:
        if action["Type"] != "forward":
            continue
        weighted = action.get("ForwardConfig", {}).get("TargetGroups", [])
        if weighted:
            forwards.extend(Forward(group_arn=item["TargetGroupArn"], weight=item.get("Weight")) for item in weighted)
        elif action.get("TargetGroupArn"):
            forwards.append(Forward(group_arn=action["TargetGroupArn"]))
    return forwards


def read_route(rule: dict) -> Route:
    paths, hosts, other = [], [], []
    for condition in rule.get("Conditions", []):
        field = condition.get("Field", "")
        if field == "path-pattern":
            options = condition.get("PathPatternConfig") or condition
            paths.extend([*options.get("Values", []), *options.get("RegexValues", [])])
        elif field == "host-header":
            options = condition.get("HostHeaderConfig") or condition
            hosts.extend([*options.get("Values", []), *options.get("RegexValues", [])])
        elif field:
            other.append(field)
    return Route(
        id=rule["RuleArn"], paths=paths, hosts=hosts, other_conditions=other,
        priority=int(rule["Priority"]) if str(rule.get("Priority", "")).isdigit() else None,
        default=rule.get("IsDefault", False), forward=forward_groups(rule.get("Actions", [])),
    )


def discover_edges(elb: BaseClient, vpc_id: str) -> list[Edge]:
    edges = []
    balancers = elb.get_paginator("describe_load_balancers").paginate()
    for page in balancers:
        for balancer in page["LoadBalancers"]:
            if balancer["Type"] != "application" or balancer["VpcId"] != vpc_id:
                continue
            arn = balancer["LoadBalancerArn"]
            listeners = []
            for listing in elb.get_paginator("describe_listeners").paginate(LoadBalancerArn=arn):
                for listener in listing["Listeners"]:
                    rules = elb.get_paginator("describe_rules").paginate(ListenerArn=listener["ListenerArn"])
                    listeners.append(Listener(
                        protocol=listener["Protocol"], port=listener["Port"],
                        routes=[read_route(rule) for result in rules for rule in result["Rules"]],
                        arn=listener["ListenerArn"],
                    ))
            groups = [
                Group(arn=group["TargetGroupArn"], name=group["TargetGroupName"],
                      port=group.get("Port", 0), target_type=group["TargetType"])
                for listing in elb.get_paginator("describe_target_groups").paginate(LoadBalancerArn=arn)
                for group in listing["TargetGroups"]
                if group.get("VpcId") == vpc_id
            ]
            edges.append(Edge(arn=arn, name=balancer["LoadBalancerName"], listeners=listeners, groups=groups,
                              subnet_ids=sorted({zone["SubnetId"] for zone in balancer.get("AvailabilityZones", [])
                                                 if zone.get("SubnetId")}),
                              scheme=balancer.get("Scheme"), state=balancer.get("State", {}).get("Code"),
                              dns_name=balancer.get("DNSName")))
    return sorted(edges, key=lambda edge: edge.name)


def target_health(elb: BaseClient, edges: list[Edge], inventory: AwsInventory) -> list[GroupHealth]:
    by_id = {node.id: node for node in inventory.instances}
    by_ip = {node.private_ip: node for node in inventory.instances if node.private_ip}
    groups = {group.arn: group for edge in edges for group in edge.groups}
    health = []
    for arn, group in groups.items():
        targets = []
        result = elb.describe_target_health(TargetGroupArn=arn)
        for item in result["TargetHealthDescriptions"]:
            target = item["Target"]
            condition = item.get("TargetHealth", {})
            target_id = target["Id"]
            node = by_id.get(target_id) if group.target_type == "instance" else by_ip.get(target_id) if group.target_type == "ip" else None
            targets.append(Target(
                id=target_id, port=target.get("Port"), node_id=node.id if node else None,
                zone=node.availability_zone if node else target.get("AvailabilityZone"),
                state=condition.get("State", "unavailable"), reason=condition.get("Reason"),
            ))
        health.append(GroupHealth(group_arn=arn, targets=targets))
    return health


def node_token(node_id: str) -> str:
    return hashlib.sha256(node_id.encode()).hexdigest()[:24]


def probe_paths(value: str) -> list[str]:
    paths = json.loads(value)
    if not isinstance(paths, list) or not 1 <= len(paths) <= 4:
        raise ValueError("Request between one and four paths")
    for path in paths:
        if not isinstance(path, str) or not re.fullmatch(r"/[A-Za-z0-9/._~-]{0,254}", path):
            raise ValueError("Expected a fixed HTTP path")
        if path.startswith("//") or any(part in {".", ".."} for part in path.split("/")):
            raise ValueError("Invalid path")
    return list(dict.fromkeys(paths))


class TlsAlbConnection(http.client.HTTPSConnection):
    def __init__(self, alb_host: str, tls_name: str, port: int | None, context: ssl.SSLContext):
        super().__init__(alb_host, port, timeout=PROBE_TIMEOUT_SECONDS, context=context)
        self.tls_name = tls_name
        self.ssl_context = context

    def connect(self):
        with socket.create_connection((self.host, self.port), timeout=self.timeout) as connection:
            self.sock = self.ssl_context.wrap_socket(connection, server_hostname=self.tls_name)


def observe_traffic(
    origin: str, configured_paths: str, edge_name: str, edges: list[Edge], health: list[GroupHealth],
    database_nodes: dict[str, str] | None = None, *, api_nodes: set[str] | None = None,
    ca_file: str | None = None, bind_alb: bool = False, lab_certificate: str | None = None,
) -> list[Probe]:
    url = urlsplit(origin)
    if (
        not url.hostname or url.scheme not in {"https", "http"} or url.username is not None
        or url.path not in {"", "/"} or url.query or url.fragment
    ):
        raise ValueError("Expected a fixed edge origin")
    selected = next((edge for edge in edges if edge.name == edge_name), None)
    if selected is None:
        raise ValueError("The configured ALB is missing from this VPC")
    allowed_groups = {group.arn for group in selected.groups}
    nodes = {
        node_token(target.node_id): target.node_id
        for group in health if group.group_arn in allowed_groups for target in group.targets if target.node_id
    }
    connection_type = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    paths = probe_paths(configured_paths)
    context = None
    if lab_certificate is not None and (
        not bind_alb or ca_file or url.hostname != "albatross.lab" or not isinstance(lab_certificate, str)
        or not lab_certificate.startswith("-----BEGIN CERTIFICATE-----")
        or lab_certificate.count("-----BEGIN") != 1 or not lab_certificate.rstrip().endswith("-----END CERTIFICATE-----")
    ):
        raise ValueError("Invalid lab ALB certificate")
    if ca_file or bind_alb:
        if url.scheme != "https" or not selected.dns_name:
            raise ValueError("An ALB-bound probe needs HTTPS and an AWS-discovered ALB DNS name")
        try:
            context = (ssl.create_default_context(cadata=lab_certificate) if lab_certificate
                       else ssl.create_default_context(cafile=ca_file))
        except OSError as exc:
            raise ValueError("Unable to load the configured probe CA") from exc

    def check(path: str) -> Probe:
        started_at = datetime.now(UTC)
        headers = {"Cache-Control": "no-cache"}
        if context:
            connection = TlsAlbConnection(selected.dns_name, url.hostname, url.port, context)
            headers["Host"] = url.netloc
        else:
            connection = connection_type(url.hostname, url.port, timeout=PROBE_TIMEOUT_SECONDS)
        try:
            connection.request("GET", path, headers=headers)
            response = connection.getresponse()
            node_id = nodes.get(response.getheader(NODE_HEADER, ""))
            database_token = response.getheader(DATABASE_HEADER, "")
            database_node_id, database_state = None, None
            if node_id and database_token and (api_nodes is None or node_id in api_nodes):
                if database_token == "unavailable":
                    database_state = "unavailable"
                elif response.status == 200:
                    database_node_id = (database_nodes or {}).get(database_token)
                    database_state = "connected" if database_node_id else "unidentified"
            return Probe(
                path=path, outcome="observed" if node_id else "unidentified", status_code=response.status,
                node_id=node_id, edge_arn=selected.arn, started_at=started_at, finished_at=datetime.now(UTC),
                database_state=database_state, database_node_id=database_node_id,
            )
        except (OSError, http.client.HTTPException):
            return Probe(path=path, outcome="unreachable", edge_arn=selected.arn, started_at=started_at)
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=len(paths)) as executor:
        return list(executor.map(check, paths))


def snapshot(
    elb: BaseClient, inventory: AwsInventory, edges: list[Edge],
    probe_origin: str, paths: str, edge_name: str, ca_file: str | None = None,
) -> TrafficSnapshot:
    health = target_health(elb, edges, inventory)
    probes, probe_error = [], None
    if probe_origin and edges:
        database_nodes = {
            node_token(node.private_ip): node.id
            for node in inventory.instances if node.private_ip and node.role in {"db", "db_restore"}
        }
        api_nodes = {node.id for node in inventory.instances if node.role == "api"}
        try:
            probes = observe_traffic(probe_origin, paths, edge_name, edges, health, database_nodes,
                                     api_nodes=api_nodes, ca_file=ca_file)
        except ValueError:
            probe_error = "응답 확인용 URL과 ALB 이름, 경로 설정을 확인하세요."
    web_edge = example_edge(edges, edge_name)
    web_nodes = {node.id for node in inventory.instances if node.role == "web" and node.state == "running"}
    web_ready = web_edge and any(
        probe.edge_arn == web_edge.arn and probe.path == "/healthz" and probe.outcome == "observed"
        and probe.status_code == 200 and probe.node_id in web_nodes for probe in probes
    )
    return TrafficSnapshot(
        vpc_id=inventory.vpc.id if inventory.vpc else None, collected_at=datetime.now(UTC),
        edges=edges, health=health, probes=probes, probe_error=probe_error,
        example_origin=probe_origin.rstrip("/") if web_ready else None,
    )


def example_edge(edges: list[Edge], name: str) -> Edge | None:
    return next((edge for edge in edges if edge.name == name and edge.scheme == "internet-facing"
                 and edge.state == "active" and edge.dns_name), None)
