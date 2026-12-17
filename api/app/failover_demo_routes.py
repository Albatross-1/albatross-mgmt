"""Resolve demonstration targets against the live resources of a single VPC."""  # 모의 장애 요청의 용도와 사용 조건을 설명한다

import json  # 모의 장애 요청에 필요한 json 모듈을 불러온다
import re  # 모의 장애 요청에 필요한 re 모듈을 불러온다
from dataclasses import dataclass  # dataclasses에서 dataclass을 가져온다
from datetime import UTC, datetime, timedelta  # datetime에서 UTC 등 3개 이름을 가져온다
from fnmatch import fnmatchcase  # fnmatch에서 fnmatchcase를 가져온다
from typing import Annotated  # typing에서 Annotated를 가져온다
from urllib.parse import urlsplit  # urllib.parse에서 urlsplit을 가져온다

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator  # pydantic에서 BaseModel 등 5개 이름을 가져온다

from .failover_demo_policy import DB_ROLES, DOCUMENTS, PROXY_DOCUMENT, DemoUnavailable  # failover_demo_policy에서 DB_ROLES 등 4개 이름을 가져온다
from .failover_demo_state import DemoNode, DemoResponse, DemoRun  # failover_demo_state에서 DemoNode 등 3개 이름을 가져온다
from .inventory import Instance  # inventory에서 Instance를 가져온다
from .stacks import StackConfig, VpcId  # stacks에서 StackConfig, VpcId를 가져온다
from .traffic import Edge, GroupHealth, Probe, Target, forward_groups, observe_traffic, target_health  # traffic에서 Edge 등 7개 이름을 가져온다

WEB_PATH = "/healthz"  # Web 경로를 현재 값에 맞춰 구성한다
API_PATH = "/api/v1/utils/db-readiness/"  # API 경로를 현재 값에 맞춰 구성한다
APP_PATHS = {"web": WEB_PATH, "api": API_PATH}  # 모의 장애 요청의 애플리케이션 경로 목록을 정한다
APP_PORTS = {"web": 80, "api": 8000}  # 모의 장애 요청의 APP_PORTS을 정한다
NodeId = Annotated[str, StringConstraints(pattern=r"^i-[0-9a-f]{8}([0-9a-f]{9})?$")]  # 모의 장애 요청의 노드 ID를 정한다
TemplateId = Annotated[str, StringConstraints(pattern=r"^EXT[a-zA-Z0-9]+$", max_length=64)]  # 모의 장애 요청의 템플릿 ID를 정한다


class AppTarget(BaseModel):  # 모의 장애 요청 요청이나 응답에서 AppTarget을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다

    node_id: NodeId  # 노드 ID 필드의 자료형을 지정한다
    fis_template_id: TemplateId | None = None  # FIS 템플릿 ID 값이 아직 없음을 나타낸다


class ApiTarget(AppTarget):  # 모의 장애 요청 관련 데이터와 동작을 ApiTarget 클래스에 모은다
    proxy_probe_node_id: NodeId | None = None  # 프록시 응답 검사 노드 ID 값이 아직 없음을 나타낸다


class DbTarget(BaseModel):  # 모의 장애 요청 요청이나 응답에서 DbTarget을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다

    members: dict[NodeId, TemplateId | None] = Field(min_length=2, max_length=2)  # members 필드의 허용값과 기본 동작을 지정한다
    writer_probe_node_id: NodeId  # Writer 응답 검사 노드 ID 필드의 자료형을 지정한다


class DemoConfig(BaseModel):  # 모의 장애 요청 요청이나 응답에서 DemoConfig을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다

    vpc_id: VpcId  # VPC ID 필드의 자료형을 지정한다
    node_id: NodeId | None = None  # 노드 ID 값이 아직 없음을 나타낸다
    fis_template_id: TemplateId | None = None  # FIS 템플릿 ID 값이 아직 없음을 나타낸다
    web: AppTarget | list[AppTarget] | None = None  # Web 값이 아직 없음을 나타낸다
    api: ApiTarget | list[ApiTarget] | None = None  # API 값이 아직 없음을 나타낸다
    db: DbTarget | None = None  # DB 값이 아직 없음을 나타낸다

    @model_validator(mode="after")  # 모델 검증 과정에서 아래 검사를 수행한다
    def legacy_web(self):  # 모의 장애 요청 입력값이 모델의 조건에 맞는지 검증한다
        if (self.fis_template_id and not self.node_id) or (self.web and self.node_id):  # self.fis_template_id 조건이 성립하지 않는 경우를 처리한다
            raise ValueError("Use either a web target or the legacy web node_id and template")  # 모의 장애 요청에서 ValueError을 호출부에 전달한다
        if self.node_id:  # self.node_id 조건에 따라 모의 장애 요청 처리를 나눈다
            self.web = AppTarget(node_id=self.node_id, fis_template_id=self.fis_template_id)  # AppTarget 호출 결과를 Web 값으로 사용한다
        if not (self.web or self.api or self.db):  # self.web 조건이 성립하지 않는 경우를 처리한다
            raise ValueError("At least one workload must be registered")  # 모의 장애 요청에서 ValueError을 호출부에 전달한다
        for targets in (self.web, self.api):  # 모의 장애 요청에서 대상 목록을 하나씩 처리한다
            if isinstance(targets, list) and len({target.node_id for target in targets}) != len(targets):  # 모의 장애 요청 값의 자료형을 검사한다
                raise ValueError("An EC2 can be registered only once per workload")  # 모의 장애 요청에서 ValueError을 호출부에 전달한다
        return self  # self을 호출부에 반환한다

    def app_target(self, workload: str, node_id: str | None = None) -> AppTarget | None:  # 모의 장애 요청의 app_target 결과를 AppTarget | None 형식으로 반환한다
        targets = self.web if workload == "web" else self.api  # 대상 목록 값을 결정할 조건을 비교한다
        if isinstance(targets, list):  # 모의 장애 요청 값의 자료형을 검사한다
            return next((target for target in targets if node_id is None or target.node_id == node_id), None)  # next 호출 결과를 반환한다
        return targets if targets and (node_id is None or targets.node_id == node_id) else None  # 모의 장애 요청의 조건 충족 여부를 반환한다

    def includes(self, run: DemoRun) -> bool:  # 모의 장애 요청에서 includes 조건을 판정한다
        if run.workload == "db":  # run.workload 값이 비교 기준과 일치하는지 확인한다
            return bool(self.db and run.standby and set(self.db.members) == {run.target.id, run.standby.id})  # bool 호출 결과를 반환한다
        return self.app_target(run.workload, run.target.id) is not None  # app_target 호출 결과를 반환한다

    def template_for(self, run: DemoRun) -> str | None:  # 모의 장애 요청의 template_for 결과를 str | None 형식으로 반환한다
        if run.workload == "db":  # run.workload 값이 비교 기준과 일치하는지 확인한다
            return self.db.members.get(run.target.id) if self.db else None  # get 호출 결과를 반환한다
        target = self.app_target(run.workload, run.target.id)  # app_target 호출 결과를 대상 값으로 사용한다
        return target.fis_template_id if target else None  # 모의 장애 요청 처리 결과를 호출부에 반환한다


def demo_node(instance: Instance) -> DemoNode:  # 모의 장애 요청의 demo_node 결과를 DemoNode 형식으로 반환한다
    return DemoNode(id=instance.id, name=instance.name or instance.id, zone=instance.availability_zone or "")  # DemoNode 호출 결과를 반환한다


@dataclass  # 선언한 필드를 기준으로 데이터 객체의 생성자를 만든다
class AppRoute:  # 모의 장애 요청 관련 데이터와 동작을 AppRoute 클래스에 모은다
    edge_arn: str  # 외부 진입점 ARN 필드의 자료형을 지정한다
    group_arn: str  # 그룹 ARN 필드의 자료형을 지정한다
    node: Instance  # 노드 필드의 자료형을 지정한다
    nodes: dict[str, Instance]  # 노드 목록 필드의 자료형을 지정한다
    targets: dict[str, Target]  # 대상 목록 필드의 자료형을 지정한다
    probes: list[Probe]  # 응답 검사 목록 필드의 자료형을 지정한다
    workload: str  # 워크로드 필드의 자료형을 지정한다
    fis_template_id: str | None  # FIS 템플릿 ID 필드의 자료형을 지정한다
    proxy: Instance | None = None  # 프록시 값이 아직 없음을 나타낸다
    proxy_host: str | None = None  # 프록시 호스트 값이 아직 없음을 나타낸다

    @property  # 계산 결과를 속성으로 읽을 수 있게 한다
    def target(self) -> Target | None:  # 대상을 호출 시점의 속성값으로 계산한다
        return self.targets.get(self.node.id)  # get 호출 결과를 반환한다

    def eligible(self, node_id: str) -> bool:  # 모의 장애 요청에서 eligible 조건을 판정한다
        candidate = self.nodes.get(node_id)  # get 호출 결과를 후보 값으로 사용한다
        return bool(candidate and candidate.state == "running" and candidate.availability_zone  # bool 호출 결과를 반환한다
                    and (self.proxy or (node_id in self.targets and self.targets[node_id].state == "healthy")))  # 정상 응답 조건도 함께 만족해야 한다

    def others(self) -> list[Instance]:  # 모의 장애 요청의 others 결과를 list[Instance] 형식으로 반환한다
        return sorted((node for node in self.nodes.values() if node.availability_zone != self.node.availability_zone  # sorted 호출 결과를 반환한다
                       and self.eligible(node.id)), key=lambda node: node.id)  # self.eligible 조건도 함께 만족해야 한다

    def ready(self) -> bool:  # 모의 장애 요청에서 ready 조건을 판정한다
        if self.proxy:  # self.proxy 조건에 따라 모의 장애 요청 처리를 나눈다
            return self.eligible(self.node.id) and bool(self.others())  # eligible 호출 결과를 반환한다
        since = datetime.now(UTC) - timedelta(seconds=20)  # 현재 시점을 since 값으로 기록한다
        return bool(self.eligible(self.node.id) and self.others()  # bool 호출 결과를 반환한다
                    and (self.response(since, original=True) or self.response(since, original=False)))  # self.response 조건도 함께 만족해야 한다

    def response(self, after: datetime, *, original: bool) -> DemoResponse | None:  # 모의 장애 요청의 response 결과를 DemoResponse | None 형식으로 반환한다
        for probe in self.probes:  # 모의 장애 요청에서 응답 검사를 하나씩 처리한다
            if (probe.edge_arn != self.edge_arn or probe.path != APP_PATHS[self.workload] or probe.outcome != "observed"  # probe.edge_arn 값이 비교 기준과 일치하는지 확인한다
                    or probe.started_at is None or probe.started_at <= after or probe.node_id is None  # 앞 조건이 거짓이면 이 조건도 검사한다
                    or probe.status_code is None or not 200 <= probe.status_code < 300 or not self.eligible(probe.node_id)):  # 앞 조건이 거짓이면 이 조건도 검사한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            responder = self.nodes[probe.node_id]  # 지정한 위치에서 responder을 읽는다
            expected = responder.id == self.node.id if original else responder.availability_zone != self.node.availability_zone  # 예상 값을 결정할 조건을 비교한다
            if expected:  # 예상 조건에 따라 모의 장애 요청 처리를 나눈다
                return DemoResponse(node=demo_node(responder), http_status=probe.status_code, requested_at=probe.started_at)  # DemoResponse 호출 결과를 반환한다
        return None  # 모의 장애 요청 결과가 없음을 반환한다


def public_listener(stack: StackConfig, edges: list[Edge]):  # 스택, edges을 받아 모의 장애 요청의 public_listener 작업을 처리한다
    probe = stack.alb_probe  # 모의 장애 요청의 응답 검사를 정한다
    origin = urlsplit(probe.origin) if probe else None  # 조건에 맞춰 출처를 선택한다
    if not origin or origin.scheme != "https":  # 출처 값이 비교 기준과 일치하는지 확인한다
        raise DemoUnavailable("실습 VPC의 공개 HTTPS 확인 경로를 등록하세요.")  # 모의 장애 요청에서 DemoUnavailable를 호출부에 전달한다
    matches = [edge for edge in edges if edge.name == probe.name and edge.scheme == "internet-facing"  # matches 값을 결정할 조건을 비교한다
               and edge.state == "active"]  # edge.state 조건도 함께 만족해야 한다
    if len(matches) != 1:  # 모의 장애 요청에서 항목 수가 허용 범위에 있는지 확인한다
        raise DemoUnavailable("등록한 공개 ALB를 확인할 수 없습니다.")  # 모의 장애 요청에서 DemoUnavailable를 호출부에 전달한다
    (edge,) = matches  # 외부 진입점을 public_listener 처리에 사용한다
    listeners = [listener for listener in edge.listeners if listener.protocol == "HTTPS" and listener.port == (origin.port or 443)]  # listeners 값을 결정할 조건을 비교한다
    if len(listeners) != 1:  # 모의 장애 요청에서 항목 수가 허용 범위에 있는지 확인한다
        raise DemoUnavailable("공개 ALB의 HTTPS 리스너를 확인할 수 없습니다.")  # 모의 장애 요청에서 DemoUnavailable를 호출부에 전달한다
    return edge, listeners[0]  # 모의 장애 요청 처리 결과를 호출부에 반환한다


def single_app_group(edge, rules, role):  # 외부 진입점, rules을 받아 모의 장애 요청의 single_app_group 작업을 처리한다
    if len(rules) == 1 and len(rules[0].forward) == 1:  # 모의 장애 요청에서 항목 수가 허용 범위에 있는지 확인한다
        (forward,) = rules[0].forward  # forward를 single_app_group 처리에 사용한다
        if forward.weight != 0:  # forward.weight 값이 비교 기준과 일치하는지 확인한다
            for group in edge.groups:  # 모의 장애 요청에서 그룹을 하나씩 처리한다
                if (group.arn == forward.group_arn and group.target_type == "instance"  # group.arn 값이 비교 기준과 일치하는지 확인한다
                        and group.port == APP_PORTS[role]):  # group.port 조건도 함께 만족해야 한다
                    return group  # 그룹을 호출부에 반환한다
    raise DemoUnavailable("승인한 서비스 EC2로 직접 연결하는 ALB 대상 그룹을 확인할 수 없습니다.")  # 모의 장애 요청에서 DemoUnavailable를 호출부에 전달한다


def app_route(stack, inventory, edges, elb, role, config: AppTarget, *, automatic=False) -> AppRoute:  # 모의 장애 요청의 app_route 결과를 AppRoute 형식으로 반환한다
    nodes = {node.id: node for node in inventory.instances if node.role == role and node.availability_zone}  # 노드 목록 값을 결정할 조건을 비교한다
    node = nodes.get(config.node_id)  # get 호출 결과를 노드 값으로 사용한다
    if not node:  # 노드 조건이 성립하지 않는 경우를 처리한다
        raise DemoUnavailable("등록한 서비스 EC2와 가용 영역을 확인할 수 없습니다.")  # 모의 장애 요청에서 DemoUnavailable를 호출부에 전달한다
    edge, listener = public_listener(stack, edges)  # 외부 진입점, 리스너를 결과에서 나누어 받는다
    defaults = [rule for rule in listener.routes if rule.default]  # defaults 값을 결정할 조건을 비교한다
    if role == "web":  # 역할 값이 비교 기준과 일치하는지 확인한다
        group = single_app_group(edge, defaults, "web")  # single_app_group 호출 결과를 그룹 값으로 사용한다
    else:  # 모의 장애 요청에서 앞 조건에 해당하지 않는 경우를 처리한다
        api_rules = [rule for rule in listener.routes if not rule.default  # api_rules 값을 결정할 조건을 비교한다
                     and any(fnmatchcase(API_PATH, path) for path in rule.paths)]  # any 조건도 함께 만족해야 한다
        if not api_rules:  # api_rules 조건이 성립하지 않는 경우를 처리한다
            return proxied_api(stack, inventory, edges, elb, config, node, nodes, edge, defaults, automatic=automatic)  # proxied_api 호출 결과를 반환한다
        if any(rule.hosts or rule.other_conditions for rule in api_rules):  # 모의 장애 요청에서 항목 중 하나라도 조건을 만족하는지 확인한다
            raise DemoUnavailable("공개 ALB에서 FastAPI 확인 요청의 전달 경로를 확정할 수 없습니다.")  # 모의 장애 요청에서 DemoUnavailable를 호출부에 전달한다
        group = single_app_group(edge, api_rules, "api")  # single_app_group 호출 결과를 그룹 값으로 사용한다
    scoped = edge.model_copy(update={"groups": [group]})  # model_copy 호출 결과를 scoped 값으로 사용한다
    (health,) = target_health(elb, [scoped], inventory)  # 상태 검사를 app_route 처리에 사용한다
    targets = {item.id: item for item in health.targets if item.node_id == item.id and item.port in (None, group.port)}  # 대상 목록 값을 결정할 조건을 비교한다
    probe = stack.alb_probe  # 모의 장애 요청의 응답 검사를 정한다
    probes = observe_traffic(probe.origin, json.dumps([APP_PATHS[role]]), edge.name, [scoped],  # 응답 검사 목록을 JSON 문자열로 직렬화한다
                            [GroupHealth(group_arn=group.arn, targets=list(targets.values()))],  # 그룹 상태 검사를 app_route 처리에 사용한다
                            ca_file=str(probe.ca_file) if probe.ca_file else None, bind_alb=automatic,  # 조건에 맞춰 ca_file를 선택한다
                            lab_certificate=probe._lab_certificate)  # 모의 장애 요청의 lab_certificate를 정한다
    return AppRoute(edge.arn, group.arn, node, nodes, targets, probes, role, config.fis_template_id)  # AppRoute 호출 결과를 반환한다


def proxied_api(stack, inventory, edges, elb, config: ApiTarget, node, nodes, web_edge, defaults, *, automatic=False):  # 스택, 인벤토리를 받아 모의 장애 요청의 proxied_api 작업을 처리한다
    web_group = single_app_group(web_edge, defaults, "web")  # single_app_group 호출 결과를 Web 그룹 값으로 사용한다
    web = web_edge.model_copy(update={"groups": [web_group]})  # model_copy 호출 결과를 Web 값으로 사용한다
    healthy_web = {target.node_id for target in target_health(elb, [web], inventory)[0].targets  # 정상 응답 Web 값을 결정할 조건을 비교한다
                   if target.state == "healthy" and target.node_id == target.id and target.port in (None, web_group.port)}  # target.state 값이 비교 기준과 일치하는지 확인한다
    candidates = sorted(  # sorted 호출 결과를 candidates 값으로 사용한다
        (item for item in inventory.instances if item.id in healthy_web and item.role == "web" and item.state == "running"  # 모의 장애 요청 값과 기대값을 비교한다
         and (automatic or item.id == config.proxy_probe_node_id)),  # 자동 조건도 함께 만족해야 한다
        key=lambda item: (item.availability_zone == node.availability_zone, item.id),  # 키 값을 결정할 조건을 비교한다
    )  # proxied_api의 인수 구성을 마친다
    if not candidates:  # candidates 조건이 성립하지 않는 경우를 처리한다
        raise DemoUnavailable("내부 API 경로를 확인할 공개 ALB의 정상 Web EC2가 필요합니다.")  # 모의 장애 요청에서 DemoUnavailable를 호출부에 전달한다
    proxy = candidates[0]  # 지정한 위치에서 프록시를 읽는다
    project = stack.vpc_project or stack.project  # 프로젝트 값을 결정할 조건을 비교한다
    candidates = [(edge, group) for edge in edges if edge.name == f"{project}-int" and edge.scheme == "internal"  # candidates 값을 결정할 조건을 비교한다
                  and edge.state == "active" for group in edge.groups if group.name == f"{project}-apiproxy"  # edge.state 조건도 함께 만족해야 한다
                  and group.target_type == "ip" and group.port == 8181  # group.target_type 조건도 함께 만족해야 한다
                  and any(listener.protocol == "HTTP" and listener.port == 80 and any(  # any 조건도 함께 만족해야 한다
                      rule.default and len(rule.forward) == 1 and rule.forward[0].group_arn == group.arn  # 모의 장애 요청 값과 기대값을 비교한다
                      and rule.forward[0].weight != 0 for rule in listener.routes) for listener in edge.listeners)]  # rule.forward 조건도 함께 만족해야 한다
    if len(candidates) != 1:  # 모의 장애 요청에서 항목 수가 허용 범위에 있는지 확인한다
        raise DemoUnavailable("스택의 내부 FastAPI ALB와 프록시 대상 그룹을 확인할 수 없습니다.")  # 모의 장애 요청에서 DemoUnavailable를 호출부에 전달한다
    (edge, group), = candidates  # 외부 진입점을 proxied_api 처리에 사용한다
    host = edge.dns_name or ""  # 호스트 값을 결정할 조건을 비교한다
    if not re.fullmatch(rf"internal-[a-z0-9-]+\.{re.escape(stack.region)}\.elb\.amazonaws\.com(?:\.cn)?", host):  # re.fullmatch 조건이 성립하지 않는 경우를 처리한다
        raise DemoUnavailable("AWS에서 확인한 내부 FastAPI ALB 주소를 사용할 수 없습니다.")  # 모의 장애 요청에서 DemoUnavailable를 호출부에 전달한다
    scoped = edge.model_copy(update={"groups": [group]})  # model_copy 호출 결과를 scoped 값으로 사용한다
    if sum(item.state == "healthy" for item in target_health(elb, [scoped], inventory)[0].targets) < 2:  # 정상 응답 값이 비교 기준과 일치하는지 확인한다
        raise DemoUnavailable("내부 FastAPI 경로의 프록시 두 대가 정상이어야 합니다.")  # 모의 장애 요청에서 DemoUnavailable를 호출부에 전달한다
    return AppRoute(edge.arn, group.arn, node, nodes, {}, [], "api", config.fis_template_id, proxy, host)  # AppRoute 호출 결과를 반환한다


@dataclass  # 선언한 필드를 기준으로 데이터 객체의 생성자를 만든다
class DatabaseRoute:  # 모의 장애 요청 관련 데이터와 동작을 DatabaseRoute 클래스에 모은다
    edge_arn: str  # 외부 진입점 ARN 필드의 자료형을 지정한다
    group_arn: str  # 그룹 ARN 필드의 자료형을 지정한다
    node: Instance  # 노드 필드의 자료형을 지정한다
    standby: Instance  # Standby 필드의 자료형을 지정한다
    witness: Instance  # witness 필드의 자료형을 지정한다
    writer_probe: Instance  # Writer 응답 검사 필드의 자료형을 지정한다
    health: dict[str, str]  # 상태 검사 필드의 자료형을 지정한다
    fis_template_id: str | None  # FIS 템플릿 ID 필드의 자료형을 지정한다

    @property  # 계산 결과를 속성으로 읽을 수 있게 한다
    def primary(self) -> Instance | None:  # Primary를 호출 시점의 속성값으로 계산한다
        possible = [node for node in (self.node, self.standby) if self.health.get(node.id) == "healthy" and node.state == "running"]  # 정상 응답 항목을 읽어 possible 값으로 사용한다
        return possible[0] if len(possible) == 1 else None  # 모의 장애 요청의 조건 충족 여부를 반환한다

    def ready(self) -> bool:  # 모의 장애 요청에서 ready 조건을 판정한다
        return bool(self.primary == self.node and self.health.get(self.standby.id) == "unhealthy"  # bool 호출 결과를 반환한다
                    and self.standby.state == self.witness.state == self.writer_probe.state == "running")  # self.standby.state 조건도 함께 만족해야 한다


def database_route(stack, inventory, elb, config: DbTarget, run: DemoRun | None) -> DatabaseRoute:  # 모의 장애 요청의 database_route 결과를 DatabaseRoute 형식으로 반환한다
    nodes = {node.id: node for node in inventory.instances if node.availability_zone and node.private_ip}  # 노드 목록 값을 결정할 조건을 비교한다
    members = {node.id: node for node in nodes.values() if node.id in config.members and node.role in DB_ROLES}  # members 값을 결정할 조건을 비교한다
    witnesses = [node for node in nodes.values() if node.role == "etcd"]  # witnesses 값을 결정할 조건을 비교한다
    writer_probe = nodes.get(config.writer_probe_node_id)  # get 호출 결과를 Writer 응답 검사 값으로 사용한다
    if len(members) != 2 or len(witnesses) != 1 or not writer_probe or writer_probe.role != "api":  # 모의 장애 요청에서 항목 수가 허용 범위에 있는지 확인한다
        raise DemoUnavailable("같은 VPC의 등록 DB 두 대, etcd 투표 노드, 쓰기 확인용 API를 확인하세요.")  # 모의 장애 요청에서 DemoUnavailable를 호출부에 전달한다
    (witness,) = witnesses  # witness을 database_route 처리에 사용한다
    if len({node.availability_zone for node in [*members.values(), witness]}) != 3:  # 모의 장애 요청에서 항목 수가 허용 범위에 있는지 확인한다
        raise DemoUnavailable("DB 두 대와 etcd 투표 노드가 서로 다른 AZ에 있어야 합니다.")  # 모의 장애 요청에서 DemoUnavailable를 호출부에 전달한다

    name = f"{stack.vpc_project or stack.project}-db"  # 이름 값을 결정할 조건을 비교한다
    balancers = [item for item in elb.describe_load_balancers(Names=[name])["LoadBalancers"]  # balancers 값을 결정할 조건을 비교한다
                 if item.get("Type") == "network" and item.get("Scheme") == "internal"  # 자료형 값이 비교 기준과 일치하는지 확인한다
                 and item.get("State", {}).get("Code") == "active" and item.get("VpcId") == inventory.vpc.id]  # 상태 조건도 함께 만족해야 한다
    if len(balancers) != 1:  # 모의 장애 요청에서 항목 수가 허용 범위에 있는지 확인한다
        raise DemoUnavailable("이 VPC의 내부 DB Writer NLB를 확인할 수 없습니다.")  # 모의 장애 요청에서 DemoUnavailable를 호출부에 전달한다
    edge_arn = balancers[0]["LoadBalancerArn"]  # 모의 장애 요청의 외부 진입점 ARN을 정한다
    groups = [item for page in elb.get_paginator("describe_target_groups").paginate(LoadBalancerArn=edge_arn)  # 그룹 목록 값을 결정할 조건을 비교한다
              for item in page["TargetGroups"] if (item.get("VpcId"), item.get("TargetType"), item.get("Protocol"),  # 모의 장애 요청에서 항목을 하나씩 처리한다
                    item.get("Port"), item.get("HealthCheckProtocol"), item.get("HealthCheckPort"), item.get("HealthCheckPath"))  # 모의 장애 요청에서 get을 호출한다
              == (inventory.vpc.id, "instance", "TCP", 5432, "HTTP", "8008", "/primary")  # 인벤토리를 database_route 처리에 사용한다
              and item.get("Matcher", {}).get("HttpCode") == "200"]  # Matcher 조건도 함께 만족해야 한다
    if len(groups) != 1:  # 모의 장애 요청에서 항목 수가 허용 범위에 있는지 확인한다
        raise DemoUnavailable("Patroni Primary를 확인하는 Writer 대상 그룹을 찾을 수 없습니다.")  # 모의 장애 요청에서 DemoUnavailable를 호출부에 전달한다
    group_arn = groups[0]["TargetGroupArn"]  # 모의 장애 요청의 그룹 ARN을 정한다
    listeners = [item for page in elb.get_paginator("describe_listeners").paginate(LoadBalancerArn=edge_arn)  # listeners 값을 결정할 조건을 비교한다
                 for item in page["Listeners"] if item.get("Protocol") == "TCP" and item.get("Port") == 5432]  # 모의 장애 요청에서 항목을 하나씩 처리한다
    forwards = forward_groups(listeners[0].get("DefaultActions", [])) if len(listeners) == 1 else []  # 기본 작업 목록 항목을 읽어 forwards 값으로 사용한다
    if len(forwards) != 1 or forwards[0].group_arn != group_arn or forwards[0].weight == 0:  # 모의 장애 요청에서 항목 수가 허용 범위에 있는지 확인한다
        raise DemoUnavailable("내부 DB Writer 리스너의 전달 경로를 확인할 수 없습니다.")  # 모의 장애 요청에서 DemoUnavailable를 호출부에 전달한다
    targets = elb.describe_target_health(TargetGroupArn=group_arn)["TargetHealthDescriptions"]  # describe_target_health 호출 결과를 대상 목록 값으로 사용한다
    health = {item["Target"]["Id"]: item["TargetHealth"]["State"] for item in targets if item["Target"].get("Port") == 5432}  # 대상 항목을 읽어 상태 검사 값으로 사용한다
    if set(health) != set(members) or len(targets) != 2:  # set 값이 비교 기준과 일치하는지 확인한다
        raise DemoUnavailable("Writer NLB에 등록된 EC2가 승인한 DB 두 대와 일치해야 합니다.")  # 모의 장애 요청에서 DemoUnavailable를 호출부에 전달한다
    leaders = [node for node in members.values() if health[node.id] == "healthy" and node.state == "running"]  # leaders 값을 결정할 조건을 비교한다
    if not run and len(leaders) != 1:  # 실행 값이 비교 기준과 일치하는지 확인한다
        raise DemoUnavailable("한 대의 현재 Primary가 확인된 후 DB 시연을 실행할 수 있습니다.")  # 모의 장애 요청에서 DemoUnavailable를 호출부에 전달한다
    node = members[run.target.id] if run else leaders[0]  # 조건에 맞춰 노드를 선택한다
    standby = next(member for member in members.values() if member.id != node.id)  # Standby 값을 결정할 조건을 비교한다
    return DatabaseRoute(edge_arn, group_arn, node, standby, witness, writer_probe, health, config.members[node.id])  # DatabaseRoute 호출 결과를 반환한다
