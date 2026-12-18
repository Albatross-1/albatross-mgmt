import asyncio  # 관리 API에 필요한 asyncio 모듈을 불러온다
import http.client  # 관리 API에 필요한 http.client 모듈을 불러온다
import logging  # 관리 API에 필요한 logging 모듈을 불러온다
import os  # 관리 API에 필요한 os 모듈을 불러온다
from contextlib import asynccontextmanager, suppress  # contextlib에서 asynccontextmanager, suppress을 가져온다
from datetime import UTC, datetime  # datetime에서 UTC, datetime를 가져온다
from functools import lru_cache  # functools에서 lru_cache를 가져온다
from time import monotonic  # time에서 monotonic를 가져온다
from typing import Any  # typing에서 Any를 가져온다

import psycopg  # 관리 API에 필요한 psycopg 모듈을 불러온다
from botocore.session import get_session  # botocore.session에서 get_session을 가져온다
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response  # fastapi에서 Depends 등 6개 이름을 가져온다
from fastapi.responses import JSONResponse  # fastapi.responses에서 JSONResponse를 가져온다

from .terraform.topology import router as topology_router  # terraform.topology에서 router as topology_router을 가져온다
from .deployments.console import router as console_router  # deployments.console에서 router as console_router을 가져온다
from .terraform.controller import router as terraform_history_router  # terraform.controller에서 router as terraform_history_router을 가져온다
from .core.scope import aws_scope  # core.scope에서 aws_scope를 가져온다
from .observations.incidents import incident_store, router as incident_router  # observations.incidents에서 incident_store, router as incident_router을 가져온다
from .deployments.progress import router as progress_router  # deployments.progress에서 router as progress_router을 가져온다
from .recovery.database import router as database_recovery_router  # recovery.database에서 router as database_recovery_router을 가져온다
from .audit_api import router as audit_router  # audit_api에서 router as audit_router을 가져온다
from .audit_runner import AuditUnavailable, vmware_nodes  # audit_runner에서 AuditUnavailable, vmware_nodes을 가져온다
from .audit_source import seed_bundled_source  # audit_source에서 seed_bundled_source를 가져온다
from .auth import (  # auth 모듈에서 관리 API에 필요한 이름을 가져온다
    BOOTSTRAP_FILE_VAR, initialize_console_auth, require_management_access, require_same_origin,  # BOOTSTRAP_FILE_VAR을 관련 항목에 포함한다
    router as auth_router,  # router을 관리 API 처리에 사용한다
)  # 관리 API의 인수 구성을 마친다
from .aws_clients import aws_client, clear_clients  # aws_clients에서 aws_client, clear_clients을 가져온다
from .aws_free_tier import router as free_tier_router  # aws_free_tier에서 router as free_tier_router을 가져온다
from .console_releases import router as console_release_router  # console_releases에서 router as console_release_router을 가져온다
from .aws_resource_summary import ResourceSummary, region_summary, resource_regions  # aws_resource_summary에서 ResourceSummary 등 3개 이름을 가져온다
from .compatibility.standalone import legacy_probe_settings  # compatibility.standalone에서 legacy_probe_settings을 가져온다
from .core.aws_errors import aws_read_errors  # core.aws_errors에서 aws_read_errors을 가져온다
from .observations.monitoring_intervals import applied_monitoring_intervals
from .core.http import error, mode  # core.http에서 error, mode를 가져온다
from .database_backup import DatabaseBackup, read_database_backup  # database_backup에서 DatabaseBackup, read_database_backup을 가져온다
from .demo_data import DemoDataUnavailable, read_demo_data  # demo_data에서 DemoDataUnavailable, read_demo_data를 가져온다
from .example_web import example_path, read_example_page  # example_web에서 example_path, read_example_page를 가져온다
from .failover_demo import make_router as make_failover_demo_router, observe_failover_demos  # failover_demo에서 make_router 등 2개 이름을 가져온다
from .inventory import (  # inventory 모듈에서 관리 API에 필요한 이름을 가져온다
    AwsInventory, describe_vpc, find_vpc, instances_in_vpc, query_inventory, tag,  # AWS 인벤토리를 관련 항목에 포함한다
)  # 관리 API의 인수 구성을 마친다
from .management_host import ManagementHostMetrics, ManagementHostSampler  # management_host에서 ManagementHostMetrics 등 2개 이름을 가져온다
from .observations.aws_inventory import observe_vpc_inventory  # observations.aws_inventory에서 observe_vpc_inventory를 가져온다
from .observations.incident_watch import observe_incidents, router as incident_watch_router  # observations.incident_watch에서 observe_incidents 등 2개 이름을 가져온다
from .observations.routes import observe_nginx_recovery, read_service_health, router as observations_router  # observations.routes에서 observe_nginx_recovery 등 3개 이름을 가져온다
from .recovery_api import make_router as make_recovery_router, observe_service_recovery  # recovery_api에서 make_router 등 2개 이름을 가져온다
from .observations.settings import monitoring_directory  # observations.settings에서 monitoring_directory를 가져온다
from .service_logs import router as service_logs_router  # service_logs에서 router as service_logs_router을 가져온다
from .stack_registration import (  # stack_registration 모듈에서 관리 API에 필요한 이름을 가져온다
    StackCreate, StackUpdate, StackVisibility, current_stacks, hidden_stack_ids, link_existing_states, register_stack,  # StackCreate를 관련 항목에 포함한다
    set_stack_hidden, update_stack, vpc_registered,  # set_stack_hidden을 관련 항목에 포함한다
)  # 관리 API의 인수 구성을 마친다
from .stack_removal import ConfirmRemoval, ReviewRemoval, preview_or_remove
from .stacks import (  # stacks 모듈에서 관리 API에 필요한 이름을 가져온다
    StackConfig, StackConfigError, StackId, StackList, StackSelection, StackSummary, legacy_stack,  # 스택 설정을 관련 항목에 포함한다
    load_stack_registry, selected_stack, web_registry_path,  # load_stack_registry를 관련 항목에 포함한다
)  # 관리 API의 인수 구성을 마친다
from .terraform_configurations import catalogue, configuration_modes  # terraform_configurations에서 catalogue, configuration_modes을 가져온다
from .terraform_api import router as terraform_router  # terraform_api에서 router as terraform_router을 가져온다
from .terraform_ecs_cleanup import observe_ecs_cleanup  # terraform_ecs_cleanup에서 observe_ecs_cleanup을 가져온다
from .terraform_source_api import router as terraform_source_router  # terraform_source_api에서 router as terraform_source_router을 가져온다
from .ansible_api import router as ansible_router  # ansible_api에서 router as ansible_router을 가져온다
from .deployments.releases import observe_releases  # deployments.releases에서 observe_releases을 가져온다
from .traffic import Edge, TrafficSnapshot, discover_edges, example_edge, snapshot, with_routing_algorithms  # 선택한 ALB의 대상 그룹 속성은 상세 요청에만 붙인다.
from .vmware import ScrapeTarget, VmwareInventory, inventory_from, scrape_targets  # vmware에서 ScrapeTarget 등 4개 이름을 가져온다

logger = logging.getLogger(__name__)  # 모듈 이름으로 관리 API 로그를 구분한다
management_host_sampler = ManagementHostSampler()  # ManagementHostSampler 호출 결과를 management_host_sampler 값으로 사용한다


@asynccontextmanager  # 작업 전후의 자원 관리를 한 곳에서 처리한다
async def lifespan(app: FastAPI):  # 애플리케이션을 받아 관리 API의 lifespan 작업을 처리한다
    if os.getenv(BOOTSTRAP_FILE_VAR):  # os.getenv 조건에 따라 관리 API 처리를 나눈다
        try:  # 관리 API 작업 중 발생할 예외를 이 범위에서 처리한다
            await asyncio.to_thread(initialize_console_auth)  # 관리 API에서 to_thread를 호출한다
        except HTTPException:  # 관리 API에서 HTTPException을 받아 처리한다
            raise RuntimeError("관리 콘솔 인증 초기화에 실패했습니다. 비밀번호 파일과 관리 DB를 확인하세요.") from None  # 관리 API의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    if os.getenv("MGMT_ENV") == "prod":  # os.getenv 값이 비교 기준과 일치하는지 확인한다
        app.state.audit_branch_index = {}  # app.state.audit_branch_index 항목을 모을 빈 공간을 준비한다
        try:  # 관리 API 작업 중 발생할 예외를 이 범위에서 처리한다
            await asyncio.to_thread(seed_bundled_source)  # 관리 API에서 to_thread를 호출한다
        except AuditUnavailable:  # 관리 API에서 AuditUnavailable를 받아 처리한다
            logger.warning("CCE release scripts could not be prepared")  # 관리 API 처리 중 확인한 내용을 로그에 남긴다
    if os.getenv("MGMT_ENV") != "prod":  # os.getenv 값이 비교 기준과 일치하는지 확인한다
        yield  # 관리 API 결과를 하나씩 넘기고 다음 호출을 기다린다
        return  # 관리 API 처리를 여기서 끝낸다
    observers = [asyncio.create_task(observe_failover_demos(demo_catalog, elb_client, ec2_client))]  # 관리 API의 observers을 정한다
    observers.append(asyncio.create_task(observe_incidents()))  # observers에 항목을 추가한다
    observers.append(asyncio.create_task(observe_releases()))  # observers에 항목을 추가한다
    observers.append(asyncio.create_task(observe_service_recovery(ec2_client, recovery_health, recovery_traffic)))  # observers에 항목을 추가한다
    if monitoring_directory():  # 모니터링 디렉터리 조건에 따라 관리 API 처리를 나눈다
        observers.append(asyncio.create_task(observe_nginx_recovery()))  # observers에 항목을 추가한다
    if os.getenv("MGMT_STACKS_FILE") or all(traffic_probe_settings()):  # os.getenv 조건에 따라 관리 API 처리를 나눈다
        observers.append(asyncio.create_task(observe_recovery()))  # observers에 항목을 추가한다
        if os.getenv("MGMT_TERRAFORM_TARGETS_FILE"):  # os.getenv 조건에 따라 관리 API 처리를 나눈다
            observers.append(asyncio.create_task(observe_ecs_cleanup()))  # observers에 항목을 추가한다
    try:  # 관리 API 작업 중 발생할 예외를 이 범위에서 처리한다
        yield  # 관리 API 결과를 하나씩 넘기고 다음 호출을 기다린다
    finally:  # 관리 API 성공 여부와 관계없이 마무리한다
        for observer in observers:  # 관리 API에서 observer을 하나씩 처리한다
            observer.cancel()  # 관리 API에서 cancel을 호출한다
        for observer in observers:  # 관리 API에서 observer을 하나씩 처리한다
            with suppress(asyncio.CancelledError):  # 관리 API 처리 후 자원을 정리할 수 있게 범위를 정한다
                await observer  # await을 lifespan 처리에 사용한다


app = FastAPI(title="Albatross Management API", lifespan=lifespan, dependencies=[Depends(require_management_access)])  # FastAPI 호출 결과를 애플리케이션 값으로 사용한다


def require_prod_audits():  # 관리 API에서 require_prod_audits 작업을 처리한다
    if mode() != "prod":  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
        raise error(409, "AUDIT_DISABLED", "운영 점검 API는 prod 환경에서 연결됩니다.")  # 관리 API 처리를 중단하고 AUDIT_DISABLED 오류를 알린다


def require_dev_demo():  # 관리 API에서 require_dev_demo 작업을 처리한다
    if mode() != "dev":  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
        raise error(409, "DEMO_DISABLED", "데모 데이터는 dev 환경에서 사용할 수 있습니다.")  # 관리 API 처리를 중단하고 DEMO_DISABLED 오류를 알린다


@app.exception_handler(DemoDataUnavailable)  # 관리 API에 app.exception_handler 데코레이터를 적용한다
async def demo_data_unavailable(_: Request, _error: DemoDataUnavailable):  # 오류를 받아 관리 API의 demo_data_unavailable 작업을 처리한다
    return JSONResponse(  # JSONResponse 호출 결과를 반환한다
        status_code=503,  # 관리 API의 상태 코드를 정한다
        content={"detail": {  # 관리 API의 내용을 정한다
            "code": "DEMO_DATA_UNAVAILABLE",  # 코드 항목에 대응하는 값을 지정한다
            "message": "데모 PostgreSQL 연결과 mgmt-db 시드 상태를 확인하세요.",  # 메시지 값에 표시할 문구를 연결한다
        }},  # demo_data_unavailable의 처리 범위를 닫는다
        headers={"Cache-Control": "no-store"},  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
    )  # demo_data_unavailable의 인수 구성을 마친다


@app.exception_handler(AuditUnavailable)  # 관리 API에 app.exception_handler 데코레이터를 적용한다
async def audit_unavailable(_: Request, exc: AuditUnavailable):  # exc를 받아 관리 API의 audit_unavailable 작업을 처리한다
    return JSONResponse(status_code=503, content={"detail": str(exc)})  # JSONResponse 호출 결과를 반환한다


@app.exception_handler(StackConfigError)  # 관리 API에 app.exception_handler 데코레이터를 적용한다
async def stack_configuration_error(_: Request, exc: StackConfigError):  # exc를 받아 관리 API의 stack_configuration_error 작업을 처리한다
    return JSONResponse(status_code=503, content={"detail": {"code": "STACK_CONFIG_INVALID", "message": str(exc)}})  # JSONResponse 호출 결과를 반환한다


@app.exception_handler(psycopg.Error)  # 관리 API에 app.exception_handler 데코레이터를 적용한다
async def audit_database_error(_: Request, exc: psycopg.Error):  # exc를 받아 관리 API의 audit_database_error 작업을 처리한다
    logger.warning("Management database request failed with %s", type(exc).__name__)  # 관리 API 처리 중 확인한 내용을 로그에 남긴다
    return JSONResponse(status_code=503, content={"detail": "관리 데이터베이스 연결과 초기화를 확인하세요."})  # JSONResponse 호출 결과를 반환한다


app.include_router(auth_router)  # 관리 API에서 include_router을 호출한다
app.include_router(incident_watch_router)  # 관리 API에서 include_router을 호출한다
app.include_router(free_tier_router)  # 관리 API에서 include_router을 호출한다
app.include_router(console_release_router)  # 관리 API에서 include_router을 호출한다
app.include_router(audit_router, dependencies=[Depends(require_prod_audits)])  # 관리 API에서 include_router을 호출한다
app.include_router(terraform_router)  # 관리 API에서 include_router을 호출한다
app.include_router(terraform_history_router)  # 관리 API에서 include_router을 호출한다
app.include_router(topology_router)  # 관리 API에서 include_router을 호출한다
app.include_router(console_router)  # 관리 API에서 include_router을 호출한다
app.include_router(incident_router)  # 관리 API에서 include_router을 호출한다
app.include_router(progress_router)  # 관리 API에서 include_router을 호출한다
app.include_router(database_recovery_router)  # 관리 API에서 include_router을 호출한다
app.include_router(terraform_source_router)  # 관리 API에서 include_router을 호출한다
app.include_router(ansible_router)  # 관리 API에서 include_router을 호출한다
app.include_router(service_logs_router)  # 관리 API에서 include_router을 호출한다
app.include_router(observations_router)  # 관리 API에서 include_router을 호출한다


def ec2_client(region: str):  # 리전을 받아 관리 API의 ec2_client 작업을 처리한다
    return aws_client("ec2", region)  # aws_client 호출 결과를 반환한다


def elb_client(region: str):  # 리전을 받아 관리 API의 elb_client 작업을 처리한다
    return aws_client("elbv2", region)  # aws_client 호출 결과를 반환한다


# Existing team_setup mounts call these two hooks after switching logins.
ec2_client.cache_clear = clear_clients  # 관리 API의 ec2_client.cache_clear을 정한다
elb_client.cache_clear = clear_clients  # 관리 API의 elb_client.cache_clear을 정한다


@lru_cache(maxsize=4)  # 같은 인수로 호출하면 최근 결과를 재사용한다
def traffic_catalog(region: str, project: str, refresh_slot: int, vpc_id: str | None = None) -> tuple[AwsInventory, list[Edge]]:  # 관리 API의 traffic_catalog 결과를 tuple[AwsInventory, list[Edge]] 형식으로 반환한다
    if vpc_id is None:  # VPC ID 값이 있는지 확인한다
        inventory = query_inventory(ec2_client(region), project)  # query_inventory 호출 결과를 인벤토리 값으로 사용한다
    else:  # 관리 API에서 앞 조건에 해당하지 않는 경우를 처리한다
        observed = observe_vpc_inventory(ec2_client(region), project, vpc_id)  # observe_vpc_inventory 호출 결과를 관측 값으로 사용한다
        inventory = AwsInventory(region=region, project=project, collected_at=datetime.now(UTC),  # 현재 시점을 인벤토리 값으로 기록한다
                                 vpc=observed.vpc, subnets=[], instances=list(observed.instances))  # 관리 API의 VPC를 정한다
    return inventory, discover_edges(elb_client(region), inventory.vpc.id) if inventory.vpc else []  # 관리 API 처리 결과를 호출부에 반환한다


def demo_catalog(stack: StackConfig) -> tuple[AwsInventory, list[Edge]]:  # 관리 API의 demo_catalog 결과를 tuple[AwsInventory, list[Edge]] 형식으로 반환한다
    return traffic_catalog(stack.region, stack.project, int(monotonic() // 5), stack.vpc_id)  # traffic_catalog 호출 결과를 반환한다


def fresh_demo_catalog(stack: StackConfig) -> tuple[AwsInventory, list[Edge]]:  # 관리 API의 fresh_demo_catalog 결과를 tuple[AwsInventory, list[Edge]] 형식으로 반환한다
    client = ec2_client(stack.region)  # ec2_client 호출 결과를 클라이언트 값으로 사용한다
    vpc = find_vpc(client, stack.project, stack.vpc_id)  # find_vpc 호출 결과를 VPC 값으로 사용한다
    instances = instances_in_vpc(client, vpc.id) if vpc else []  # 조건에 맞춰 인스턴스 목록을 선택한다
    inventory = AwsInventory(region=stack.region, project=stack.project, collected_at=datetime.now(UTC),  # 현재 시점을 인벤토리 값으로 기록한다
                             vpc=vpc, subnets=[], instances=instances)  # 관리 API의 VPC를 정한다
    return inventory, discover_edges(elb_client(stack.region), vpc.id) if vpc else []  # 관리 API 처리 결과를 호출부에 반환한다


def recovery_health(stack):  # 스택을 받아 관리 API의 recovery_health 작업을 처리한다
    return read_service_health(stack, with_sample_time=True)  # read_service_health 호출 결과를 반환한다


def recovery_traffic(stack):  # 스택을 받아 관리 API의 recovery_traffic 작업을 처리한다
    return snapshot(elb_client(stack.region), *demo_catalog(stack), "", "", "")  # snapshot 호출 결과를 반환한다


app.include_router(make_failover_demo_router(demo_catalog, fresh_demo_catalog, ec2_client, elb_client))  # 관리 API에서 include_router을 호출한다
app.include_router(make_recovery_router(ec2_client, recovery_health, recovery_traffic, fresh_demo_catalog, elb_client))  # 관리 API에서 include_router을 호출한다


@lru_cache(maxsize=8)  # 같은 인수로 호출하면 최근 결과를 재사용한다
def traffic_state(region: str, project: str, slot: int, origin: str, paths: str, name: str,  # 리전, 프로젝트를 받아 관리 API의 traffic_state 작업을 처리한다
                  *, refresh_topology: bool = False, ca_file: str | None = None,  # refresh_topology를 traffic_state 처리에 사용한다
                  vpc_id: str | None = None) -> TrafficSnapshot:  # VPC ID 값을 결정할 조건을 비교한다
    catalog_slot = slot if refresh_topology else slot - slot % 12  # 조건에 맞춰 catalog_slot을 선택한다
    inventory, edges = traffic_catalog(region, project, catalog_slot, vpc_id)  # 인벤토리, edges을 결과에서 나누어 받는다
    return snapshot(elb_client(region), inventory, edges, origin, paths, name, ca_file)  # snapshot 호출 결과를 반환한다


@app.get("/api/health")  # 관리 API의 GET 요청을 아래 함수에 연결한다
def health():  # 관리 API에서 health 경로의 GET 요청을 처리한다
    return {"status": "ok", "environment": mode()}  # 관리 API 처리 결과를 호출부에 반환한다


@app.get("/api/metrics/management-host", response_model=ManagementHostMetrics)  # 관리 API의 GET 요청을 아래 함수에 연결한다
def management_host_metrics(response: Response) -> ManagementHostMetrics:  # 관리 API에서 management-host 경로의 GET 요청을 처리한다
    response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
    return management_host_sampler.sample(os.getenv("MGMT_HOST_PROC_DIR", ""))  # sample 호출 결과를 반환한다


@app.get("/api/aws/resources/summary", response_model=ResourceSummary)  # 관리 API의 GET 요청을 아래 함수에 연결한다
def aws_resources(response: Response):  # 관리 API에서 summary 경로의 GET 요청을 처리한다
    response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
    if mode() != "prod":  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
        return ResourceSummary()  # ResourceSummary 호출 결과를 반환한다
    return ResourceSummary(regions=[region_summary(region, ec2_client, elb_client) for region in resource_regions()])  # ResourceSummary 호출 결과를 반환한다


@lru_cache(maxsize=16)  # 같은 인수로 호출하면 최근 결과를 재사용한다
def stack_vpc(region: str, project: str, refresh_slot: int, vpc_id: str | None = None) -> str | None:  # 관리 API의 stack_vpc 결과를 str | None 형식으로 반환한다
    vpc = find_vpc(ec2_client(region), project, vpc_id)  # find_vpc 호출 결과를 VPC 값으로 사용한다
    return vpc.id if vpc else None  # 관리 API 처리 결과를 호출부에 반환한다


def stack_summary(stack: StackConfig, *, observe: bool) -> StackSummary:  # 관리 API의 stack_summary 결과를 StackSummary 형식으로 반환한다
    summary = StackSummary(  # StackSummary 호출 결과를 요약 값으로 사용한다
        stack_id=stack.stack_id, display_name=stack.display_name, os=stack.os, project=stack.project,  # 관리 API의 스택 ID를 정한다
        region=stack.region, vpc_id=stack.vpc_id, vpc_mode=stack.vpc_mode, configuration_id=stack.configuration_id,  # 관리 API의 리전을 정한다
        terraform_available=(stack.vpc_mode == "pending" or bool(stack.configuration_id)) if stack.vpc_mode else None,  # 빈 스택에서도 인프라 구성을 열 수 있다
        alb_probes_configured=bool(stack.alb_probe) if not stack.legacy else None,  # 조건에 맞춰 ALB 응답 검사 목록 설정 여부를 선택한다
    )  # stack_summary의 인수 구성을 마친다
    if observe and stack.vpc_mode not in ("pending", "terraform"):  # 미구성 스택과 일반 폴더는 VPC를 조회하지 않는다
        try:  # 관리 API 작업 중 발생할 예외를 이 범위에서 처리한다
            with aws_read_errors("관리 백엔드의 IAM 역할에 VPC 조회 권한이 필요합니다.", "스택 VPC"):  # 관리 API 처리 후 자원을 정리할 수 있게 범위를 정한다
                observed = stack_vpc(stack.region, stack.project, int(monotonic() // 15), stack.vpc_id)  # 현재 시점을 관측 값으로 기록한다
                summary.vpc_id = observed or stack.vpc_id  # summary.vpc_id 값을 결정할 조건을 비교한다
                summary.vpc_status = "observed" if observed else "unavailable" if stack.vpc_id else "not_created"  # 조건에 맞춰 summary.vpc_status을 선택한다
        except HTTPException:  # 관리 API에서 HTTPException을 받아 처리한다
            summary.vpc_status = "unavailable"  # 관리 API의 summary.vpc_status을 정한다
    return summary  # 요약을 호출부에 반환한다


@app.get("/api/stacks", response_model=StackList)  # 관리 API의 GET 요청을 아래 함수에 연결한다
def stacks(response: Response) -> StackList:  # 관리 API에서 stacks 경로의 GET 요청을 처리한다
    environment = mode()  # mode 호출 결과를 실행 환경 값으로 사용한다
    registry = load_stack_registry()  # load_stack_registry 호출 결과를 등록 정보 값으로 사용한다
    legacy = legacy_stack() if registry is None else None  # legacy 값을 결정할 조건을 비교한다
    configured = registry.stacks if registry else [legacy] if legacy else []  # 조건에 맞춰 설정 여부를 선택한다
    default_id = registry.default_stack_id if registry else legacy.stack_id if legacy else None  # 조건에 맞춰 기본 ID를 선택한다
    hidden_ids = set()  # hidden_ids 항목을 모을 빈 공간을 준비한다
    linked = configured  # 관리 API의 linked를 정한다
    if environment == "prod" and registry:  # 실행 환경 값이 비교 기준과 일치하는지 확인한다
        location = web_registry_path()  # web_registry_path 호출 결과를 location 값으로 사용한다
        if location:  # location 조건에 따라 관리 API 처리를 나눈다
            response.headers["X-Albatross-Stack-Visibility"] = "1"  # response.headers에 키별 값을 기록한다
            hidden_ids = hidden_stack_ids(location)  # hidden_stack_ids 호출 결과를 hidden_ids 값으로 사용한다
        linked = link_existing_states([stack for stack in configured if stack.stack_id not in hidden_ids], binding_vpc)  # linked 값을 결정할 조건을 비교한다
    ordered = sorted(linked, key=lambda stack: stack.stack_id != default_id)  # ordered 값을 결정할 조건을 비교한다
    visible = [stack_summary(stack, observe=environment == "prod") for stack in ordered if stack.stack_id not in hidden_ids]  # 표시 여부 값을 결정할 조건을 비교한다
    hidden = [stack_summary(stack, observe=False) for stack in configured if stack.stack_id in hidden_ids]  # hidden 값을 결정할 조건을 비교한다
    # Keep the registry default when it is visible and select another card when it is hidden.
    response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
    return StackList(stacks=visible, hidden_stacks=hidden, default_stack_id=visible[0].stack_id if visible else None)  # StackList 호출 결과를 반환한다


def binding_vpc(region: str, vpc_id: str):  # 리전, VPC ID를 받아 관리 API의 binding_vpc 작업을 처리한다
    try:  # 관리 API 작업 중 발생할 예외를 이 범위에서 처리한다
        with aws_read_errors("관리 AWS 자격 증명의 VPC 조회 권한을 확인하세요.", "VPC"):  # 관리 API 처리 후 자원을 정리할 수 있게 범위를 정한다
            return describe_vpc(ec2_client(region), vpc_id)  # describe_vpc 호출 결과를 반환한다
    except HTTPException:  # 관리 API에서 HTTPException을 받아 처리한다
        # The existing card stays visible while AWS login or discovery is unavailable.
        return None  # 관리 API 결과가 없음을 반환한다


def require_stack_registration(response: Response):  # 응답을 받아 관리 API의 require_stack_registration 작업을 처리한다
    response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
    if mode() != "prod" or web_registry_path() is None:  # 실행 모드 값이 있는지 확인한다
        raise error(503, "STACK_REGISTRATION_DISABLED", "이 관리 VM의 웹 스택 등록 설정을 확인하세요.")  # 관리 API 처리를 중단하고 STACK_REGISTRATION_DISABLED 오류를 알린다
    if not os.getenv("MGMT_STACKS_FILE", "").strip() and legacy_stack():  # os.getenv 조건이 성립하지 않는 경우를 처리한다
        raise error(409, "STACK_REGISTRY_REQUIRED", "기존 단일 환경을 스택 목록에 등록한 뒤 VPC를 추가하세요.")  # 관리 API 처리를 중단하고 STACK_REGISTRY_REQUIRED 오류를 알린다


@lru_cache(maxsize=8)  # 같은 인수로 호출하면 최근 결과를 재사용한다
def available_vpc_regions(lookup_region: str, slot: int) -> tuple[str, ...]:  # 관리 API의 available_vpc_regions 결과를 tuple[str, ...] 형식으로 반환한다
    with aws_read_errors("관리 AWS 자격 증명의 리전 조회 권한을 확인하세요.", "리전"):  # 관리 API 처리 후 자원을 정리할 수 있게 범위를 정한다
        regions = ec2_client(lookup_region).describe_regions(AllRegions=False)["Regions"]  # ec2_client 호출 결과를 리전 목록 값으로 사용한다
    names = {item["RegionName"] for item in regions}  # 이름 목록 값을 결정할 조건을 비교한다
    return tuple(sorted(names, key=lambda name: (name != lookup_region, name)))  # tuple 호출 결과를 반환한다


def vpc_regions() -> tuple[str, ...]:  # 관리 API의 vpc_regions 결과를 tuple[str, ...] 형식으로 반환한다
    return available_vpc_regions(os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "ap-northeast-2",  # available_vpc_regions 호출 결과를 반환한다
                                 int(monotonic() // 60))  # 관리 API에서 int을 호출한다


@lru_cache(maxsize=4)  # 같은 인수로 호출하면 최근 결과를 재사용한다
def terraform_regions(preferred: str) -> tuple[str, ...]:  # 관리 API의 terraform_regions 결과를 tuple[str, ...] 형식으로 반환한다
    # The SDK region list is local. A standalone module may have no AWS provider.
    names = get_session().get_available_regions("ec2")  # get_session 호출 결과를 이름 목록 값으로 사용한다
    return tuple(sorted(names, key=lambda name: (name != preferred, name)))  # tuple 호출 결과를 반환한다


def registration_regions(terraform_only: bool):  # terraform_only를 받아 관리 API의 registration_regions 작업을 처리한다
    if terraform_only:  # terraform_only 조건에 따라 관리 API 처리를 나눈다
        return terraform_regions(os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "ap-northeast-2")  # terraform_regions 호출 결과를 반환한다
    return vpc_regions()  # vpc_regions 호출 결과를 반환한다


@app.get("/api/stacks/vpc-regions", dependencies=[Depends(require_stack_registration)])  # 관리 API의 GET 요청을 아래 함수에 연결한다
def stack_regions(terraform_only: bool = False):  # 관리 API에서 vpc-regions 경로의 GET 요청을 처리한다
    return {"regions": registration_regions(terraform_only)}  # 관리 API 처리 결과를 호출부에 반환한다


@app.get("/api/stacks/vpcs", dependencies=[Depends(require_stack_registration)])  # 관리 API의 GET 요청을 아래 함수에 연결한다
def stack_vpcs(region: str = Query(pattern=r"^[a-z][a-z0-9-]{1,31}$")):  # 관리 API에서 vpcs 경로의 GET 요청을 처리한다
    if region not in vpc_regions():  # 리전 조건이 성립하지 않는 경우를 처리한다
        raise error(422, "REGION_UNAVAILABLE", "이 계정에서 사용할 수 있는 리전을 선택하세요.")  # 관리 API 처리를 중단하고 REGION_UNAVAILABLE 오류를 알린다
    registered = current_stacks()  # current_stacks 호출 결과를 등록된 값으로 사용한다
    with aws_read_errors("관리 AWS 자격 증명의 VPC 조회 권한을 확인하세요.", "VPC 목록"):  # 관리 API 처리 후 자원을 정리할 수 있게 범위를 정한다
        pages = ec2_client(region).get_paginator("describe_vpcs").paginate(  # ec2_client 호출 결과를 페이지 목록 값으로 사용한다
            Filters=[{"Name": "state", "Values": ["available"]}],  # 관리 API의 Filters을 정한다
        )  # stack_vpcs의 인수 구성을 마친다
        choices = [{  # 관리 API의 choices을 정한다
            "vpc_id": item["VpcId"], "name": tag(item, "Name"), "cidr_block": item.get("CidrBlock"),  # VPC ID 항목에 대응하는 값을 지정한다
            "already_registered": vpc_registered(registered, region, item["VpcId"], tag(item, "Project")),  # already_registered 항목에 대응하는 값을 지정한다
        } for page in pages for item in page["Vpcs"] if item["State"] == "available"]  # 관리 API 값과 기대값을 비교한다
    return {"vpcs": sorted(choices, key=lambda item: (item["name"] or "", item["vpc_id"]))}  # 관리 API 처리 결과를 호출부에 반환한다


@app.get("/api/stacks/templates", dependencies=[Depends(require_stack_registration)])  # 관리 API의 GET 요청을 아래 함수에 연결한다
def stack_templates():  # 관리 API에서 templates 경로의 GET 요청을 처리한다
    return {"configurations": [  # 관리 API 처리 결과를 호출부에 반환한다
        {"id": name, "label": name, "vpc_modes": modes}  # 이름을 stack_templates 처리에 사용한다
        for name, root in catalogue().items() if (modes := configuration_modes(root))  # 관리 API에서 name, root을 하나씩 처리한다
    ]}  # stack_templates의 처리 범위를 닫는다


@app.post("/api/stacks", status_code=201, response_model=StackSummary,  # 관리 API의 POST 요청을 아래 함수에 연결한다
          dependencies=[Depends(require_stack_registration), Depends(require_same_origin)])  # 관리 API의 의존 대상을 정한다
def create_stack(body: StackCreate) -> StackSummary:  # 관리 API에서 스택을 만든다
    if body.region not in registration_regions(body.vpc_mode in ("pending", "terraform")):  # 미구성 스택과 일반 폴더는 로컬 SDK에서 지원하는 리전을 검증한다
        raise error(422, "REGION_UNAVAILABLE", "이 계정에서 사용할 수 있는 리전을 선택하세요.")  # 관리 API 처리를 중단하고 REGION_UNAVAILABLE 오류를 알린다
    project, resource = None, None  # 프로젝트, 리소스를 결과에서 나누어 받는다
    if body.vpc_id:  # 관리 API의 VPC 식별자 조건을 검사한다
        with aws_read_errors("관리 AWS 자격 증명의 VPC 조회 권한을 확인하세요.", "VPC"):  # 관리 API 처리 후 자원을 정리할 수 있게 범위를 정한다
            resource = describe_vpc(ec2_client(body.region), body.vpc_id)  # describe_vpc 호출 결과를 리소스 값으로 사용한다
        if not resource or resource["State"] != "available":  # 상태 값이 비교 기준과 일치하는지 확인한다
            raise error(404, "VPC_NOT_FOUND", "선택한 리전에 연결할 수 있는 VPC가 없습니다.")  # 관리 API 처리를 중단하고 VPC_NOT_FOUND 오류를 알린다
        project = tag(resource, "Project")  # tag 호출 결과를 프로젝트 값으로 사용한다
    summary = stack_summary(register_stack(body, project, resource), observe=False)  # stack_summary 호출 결과를 요약 값으로 사용한다
    if body.vpc_mode not in ("pending", "terraform"):  # VPC가 있는 유형에만 생성 또는 관측 상태를 표시한다
        summary.vpc_status = "observed" if body.vpc_id else "not_created"  # 조건에 맞춰 summary.vpc_status을 선택한다
    return summary  # 요약을 호출부에 반환한다


@app.patch("/api/stacks/{stack_id}", response_model=StackSummary,  # 관리 API의 PATCH 요청을 아래 함수에 연결한다
           dependencies=[Depends(require_stack_registration), Depends(require_same_origin)])  # 관리 API의 의존 대상을 정한다
def patch_stack(stack_id: StackId, body: StackUpdate) -> StackSummary:  # 관리 API에서 스택을 수정한다
    return stack_summary(update_stack(stack_id, body), observe=False)  # stack_summary 호출 결과를 반환한다


@app.patch("/api/stacks/{stack_id}/visibility", response_model=StackVisibility,  # 관리 API의 PATCH 요청을 아래 함수에 연결한다
           dependencies=[Depends(require_stack_registration), Depends(require_same_origin)])  # 관리 API의 의존 대상을 정한다
def patch_stack_visibility(stack_id: StackId, body: StackVisibility) -> StackVisibility:  # 관리 API에서 stack_visibility를 수정한다
    set_stack_hidden(stack_id, body.hidden)  # 관리 API에서 set_stack_hidden을 호출한다
    return body  # 본문을 호출부에 반환한다


@app.get("/api/stacks/{stack_id}/deletion", dependencies=[Depends(require_stack_registration)])
def preview_stack_removal(stack_id: StackId):
    return preview_or_remove(stack_id)


@app.post("/api/stacks/{stack_id}/deletion/plan",
          dependencies=[Depends(require_stack_registration), Depends(require_same_origin)])
def plan_stack_removal(stack_id: StackId, body: ReviewRemoval):
    return preview_or_remove(stack_id, review=body)


@app.post("/api/stacks/{stack_id}/deletion",
          dependencies=[Depends(require_stack_registration), Depends(require_same_origin)])
def remove_stack(stack_id: StackId, body: ConfirmRemoval):
    return preview_or_remove(stack_id, body)


@app.get("/api/stacks/{stack_id}/database-backup", response_model=DatabaseBackup)  # 관리 API의 GET 요청을 아래 함수에 연결한다
def database_backup(stack_id: str, response: Response) -> DatabaseBackup:  # 관리 API에서 database-backup 경로의 GET 요청을 처리한다
    stack = selected_stack(stack_id)  # selected_stack 호출 결과를 스택 값으로 사용한다
    if mode() != "prod" or stack is None or stack.legacy:  # 실행 모드 값이 있는지 확인한다
        raise error(404, "DATABASE_BACKUP_NOT_FOUND", "이 환경의 DB 백업 정보를 확인할 수 없습니다.")  # 관리 API 처리를 중단하고 DATABASE_BACKUP_NOT_FOUND 오류를 알린다
    response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
    return read_database_backup(stack)  # read_database_backup 호출 결과를 반환한다


@app.get("/api/demo/environment", dependencies=[Depends(require_dev_demo)])  # 관리 API의 GET 요청을 아래 함수에 연결한다
def demo_environment(response: Response) -> dict[str, Any]:  # 관리 API에서 environment 경로의 GET 요청을 처리한다
    data = read_demo_data("environment")  # read_demo_data 호출 결과를 데이터 값으로 사용한다
    if data is None:  # 데이터 값이 있는지 확인한다
        raise DemoDataUnavailable  # 관리 API에서 DemoDataUnavailable를 호출부에 전달한다
    response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
    return data  # 데이터를 호출부에 반환한다


@app.get("/api/demo/metrics/{node_id}", dependencies=[Depends(require_dev_demo)])  # 관리 API의 GET 요청을 아래 함수에 연결한다
def demo_metrics(node_id: str, response: Response) -> dict[str, Any]:  # 관리 API에서 node_id 경로의 GET 요청을 처리한다
    data = read_demo_data("metrics", node_id=node_id)  # read_demo_data 호출 결과를 데이터 값으로 사용한다
    if data is None:  # 데이터 값이 있는지 확인한다
        raise error(404, "DEMO_NODE_NOT_FOUND", "이 노드의 데모 지표가 없습니다.")  # 관리 API 처리를 중단하고 DEMO_NODE_NOT_FOUND 오류를 알린다
    response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
    return data  # 데이터를 호출부에 반환한다


@app.get("/api/inventory/vmware", response_model=VmwareInventory)  # 관리 API의 GET 요청을 아래 함수에 연결한다
def vmware_inventory(response: Response, stack: StackSelection) -> VmwareInventory:  # 관리 API에서 vmware 경로의 GET 요청을 처리한다
    if mode() != "prod":  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
        raise error(409, "VMWARE_INVENTORY_DISABLED", "VMware 운영 인벤토리는 prod 환경에서 연결됩니다.")  # 관리 API 처리를 중단하고 VMWARE_INVENTORY_DISABLED 오류를 알린다
    response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
    return inventory_from(vmware_nodes() if stack is None or stack.includes_vmware else {})  # inventory_from 호출 결과를 반환한다


@app.get("/api/metrics/vmware-targets", response_model=list[ScrapeTarget])  # 관리 API의 GET 요청을 아래 함수에 연결한다
def vmware_targets() -> list[ScrapeTarget]:  # 관리 API에서 vmware-targets 경로의 GET 요청을 처리한다
    if mode() != "prod":  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
        return []  # 관리 API 처리 결과를 호출부에 반환한다
    registry = load_stack_registry()  # load_stack_registry 호출 결과를 등록 정보 값으로 사용한다
    default = registry.default if registry else None  # 기본을 vmware_targets 처리에 사용한다
    project = default.project if default and default.includes_vmware else os.getenv("MGMT_AWS_PROJECT", "").strip()  # 프로젝트를 실행 환경에서 읽는다
    if not project:  # 프로젝트 조건이 성립하지 않는 경우를 처리한다
        return []  # 관리 API 처리 결과를 호출부에 반환한다
    return scrape_targets(vmware_nodes(), project)  # scrape_targets 호출 결과를 반환한다


@app.get("/api/inventory/aws", response_model=AwsInventory)  # 관리 API의 GET 요청을 아래 함수에 연결한다
def aws_inventory(response: Response, stack: StackSelection) -> AwsInventory:  # 관리 API에서 aws 경로의 GET 요청을 처리한다
    if mode() != "prod":  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
        raise error(409, "AWS_INVENTORY_DISABLED", "실제 인벤토리를 조회하려면 백엔드의 MGMT_ENV를 prod로 설정하세요.")  # 관리 API 처리를 중단하고 AWS_INVENTORY_DISABLED 오류를 알린다
    region, project = aws_scope(stack)  # 리전, 프로젝트를 결과에서 나누어 받는다
    with aws_read_errors("관리 백엔드의 IAM 역할에 EC2 인벤토리 조회 권한이 필요합니다.", "인벤토리"):  # 관리 API 처리 후 자원을 정리할 수 있게 범위를 정한다
        client = ec2_client(region)  # ec2_client 호출 결과를 클라이언트 값으로 사용한다
        vpc_id = stack.vpc_id if stack else None  # 조건에 맞춰 VPC ID를 선택한다
        observed = observe_vpc_inventory(client, project, vpc_id) if stack and not stack.legacy else None  # 관측 값을 결정할 조건을 비교한다
        inventory = query_inventory(client, project, include_gateways=stack is not None,  # 인벤토리 값을 결정할 조건을 비교한다
                                    include_status_checks=True, vpc_id=vpc_id, observed=observed)  # 관리 API의 include_status_checks을 정한다
    response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
    if stack:  # 스택 조건에 따라 관리 API 처리를 나눈다
        inventory.stack_id = stack.stack_id  # 관리 API의 inventory.stack_id를 정한다
        inventory.monitoring_intervals = applied_monitoring_intervals(stack)  # 인벤토리와 함께 최신 적용본을 읽는다.
        inventory.database_endpoint = stack.database_endpoint  # 관리 API의 inventory.database_endpoint을 정한다
    return inventory  # 인벤토리를 호출부에 반환한다


@app.get("/api/traffic/alb", response_model=TrafficSnapshot)  # 관리 API의 GET 요청을 아래 함수에 연결한다
def traffic(response: Response, stack: StackSelection, include_probes: bool = True,
            routing_for: str | None = None) -> TrafficSnapshot:  # 관리 API에서 alb 경로의 GET 요청을 처리한다
    if mode() != "prod":  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
        raise error(409, "AWS_TRAFFIC_DISABLED", "운영 ALB 조회는 prod 환경에서 연결됩니다.")  # 관리 API 처리를 중단하고 AWS_TRAFFIC_DISABLED 오류를 알린다
    region, project = aws_scope(stack)  # 리전, 프로젝트를 결과에서 나누어 받는다
    origin, paths, name = traffic_probe_settings(stack) if include_probes else ("", "", "")  # 출처, 경로 목록, 이름을 결과에서 나누어 받는다
    with aws_read_errors("관리 백엔드의 IAM 역할에 ALB 리스너와 대상 상태 조회 권한이 필요합니다.", "ALB 대상"):  # 관리 API 처리 후 자원을 정리할 수 있게 범위를 정한다
        traffic = traffic_state(region, project, int(monotonic() // 5), origin, paths, name,  # 현재 시점을 traffic 값으로 기록한다
                                refresh_topology=stack is not None, ca_file=traffic_probe_ca(stack) if include_probes else None,  # refresh_topology 값을 결정할 조건을 비교한다
                                vpc_id=stack.vpc_id if stack else None)  # 조건에 맞춰 VPC ID를 선택한다
    response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
    if routing_for:
        traffic = with_routing_algorithms(elb_client(region), traffic, routing_for)
    return traffic.model_copy(update={"stack_id": stack.stack_id}) if stack else traffic  # model_copy 호출 결과를 반환한다


def traffic_probe_settings(stack: StackConfig | None = None) -> tuple[str, str, str]:  # 관리 API의 traffic_probe_settings 결과를 tuple[str, str, str] 형식으로 반환한다
    if stack and not stack.legacy:  # 스택 조건이 성립하지 않는 경우를 처리한다
        return stack.alb_probe.arguments() if stack.alb_probe else ("", "", "")  # arguments 호출 결과를 반환한다
    return legacy_probe_settings()  # legacy_probe_settings 호출 결과를 반환한다


def traffic_probe_ca(stack: StackConfig | None) -> str | None:  # 관리 API의 traffic_probe_ca 결과를 str | None 형식으로 반환한다
    return str(stack.alb_probe.ca_file) if stack and stack.alb_probe and stack.alb_probe.ca_file else None  # str 호출 결과를 반환한다


@app.get("/api/stacks/{stack_id}/example/nginx/{resource:path}")  # 관리 API의 GET 요청을 아래 함수에 연결한다
def nginx_example(stack_id: str, resource: str, request: Request) -> Response:  # 관리 API에서 resource:path 경로의 GET 요청을 처리한다
    # The gateway serves examples from isolated loopback hostnames, separate from the management UI.
    if mode() != "prod" or request.url.hostname != f"{stack_id}.albatross.localhost":  # 관리 API의 스택 식별자 조건을 검사한다
        raise error(404, "EXAMPLE_NOT_FOUND", "예시 페이지를 찾을 수 없습니다.")  # 관리 API 처리를 중단하고 EXAMPLE_NOT_FOUND 오류를 알린다
    stack = selected_stack(stack_id)  # selected_stack 호출 결과를 스택 값으로 사용한다
    path = example_path(resource)  # example_path 호출 결과를 경로 값으로 사용한다
    if not stack or not path:  # 스택 조건이 성립하지 않는 경우를 처리한다
        raise error(404, "EXAMPLE_NOT_FOUND", "예시 페이지를 찾을 수 없습니다.")  # 관리 API 처리를 중단하고 EXAMPLE_NOT_FOUND 오류를 알린다
    origin, paths, edge_name = traffic_probe_settings(stack)  # 출처, 경로 목록, 외부 진입점 이름을 결과에서 나누어 받는다
    if not origin:  # 출처 조건이 성립하지 않는 경우를 처리한다
        raise error(404, "EXAMPLE_NOT_CONFIGURED", "예시 NGINX 주소를 등록한 뒤 열 수 있습니다.")  # 관리 API 처리를 중단하고 EXAMPLE_NOT_CONFIGURED 오류를 알린다
    region, project = aws_scope(stack)  # 리전, 프로젝트를 결과에서 나누어 받는다
    ca_file = traffic_probe_ca(stack)  # traffic_probe_ca 호출 결과를 ca_file 값으로 사용한다
    slot = int(monotonic() // 5)  # 현재 시점을 slot 값으로 기록한다
    with aws_read_errors("ALB 조회 권한을 확인하세요.", "예시 NGINX"):  # 관리 API 처리 후 자원을 정리할 수 있게 범위를 정한다
        _, edges = traffic_catalog(region, project, slot)  # _, edges을 결과에서 나누어 받는다
        observed = traffic_state(region, project, slot, origin, paths, edge_name, refresh_topology=True, ca_file=ca_file)  # traffic_state 호출 결과를 관측 값으로 사용한다
    edge = example_edge(edges, edge_name)  # example_edge 호출 결과를 외부 진입점 값으로 사용한다
    if not edge or not observed.example_origin:  # 외부 진입점 조건이 성립하지 않는 경우를 처리한다
        raise error(404, "EXAMPLE_NOT_READY", "예시 NGINX를 연결할 ALB가 아직 준비되지 않았습니다.")  # 관리 API 처리를 중단하고 EXAMPLE_NOT_READY 오류를 알린다
    try:  # 관리 API 작업 중 발생할 예외를 이 범위에서 처리한다
        upstream = read_example_page(edge, observed.example_origin, ca_file, path)  # read_example_page 호출 결과를 upstream 값으로 사용한다
    except (OSError, http.client.HTTPException, ValueError):  # 관리 API에서 OSError, HTTPException, ValueError을 받아 처리한다
        raise error(502, "EXAMPLE_UNAVAILABLE", "예시 NGINX 페이지가 응답하지 않습니다.") from None  # 관리 API 처리를 중단하고 EXAMPLE_UNAVAILABLE 오류를 알린다
    if upstream is None:  # upstream 값이 있는지 확인한다
        raise error(404, "EXAMPLE_NOT_FOUND", "예시 페이지를 찾을 수 없습니다.")  # 관리 API 처리를 중단하고 EXAMPLE_NOT_FOUND 오류를 알린다
    body, kind = upstream  # 본문, 유형을 결과에서 나누어 받는다
    return Response(body, media_type=kind, headers={  # Response 호출 결과를 반환한다
        "Cache-Control": "no-store",  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
        "Referrer-Policy": "no-referrer",  # Referrer-Policy 항목에 대응하는 값을 지정한다
        "X-Content-Type-Options": "nosniff",  # X-Content-Type-Options 항목에 대응하는 값을 지정한다
        "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "  # Content-Security-Policy 항목에 대응하는 값을 지정한다
                                   "connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'none'",  # connect을 nginx_example 처리에 사용한다
    })  # nginx_example의 처리 범위를 닫는다


def verify_pending_incidents(stack: StackConfig | None = None):  # 관리 API에서 대기 중인 사고 목록을 검증한다
    region, project = aws_scope(stack)  # 리전, 프로젝트를 결과에서 나누어 받는다
    store = incident_store()  # incident_store 호출 결과를 저장소 값으로 사용한다
    pending = store.awaiting_verification(region, project)  # awaiting_verification 호출 결과를 대기 중인 값으로 사용한다
    if not pending:  # 대기 중인 조건이 성립하지 않는 경우를 처리한다
        return  # 관리 API 처리를 여기서 끝낸다
    observed = traffic_state(region, project, int(monotonic() // 5), *traffic_probe_settings(stack),  # 현재 시점을 관측 값으로 기록한다
                             refresh_topology=stack is not None, ca_file=traffic_probe_ca(stack))  # refresh_topology 값을 결정할 조건을 비교한다
    for incident in pending:  # 관리 API에서 사고를 하나씩 처리한다
        if incident.vpc_id != observed.vpc_id or incident.dns_ready_at is None:  # incident.vpc_id 값이 있는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        proof = min((probe for probe in observed.probes if (  # proof 값을 결정할 조건을 비교한다
            probe.outcome == "observed" and probe.status_code == 200 and probe.node_id  # 관리 API 값과 기대값을 비교한다
            and probe.database_state == "connected" and probe.database_node_id == incident.target_id  # probe.database_state 조건도 함께 만족해야 한다
            and probe.started_at and probe.finished_at and incident.dns_ready_at <= probe.started_at <= probe.finished_at  # probe.started_at 조건도 함께 만족해야 한다
        )), key=lambda probe: probe.finished_at, default=None)  # 키를 verify_pending_incidents 처리에 사용한다
        if proof:  # proof 조건에 따라 관리 API 처리를 나눈다
            store.record(incident.id, 'app_verified', proof.finished_at, 'ALB · FastAPI', proof.node_id,  # 관리 API에서 record를 호출한다
                         f'HTTP 200 · {proof.path} · {incident.target_id}', probe_started_at=proof.started_at)  # HTTP을 verify_pending_incidents 처리에 사용한다


async def observe_recovery():  # 관리 API에서 복구를 관측한다
    while True:  # 관리 API의 반복을 계속할 조건을 확인한다
        try:  # 관리 API 작업 중 발생할 예외를 이 범위에서 처리한다
            registry = load_stack_registry()  # load_stack_registry 호출 결과를 등록 정보 값으로 사용한다
            configured = [stack for stack in registry.stacks if stack.alb_probe] if registry else [None]  # 설정 여부 값을 결정할 조건을 비교한다
            results = await asyncio.gather(*(asyncio.to_thread(verify_pending_incidents, stack) for stack in configured),  # 비동기 작업을 마친 뒤 결과 목록을 받는다
                                           return_exceptions=True)  # 관리 API 처리 결과를 호출부에 반환한다
            for result in results:  # 관리 API에서 결과를 하나씩 처리한다
                if isinstance(result, Exception):  # 관리 API 값의 자료형을 검사한다
                    logger.warning("Incident recovery verification failed with %s", type(result).__name__)  # 관리 API 처리 중 확인한 내용을 로그에 남긴다
        except StackConfigError as exc:  # 관리 API에서 StackConfigError을 받아 처리한다
            logger.warning("Incident recovery stacks unavailable (%s)", type(exc).__name__)  # 관리 API 처리 중 확인한 내용을 로그에 남긴다
        await asyncio.sleep(5)  # 관리 API에서 sleep을 호출한다
