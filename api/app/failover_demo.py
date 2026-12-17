"""One-node failover demonstrations with independently observed system recovery."""  # 모의 장애의 용도와 사용 조건을 설명한다

import asyncio  # 모의 장애에 필요한 asyncio 모듈을 불러온다
import logging  # 모의 장애에 필요한 logging 모듈을 불러온다
import os  # 모의 장애에 필요한 os 모듈을 불러온다
import sqlite3  # 모의 장애에 필요한 sqlite3 모듈을 불러온다
from contextlib import contextmanager  # contextlib에서 contextmanager을 가져온다
from dataclasses import dataclass, field, replace  # dataclasses에서 dataclass 등 3개 이름을 가져온다
from datetime import UTC, datetime, timedelta  # datetime에서 UTC 등 3개 이름을 가져온다
from typing import Annotated  # typing에서 Annotated를 가져온다
from uuid import UUID  # uuid에서 UUID를 가져온다

import psycopg  # 모의 장애에 필요한 psycopg 모듈을 불러온다
from botocore.exceptions import BotoCoreError, ClientError  # botocore.exceptions에서 BotoCoreError, ClientError을 가져온다
from fastapi import APIRouter, Depends, Header, HTTPException, Response  # fastapi에서 APIRouter 등 5개 이름을 가져온다
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter  # pydantic에서 BaseModel 등 4개 이름을 가져온다

from .auth import require_same_origin, require_session  # auth에서 require_same_origin, require_session을 가져온다
from .failover_demo_checks import database_ready, observe_proxy, proxy_ready  # failover_demo_checks에서 database_ready 등 3개 이름을 가져온다
from .failover_demo_policy import DOCUMENTS, PROXY_DOCUMENT, DemoUnavailable, verify_fis_template  # failover_demo_policy에서 DOCUMENTS 등 4개 이름을 가져온다
from .failover_demo_recovery import require_manual_monitors, monitor_ids, monitor_start, require_monitors  # failover_demo_recovery에서 require_manual_monitors 등 4개 이름을 가져온다
from .failover_demo_routes import (  # failover_demo_routes 모듈에서 모의 장애에 필요한 이름을 가져온다
    AppRoute, DatabaseRoute, DemoConfig, NodeId, app_route, database_route, demo_node,  # 애플리케이션 경로를 관련 항목에 포함한다
)  # 모의 장애의 인수 구성을 마친다
from .failover_demo_selection import (  # failover_demo_selection 모듈에서 모의 장애에 필요한 이름을 가져온다
    DemoSelection, automatic_config, automatic_probe, managed_inventory, managed_vpc, verify_document,  # 모의 장애 선택 정보를 관련 항목에 포함한다
)  # 모의 장애의 인수 구성을 마친다
from .failover_demo_state import (  # failover_demo_state 모듈에서 모의 장애에 필요한 이름을 가져온다
    ACTIVE, CONFIG, WORKLOADS, DemoEvent, DemoKind, DemoNode, DemoRun, DemoStore, DemoWorkload,  # 활성을 관련 항목에 포함한다
    recent_events,  # recent_events을 관련 항목에 포함한다
)  # 모의 장애의 인수 구성을 마친다
from .inventory import tag  # inventory에서 tag을 가져온다
from .service_lifecycle import service_store  # service_lifecycle에서 service_store를 가져온다
from .stack_state import api_roots, web_state_scope  # stack_state에서 api_roots, web_state_scope를 가져온다
from .stacks import StackConfig, StackId, VpcId, selected_stack, web_registry_path  # stacks에서 StackConfig 등 5개 이름을 가져온다
from .terraform_execution import ExecutionError, load_runner  # terraform_execution에서 ExecutionError, load_runner을 가져온다

logger = logging.getLogger(__name__)  # 모듈 이름으로 모의 장애 로그를 구분한다
from .failover.contracts import (  # failover.contracts 모듈에서 모의 장애에 필요한 이름을 가져온다
    SSM_END,  # SSM 종료를 관련 항목에 포함한다
    FIS_END,  # FIS 종료를 관련 항목에 포함한다
    OBSERVATION_WINDOW,  # OBSERVATION_WINDOW를 관련 항목에 포함한다
    MANUAL_WAIT,  # 수동 대기를 관련 항목에 포함한다
    WORKLOAD_NAMES,  # 워크로드 이름 목록을 관련 항목에 포함한다
    Route,  # 경로를 관련 항목에 포함한다
)  # 모의 장애의 인수 구성을 마친다
from .failover.provider import (  # failover.provider 모듈에서 모의 장애에 필요한 이름을 가져온다
    client,  # 클라이언트를 관련 항목에 포함한다
    ssm_command,  # SSM 명령을 관련 항목에 포함한다
    verify_ssm,  # verify_ssm을 관련 항목에 포함한다
    selected_fis_template,  # 선택한 FIS 템플릿을 관련 항목에 포함한다
    verify_ec2,  # verify_ec2를 관련 항목에 포함한다
    provider_status,  # provider_status을 관련 항목에 포함한다
    find_provider_id,  # find_provider_id를 관련 항목에 포함한다
)  # 모의 장애의 인수 구성을 마친다
from .failover.evidence import (  # failover.evidence 모듈에서 모의 장애에 필요한 이름을 가져온다
    matches_run,  # matches_run을 관련 항목에 포함한다
    outage_observed,  # outage_observed를 관련 항목에 포함한다
    application_evidence,  # application_evidence를 관련 항목에 포함한다
    database_evidence,  # 데이터베이스 판정 근거를 관련 항목에 포함한다
    observation_deadline,  # 관측 마감 시각을 관련 항목에 포함한다
    with_manual_request,  # with_manual_request을 관련 항목에 포함한다
    update_observation,  # 갱신 관측을 관련 항목에 포함한다
)  # 모의 장애의 인수 구성을 마친다


class StartDemo(DemoSelection):  # 모의 장애 관련 데이터와 동작을 StartDemo 클래스에 모은다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    kind: DemoKind  # 유형 필드의 자료형을 지정한다
    manual_start: bool = Field(default=False, strict=True)  # 수동 시작 필드의 허용값과 기본 동작을 지정한다
    replica_target: bool = Field(default=False, strict=True)  # 복제본 대상 필드의 허용값과 기본 동작을 지정한다
    workload: DemoWorkload = "web"  # 모의 장애의 워크로드를 정한다
    standby_id: NodeId | None = None  # Standby ID 값이 아직 없음을 나타낸다


class WorkloadView(BaseModel):  # 모의 장애 요청이나 응답에서 WorkloadView를 검증할 기준을 정한다
    edge_arn: str | None = None  # 외부 진입점 ARN 값이 아직 없음을 나타낸다
    group_arn: str | None = None  # 그룹 ARN 값이 아직 없음을 나타낸다
    target: DemoNode | None = None  # 대상 값이 아직 없음을 나타낸다
    standby: DemoNode | None = None  # Standby 값이 아직 없음을 나타낸다
    primary: DemoNode | None = None  # Primary 값이 아직 없음을 나타낸다
    service_enabled: bool = False  # 서비스 사용 여부를 거짓으로 설정한다
    ec2_enabled: bool = False  # EC2 사용 여부를 거짓으로 설정한다
    manual_start: bool = False  # 수동 시작을 거짓으로 설정한다
    replica_target: bool = False  # 복제본 대상을 거짓으로 설정한다
    ec2_message: str | None = None  # EC2 메시지 값이 아직 없음을 나타낸다
    autonomous_recovery: bool = True  # autonomous_recovery를 참으로 설정한다
    run: DemoRun | None = None  # 실행 값이 아직 없음을 나타낸다
    message: str | None = None  # 메시지 값이 아직 없음을 나타낸다


class DemoView(WorkloadView):  # 모의 장애 관련 데이터와 동작을 DemoView 클래스에 모은다
    stack_id: str  # 스택 ID 필드의 자료형을 지정한다
    vpc_id: str | None = None  # VPC ID 값이 아직 없음을 나타낸다
    scope: DemoSelection | None = None  # 범위 값이 아직 없음을 나타낸다
    workloads: dict[DemoWorkload, WorkloadView] = Field(default_factory=dict)  # 워크로드 목록 필드의 허용값과 기본 동작을 지정한다
    active_run: DemoRun | None = None  # 활성 실행 값이 아직 없음을 나타낸다


def demo_configurations() -> dict[str, DemoConfig]:  # 모의 장애의 demo_configurations 결과를 dict[str, DemoConfig] 형식으로 반환한다
    try:  # 모의 장애 작업 중 발생할 예외를 이 범위에서 처리한다
        settings = TypeAdapter(dict[StackId, DemoConfig]).validate_json(CONFIG.read_bytes())  # TypeAdapter 호출 결과를 설정 값으로 사용한다
    except FileNotFoundError:  # 모의 장애에서 FileNotFoundError을 받아 처리한다
        return {}  # 모의 장애 처리 결과를 호출부에 반환한다
    if len({item.vpc_id for item in settings.values()}) != len(settings):  # 모의 장애에서 항목 수가 허용 범위에 있는지 확인한다
        raise DemoUnavailable("같은 VPC에 시연 대상을 중복 등록할 수 없습니다.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
    return settings  # 설정을 호출부에 반환한다


@contextmanager  # 작업 전후의 자원 관리를 한 곳에서 처리한다
def mutation_errors():  # 모의 장애에서 mutation_errors 작업을 처리한다
    try:  # 모의 장애 작업 중 발생할 예외를 이 범위에서 처리한다
        yield  # 모의 장애 결과를 하나씩 넘기고 다음 호출을 기다린다
    except DemoUnavailable as exc:  # 모의 장애에서 DemoUnavailable를 받아 처리한다
        raise HTTPException(409, detail={"message": str(exc)}) from None  # 모의 장애 처리를 중단하고 message 오류를 알린다
    except (ExecutionError, psycopg.errors.UniqueViolation):  # 모의 장애에서 ExecutionError을 받아 처리한다
        raise HTTPException(409, detail={"message": "이 VPC에서 다른 작업이 진행 중입니다."}) from None  # 모의 장애 처리를 중단하고 message 오류를 알린다
    except (OSError, ValueError, sqlite3.Error, psycopg.Error, BotoCoreError, ClientError):  # 모의 장애에서 OSError, ValueError, Error을 받아 처리한다
        raise HTTPException(503, detail={"message": "시연 설정, AWS 실행 권한 또는 관리 작업 기록을 확인하세요."}) from None  # 모의 장애 처리를 중단하고 message 오류를 알린다


@contextmanager  # 작업 전후의 자원 관리를 한 곳에서 처리한다
def reserve_stack(stack: StackConfig, *, automatic: bool = False):  # 모의 장애에서 스택을 예약한다
    try:  # 모의 장애 작업 중 발생할 예외를 이 범위에서 처리한다
        runner = load_runner(stack)  # load_runner 호출 결과를 실행기 값으로 사용한다
    except ExecutionError as exc:  # 모의 장애에서 ExecutionError을 받아 처리한다
        if exc.code not in {"runner_disabled", "stack_observation_only", "target_unregistered"}:  # exc.code 조건이 성립하지 않는 경우를 처리한다
            raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
        if automatic:  # 자동 조건에 따라 모의 장애 처리를 나눈다
            raise DemoUnavailable("시연을 실행하려면 관리 VM의 Terraform 실행기와 작업 잠금이 필요합니다.") from None  # 모의 장애의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
        runner = None  # 실행기 값이 아직 없음을 나타낸다
    if runner:  # 실행기 조건에 따라 모의 장애 처리를 나눈다
        with runner.reserve():  # 모의 장애 처리 후 자원을 정리할 수 있게 범위를 정한다
            yield  # 모의 장애 결과를 하나씩 넘기고 다음 호출을 기다린다
    else:  # 모의 장애에서 앞 조건에 해당하지 않는 경우를 처리한다
        yield  # 모의 장애 결과를 하나씩 넘기고 다음 호출을 기다린다


def read_observations(stack, config, catalog):  # 모의 장애에서 관측 목록을 읽는다
    inventory, edges = catalog(stack)  # 인벤토리, edges을 결과에서 나누어 받는다
    if not inventory.vpc or inventory.vpc.id != config.vpc_id:  # 모의 장애의 VPC 식별자 조건을 검사한다
        raise DemoUnavailable("현재 VPC가 시연에 등록한 VPC와 다릅니다.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
    return inventory, edges  # 모의 장애 처리 결과를 호출부에 반환한다


def read_route(stack, config, inventory, edges, elb, workload, run=None, *, node_id=None, automatic=False) -> Route:  # 모의 장애에서 경로를 읽는다
    target = config.db if workload == "db" else config.app_target(workload, run.target.id if run else node_id)  # 대상 값을 결정할 조건을 비교한다
    if not target:  # 대상 조건이 성립하지 않는 경우를 처리한다
        raise DemoUnavailable(f"선택한 EC2를 실습용 {WORKLOAD_NAMES[workload]} 대상으로 등록하세요.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
    if workload == "db":  # 워크로드 값이 비교 기준과 일치하는지 확인한다
        return database_route(stack, inventory, elb, target, run)  # database_route 호출 결과를 반환한다
    return app_route(stack, inventory, edges, elb, workload, target, automatic=automatic)  # app_route 호출 결과를 반환한다


@dataclass  # 선언한 필드를 기준으로 데이터 객체의 생성자를 만든다
class ResolvedDemo:  # 모의 장애 관련 데이터와 동작을 ResolvedDemo 클래스에 모은다
    config: DemoConfig  # 설정 필드의 자료형을 지정한다
    route: Route  # 경로 필드의 자료형을 지정한다
    owner: str | None = None  # 소유자 값이 아직 없음을 나타낸다
    monitors: dict[str, str] = field(default_factory=dict)  # field 호출 결과를 monitors 값으로 사용한다

    @property  # 계산 결과를 속성으로 읽을 수 있게 한다
    def automatic(self) -> bool:  # 자동을 호출 시점의 속성값으로 계산한다
        return self.owner is not None  # 모의 장애 처리 결과를 호출부에 반환한다


def manual_target(config: DemoConfig | None, selection: DemoSelection) -> bool:  # 모의 장애에서 manual_target 조건을 판정한다
    if not config or selection.vpc_id != config.vpc_id:  # 모의 장애의 VPC 식별자 조건을 검사한다
        return False  # 모의 장애 조건의 판정 결과를 거짓으로 반환한다
    if selection.workload == "db":  # selection.workload 값이 비교 기준과 일치하는지 확인한다
        return bool(config.db and selection.node_id in config.db.members)  # bool 호출 결과를 반환한다
    return config.app_target(selection.workload, selection.node_id) is not None  # app_target 호출 결과를 반환한다


def resolve_selection(stack, config, selection: DemoSelection, catalog, ec2, elb, run=None) -> ResolvedDemo:  # 모의 장애에서 선택 정보를 확인한다
    use_manual = not run.automatic if run else manual_target(config, selection)  # 조건에 맞춰 use_manual을 선택한다
    if use_manual:  # use_manual 조건에 따라 모의 장애 처리를 나눈다
        if not manual_target(config, selection) or (run and not config.includes(run)):  # 수동 대상 조건이 성립하지 않는 경우를 처리한다
            raise DemoUnavailable("진행 중인 시연의 실습 대상 등록을 확인하세요.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
        inventory, edges = read_observations(stack, config, catalog)  # 인벤토리, edges을 결과에서 나누어 받는다
        route = read_route(stack, config, inventory, edges, elb(stack.region), selection.workload, run,  # read_route 호출 결과를 경로 값으로 사용한다
                           node_id=selection.node_id)  # 모의 장애의 노드 ID를 정한다
        return ResolvedDemo(config, route, monitors=monitor_ids(inventory))  # ResolvedDemo 호출 결과를 반환한다

    managed = managed_vpc(stack, selection.vpc_id, ec2(stack.region), client("sts", stack.region))  # managed_vpc 호출 결과를 관리 대상 값으로 사용한다
    scoped_stack = stack.model_copy(update={"project": managed.ownership.project, "vpc_id": selection.vpc_id})  # model_copy 호출 결과를 scoped_stack 값으로 사용한다
    inventory, edges = catalog(scoped_stack)  # 인벤토리, edges을 결과에서 나누어 받는다
    if (not inventory.vpc or inventory.vpc.id != selection.vpc_id  # 모의 장애의 VPC 식별자 조건을 검사한다
            or inventory.region != managed.ownership.region):  # 앞 조건이 거짓이면 이 조건도 검사한다
        raise DemoUnavailable("현재 AWS 인벤토리와 선택한 VPC·리전이 일치하지 않습니다.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
    inventory = managed_inventory(inventory, managed)  # managed_inventory 호출 결과를 인벤토리 값으로 사용한다
    config = automatic_config(selection, inventory)  # automatic_config 호출 결과를 설정 값으로 사용한다
    if run and not config.includes(run):  # 실행 조건이 성립하지 않는 경우를 처리한다
        raise DemoUnavailable("기록에 저장된 시연 대상이 이 VPC의 현재 구성과 일치하지 않습니다.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
    if selection.workload != "db":  # selection.workload 값이 비교 기준과 일치하는지 확인한다
        scoped_stack = scoped_stack.model_copy(update={"alb_probe": automatic_probe(scoped_stack, managed, edges)})  # model_copy 호출 결과를 scoped_stack 값으로 사용한다
    route = read_route(scoped_stack, config, inventory, edges, elb(stack.region), selection.workload, run,  # read_route 호출 결과를 경로 값으로 사용한다
                       node_id=selection.node_id, automatic=True)  # 모의 장애의 노드 ID를 정한다
    if any(arn.split(":")[3:5] != [stack.region, managed.ownership.account] for arn in (route.edge_arn, route.group_arn)):  # 모의 장애에서 항목 중 하나라도 조건을 만족하는지 확인한다
        raise DemoUnavailable("연결 경로와 선택한 VPC의 AWS 계정·리전이 일치하지 않습니다.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
    route.fis_template_id = managed.templates.get(selection.node_id)  # get 호출 결과를 route.fis_template_id 값으로 사용한다
    return ResolvedDemo(config, route, managed.ownership.account, monitor_ids(inventory))  # ResolvedDemo 호출 결과를 반환한다


def unavailable_reason(route: Route, workload: DemoWorkload) -> str:  # 모의 장애의 unavailable_reason 결과를 str 형식으로 반환한다
    if isinstance(route, DatabaseRoute):  # 모의 장애 값의 자료형을 검사한다
        return "DB Primary와 대기 서버, etcd 투표 노드, 쓰기 확인용 FastAPI가 모두 실행 중인지 확인하세요."  # 모의 장애 처리 결과를 호출부에 반환한다
    if route.node.state != "running":  # route.node.state 값이 비교 기준과 일치하는지 확인한다
        return "선택한 EC2가 실행 중일 때만 장애를 시연할 수 있습니다."  # 모의 장애 처리 결과를 호출부에 반환한다
    name = WORKLOAD_NAMES[workload]  # 지정한 위치에서 이름을 읽는다
    if not route.eligible(route.node.id):  # route.eligible 조건이 성립하지 않는 경우를 처리한다
        return f"선택한 서버의 {name} 서비스가 ALB 상태 검사를 통과하지 못했습니다. 예시 서비스와 대상 그룹을 확인하세요."  # 모의 장애 처리 결과를 호출부에 반환한다
    if not route.others():  # route.others 조건이 성립하지 않는 경우를 처리한다
        return f"요청을 대신 받을 다른 가용 영역의 정상 {name} 서버가 필요합니다."  # 모의 장애 처리 결과를 호출부에 반환한다
    probe = next(iter(route.probes), None)  # next 호출 결과를 응답 검사 값으로 사용한다
    if not probe or probe.outcome == "unreachable":  # 응답 검사 값이 비교 기준과 일치하는지 확인한다
        return "관리 VM이 공개 ALB에 연결하지 못했습니다. HTTPS 인증서와 관리 VM의 공인 IP에 대한 443 허용 여부를 확인하세요."  # 모의 장애 처리 결과를 호출부에 반환한다
    if probe.status_code and not 200 <= probe.status_code < 300:  # probe.status_code 조건이 성립하지 않는 경우를 처리한다
        return f"{name} 상태 확인 요청에 HTTP {probe.status_code} 응답이 왔습니다. 예시 서비스 상태를 확인하세요."  # 모의 장애 처리 결과를 호출부에 반환한다
    return f"{name} 응답에서 현재 대상 그룹의 EC2를 확인하지 못했습니다. 서비스 배포와 응답 헤더를 확인하세요."  # 모의 장애 처리 결과를 호출부에 반환한다


def verify_observation_documents(ssm, route: Route):  # 모의 장애에서 verify_observation_documents을 호출할 때 필요한 입력과 처리 순서를 정의한다
    if isinstance(route, DatabaseRoute):  # 모의 장애 값의 자료형을 검사한다
        verify_document(ssm, DOCUMENTS["db"])  # 모의 장애에서 verify_document을 호출한다
        verify_document(ssm, DOCUMENTS["api"])  # 모의 장애에서 verify_document을 호출한다
    elif route.proxy:  # route.proxy 조건에 따라 모의 장애 처리를 나눈다
        verify_document(ssm, DOCUMENTS["api"])  # 모의 장애에서 verify_document을 호출한다
        verify_document(ssm, PROXY_DOCUMENT)  # 모의 장애에서 verify_document을 호출한다


def verify_service_recovery(ssm, route: Route, workload: DemoWorkload):  # 모의 장애에서 서비스 복구를 검증한다
    if isinstance(route, AppRoute) and not route.proxy:  # 모의 장애 값의 자료형을 검사한다
        verify_document(ssm, DOCUMENTS[workload])  # 모의 장애에서 verify_document을 호출한다
    verify_ssm(ssm, route.node.id)  # 모의 장애에서 verify_ssm을 호출한다


def run_selection(run: DemoRun) -> DemoSelection:  # 모의 장애에서 선택 정보를 실행한다
    return DemoSelection(vpc_id=run.vpc_id, node_id=run.target.id, workload=run.workload)  # DemoSelection 호출 결과를 반환한다


def observe_run(store: DemoStore, run: DemoRun, config: DemoConfig, route: Route, region: str):  # 현재 관측 결과를 기존 모의 장애 실행과 대조한다
    now = datetime.now(UTC)  # 현재 시점을 now 값으로 기록한다
    if not matches_run(run, route):  # matches_run 조건이 성립하지 않는 경우를 처리한다
        raise DemoUnavailable("관측 대상이 시연을 시작한 서버와 다릅니다.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
    if not run.provider_id and now - run.started_at > timedelta(seconds=10):  # run.provider_id 조건이 성립하지 않는 경우를 처리한다
        if provider_id := find_provider_id(run, config, region):  # provider_id 조건에 따라 모의 장애 처리를 나눈다
            run = store.update(run, run.model_copy(update={  # update 호출 결과를 실행 값으로 사용한다
                "provider_id": provider_id, "phase": "running", "accepted_at": now, "message": None,  # provider_id 항목에 대응하는 값을 지정한다
            }))  # observe_run의 처리 범위를 닫는다
    evidence = {}  # 판정 근거 항목을 모을 빈 공간을 준비한다
    provider = provider_status(run, region, evidence)  # provider_status 호출 결과를 provider 값으로 사용한다
    if run.kind == "ec2" and run.outage_at and not run.ec2_running_at and route.node.state == "running":  # run.kind 값이 비교 기준과 일치하는지 확인한다
        evidence["ec2_running_at"] = now  # 판정 근거에 키별 값을 기록한다
    evidence.update(monitor_start(run.model_copy(update=evidence), region, now))  # 판정 근거를 갱신한다
    observed = run.model_copy(update=evidence) if evidence else run  # 조건에 맞춰 관측을 선택한다
    ssm = client("ssm", region) if isinstance(route, DatabaseRoute) or route.proxy else None  # SSM 값을 결정할 조건을 비교한다
    if ssm is not None and (run.automatic or run.autonomous):  # SSM 값이 있는지 확인한다
        verify_observation_documents(ssm, route)  # 모의 장애에서 verify_observation_documents을 호출한다
    if isinstance(route, AppRoute) and route.proxy and (  # 모의 장애 값의 자료형을 검사한다
        run.outage_at or provider in (FIS_END if run.kind == "ec2" else SSM_END) or now >= observation_deadline(run)  # 모의 장애 값과 기대값을 비교한다
    ):  # observe_run의 인수 구성을 마친다
        observe_proxy(ssm, route)  # 모의 장애에서 observe_proxy를 호출한다
    updated = update_observation(with_manual_request(observed), route, provider, datetime.now(UTC), ssm)  # 현재 시점을 수정 값으로 기록한다
    saved = store.update(run, updated)  # update 호출 결과를 저장된 값으로 사용한다
    sync_server_recovery(saved)  # 모의 장애에서 sync_server_recovery를 호출한다
    return saved, provider  # 모의 장애 처리 결과를 호출부에 반환한다


def server_recovery_scope_matches(stack: StackConfig, run: DemoRun, region: str, account: str) -> bool:  # 모의 장애에서 server_recovery_scope_matches 조건을 판정한다
    if stack.vpc_id:  # 모의 장애의 VPC 식별자 조건을 검사한다
        return stack.vpc_id == run.vpc_id  # 모의 장애의 조건 충족 여부를 반환한다
    # New VPCs can be replaced under the same stack ID. Bind the result to the live state.
    registry = web_registry_path()  # web_registry_path 호출 결과를 등록 정보 값으로 사용한다
    if stack.vpc_mode != "new" or not stack.terraform_lineage or not registry:  # stack.vpc_mode 값이 비교 기준과 일치하는지 확인한다
        return False  # 모의 장애 조건의 판정 결과를 거짓으로 반환한다
    try:  # 모의 장애 작업 중 발생할 예외를 이 범위에서 처리한다
        scope = web_state_scope(stack.model_dump(mode="json"), api_roots(registry))  # web_state_scope 호출 결과를 범위 값으로 사용한다
    except (OSError, ValueError, TypeError, KeyError, AttributeError):  # 모의 장애에서 OSError, ValueError, TypeError을 받아 처리한다
        return False  # 모의 장애 조건의 판정 결과를 거짓으로 반환한다
    return (scope.vpc_id, scope.region, scope.account) == (run.vpc_id, region, account)  # 모의 장애의 조건 충족 여부를 반환한다


def sync_server_recovery(run: DemoRun):  # 모의 장애에서 서버 복구를 동기화한다
    """Keep recovery attribution independent of whether another AZ was sampled."""  # 모의 장애의 용도와 사용 조건을 설명한다
    if run.manual_start or run.kind != "ec2" or run.workload not in ("web", "api", "db") or run.phase not in ("completed", "unverified"):  # run.manual_start 값이 비교 기준과 일치하는지 확인한다
        return  # 모의 장애 처리를 여기서 끝낸다
    reply = run.recovered_response  # 모의 장애의 reply를 정한다
    if (not run.outage_at or not run.monitor_start_at or not run.ec2_running_at or not run.finished_at  # run.outage_at 조건이 성립하지 않는 경우를 처리한다
            or not run.started_at <= run.outage_at < run.monitor_start_at <= run.ec2_running_at <= run.finished_at):  # 앞 조건이 거짓이면 이 조건도 검사한다
        return  # 모의 장애 처리를 여기서 끝낸다
    if run.workload == "db":  # run.workload 값이 비교 기준과 일치하는지 확인한다
        if (run.phase != "completed" or not run.db_write or not run.db_replica_rejoined_at  # run.phase 값이 비교 기준과 일치하는지 확인한다
                or not run.standby or run.db_write.node.id != run.standby.id  # 앞 조건이 거짓이면 이 조건도 검사한다
                or not run.monitor_start_at <= run.db_replica_rejoined_at <= run.finished_at):  # 앞 조건이 거짓이면 이 조건도 검사한다
            return  # 모의 장애 처리를 여기서 끝낸다
    elif (not reply or reply.node.id != run.target.id or reply.http_status != 200  # reply 값이 비교 기준과 일치하는지 확인한다
          or not run.monitor_start_at <= reply.requested_at <= run.finished_at):  # 앞 조건이 거짓이면 이 조건도 검사한다
        return  # 모의 장애 처리를 여기서 끝낸다
    try:  # 모의 장애 작업 중 발생할 예외를 이 범위에서 처리한다
        stack = selected_stack(run.stack_id)  # selected_stack 호출 결과를 스택 값으로 사용한다
        arn = run.group_arn.split(":")  # split 호출 결과를 ARN 값으로 사용한다
        if not stack or len(arn) < 6 or not arn[4].isdigit():  # 스택 조건이 성립하지 않는 경우를 처리한다
            return  # 모의 장애 처리를 여기서 끝낸다
        if not server_recovery_scope_matches(stack, run, arn[3], arn[4]):  # server_recovery_scope_matches 조건이 성립하지 않는 경우를 처리한다
            return  # 모의 장애 처리를 여기서 끝낸다
        tasks = service_store(run.stack_id, web_managed=bool(stack.terraform_lineage))  # service_store 호출 결과를 tasks 값으로 사용한다
        if tasks:  # tasks 조건에 따라 모의 장애 처리를 나눈다
            # HTTP can arrive slightly before the inventory poll sees the running state.
            tasks.record_monitored_start(  # 모의 장애에서 record_monitored_start을 호출한다
                stack=run.stack_id, vpc=run.vpc_id, account=arn[4],  # 모의 장애의 스택을 정한다
                instance=run.target.id, role=run.workload, name=run.target.name, demo_id=str(run.run_id),  # 모의 장애의 인스턴스를 정한다
                outage=run.outage_at.isoformat(), requested=run.monitor_start_at.isoformat(),  # isoformat 호출 결과를 outage 값으로 사용한다
                running=run.ec2_running_at.isoformat(), restored=run.finished_at.isoformat())  # isoformat 호출 결과를 실행 중인 값으로 사용한다
    except (OSError, ValueError, sqlite3.Error, HTTPException, ExecutionError):  # 모의 장애에서 OSError, ValueError, Error을 받아 처리한다
        logger.warning("Could not sync server recovery %s", run.run_id, exc_info=True)  # 모의 장애 처리 중 확인한 내용을 로그에 남긴다


def optional_configurations() -> dict[str, DemoConfig]:  # 모의 장애의 optional_configurations 결과를 dict[str, DemoConfig] 형식으로 반환한다
    try:  # 모의 장애 작업 중 발생할 예외를 이 범위에서 처리한다
        return demo_configurations()  # demo_configurations 호출 결과를 반환한다
    except (OSError, ValueError):  # 모의 장애에서 OSError, ValueError을 받아 처리한다
        logger.debug("Cannot read the optional manual failover demo configuration")  # 모의 장애 처리 중 확인한 내용을 로그에 남긴다
        return {}  # 모의 장애 처리 결과를 호출부에 반환한다


def collect_running_demos(catalog, elb, ec2):  # 모의 장애에서 running_demos을 수집한다
    settings = optional_configurations()  # optional_configurations 호출 결과를 설정 값으로 사용한다
    store = DemoStore()  # DemoStore 호출 결과를 저장소 값으로 사용한다
    active = store.active()  # active 호출 결과를 활성 값으로 사용한다
    for run in active:  # 모의 장애에서 실행을 하나씩 처리한다
        config = settings.get(run.stack_id)  # get 호출 결과를 설정 값으로 사용한다
        try:  # 모의 장애 작업 중 발생할 예외를 이 범위에서 처리한다
            stack = selected_stack(run.stack_id)  # selected_stack 호출 결과를 스택 값으로 사용한다
            if not stack:  # 스택 조건이 성립하지 않는 경우를 처리한다
                raise DemoUnavailable("등록한 스택을 찾을 수 없습니다.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
            resolved = resolve_selection(stack, config, run_selection(run), catalog, ec2, elb, run)  # resolve_selection 호출 결과를 resolved 값으로 사용한다
            if not matches_run(run, resolved.route):  # matches_run 조건이 성립하지 않는 경우를 처리한다
                raise DemoUnavailable("기록에 저장된 시연 대상의 연결 경로가 변경되었습니다.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
            observe_run(store, run, resolved.config, resolved.route, stack.region)  # 모의 장애에서 observe_run을 호출한다
        except (HTTPException, OSError, ValueError, BotoCoreError, ClientError):  # 모의 장애에서 HTTPException, OSError, ValueError을 받아 처리한다
            logger.debug("Failover demo observations unavailable for %s", run.stack_id)  # 모의 장애 처리 중 확인한 내용을 로그에 남긴다
            now = datetime.now(UTC)  # 현재 시점을 now 값으로 기록한다
            if now >= observation_deadline(with_manual_request(run)):  # now 조건에 따라 모의 장애 처리를 나눈다
                # Keep the original target and the evidence already recorded.
                store.update(run, run.model_copy(update={  # 저장소를 갱신한다
                    "phase": "unverified", "finished_at": now,  # 단계 항목에 대응하는 값을 지정한다
                    "message": "관측이 끊겨 자체 복구를 확인하지 못했습니다. 해당 VPC의 서버와 서비스를 확인하세요.",  # 메시지 값에 표시할 문구를 연결한다
                }))  # collect_running_demos의 처리 범위를 닫는다
    return bool(active)  # bool 호출 결과를 반환한다


async def observe_failover_demos(catalog, elb, ec2):  # 모의 장애에서 failover_demos을 관측한다
    while True:  # 모의 장애의 반복을 계속할 조건을 확인한다
        try:  # 모의 장애 작업 중 발생할 예외를 이 범위에서 처리한다
            active = await asyncio.to_thread(collect_running_demos, catalog, elb, ec2)  # 비동기 작업을 마친 뒤 활성을 받는다
        except (OSError, ValueError, psycopg.Error):  # 모의 장애에서 OSError, ValueError, Error을 받아 처리한다
            active = False  # 활성을 거짓으로 설정한다
            logger.debug("Cannot read failover demo configuration or history")  # 모의 장애 처리 중 확인한 내용을 로그에 남긴다
        await asyncio.sleep(2 if active else 5)  # 모의 장애에서 sleep을 호출한다


def replica_route(resolved, node_id):  # resolved, 노드 ID를 받아 모의 장애의 replica_route 작업을 처리한다
    route = resolved.route  # 모의 장애의 경로를 정한다
    if not isinstance(route, DatabaseRoute) or route.standby.id != node_id or not route.ready():  # 모의 장애에서 예상한 자료형과 다른지 확인한다
        raise DemoUnavailable("현재 대기 DB가 바뀌었습니다. 다시 확인하세요.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
    template = route.fis_template_id if resolved.automatic else resolved.config.db.members[node_id]  # 조건에 맞춰 템플릿을 선택한다
    return replace(route, node=route.standby, standby=route.node, fis_template_id=template)  # replace 호출 결과를 반환한다


def manual_ready(stack, resolved, route, tasks):  # 스택, resolved를 받아 모의 장애의 manual_ready 작업을 처리한다
    from .recovery.service import recovery_context, server_target  # recovery.service에서 recovery_context, server_target을 가져온다
    current, _, registered = recovery_context(stack.stack_id)  # 현재, _, 등록된을 결과에서 나누어 받는다
    if (not tasks or current.vpc_id != resolved.config.vpc_id or not tasks.recovery_available(stack.stack_id)  # 모의 장애의 VPC 식별자 조건을 검사한다
            or tasks.recovery_intent(stack.stack_id, current.vpc_id) != "running"):  # 앞 조건이 거짓이면 이 조건도 검사한다
        raise DemoUnavailable("수동 시작을 지원하는 호스트 워커와 서비스 가동 기록을 확인하세요.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
    ec2 = client("ec2", stack.region)  # client 호출 결과를 EC2 값으로 사용한다
    if server_target(current, load_runner(registered), route.node.id, ec2) != ("running", "manual"):  # 서버 대상 값이 비교 기준과 일치하는지 확인한다
        raise DemoUnavailable("수동 복구 대상이 변경됐습니다.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
    try:  # 모의 장애 작업 중 발생할 예외를 이 범위에서 처리한다
        ec2.start_instances(InstanceIds=[route.node.id], DryRun=True)  # 모의 장애에서 start_instances을 호출한다
    except ClientError as exc:  # 모의 장애에서 ClientError을 받아 처리한다
        if exc.response.get("Error", {}).get("Code") != "DryRunOperation":  # 오류 값이 비교 기준과 일치하는지 확인한다
            raise DemoUnavailable("EC2 시작 권한을 확인할 수 없어 중지하지 않습니다.") from None  # 모의 장애의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    else:  # 모의 장애에서 앞 조건에 해당하지 않는 경우를 처리한다
        raise DemoUnavailable("EC2 시작 권한 확인 결과가 올바르지 않습니다.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
    require_manual_monitors(stack.stack_id, stack.region, current.vpc_id, route.node.id, resolved.monitors)  # 모의 장애에서 require_manual_monitors을 호출한다


def make_router(catalog, fresh_catalog, ec2, elb):  # 카탈로그, fresh_catalog을 받아 모의 장애의 make_router 작업을 처리한다
    router = APIRouter(prefix="/api/stacks/{stack_id}/failover-demo")  # 모의 장애 요청을 묶을 라우터를 만든다

    def context(stack_id: str, *, automatic: bool = False):  # 스택 ID, 자동을 받아 모의 장애의 context 작업을 처리한다
        stack = selected_stack(stack_id)  # selected_stack 호출 결과를 스택 값으로 사용한다
        if not stack or stack.legacy or os.getenv("MGMT_ENV") != "prod":  # 스택 값이 비교 기준과 일치하는지 확인한다
            return stack, None, None  # 모의 장애 처리 결과를 호출부에 반환한다
        settings = optional_configurations() if automatic else demo_configurations()  # 조건에 맞춰 설정을 선택한다
        config = settings.get(stack_id)  # get 호출 결과를 설정 값으로 사용한다
        return stack, config, DemoStore() if config or automatic else None  # 모의 장애 처리 결과를 호출부에 반환한다

    def recovery_options(stack, resolved, view, workload, *, unified=False):  # 스택, resolved를 받아 모의 장애의 recovery_options 작업을 처리한다
        route = resolved.route  # 모의 장애의 경로를 정한다
        if isinstance(route, DatabaseRoute) or route.proxy:  # 모의 장애 값의 자료형을 검사한다
            try:  # 모의 장애 작업 중 발생할 예외를 이 범위에서 처리한다
                verify_observation_documents(client("ssm", stack.region), route)  # 모의 장애에서 verify_observation_documents을 호출한다
            except DemoUnavailable as exc:  # 모의 장애에서 DemoUnavailable를 받아 처리한다
                view.message = view.ec2_message = str(exc)  # 모의 장애의 view.message를 정한다
                return  # 모의 장애 처리를 여기서 끝낸다
        try:  # 모의 장애 작업 중 발생할 예외를 이 범위에서 처리한다
            verify_service_recovery(client("ssm", stack.region), route, workload)  # 모의 장애에서 verify_service_recovery를 호출한다
        except (BotoCoreError, ClientError):  # 모의 장애에서 BotoCoreError, ClientError을 받아 처리한다
            view.message = "선택한 EC2의 SSM 연결을 읽지 못했습니다. AWS 권한과 연결을 확인하세요."  # 모의 장애의 view.message를 정한다
        except DemoUnavailable as exc:  # 모의 장애에서 DemoUnavailable를 받아 처리한다
            view.message = str(exc)  # 모의 장애의 view.message를 정한다
        else:  # 모의 장애에서 앞 조건에 해당하지 않는 경우를 처리한다
            view.service_enabled = True  # view.service_enabled를 참으로 설정한다
        try:  # 모의 장애 작업 중 발생할 예외를 이 범위에서 처리한다
            if unified:  # unified 조건에 따라 모의 장애 처리를 나눈다
                data = ec2(stack.region).describe_instances(InstanceIds=[route.node.id])  # ec2 호출 결과를 데이터 값으로 사용한다
                node = data["Reservations"][0]["Instances"][0]  # 모의 장애의 노드를 정한다
                view.manual_start = (tag(node, "AutoRecover") == "false" and  # view.manual_start 값을 결정할 조건을 비교한다
                                     tag(node, "AlbatrossManualRecovery") == "true")  # 모의 장애에서 tag을 호출한다
            arn = verify_ec2(ec2(stack.region), resolved.config.vpc_id, route, stack.region,  # verify_ec2 호출 결과를 ARN 값으로 사용한다
                             owner=resolved.owner, manual=view.manual_start)  # 모의 장애의 소유자를 정한다
            fis = client("fis", stack.region)  # client 호출 결과를 FIS 값으로 사용한다
            if resolved.automatic:  # resolved.automatic 조건에 따라 모의 장애 처리를 나눈다
                selected_fis_template(fis, arn, template_id=route.fis_template_id, vpc_id=resolved.config.vpc_id)  # 모의 장애에서 selected_fis_template를 호출한다
            elif route.fis_template_id:  # route.fis_template_id 조건에 따라 모의 장애 처리를 나눈다
                verify_fis_template(fis.get_experiment_template(id=route.fis_template_id)["experimentTemplate"], arn)  # 모의 장애에서 verify_fis_template를 호출한다
            else:  # 모의 장애에서 앞 조건에 해당하지 않는 경우를 처리한다
                raise DemoUnavailable("이 EC2의 중지 전용 FIS 템플릿을 등록하세요.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
            check = require_manual_monitors if view.manual_start else require_monitors  # 조건에 맞춰 검사를 선택한다
            check(stack.stack_id, stack.region, resolved.config.vpc_id, route.node.id, resolved.monitors)  # 모의 장애에서 check을 호출한다
        except (BotoCoreError, ClientError):  # 모의 장애에서 BotoCoreError, ClientError을 받아 처리한다
            view.ec2_message = "선택한 EC2에서 자동 재기동을 사용할 수 있는지 확인하지 못했습니다."  # 모의 장애의 view.ec2_message를 정한다
        except DemoUnavailable as exc:  # 모의 장애에서 DemoUnavailable를 받아 처리한다
            view.ec2_message = str(exc)  # 모의 장애의 view.ec2_message를 정한다
        else:  # 모의 장애에서 앞 조건에 해당하지 않는 경우를 처리한다
            view.ec2_enabled = True  # view.ec2_enabled를 참으로 설정한다

    def workload_view(stack, workload, previous, active, store, node_id, resolve, unified=False):  # 스택, 워크로드를 받아 모의 장애의 workload_view 작업을 처리한다
        view = WorkloadView(run=previous)  # WorkloadView 호출 결과를 화면 값으로 사용한다
        if previous and previous.stack_id == stack.stack_id and stack.vpc_id in (None, previous.vpc_id):  # 모의 장애의 VPC 식별자 조건을 검사한다
            sync_server_recovery(previous)  # 모의 장애에서 sync_server_recovery를 호출한다
        try:  # 모의 장애 작업 중 발생할 예외를 이 범위에서 처리한다
            run = (active if active and active.workload == workload and active.stack_id == stack.stack_id  # 실행 값을 결정할 조건을 비교한다
                   and (node_id is None or active.target.id == node_id) else None)  # 노드 ID 값이 있는지 확인한다
            resolved = resolve(run)  # resolve 호출 결과를 resolved 값으로 사용한다
            route = resolved.route  # 모의 장애의 경로를 정한다
            # The current Writer can differ from the selected node or the
            # original target. Never turn a role observation into permission.
            if isinstance(route, DatabaseRoute) and (primary := route.primary):  # 모의 장애 값의 자료형을 검사한다
                view.primary = demo_node(primary)  # demo_node 호출 결과를 view.primary 값으로 사용한다
            replica = unified and not run and isinstance(route, DatabaseRoute) and route.standby.id == node_id  # 복제본 값을 결정할 조건을 비교한다
            if replica:  # 복제본 조건에 따라 모의 장애 처리를 나눈다
                resolved.route = route = replica_route(resolved, node_id)  # 모의 장애의 resolved.route를 정한다
                view.replica_target = True  # view.replica_target을 참으로 설정한다
            if node_id is not None and route.node.id != node_id:  # 노드 ID 값이 있는지 확인한다
                raise DemoUnavailable(f"대기 DB입니다. 현재 리더 {route.node.name or route.node.id}를 선택하세요.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
            view.target = demo_node(route.node)  # demo_node 호출 결과를 view.target 값으로 사용한다
            view.edge_arn, view.group_arn = route.edge_arn, route.group_arn  # 화면을 workload_view 처리에 사용한다
            if isinstance(route, DatabaseRoute):  # 모의 장애 값의 자료형을 검사한다
                view.standby = demo_node(route.standby)  # demo_node 호출 결과를 view.standby 값으로 사용한다
            if run and isinstance(route, AppRoute) and not route.proxy:  # 모의 장애 값의 자료형을 검사한다
                view.run, _ = observe_run(store, run, resolved.config, route, stack.region)  # 화면을 workload_view 처리에 사용한다
            elif run:  # 실행 조건에 따라 모의 장애 처리를 나눈다
                view.run = run  # 모의 장애의 view.run을 정한다
                # DB and private API diagnostics are collected in the background.
            if active:  # 활성 조건에 따라 모의 장애 처리를 나눈다
                if not run:  # 실행 조건이 성립하지 않는 경우를 처리한다
                    view.message = "이 VPC에서 다른 모의 장애가 진행 중입니다."  # 모의 장애의 view.message를 정한다
            elif not replica and not route.ready():  # 복제본 조건이 성립하지 않는 경우를 처리한다
                view.message = unavailable_reason(route, workload)  # unavailable_reason 호출 결과를 view.message 값으로 사용한다
            else:  # 모의 장애에서 앞 조건에 해당하지 않는 경우를 처리한다
                recovery_options(stack, resolved, view, workload, unified=unified)  # 모의 장애에서 recovery_options을 호출한다
                if replica:  # 복제본 조건에 따라 모의 장애 처리를 나눈다
                    view.service_enabled = False  # view.service_enabled를 거짓으로 설정한다
        except DemoUnavailable as exc:  # 모의 장애에서 DemoUnavailable를 받아 처리한다
            view.message = str(exc)  # 모의 장애의 view.message를 정한다
        except (OSError, ValueError, psycopg.Error, BotoCoreError, ClientError):  # 모의 장애에서 OSError, ValueError, Error을 받아 처리한다
            view.message = "AWS에서 시연 대상 상태를 읽지 못했습니다."  # 모의 장애의 view.message를 정한다
        return view  # 화면을 호출부에 반환한다

    @router.get("")  # 모의 장애의 GET 요청을 아래 함수에 연결한다
    def status(stack_id: StackId, response: Response, node_id: NodeId | None = None,  # 스택 ID, 응답을 받아 모의 장애의 status 작업을 처리한다
               vpc_id: VpcId | None = None, workload: DemoWorkload | None = None, unified: bool = False) -> DemoView:  # VPC ID 값을 결정할 조건을 비교한다
        response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
        scoped = vpc_id is not None or workload is not None  # scoped 값을 결정할 조건을 비교한다
        if scoped and not (node_id and vpc_id and workload):  # 모의 장애의 VPC 식별자 조건을 검사한다
            raise HTTPException(422, detail={"message": "VPC, EC2와 서비스 종류를 함께 선택하세요."})  # 모의 장애 처리를 중단하고 message 오류를 알린다
        selection = DemoSelection(vpc_id=vpc_id, node_id=node_id, workload=workload) if scoped else None  # 조건에 맞춰 선택 정보를 선택한다
        view = DemoView(stack_id=stack_id, vpc_id=vpc_id, scope=selection,  # DemoView 호출 결과를 화면 값으로 사용한다
                        workloads={role: WorkloadView() for role in WORKLOADS})  # 워크로드 목록 값을 결정할 조건을 비교한다
        try:  # 모의 장애 작업 중 발생할 예외를 이 범위에서 처리한다
            stack, config, store = context(stack_id, automatic=scoped)  # 스택, 설정, 저장소를 결과에서 나누어 받는다
            if not store:  # 저장소 조건이 성립하지 않는 경우를 처리한다
                raise DemoUnavailable("모의 장애에 사용할 실습 VPC를 등록하세요.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
            vpc_id = selection.vpc_id if selection else config.vpc_id  # 조건에 맞춰 VPC ID를 선택한다
            view.vpc_id = vpc_id  # 모의 장애의 view.vpc_id를 정한다
            previous = store.latest(stack_id, vpc_id, node_id)  # latest 호출 결과를 이전 값으로 사용한다
            active = store.active_for(stack_id, vpc_id)  # active_for 호출 결과를 활성 값으로 사용한다
            view.workloads = {role: WorkloadView(run=previous.get(role)) for role in WORKLOADS}  # view.workloads 값을 결정할 조건을 비교한다
            if active and (active.vpc_id != vpc_id or active.stack_id != stack_id):  # 모의 장애의 VPC 식별자 조건을 검사한다
                raise DemoUnavailable("같은 스택 또는 VPC의 이전 시연이 진행 중입니다.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
            if selection:  # 선택 정보 조건에 따라 모의 장애 처리를 나눈다
                view.workloads[workload] = workload_view(  # view.workloads에 키별 값을 기록한다
                    stack, workload, previous.get(workload), active, store, node_id,  # 스택을 관련 항목에 포함한다
                    lambda run: resolve_selection(stack, config, selection, catalog, ec2, elb, run), unified,  # lambda를 status 처리에 사용한다
                )  # status의 인수 구성을 마친다
            else:  # 모의 장애에서 앞 조건에 해당하지 않는 경우를 처리한다
                inventory, edges = read_observations(stack, config, catalog)  # 인벤토리, edges을 결과에서 나누어 받는다
                roles = WORKLOADS  # 모의 장애의 역할 목록을 정한다
                if node_id is not None:  # 노드 ID 값이 있는지 확인한다
                    role = next((node.role for node in inventory.instances if node.id == node_id), None)  # 역할 값을 결정할 조건을 비교한다
                    role = "db" if role == "db_standby" else role  # 역할 값을 결정할 조건을 비교한다
                    if role not in WORKLOADS:  # 역할 조건이 성립하지 않는 경우를 처리한다
                        raise DemoUnavailable("이 VPC의 Web, FastAPI 또는 PostgreSQL 시연 대상을 선택하세요.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
                    roles = (role,)  # 모의 장애의 역할 목록을 정한다

                def resolve_manual(role, run):  # 모의 장애에서 수동을 확인한다
                    if run and run.automatic:  # 실행 조건에 따라 모의 장애 처리를 나눈다
                        return resolve_selection(stack, config, run_selection(run), catalog, ec2, elb, run)  # resolve_selection 호출 결과를 반환한다
                    if run and (run.vpc_id != config.vpc_id or not config.includes(run)):  # 모의 장애의 VPC 식별자 조건을 검사한다
                        raise DemoUnavailable("진행 중인 시연의 실습 대상 등록을 확인하세요.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
                    return ResolvedDemo(config, read_route(stack, config, inventory, edges, elb(stack.region),  # ResolvedDemo 호출 결과를 반환한다
                                                           role, run, node_id=node_id), monitors=monitor_ids(inventory))  # 역할, 실행, 노드 ID를 결과에서 나누어 받는다

                for role in roles:  # 모의 장애에서 역할을 하나씩 처리한다
                    view.workloads[role] = workload_view(stack, role, previous.get(role), active, store, node_id,  # view.workloads에 키별 값을 기록한다
                                                         lambda run: resolve_manual(role, run))  # lambda를 status 처리에 사용한다
            if active:  # 활성 조건에 따라 모의 장애 처리를 나눈다
                current = view.workloads[active.workload].run  # 모의 장애의 현재를 정한다
                if current is None or current.run_id != active.run_id:  # 현재 값이 있는지 확인한다
                    current = active  # 모의 장애의 현재를 정한다
                view.active_run = current if current.phase in ACTIVE else None  # view.active_run 값을 결정할 조건을 비교한다
            item = view.workloads[workload if scoped else "web"]  # 조건에 맞춰 항목을 선택한다
            return view.model_copy(update={key: getattr(item, key) for key in WorkloadView.model_fields})  # model_copy 호출 결과를 반환한다
        except DemoUnavailable as exc:  # 모의 장애에서 DemoUnavailable를 받아 처리한다
            view.message = str(exc)  # 모의 장애의 view.message를 정한다
        except (OSError, ValueError, psycopg.Error, BotoCoreError, ClientError):  # 모의 장애에서 OSError, ValueError, Error을 받아 처리한다
            view.message = "AWS 관측 또는 시연 기록을 읽지 못했습니다. 마지막으로 확인한 결과를 표시합니다."  # 모의 장애의 view.message를 정한다
        for item in view.workloads.values():  # 모의 장애에서 항목을 하나씩 처리한다
            item.message = view.message  # 모의 장애의 item.message를 정한다
        return view  # 화면을 호출부에 반환한다

    @router.get("/timeline")  # 모의 장애의 GET 요청을 아래 함수에 연결한다
    def timeline(stack_id: StackId, response: Response, vpc_id: VpcId | None = None) -> list[DemoEvent]:  # 모의 장애에서 timeline 경로의 GET 요청을 처리한다
        response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
        if not selected_stack(stack_id) or os.getenv("MGMT_ENV") != "prod":  # 모의 장애의 스택 식별자 조건을 검사한다
            return []  # 모의 장애 처리 결과를 호출부에 반환한다
        try:  # 모의 장애 작업 중 발생할 예외를 이 범위에서 처리한다
            return recent_events(stack_id, vpc_id)  # recent_events 호출 결과를 반환한다
        except (ValueError, psycopg.Error):  # 모의 장애에서 ValueError, Error을 받아 처리한다
            raise HTTPException(503, detail={"message": "관리 PostgreSQL의 장애 타임라인을 읽지 못했습니다."}) from None  # 모의 장애 처리를 중단하고 message 오류를 알린다

    @router.get("/runs/{run_id}", response_model=DemoRun)  # 모의 장애의 GET 요청을 아래 함수에 연결한다
    def progress(stack_id: StackId, run_id: UUID, response: Response, vpc_id: VpcId, node_id: NodeId,  # 모의 장애에서 run_id 경로의 GET 요청을 처리한다
                 workload: DemoWorkload) -> DemoRun:  # 워크로드 필드의 자료형을 지정한다
        response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
        stack = selected_stack(stack_id)  # selected_stack 호출 결과를 스택 값으로 사용한다
        if stack and not stack.legacy and os.getenv("MGMT_ENV") == "prod" and stack.vpc_id in (None, vpc_id):  # 모의 장애의 VPC 식별자 조건을 검사한다
            try:  # 모의 장애 작업 중 발생할 예외를 이 범위에서 처리한다
                run = DemoStore().read(stack_id, run_id)  # DemoStore 호출 결과를 실행 값으로 사용한다
            except (ValueError, psycopg.Error):  # 모의 장애에서 ValueError, Error을 받아 처리한다
                raise HTTPException(503, detail={"message": "장애 시연 진행 기록을 읽지 못했습니다."}) from None  # 모의 장애 처리를 중단하고 message 오류를 알린다
            if run and (run.vpc_id, run.target.id, run.workload) == (vpc_id, node_id, workload):  # 모의 장애의 VPC 식별자 조건을 검사한다
                return run  # 실행을 호출부에 반환한다
        raise HTTPException(404, detail={"message": "선택한 서버의 장애 시연 기록을 찾지 못했습니다."})  # 모의 장애 처리를 중단하고 message 오류를 알린다

    @router.post("", status_code=202, dependencies=[Depends(require_same_origin), Depends(require_session)])  # 모의 장애의 POST 요청을 아래 함수에 연결한다
    def start(stack_id: StackId, body: StartDemo, request_id: Annotated[UUID, Header(alias="Idempotency-Key")]) -> DemoRun:  # 모의 장애의 start 결과를 DemoRun 형식으로 반환한다
        with mutation_errors():  # 모의 장애 처리 후 자원을 정리할 수 있게 범위를 정한다
            stack, config, store = context(stack_id, automatic=True)  # 스택, 설정, 저장소를 결과에서 나누어 받는다
            if not store:  # 저장소 조건이 성립하지 않는 경우를 처리한다
                raise DemoUnavailable("선택한 시연 대상이 변경됐습니다. 대상을 다시 확인하세요.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다

            def previous_request(prior):  # prior을 받아 모의 장애의 previous_request 작업을 처리한다
                standby_id = prior.standby.id if prior.standby else None  # 조건에 맞춰 Standby ID를 선택한다
                if (prior.vpc_id, prior.target.id, prior.kind, prior.workload, standby_id, prior.manual_start, prior.replica_target) == (  # 모의 장애의 VPC 식별자 조건을 검사한다
                    body.vpc_id, body.node_id, body.kind, body.workload, body.standby_id, body.manual_start, body.replica_target,  # 본문을 previous_request 처리에 사용한다
                ):  # previous_request의 인수 구성을 마친다
                    return prior  # prior을 호출부에 반환한다
                raise DemoUnavailable("같은 요청 ID에 다른 시연이 등록되어 있습니다.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다

            if prior := store.read(stack_id, request_id):  # 모의 장애의 스택 식별자 조건을 검사한다
                return previous_request(prior)  # previous_request 호출 결과를 반환한다
            with reserve_stack(stack, automatic=not manual_target(config, body)):  # 모의 장애 처리 후 자원을 정리할 수 있게 범위를 정한다
                if prior := store.read(stack_id, request_id):  # 모의 장애의 스택 식별자 조건을 검사한다
                    return previous_request(prior)  # previous_request 호출 결과를 반환한다
                if store.active_for(stack_id, body.vpc_id):  # 모의 장애의 VPC 식별자 조건을 검사한다
                    raise DemoUnavailable("이 VPC에서 다른 장애 시연이 진행 중입니다.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
                tasks = service_store(stack_id, web_managed=bool(stack.terraform_lineage))  # service_store 호출 결과를 tasks 값으로 사용한다
                if tasks and (tasks.active(stack_id) or tasks.recovery_busy(stack_id, waiting_vpc=body.vpc_id)):  # 모의 장애의 VPC 식별자 조건을 검사한다
                    raise DemoUnavailable("서비스 가동·중지 또는 복구 작업이 진행 중입니다.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
                resolved = resolve_selection(stack, config, body, fresh_catalog, ec2, elb)  # resolve_selection 호출 결과를 resolved 값으로 사용한다
                if (body.manual_start or body.replica_target) and body.kind != "ec2":  # body.manual_start 값이 비교 기준과 일치하는지 확인한다
                    raise DemoUnavailable("서버 시연에서만 지원하는 옵션입니다.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
                primary_route = resolved.route  # 모의 장애의 Primary 경로를 정한다
                route = replica_route(resolved, body.node_id) if body.replica_target else primary_route  # 조건에 맞춰 경로를 선택한다
                standby = demo_node(route.standby) if isinstance(route, DatabaseRoute) else None  # 조건에 맞춰 Standby를 선택한다
                if (route.node.id, standby.id if standby else None) != (body.node_id, body.standby_id):  # route.node.id 값이 비교 기준과 일치하는지 확인한다
                    raise DemoUnavailable("시연 대상 또는 현재 DB Primary가 변경됐습니다. 대상을 다시 확인하세요.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
                if not primary_route.ready():  # primary_route.ready 조건이 성립하지 않는 경우를 처리한다
                    raise DemoUnavailable(unavailable_reason(route, body.workload))  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
                ssm = client("ssm", stack.region) if body.kind == "service" or isinstance(route, DatabaseRoute) or route.proxy else None  # SSM 값을 결정할 조건을 비교한다
                if ssm is not None:  # SSM 값이 있는지 확인한다
                    verify_observation_documents(ssm, route)  # 모의 장애에서 verify_observation_documents을 호출한다
                if isinstance(route, DatabaseRoute) and not database_ready(ssm, primary_route):  # 모의 장애 값의 자료형을 검사한다
                    raise DemoUnavailable("Patroni의 일시 중지와 승격 제외 설정, Primary 쓰기, Standby 스트리밍 복제, etcd 투표 노드 3대의 상태를 확인하세요.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
                if isinstance(route, AppRoute) and route.proxy and not proxy_ready(ssm, route):  # 모의 장애 값의 자료형을 검사한다
                    raise DemoUnavailable("두 FastAPI EC2의 정상 응답과 내부 ALB의 실제 API 응답을 확인하세요.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
                fis_template_id = None  # FIS 템플릿 ID 값이 아직 없음을 나타낸다
                if body.kind == "ec2":  # body.kind 값이 비교 기준과 일치하는지 확인한다
                    if body.manual_start:  # body.manual_start 조건에 따라 모의 장애 처리를 나눈다
                        manual_ready(stack, resolved, route, tasks)  # 모의 장애에서 manual_ready를 호출한다
                    else:  # 모의 장애에서 앞 조건에 해당하지 않는 경우를 처리한다
                        require_monitors(stack_id, stack.region, body.vpc_id, route.node.id, resolved.monitors)  # 모의 장애에서 require_monitors을 호출한다
                    if isinstance(route, DatabaseRoute):  # 모의 장애 값의 자료형을 검사한다
                        current = resolve_selection(stack, config, body, fresh_catalog, ec2, elb).route  # resolve_selection 호출 결과를 현재 값으로 사용한다
                        if not current.ready() or current.node.id != primary_route.node.id or current.standby.id != primary_route.standby.id or current.group_arn != route.group_arn:  # current.ready 값이 비교 기준과 일치하는지 확인한다
                            raise DemoUnavailable("현재 DB Primary나 Writer의 연결 상태가 변경됐습니다. 다시 확인하세요.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
                    fis = client("fis", stack.region)  # client 호출 결과를 FIS 값으로 사용한다
                    arn = verify_ec2(ec2(stack.region), body.vpc_id, route, stack.region, owner=resolved.owner, manual=body.manual_start)  # verify_ec2 호출 결과를 ARN 값으로 사용한다
                    if resolved.automatic:  # resolved.automatic 조건에 따라 모의 장애 처리를 나눈다
                        fis_template_id = selected_fis_template(fis, arn, template_id=route.fis_template_id,  # selected_fis_template 호출 결과를 FIS 템플릿 ID 값으로 사용한다
                                                                vpc_id=body.vpc_id)  # 모의 장애의 VPC ID를 정한다
                    else:  # 모의 장애에서 앞 조건에 해당하지 않는 경우를 처리한다
                        fis_template_id = route.fis_template_id  # 모의 장애의 FIS 템플릿 ID를 정한다
                        if not fis_template_id:  # FIS 템플릿 ID 조건이 성립하지 않는 경우를 처리한다
                            raise DemoUnavailable("EC2 중지 전용 FIS 템플릿을 등록하세요.")  # 모의 장애에서 DemoUnavailable를 호출부에 전달한다
                        verify_fis_template(fis.get_experiment_template(id=fis_template_id)["experimentTemplate"], arn)  # 모의 장애에서 verify_fis_template를 호출한다
                else:  # 모의 장애에서 앞 조건에 해당하지 않는 경우를 처리한다
                    verify_service_recovery(ssm, route, body.workload)  # 모의 장애에서 verify_service_recovery를 호출한다
                run = DemoRun(run_id=request_id, stack_id=stack_id, vpc_id=body.vpc_id, edge_arn=route.edge_arn,  # DemoRun 호출 결과를 실행 값으로 사용한다
                              group_arn=route.group_arn, target=demo_node(route.node), kind=body.kind, workload=body.workload,  # 모의 장애의 그룹 ARN을 정한다
                              standby=standby, started_at=datetime.now(UTC), automatic=resolved.automatic,  # 현재 시점을 Standby 값으로 기록한다
                              autonomous=True, manual_start=body.manual_start, replica_target=body.replica_target,  # 모의 장애의 autonomous을 정한다
                              monitors=resolved.monitors if body.kind == "ec2" and not body.manual_start else {},  # monitors 값을 결정할 조건을 비교한다
                              fis_template_id=fis_template_id)  # 모의 장애의 FIS 템플릿 ID를 정한다
                try:  # 모의 장애 작업 중 발생할 예외를 이 범위에서 처리한다
                    store.add(run)  # 저장소에 항목을 추가한다
                except psycopg.errors.UniqueViolation:  # 모의 장애에서 처리 중 발생한 오류를 받아 처리한다
                    if prior := store.read(stack_id, request_id):  # 모의 장애의 스택 식별자 조건을 검사한다
                        return previous_request(prior)  # previous_request 호출 결과를 반환한다
                    raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
                try:  # 모의 장애 작업 중 발생할 예외를 이 범위에서 처리한다
                    if body.kind == "ec2":  # body.kind 값이 비교 기준과 일치하는지 확인한다
                        started = fis.start_experiment(experimentTemplateId=run.fis_template_id, clientToken=str(run.run_id),  # start_experiment 호출 결과를 시작 값으로 사용한다
                                                       tags={"AlbatrossDemoRun": str(run.run_id)})  # 모의 장애의 태그 목록을 정한다
                        provider_id = started["experiment"]["id"]  # 모의 장애의 provider_id를 정한다
                    else:  # 모의 장애에서 앞 조건에 해당하지 않는 경우를 처리한다
                        provider_id = ssm_command(ssm, run, route.node.private_ip)  # ssm_command 호출 결과를 provider_id 값으로 사용한다
                except ClientError as exc:  # 모의 장애에서 ClientError을 받아 처리한다
                    if exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0) in {400, 403, 404, 429}:  # 응답 메타데이터 조건에 따라 모의 장애 처리를 나눈다
                        return store.update(run, run.model_copy(update={"phase": "failed",  # update 호출 결과를 반환한다
                            "finished_at": datetime.now(UTC),  # 종료 시각 항목에 대응하는 값을 지정한다
                            "message": "AWS가 시연 요청을 거절했습니다. 실행 권한과 SSM·FIS 등록을 확인하세요."}))  # 메시지 항목에 대응하는 값을 지정한다
                    raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
                except (BotoCoreError, KeyError):  # 모의 장애에서 BotoCoreError, KeyError을 받아 처리한다
                    return store.update(run, run.model_copy(update={"message":  # update 호출 결과를 반환한다
                        "AWS 요청 결과를 확인하지 못했습니다. 대상을 중복 실행하지 않고 관측합니다."}))  # ‘요청 결과를 확인하지 못했습니다’ 문구를 모의 장애에 포함한다
                return store.update(run, run.model_copy(update={  # update 호출 결과를 반환한다
                    "provider_id": provider_id, "phase": "running", "accepted_at": datetime.now(UTC),  # provider_id 항목에 대응하는 값을 지정한다
                }))  # start의 처리 범위를 닫는다

    return router  # router을 호출부에 반환한다
