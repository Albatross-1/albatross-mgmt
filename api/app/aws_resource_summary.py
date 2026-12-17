import logging  # AWS 자원 집계에 필요한 logging 모듈을 불러온다
from datetime import UTC, datetime  # datetime에서 UTC, datetime를 가져온다
from threading import Lock  # threading에서 Lock을 가져온다
from time import monotonic  # time에서 monotonic를 가져온다
from typing import Literal  # typing에서 Literal을 가져온다

from botocore.exceptions import BotoCoreError, ClientError  # botocore.exceptions에서 BotoCoreError, ClientError을 가져온다
from pydantic import AwareDatetime, BaseModel, Field  # pydantic에서 AwareDatetime 등 3개 이름을 가져온다

from .stacks import legacy_stack, load_stack_registry  # stacks에서 legacy_stack, load_stack_registry를 가져온다


logger = logging.getLogger(__name__)  # 모듈 이름으로 AWS 자원 집계 로그를 구분한다
CACHE_SECONDS = 60  # AWS 자원 집계의 캐시 초를 정한다
EC2_LIVE_STATES = {"pending", "running", "stopping", "stopped", "shutting-down"}  # AWS 자원 집계의 EC2_LIVE_STATES을 정한다
NAT_LIVE_STATES = {"pending", "available", "deleting"}  # AWS 자원 집계의 NAT_LIVE_STATES을 정한다


class ResourceCounts(BaseModel):  # AWS 자원 집계 요청이나 응답에서 ResourceCounts을 검증할 기준을 정한다
    vpcs: int  # VPC 목록 필드의 자료형을 지정한다
    subnets: int  # subnets 필드의 자료형을 지정한다
    ec2_running: int  # EC2 실행 중인 필드의 자료형을 지정한다
    ec2_other: int  # ec2_other 필드의 자료형을 지정한다
    nat_gateways: int  # nat_gateways 필드의 자료형을 지정한다
    load_balancers: int  # load_balancers 필드의 자료형을 지정한다


class RegionResourceSummary(BaseModel):  # AWS 자원 집계 요청이나 응답에서 RegionResourceSummary를 검증할 기준을 정한다
    region: str  # 리전 필드의 자료형을 지정한다
    collected_at: AwareDatetime  # 수집 시각 필드의 자료형을 지정한다
    status: Literal["ready", "unavailable"]  # 상태 필드의 자료형을 지정한다
    counts: ResourceCounts | None  # 집계 필드의 자료형을 지정한다


class ResourceSummary(BaseModel):  # AWS 자원 집계 요청이나 응답에서 ResourceSummary를 검증할 기준을 정한다
    regions: list[RegionResourceSummary] = Field(default_factory=list)  # 리전 목록 필드의 허용값과 기본 동작을 지정한다


region_cache: dict[str, tuple[float, RegionResourceSummary]] = {}  # 리전 캐시 항목을 모을 빈 공간을 준비한다
region_cache_lock = Lock()  # Lock 호출 결과를 리전 캐시 잠금 값으로 사용한다


def resource_regions() -> list[str]:  # AWS 자원 집계의 resource_regions 결과를 list[str] 형식으로 반환한다
    registry = load_stack_registry()  # load_stack_registry 호출 결과를 등록 정보 값으로 사용한다
    if registry:  # 등록 정보 조건에 따라 AWS 자원 집계 처리를 나눈다
        return sorted({stack.region for stack in registry.stacks})  # sorted 호출 결과를 반환한다
    stack = legacy_stack()  # legacy_stack 호출 결과를 스택 값으로 사용한다
    return [stack.region] if stack else []  # AWS 자원 집계 처리 결과를 호출부에 반환한다


def resources(client, operation: str, field: str, **filters):  # 클라이언트, operation을 받아 AWS 자원 집계의 resources 작업을 처리한다
    for page in client.get_paginator(operation).paginate(PaginationConfig={"PageSize": 100}, **filters):  # AWS 자원 집계에서 페이지를 하나씩 처리한다
        yield from page.get(field, [])  # AWS 자원 집계 결과를 하나씩 넘기고 다음 호출을 기다린다


def count_resources(ec2, elbv2) -> ResourceCounts:  # AWS 자원 집계의 count_resources 결과를 ResourceCounts 형식으로 반환한다
    reservations = resources(ec2, "describe_instances", "Reservations",  # resources 호출 결과를 reservations 값으로 사용한다
                             Filters=[{"Name": "instance-state-name", "Values": sorted(EC2_LIVE_STATES)}])  # AWS 자원 집계의 Filters을 정한다
    running, other = 0, 0  # 실행 중인, other을 결과에서 나누어 받는다
    for reservation in reservations:  # AWS 자원 집계에서 reservation을 하나씩 처리한다
        for instance in reservation.get("Instances", []):  # AWS 자원 집계에서 인스턴스를 하나씩 처리한다
            state = instance["State"]["Name"]  # AWS 자원 집계의 상태를 정한다
            if state == "running":  # 상태 값이 비교 기준과 일치하는지 확인한다
                running += 1  # 실행 중인을 count_resources 처리에 사용한다
            elif state in EC2_LIVE_STATES:  # 상태 조건에 따라 AWS 자원 집계 처리를 나눈다
                other += 1  # other을 count_resources 처리에 사용한다
    nat = resources(ec2, "describe_nat_gateways", "NatGateways",  # resources 호출 결과를 nat 값으로 사용한다
                    Filter=[{"Name": "state", "Values": sorted(NAT_LIVE_STATES)}])  # AWS 자원 집계의 필터를 정한다
    return ResourceCounts(  # ResourceCounts 호출 결과를 반환한다
        vpcs=sum(1 for _ in resources(ec2, "describe_vpcs", "Vpcs")),  # VPC 목록 값을 결정할 조건을 비교한다
        subnets=sum(1 for _ in resources(ec2, "describe_subnets", "Subnets")),  # subnets 값을 결정할 조건을 비교한다
        ec2_running=running,  # AWS 자원 집계의 EC2 실행 중인을 정한다
        ec2_other=other,  # AWS 자원 집계의 ec2_other을 정한다
        nat_gateways=sum(1 for gateway in nat if gateway["State"] in NAT_LIVE_STATES),  # nat_gateways 값을 결정할 조건을 비교한다
        load_balancers=sum(1 for _ in resources(elbv2, "describe_load_balancers", "LoadBalancers")),  # load_balancers 값을 결정할 조건을 비교한다
    )  # count_resources의 인수 구성을 마친다


def region_summary(region: str, ec2_client, elb_client) -> RegionResourceSummary:  # AWS 자원 집계의 region_summary 결과를 RegionResourceSummary 형식으로 반환한다
    with region_cache_lock:  # 같은 AWS 자원 집계 작업이 겹치지 않도록 잠금을 유지한다
        cached = region_cache.get(region)  # get 호출 결과를 캐시된 값으로 사용한다
        if cached and cached[0] > monotonic():  # 캐시된 조건에 따라 AWS 자원 집계 처리를 나눈다
            return cached[1]  # AWS 자원 집계 처리 결과를 호출부에 반환한다
        try:  # AWS 자원 집계 작업 중 발생할 예외를 이 범위에서 처리한다
            counts = count_resources(ec2_client(region), elb_client(region))  # count_resources 호출 결과를 집계 값으로 사용한다
        except (BotoCoreError, ClientError, KeyError, TypeError, ValueError) as exc:  # AWS 자원 집계에서 BotoCoreError, ClientError, KeyError을 받아 처리한다
            logger.warning("AWS resource summary unavailable in %s (%s)", region, type(exc).__name__)  # AWS 자원 집계 처리 중 확인한 내용을 로그에 남긴다
            counts = None  # 집계 값이 아직 없음을 나타낸다
        result = RegionResourceSummary(region=region, collected_at=datetime.now(UTC),  # 현재 시점을 결과 값으로 기록한다
                                       status="ready" if counts is not None else "unavailable", counts=counts)  # 상태 값을 결정할 조건을 비교한다
        region_cache[region] = (monotonic() + CACHE_SECONDS, result)  # 리전 캐시에 키별 값을 기록한다
        return result  # 결과를 호출부에 반환한다
