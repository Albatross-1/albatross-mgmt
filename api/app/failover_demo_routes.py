"""Resolve demonstration targets against the live resources of a single VPC."""

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from fnmatch import fnmatchcase
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .failover_demo_state import DemoNode, DemoResponse, DemoRun
from .inventory import AwsInventory, Instance
from .stacks import StackConfig, VpcId
from .traffic import Edge, GroupHealth, Probe, Target, forward_groups, observe_traffic, target_health

WEB_PATH = "/healthz"
API_PATH = "/api/v1/utils/db-readiness/"
APP_PATHS = {"web": WEB_PATH, "api": API_PATH}
APP_PORTS = {"web": 80, "api": 8000}
DOCUMENTS = {"web": "Albatross-WebFailoverDemo", "api": "Albatross-ApiFailoverDemo", "db": "Albatross-DatabaseFailoverDemoTls"}
PROXY_DOCUMENT = "Albatross-ApiProxyObservation"
DB_ROLES = {"db", "db_standby"}
NodeId = Annotated[str, StringConstraints(pattern=r"^i-[0-9a-f]{8}([0-9a-f]{9})?$")]
TemplateId = Annotated[str, StringConstraints(pattern=r"^EXT[a-zA-Z0-9]+$", max_length=64)]


class DemoUnavailable(ValueError):
    pass


class AppTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_id: NodeId
    fis_template_id: TemplateId | None = None


class ApiTarget(AppTarget):
    proxy_probe_node_id: NodeId | None = None


class DbTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    members: dict[NodeId, TemplateId | None] = Field(min_length=2, max_length=2)
    writer_probe_node_id: NodeId


class DemoConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vpc_id: VpcId
    node_id: NodeId | None = None
    fis_template_id: TemplateId | None = None
    web: AppTarget | list[AppTarget] | None = None
    api: ApiTarget | list[ApiTarget] | None = None
    db: DbTarget | None = None

    @model_validator(mode="after")
    def legacy_web(self):
        if (self.fis_template_id and not self.node_id) or (self.web and self.node_id):
            raise ValueError("Use either a web target or the legacy web node_id and template")
        if self.node_id:
            self.web = AppTarget(node_id=self.node_id, fis_template_id=self.fis_template_id)
        if not (self.web or self.api or self.db):
            raise ValueError("At least one workload must be registered")
        for targets in (self.web, self.api):
            if isinstance(targets, list) and len({target.node_id for target in targets}) != len(targets):
                raise ValueError("An EC2 can be registered only once per workload")
        return self

    def app_target(self, workload: str, node_id: str | None = None) -> AppTarget | None:
        targets = self.web if workload == "web" else self.api
        if isinstance(targets, list):
            return next((target for target in targets if node_id is None or target.node_id == node_id), None)
        return targets if targets and (node_id is None or targets.node_id == node_id) else None

    def includes(self, run: DemoRun) -> bool:
        if run.workload == "db":
            return bool(self.db and run.standby and set(self.db.members) == {run.target.id, run.standby.id})
        return self.app_target(run.workload, run.target.id) is not None

    def template_for(self, run: DemoRun) -> str | None:
        if run.workload == "db":
            return self.db.members.get(run.target.id) if self.db else None
        target = self.app_target(run.workload, run.target.id)
        return target.fis_template_id if target else None


def demo_node(instance: Instance) -> DemoNode:
    return DemoNode(id=instance.id, name=instance.name or instance.id, zone=instance.availability_zone or "")


@dataclass
class AppRoute:
    edge_arn: str
    group_arn: str
    node: Instance
    nodes: dict[str, Instance]
    targets: dict[str, Target]
    probes: list[Probe]
    workload: str
    fis_template_id: str | None
    proxy: Instance | None = None
    proxy_host: str | None = None

    @property
    def target(self) -> Target | None:
        return self.targets.get(self.node.id)

    def eligible(self, node_id: str) -> bool:
        candidate = self.nodes.get(node_id)
        return bool(candidate and candidate.state == "running" and candidate.availability_zone
                    and (self.proxy or (node_id in self.targets and self.targets[node_id].state == "healthy")))

    def others(self) -> list[Instance]:
        return sorted((node for node in self.nodes.values() if node.availability_zone != self.node.availability_zone
                       and self.eligible(node.id)), key=lambda node: node.id)

    def ready(self) -> bool:
        if self.proxy:
            return self.eligible(self.node.id) and bool(self.others())
        since = datetime.now(UTC) - timedelta(seconds=20)
        return bool(self.eligible(self.node.id) and self.others()
                    and (self.response(since, original=True) or self.response(since, original=False)))

    def response(self, after: datetime, *, original: bool) -> DemoResponse | None:
        for probe in self.probes:
            if (probe.edge_arn != self.edge_arn or probe.path != APP_PATHS[self.workload] or probe.outcome != "observed"
                    or probe.started_at is None or probe.started_at <= after or probe.node_id is None
                    or probe.status_code is None or not 200 <= probe.status_code < 300 or not self.eligible(probe.node_id)):
                continue
            responder = self.nodes[probe.node_id]
            expected = responder.id == self.node.id if original else responder.availability_zone != self.node.availability_zone
            if expected:
                return DemoResponse(node=demo_node(responder), http_status=probe.status_code, requested_at=probe.started_at)
        return None


def public_listener(stack: StackConfig, edges: list[Edge]):
    probe = stack.alb_probe
    origin = urlsplit(probe.origin) if probe else None
    if not origin or origin.scheme != "https":
        raise DemoUnavailable("실습 VPC의 공개 HTTPS 확인 경로를 등록하세요.")
    matches = [edge for edge in edges if edge.name == probe.name and edge.scheme == "internet-facing"
               and edge.state == "active"]
    if len(matches) != 1:
        raise DemoUnavailable("등록한 공개 ALB를 확인할 수 없습니다.")
    (edge,) = matches
    listeners = [listener for listener in edge.listeners if listener.protocol == "HTTPS" and listener.port == (origin.port or 443)]
    if len(listeners) != 1:
        raise DemoUnavailable("공개 ALB의 HTTPS 리스너를 확인할 수 없습니다.")
    return edge, listeners[0]


def single_app_group(edge, rules, role):
    if len(rules) == 1 and len(rules[0].forward) == 1:
        (forward,) = rules[0].forward
        if forward.weight != 0:
            for group in edge.groups:
                if (group.arn == forward.group_arn and group.target_type == "instance"
                        and group.port == APP_PORTS[role]):
                    return group
    raise DemoUnavailable("승인한 서비스 EC2로 직접 연결하는 ALB 대상 그룹을 확인할 수 없습니다.")


def app_route(stack, inventory, edges, elb, role, config: AppTarget, *, automatic=False) -> AppRoute:
    nodes = {node.id: node for node in inventory.instances if node.role == role and node.availability_zone}
    node = nodes.get(config.node_id)
    if not node:
        raise DemoUnavailable("등록한 서비스 EC2와 가용 영역을 확인할 수 없습니다.")
    edge, listener = public_listener(stack, edges)
    defaults = [rule for rule in listener.routes if rule.default]
    if role == "web":
        group = single_app_group(edge, defaults, "web")
    else:
        api_rules = [rule for rule in listener.routes if not rule.default
                     and any(fnmatchcase(API_PATH, path) for path in rule.paths)]
        if not api_rules:
            return proxied_api(stack, inventory, edges, elb, config, node, nodes, edge, defaults, automatic=automatic)
        if any(rule.hosts or rule.other_conditions for rule in api_rules):
            raise DemoUnavailable("공개 ALB에서 FastAPI 확인 요청의 전달 경로를 확정할 수 없습니다.")
        group = single_app_group(edge, api_rules, "api")
    scoped = edge.model_copy(update={"groups": [group]})
    (health,) = target_health(elb, [scoped], inventory)
    targets = {item.id: item for item in health.targets if item.node_id == item.id and item.port in (None, group.port)}
    probe = stack.alb_probe
    probes = observe_traffic(probe.origin, json.dumps([APP_PATHS[role]]), edge.name, [scoped],
                            [GroupHealth(group_arn=group.arn, targets=list(targets.values()))],
                            ca_file=str(probe.ca_file) if probe.ca_file else None, bind_alb=automatic)
    return AppRoute(edge.arn, group.arn, node, nodes, targets, probes, role, config.fis_template_id)


def proxied_api(stack, inventory, edges, elb, config: ApiTarget, node, nodes, web_edge, defaults, *, automatic=False):
    web_group = single_app_group(web_edge, defaults, "web")
    web = web_edge.model_copy(update={"groups": [web_group]})
    healthy_web = {target.node_id for target in target_health(elb, [web], inventory)[0].targets
                   if target.state == "healthy" and target.node_id == target.id and target.port in (None, web_group.port)}
    candidates = sorted(
        (item for item in inventory.instances if item.id in healthy_web and item.role == "web" and item.state == "running"
         and (automatic or item.id == config.proxy_probe_node_id)),
        key=lambda item: (item.availability_zone == node.availability_zone, item.id),
    )
    if not candidates:
        raise DemoUnavailable("내부 API 경로를 확인할 공개 ALB의 정상 Web EC2가 필요합니다.")
    proxy = candidates[0]
    project = stack.vpc_project or stack.project
    candidates = [(edge, group) for edge in edges if edge.name == f"{project}-int" and edge.scheme == "internal"
                  and edge.state == "active" for group in edge.groups if group.name == f"{project}-apiproxy"
                  and group.target_type == "ip" and group.port == 8181
                  and any(listener.protocol == "HTTP" and listener.port == 80 and any(
                      rule.default and len(rule.forward) == 1 and rule.forward[0].group_arn == group.arn
                      and rule.forward[0].weight != 0 for rule in listener.routes) for listener in edge.listeners)]
    if len(candidates) != 1:
        raise DemoUnavailable("스택의 내부 FastAPI ALB와 프록시 대상 그룹을 확인할 수 없습니다.")
    (edge, group), = candidates
    host = edge.dns_name or ""
    if not re.fullmatch(rf"internal-[a-z0-9-]+\.{re.escape(stack.region)}\.elb\.amazonaws\.com(?:\.cn)?", host):
        raise DemoUnavailable("AWS에서 확인한 내부 FastAPI ALB 주소를 사용할 수 없습니다.")
    scoped = edge.model_copy(update={"groups": [group]})
    if sum(item.state == "healthy" for item in target_health(elb, [scoped], inventory)[0].targets) < 2:
        raise DemoUnavailable("내부 FastAPI 경로의 프록시 두 대가 정상이어야 합니다.")
    return AppRoute(edge.arn, group.arn, node, nodes, {}, [], "api", config.fis_template_id, proxy, host)


@dataclass
class DatabaseRoute:
    edge_arn: str
    group_arn: str
    node: Instance
    standby: Instance
    witness: Instance
    writer_probe: Instance
    health: dict[str, str]
    fis_template_id: str | None

    @property
    def primary(self) -> Instance | None:
        possible = [node for node in (self.node, self.standby) if self.health.get(node.id) == "healthy" and node.state == "running"]
        return possible[0] if len(possible) == 1 else None

    def ready(self) -> bool:
        return bool(self.primary == self.node and self.health.get(self.standby.id) == "unhealthy"
                    and self.standby.state == self.witness.state == self.writer_probe.state == "running")


def database_route(stack, inventory, elb, config: DbTarget, run: DemoRun | None) -> DatabaseRoute:
    nodes = {node.id: node for node in inventory.instances if node.availability_zone and node.private_ip}
    members = {node.id: node for node in nodes.values() if node.id in config.members and node.role in DB_ROLES}
    witnesses = [node for node in nodes.values() if node.role == "etcd"]
    writer_probe = nodes.get(config.writer_probe_node_id)
    if len(members) != 2 or len(witnesses) != 1 or not writer_probe or writer_probe.role != "api":
        raise DemoUnavailable("같은 VPC의 등록 DB 두 대, etcd 투표 노드, 쓰기 확인용 API를 확인하세요.")
    (witness,) = witnesses
    if len({node.availability_zone for node in [*members.values(), witness]}) != 3:
        raise DemoUnavailable("DB 두 대와 etcd 투표 노드가 서로 다른 AZ에 있어야 합니다.")

    name = f"{stack.vpc_project or stack.project}-db"
    balancers = [item for item in elb.describe_load_balancers(Names=[name])["LoadBalancers"]
                 if item.get("Type") == "network" and item.get("Scheme") == "internal"
                 and item.get("State", {}).get("Code") == "active" and item.get("VpcId") == inventory.vpc.id]
    if len(balancers) != 1:
        raise DemoUnavailable("이 VPC의 내부 DB Writer NLB를 확인할 수 없습니다.")
    edge_arn = balancers[0]["LoadBalancerArn"]
    groups = [item for page in elb.get_paginator("describe_target_groups").paginate(LoadBalancerArn=edge_arn)
              for item in page["TargetGroups"] if (item.get("VpcId"), item.get("TargetType"), item.get("Protocol"),
                    item.get("Port"), item.get("HealthCheckProtocol"), item.get("HealthCheckPort"), item.get("HealthCheckPath"))
              == (inventory.vpc.id, "instance", "TCP", 5432, "HTTP", "8008", "/primary")
              and item.get("Matcher", {}).get("HttpCode") == "200"]
    if len(groups) != 1:
        raise DemoUnavailable("Patroni Primary를 확인하는 Writer 대상 그룹을 찾을 수 없습니다.")
    group_arn = groups[0]["TargetGroupArn"]
    listeners = [item for page in elb.get_paginator("describe_listeners").paginate(LoadBalancerArn=edge_arn)
                 for item in page["Listeners"] if item.get("Protocol") == "TCP" and item.get("Port") == 5432]
    forwards = forward_groups(listeners[0].get("DefaultActions", [])) if len(listeners) == 1 else []
    if len(forwards) != 1 or forwards[0].group_arn != group_arn or forwards[0].weight == 0:
        raise DemoUnavailable("내부 DB Writer 리스너의 전달 경로를 확인할 수 없습니다.")
    targets = elb.describe_target_health(TargetGroupArn=group_arn)["TargetHealthDescriptions"]
    health = {item["Target"]["Id"]: item["TargetHealth"]["State"] for item in targets if item["Target"].get("Port") == 5432}
    if set(health) != set(members) or len(targets) != 2:
        raise DemoUnavailable("Writer NLB에 등록된 EC2가 승인한 DB 두 대와 일치해야 합니다.")
    leaders = [node for node in members.values() if health[node.id] == "healthy" and node.state == "running"]
    if not run and len(leaders) != 1:
        raise DemoUnavailable("한 대의 현재 Primary가 확인된 후 DB 시연을 실행할 수 있습니다.")
    node = members[run.target.id] if run else leaders[0]
    standby = next(member for member in members.values() if member.id != node.id)
    return DatabaseRoute(edge_arn, group_arn, node, standby, witness, writer_probe, health, config.members[node.id])
