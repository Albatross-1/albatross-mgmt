from __future__ import annotations  # 타입 이름의 평가를 미뤄 아직 정의되지 않은 형식도 참조한다

from concurrent.futures import ThreadPoolExecutor  # concurrent.futures에서 ThreadPoolExecutor을 가져온다
from dataclasses import dataclass  # dataclasses에서 dataclass을 가져온다
from datetime import UTC, datetime  # datetime에서 UTC, datetime를 가져온다
from typing import Any, Literal  # typing에서 Any, Literal을 가져온다

from botocore.client import BaseClient  # botocore.client에서 BaseClient을 가져온다
from botocore.exceptions import (  # botocore.exceptions 모듈에서 AWS 인벤토리에 필요한 이름을 가져온다
    BotoCoreError, ClientError, ConnectionClosedError, ConnectTimeoutError, EndpointConnectionError, ReadTimeoutError,  # BotoCoreError을 관련 항목에 포함한다
)  # AWS 인벤토리의 인수 구성을 마친다
from pydantic import BaseModel, Field  # pydantic에서 BaseModel, Field를 가져온다

from .observations.monitoring_intervals import MonitoringIntervals
from .stacks import DatabaseEndpoint  # stacks에서 DatabaseEndpoint을 가져온다

Exposure = Literal["public", "private", "unknown"]  # 지정한 위치에서 Exposure를 읽는다


class Vpc(BaseModel):  # AWS 인벤토리 요청이나 응답에서 Vpc를 검증할 기준을 정한다
    id: str  # ID 필드의 자료형을 지정한다
    name: str | None  # 이름 필드의 자료형을 지정한다
    state: str  # 상태 필드의 자료형을 지정한다
    cidrs: list[str]  # cidrs 필드의 자료형을 지정한다


class Subnet(BaseModel):  # AWS 인벤토리 요청이나 응답에서 Subnet을 검증할 기준을 정한다
    id: str  # ID 필드의 자료형을 지정한다
    name: str | None  # 이름 필드의 자료형을 지정한다
    availability_zone: str  # 가용 영역 필드의 자료형을 지정한다
    state: str  # 상태 필드의 자료형을 지정한다
    cidrs: list[str]  # cidrs 필드의 자료형을 지정한다
    exposure: Exposure  # exposure 필드의 자료형을 지정한다
    route_table_id: str | None = None  # 경로 표 ID 값이 아직 없음을 나타낸다
    default_routes: list[DefaultRoute] = Field(default_factory=list)  # 기본 경로 목록 필드의 허용값과 기본 동작을 지정한다
    map_public_ip_on_launch: bool | None = None  # map_public_ip_on_launch 값이 아직 없음을 나타낸다


class DefaultRoute(BaseModel):  # AWS 인벤토리 요청이나 응답에서 DefaultRoute를 검증할 기준을 정한다
    destination: str  # destination 필드의 자료형을 지정한다
    target_type: str | None  # 대상 자료형 필드의 자료형을 지정한다
    target_id: str | None  # 대상 ID 필드의 자료형을 지정한다
    state: str | None  # 상태 필드의 자료형을 지정한다


class RouteTable(BaseModel):  # AWS 인벤토리 요청이나 응답에서 RouteTable를 검증할 기준을 정한다
    id: str  # ID 필드의 자료형을 지정한다
    main: bool  # main 필드의 자료형을 지정한다
    default_routes: list[DefaultRoute]  # 기본 경로 목록 필드의 자료형을 지정한다
    exposure: Exposure  # exposure 필드의 자료형을 지정한다


class InternetGateway(BaseModel):  # AWS 인벤토리 요청이나 응답에서 InternetGateway를 검증할 기준을 정한다
    id: str  # ID 필드의 자료형을 지정한다
    name: str | None  # 이름 필드의 자료형을 지정한다
    vpc_id: str  # VPC ID 필드의 자료형을 지정한다
    state: str | None  # 상태 필드의 자료형을 지정한다


class NatGateway(BaseModel):  # AWS 인벤토리 요청이나 응답에서 NatGateway를 검증할 기준을 정한다
    id: str  # ID 필드의 자료형을 지정한다
    name: str | None  # 이름 필드의 자료형을 지정한다
    vpc_id: str  # VPC ID 필드의 자료형을 지정한다
    subnet_id: str | None  # 서브넷 ID 필드의 자료형을 지정한다
    state: str  # 상태 필드의 자료형을 지정한다
    connectivity_type: str | None  # connectivity_type 필드의 자료형을 지정한다
    availability_mode: str | None = None  # 가용 실행 모드 값이 아직 없음을 나타낸다


class AwsStatusChecks(BaseModel):  # AWS 인벤토리 요청이나 응답에서 AwsStatusChecks을 검증할 기준을 정한다
    status: Literal["observed", "unavailable", "permission_denied", "not_applicable"]  # 상태 필드의 자료형을 지정한다
    system: str | None = None  # system 값이 아직 없음을 나타낸다
    instance: str | None = None  # 인스턴스 값이 아직 없음을 나타낸다


class Instance(BaseModel):  # AWS 인벤토리 요청이나 응답에서 Instance를 검증할 기준을 정한다
    id: str  # ID 필드의 자료형을 지정한다
    name: str | None  # 이름 필드의 자료형을 지정한다
    subnet_id: str | None  # 서브넷 ID 필드의 자료형을 지정한다
    availability_zone: str | None  # 가용 영역 필드의 자료형을 지정한다
    instance_type: str  # 인스턴스 자료형 필드의 자료형을 지정한다
    private_ip: str | None  # 사설 IP 필드의 자료형을 지정한다
    state: str  # 상태 필드의 자료형을 지정한다
    role: str | None = None  # 역할 값이 아직 없음을 나타낸다
    aws_status_checks: AwsStatusChecks | None = None  # AWS 상태 검사 목록 값이 아직 없음을 나타낸다


class AwsInventory(BaseModel):  # AWS 인벤토리 요청이나 응답에서 AwsInventory를 검증할 기준을 정한다
    source: Literal["aws"] = "aws"  # AWS 인벤토리의 원본을 정한다
    region: str  # 리전 필드의 자료형을 지정한다
    project: str  # 프로젝트 필드의 자료형을 지정한다
    collected_at: datetime  # 수집 시각 필드의 자료형을 지정한다
    vpc: Vpc | None  # VPC 필드의 자료형을 지정한다
    subnets: list[Subnet]  # subnets 필드의 자료형을 지정한다
    instances: list[Instance]  # 인스턴스 목록 필드의 자료형을 지정한다
    monitoring_intervals: MonitoringIntervals | None = None  # 스택에 적용된 수집·전송 주기
    stack_id: str | None = None  # 스택 ID 값이 아직 없음을 나타낸다
    route_tables: list[RouteTable] = Field(default_factory=list)  # route_tables 필드의 허용값과 기본 동작을 지정한다
    internet_gateways: list[InternetGateway] = Field(default_factory=list)  # internet_gateways 필드의 허용값과 기본 동작을 지정한다
    nat_gateways: list[NatGateway] = Field(default_factory=list)  # nat_gateways 필드의 허용값과 기본 동작을 지정한다
    gateway_status: dict[str, Literal["observed", "unavailable", "not_collected"]] = Field(default_factory=dict)  # gateway_status 필드의 허용값과 기본 동작을 지정한다
    database_endpoint: DatabaseEndpoint | None = None  # 데이터베이스 엔드포인트 값이 아직 없음을 나타낸다


class MultipleProjectVpcs(Exception):  # AWS 인벤토리 관련 데이터와 동작을 MultipleProjectVpcs 클래스에 모은다
    pass  # 이 분기에서는 추가 처리 없이 진행한다


def tag(resource: dict[str, Any], key: str) -> str | None:  # AWS 인벤토리에서 지정한 이름에 해당하는 태그 값을 찾는다
    return next(  # next 호출 결과를 반환한다
        (item["Value"] for item in resource.get("Tags", [])  # AWS 인벤토리의 각 항목을 조건에 맞춰 변환한다
         if item["Key"] == key and item.get("Value", "").strip()),  # 키 값이 비교 기준과 일치하는지 확인한다
        None,  # None를 관련 항목에 포함한다
    )  # tag의 인수 구성을 마친다


def cidrs(resource: dict[str, Any]) -> list[str]:  # AWS 인벤토리의 cidrs 결과를 list[str] 형식으로 반환한다
    blocks = [resource["CidrBlock"]] if resource.get("CidrBlock") else []  # CidrBlock 항목을 읽어 blocks 값으로 사용한다
    for prefix in ("CidrBlock", "Ipv6CidrBlock"):  # AWS 인벤토리에서 접두사를 하나씩 처리한다
        blocks.extend(  # blocks에 항목을 추가한다
            entry[prefix]  # 항목을 cidrs 처리에 사용한다
            for entry in resource.get(f"{prefix}AssociationSet", [])  # AWS 인벤토리에서 항목을 하나씩 처리한다
            if entry.get(f"{prefix}State", {}).get("State") == "associated" and entry.get(prefix)  # 상태 값이 비교 기준과 일치하는지 확인한다
        )  # cidrs의 인수 구성을 마친다
    return list(dict.fromkeys(blocks))  # list 호출 결과를 반환한다


def default_route(route: dict, destination: str) -> DefaultRoute:  # AWS 인벤토리의 default_route 결과를 DefaultRoute 형식으로 반환한다
    targets = {  # AWS 인벤토리의 대상 목록을 정한다
        "NatGatewayId": "nat_gateway", "EgressOnlyInternetGatewayId": "egress_only_internet_gateway",  # NatGatewayId 항목에 대응하는 값을 지정한다
        "TransitGatewayId": "transit_gateway", "NetworkInterfaceId": "network_interface",  # TransitGatewayId 항목에 대응하는 값을 지정한다
        "InstanceId": "instance", "VpcPeeringConnectionId": "vpc_peering", "GatewayId": "gateway",  # 인스턴스 ID 항목에 대응하는 값을 지정한다
        "VpcEndpointId": "vpc_endpoint", "LocalGatewayId": "local_gateway", "CoreNetworkArn": "core_network",  # VPC 엔드포인트 ID 항목에 대응하는 값을 지정한다
    }  # default_route의 처리 범위를 닫는다
    target_type, target_id = next(((kind, route[key]) for key, kind in targets.items() if route.get(key)), (None, None))  # 대상 자료형, 대상 ID를 결과에서 나누어 받는다
    if target_type == "gateway" and target_id.startswith("igw-"):  # 대상 자료형 값이 비교 기준과 일치하는지 확인한다
        target_type = "internet_gateway"  # AWS 인벤토리의 대상 자료형을 정한다
    return DefaultRoute(destination=destination, target_type=target_type, target_id=target_id, state=route.get("State"))  # DefaultRoute 호출 결과를 반환한다


def route_topology(raw_tables: list[dict]) -> tuple[list[RouteTable], dict[str, RouteTable | None], RouteTable | None]:  # AWS 인벤토리의 route_topology 결과를 tuple[list[RouteTable], dict[str 형식으로 반환한다
    tables, by_subnet, main = [], {}, None  # tables, by_subnet, main을 결과에서 나누어 받는다
    for raw in raw_tables:  # AWS 인벤토리에서 원본 값을 하나씩 처리한다
        raw_associations = raw.get("Associations", [])  # Associations 항목을 읽어 raw_associations 값으로 사용한다
        associations = [association for association in raw_associations  # associations 값을 결정할 조건을 비교한다
                        if association.get("AssociationState", {}).get("State") in (None, "associated")]  # AssociationState 조건에 따라 AWS 인벤토리 처리를 나눈다
        routes = []  # 경로 목록 항목을 모을 빈 공간을 준비한다
        raw_routes = raw.get("Routes", [])  # 경로 목록 항목을 읽어 원본 값 경로 목록 값으로 사용한다
        for route in raw_routes:  # AWS 인벤토리에서 경로를 하나씩 처리한다
            destination = route.get("DestinationCidrBlock") or route.get("DestinationIpv6CidrBlock")  # DestinationCidrBlock 항목을 읽어 destination 값으로 사용한다
            if destination in {"0.0.0.0/0", "::/0"}:  # destination 조건에 따라 AWS 인벤토리 처리를 나눈다
                routes.append(default_route(route, destination))  # 경로 목록에 항목을 추가한다
        public = any(route.get("State") == "active" and (route.get("GatewayId") or "").startswith("igw-")  # 상태 항목을 읽어 공개 값으로 사용한다
                     for route in raw_routes)  # AWS 인벤토리에서 경로를 하나씩 처리한다
        table = RouteTable(id=raw["RouteTableId"], main=any(item.get("Main") for item in associations),  # 경로 표 ID 항목을 읽어 표 값으로 사용한다
                           default_routes=routes, exposure="public" if public else "private")  # 조건에 맞춰 기본 경로 목록을 선택한다
        tables.append(table)  # tables에 항목을 추가한다
        if table.main:  # table.main 조건에 따라 AWS 인벤토리 처리를 나눈다
            main = table  # AWS 인벤토리의 main을 정한다
        for association in raw_associations:  # AWS 인벤토리에서 association을 하나씩 처리한다
            state = association.get("AssociationState", {}).get("State")  # AssociationState 항목을 읽어 상태 값으로 사용한다
            if state in {"associating", "disassociating"} and (subnet_id := association.get("SubnetId")):  # associating 조건에 따라 AWS 인벤토리 처리를 나눈다
                by_subnet.setdefault(subnet_id, None)  # AWS 인벤토리에서 setdefault을 호출한다
        for association in associations:  # AWS 인벤토리에서 association을 하나씩 처리한다
            if subnet_id := association.get("SubnetId"):  # 서브넷 ID 조건에 따라 AWS 인벤토리 처리를 나눈다
                by_subnet[subnet_id] = table  # by_subnet에 키별 값을 기록한다
    return sorted(tables, key=lambda table: table.id), by_subnet, main  # sorted 호출 결과를 반환한다


def optional_gateways(ec2: BaseClient, operation: str, key: str, filter_name: str, vpc_id: str) -> tuple[list[dict], str]:  # AWS 인벤토리의 optional_gateways 결과를 tuple[list[dict], str] 형식으로 반환한다
    filter_argument = "Filter" if operation == "describe_nat_gateways" else "Filters"  # 필터 인수 값을 결정할 조건을 비교한다
    try:  # AWS 인벤토리 작업 중 발생할 예외를 이 범위에서 처리한다
        return [item for page in ec2.get_paginator(operation).paginate(  # AWS 인벤토리 처리 결과를 호출부에 반환한다
            **{filter_argument: [{"Name": filter_name, "Values": [vpc_id]}]},  # 필터 인수를 optional_gateways 처리에 사용한다
        ) for item in page[key]], "observed"  # AWS 인벤토리의 각 항목을 조건에 맞춰 변환한다
    except (ConnectionClosedError, ConnectTimeoutError, EndpointConnectionError, ReadTimeoutError):  # AWS 인벤토리에서 ConnectionClosedError, ConnectTimeoutError, EndpointConnectionError을 받아 처리한다
        return [], "unavailable"  # AWS 인벤토리 처리 결과를 호출부에 반환한다
    except ClientError as exc:  # AWS 인벤토리에서 ClientError을 받아 처리한다
        code = exc.response["Error"]["Code"]  # AWS 인벤토리의 코드를 정한다
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)  # 응답 메타데이터 항목을 읽어 상태 값으로 사용한다
        if status != 429 and status < 500 and code not in {  # 상태 값이 비교 기준과 일치하는지 확인한다
            "UnauthorizedOperation", "AccessDenied", "AccessDeniedException", "RequestLimitExceeded", "Throttling",  # UnauthorizedOperation을 optional_gateways 처리에 사용한다
        }:  # optional_gateways의 처리 범위를 닫는다
            raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
        return [], "unavailable"  # AWS 인벤토리 처리 결과를 호출부에 반환한다


def find_project_vpc(ec2: BaseClient, project: str) -> Vpc | None:  # AWS 인벤토리에서 프로젝트 VPC를 찾는다
    project_filter = project.translate(str.maketrans({"*": r"\*", "?": r"\?", "\\": r"\\"}))  # translate 호출 결과를 프로젝트 필터 값으로 사용한다
    project_vpcs = [  # AWS 인벤토리의 프로젝트 VPC 목록을 정한다
        vpc  # VPC를 find_project_vpc 처리에 사용한다
        for page in ec2.get_paginator("describe_vpcs").paginate(  # AWS 인벤토리에서 페이지를 하나씩 처리한다
            Filters=[{"Name": "tag:Project", "Values": [project_filter]}],  # AWS 인벤토리의 Filters을 정한다
        )  # find_project_vpc의 인수 구성을 마친다
        for vpc in page["Vpcs"]  # AWS 인벤토리에서 VPC를 하나씩 처리한다
        if tag(vpc, "Project") == project  # 태그 값이 비교 기준과 일치하는지 확인한다
    ]  # find_project_vpc의 값 구성을 마친다
    if not project_vpcs:  # 프로젝트 VPC 목록 조건이 성립하지 않는 경우를 처리한다
        return None  # AWS 인벤토리 결과가 없음을 반환한다
    if len(project_vpcs) > 1:  # AWS 인벤토리에서 항목 수가 허용 범위에 있는지 확인한다
        raise MultipleProjectVpcs  # AWS 인벤토리에서 MultipleProjectVpcs을 호출부에 전달한다

    return to_vpc(project_vpcs[0])  # to_vpc 호출 결과를 반환한다


def to_vpc(resource: dict) -> Vpc:  # AWS 인벤토리의 to_vpc 결과를 Vpc 형식으로 반환한다
    return Vpc(id=resource["VpcId"], name=tag(resource, "Name"), state=resource["State"], cidrs=cidrs(resource))  # Vpc 호출 결과를 반환한다


def describe_vpc(ec2: BaseClient, vpc_id: str) -> dict | None:  # AWS 인벤토리에서 VPC를 조회한다
    try:  # AWS 인벤토리 작업 중 발생할 예외를 이 범위에서 처리한다
        return next((item for item in ec2.describe_vpcs(VpcIds=[vpc_id])["Vpcs"] if item["VpcId"] == vpc_id), None)  # next 호출 결과를 반환한다
    except ClientError as exc:  # AWS 인벤토리에서 ClientError을 받아 처리한다
        if exc.response.get("Error", {}).get("Code") == "InvalidVpcID.NotFound":  # 오류 값이 비교 기준과 일치하는지 확인한다
            return None  # AWS 인벤토리 결과가 없음을 반환한다
        raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다


def find_vpc(ec2: BaseClient, project: str, vpc_id: str | None = None) -> Vpc | None:  # AWS 인벤토리에서 VPC를 찾는다
    if vpc_id is None:  # VPC ID 값이 있는지 확인한다
        return find_project_vpc(ec2, project)  # find_project_vpc 호출 결과를 반환한다
    resource = describe_vpc(ec2, vpc_id)  # describe_vpc 호출 결과를 리소스 값으로 사용한다
    return to_vpc(resource) if resource else None  # to_vpc 호출 결과를 반환한다


def instances_in_vpc(ec2: BaseClient, vpc_id: str) -> list[Instance]:  # AWS 인벤토리의 instances_in_vpc 결과를 list[Instance] 형식으로 반환한다
    filters = [  # AWS 인벤토리의 filters을 정한다
        {"Name": "vpc-id", "Values": [vpc_id]},  # 이름을 instances_in_vpc 처리에 사용한다
        {"Name": "instance-state-name", "Values": ["pending", "running", "stopping", "stopped", "shutting-down"]},  # 이름을 instances_in_vpc 처리에 사용한다
    ]  # instances_in_vpc의 값 구성을 마친다
    return [  # AWS 인벤토리 처리 결과를 호출부에 반환한다
        Instance(  # AWS 인벤토리에서 Instance를 호출한다
            id=item["InstanceId"], name=tag(item, "Name"), subnet_id=item.get("SubnetId"),  # 인스턴스 ID 항목을 읽어 ID 값으로 사용한다
            availability_zone=item.get("Placement", {}).get("AvailabilityZone"),  # Placement 항목을 읽어 가용 영역 값으로 사용한다
            instance_type=item["InstanceType"], private_ip=item.get("PrivateIpAddress"), state=item["State"]["Name"],  # 인스턴스 자료형을 읽고 키가 없을 때의 처리를 정한다
            role=tag(item, "Role"),  # tag 호출 결과를 역할 값으로 사용한다
        )  # instances_in_vpc의 인수 구성을 마친다
        for page in ec2.get_paginator("describe_instances").paginate(Filters=filters)  # AWS 인벤토리에서 페이지를 하나씩 처리한다
        for reservation in page["Reservations"]  # AWS 인벤토리에서 reservation을 하나씩 처리한다
        for item in reservation["Instances"]  # AWS 인벤토리에서 항목을 하나씩 처리한다
    ]  # instances_in_vpc의 값 구성을 마친다


def collect_instance_status(ec2: BaseClient, instances: list[Instance]) -> None:  # AWS 인벤토리에서 인스턴스 상태를 수집한다
    running = []  # 실행 중인 항목을 모을 빈 공간을 준비한다
    for node in instances:  # AWS 인벤토리에서 노드를 하나씩 처리한다
        if node.state == "running":  # node.state 값이 비교 기준과 일치하는지 확인한다
            running.append(node)  # 실행 중인에 항목을 추가한다
        else:  # AWS 인벤토리에서 앞 조건에 해당하지 않는 경우를 처리한다
            node.aws_status_checks = AwsStatusChecks(status="not_applicable")  # AwsStatusChecks 호출 결과를 node.aws_status_checks 값으로 사용한다
    for offset in range(0, len(running), 100):  # AWS 인벤토리에서 시작 위치를 하나씩 처리한다
        batch = running[offset:offset + 100]  # 지정한 위치에서 batch을 읽는다
        checks = {}  # 검사 목록 항목을 모을 빈 공간을 준비한다
        failure = "unavailable"  # AWS 인벤토리의 실패를 정한다
        try:  # AWS 인벤토리 작업 중 발생할 예외를 이 범위에서 처리한다
            replies = ec2.get_paginator("describe_instance_status").paginate(  # get_paginator 호출 결과를 replies 값으로 사용한다
                InstanceIds=[node.id for node in batch], IncludeAllInstances=True,  # 인스턴스 ID 목록 값을 결정할 조건을 비교한다
            )  # collect_instance_status의 인수 구성을 마친다
            checks = {item["InstanceId"]: item for page in replies for item in page.get("InstanceStatuses", [])}  # 인스턴스 ID 항목을 읽어 검사 목록 값으로 사용한다
        except ClientError as exc:  # AWS 인벤토리에서 ClientError을 받아 처리한다
            if exc.response.get("Error", {}).get("Code") in {  # 오류 조건에 따라 AWS 인벤토리 처리를 나눈다
                "UnauthorizedOperation", "AccessDenied", "AccessDeniedException",  # UnauthorizedOperation을 collect_instance_status 처리에 사용한다
            }:  # collect_instance_status의 처리 범위를 닫는다
                failure = "permission_denied"  # AWS 인벤토리의 실패를 정한다
        except BotoCoreError:  # AWS 인벤토리에서 BotoCoreError을 받아 처리한다
            pass  # 이 분기에서는 추가 처리 없이 진행한다
        for node in batch:  # AWS 인벤토리에서 노드를 하나씩 처리한다
            item = checks.get(node.id, {})  # get 호출 결과를 항목 값으로 사용한다
            if item.get("InstanceState", {}).get("Name", "running") != "running":  # 인스턴스 상태 값이 비교 기준과 일치하는지 확인한다
                node.aws_status_checks = AwsStatusChecks(status="not_applicable")  # AwsStatusChecks 호출 결과를 node.aws_status_checks 값으로 사용한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            system = item.get("SystemStatus", {}).get("Status")  # SystemStatus 항목을 읽어 system 값으로 사용한다
            instance = item.get("InstanceStatus", {}).get("Status")  # 인스턴스 상태 항목을 읽어 인스턴스 값으로 사용한다
            node.aws_status_checks = AwsStatusChecks(  # AwsStatusChecks 호출 결과를 node.aws_status_checks 값으로 사용한다
                status="observed" if system or instance else failure, system=system, instance=instance,  # 상태 값을 결정할 조건을 비교한다
            )  # collect_instance_status의 인수 구성을 마친다


@dataclass(frozen=True)  # 선언한 필드를 기준으로 데이터 객체의 생성자를 만든다
class VpcInventory:  # AWS 인벤토리 관련 데이터와 동작을 VpcInventory 클래스에 모은다
    vpc: Vpc | None  # VPC 필드의 자료형을 지정한다
    instances: tuple[Instance, ...]  # 인스턴스 목록 필드의 자료형을 지정한다


network_reads = ThreadPoolExecutor(max_workers=16, thread_name_prefix="aws-inventory")  # ThreadPoolExecutor 호출 결과를 network_reads 값으로 사용한다


def vpc_pages(ec2: BaseClient, operation: str, key: str, vpc_filter: dict) -> list[dict]:  # AWS 인벤토리의 vpc_pages 결과를 list[dict] 형식으로 반환한다
    return [item for page in ec2.get_paginator(operation).paginate(Filters=[vpc_filter]) for item in page[key]]  # AWS 인벤토리 처리 결과를 호출부에 반환한다


def query_inventory(ec2: BaseClient, project: str, *, include_gateways: bool = False,  # EC2, 프로젝트를 받아 AWS 인벤토리의 query_inventory 작업을 처리한다
                    include_status_checks: bool = False, vpc_id: str | None = None,  # AWS 인벤토리의 include_status_checks을 정한다
                    observed: VpcInventory | None = None) -> AwsInventory:  # 관측 값을 결정할 조건을 비교한다
    region = ec2.meta.region_name  # AWS 인벤토리의 리전을 정한다
    vpc = observed.vpc if observed is not None else find_vpc(ec2, project, vpc_id)  # VPC 값을 결정할 조건을 비교한다
    gateway_status = dict.fromkeys(("internet_gateways", "nat_gateways"), "not_collected")  # fromkeys 호출 결과를 gateway_status 값으로 사용한다
    if not vpc:  # VPC 조건이 성립하지 않는 경우를 처리한다
        return AwsInventory(region=region, project=project, collected_at=datetime.now(UTC), vpc=None, subnets=[],  # AwsInventory 호출 결과를 반환한다
                            instances=[], gateway_status=gateway_status)  # AWS 인벤토리의 인스턴스 목록을 정한다
    vpc_filter = {"Name": "vpc-id", "Values": [vpc.id]}  # AWS 인벤토리의 VPC 필터를 정한다
    # Registered views share a VPC observation. Independent network lookups can
    # start together without modifying the shared compute snapshot.
    if observed is not None:  # 관측 값이 있는지 확인한다
        routes = network_reads.submit(vpc_pages, ec2, "describe_route_tables", "RouteTables", vpc_filter)  # submit 호출 결과를 경로 목록 값으로 사용한다
        subnets_read = network_reads.submit(vpc_pages, ec2, "describe_subnets", "Subnets", vpc_filter)  # submit 호출 결과를 subnets_read 값으로 사용한다
        instances = [node.model_copy() for node in observed.instances]  # 인스턴스 목록 값을 결정할 조건을 비교한다
        checks = network_reads.submit(collect_instance_status, ec2, instances) if include_status_checks else None  # 조건에 맞춰 검사 목록을 선택한다
        igws = network_reads.submit(optional_gateways, ec2, "describe_internet_gateways", "InternetGateways",  # submit 호출 결과를 igws 값으로 사용한다
                                    "attachment.vpc-id", vpc.id) if include_gateways else None  # 연결 정보를 query_inventory 처리에 사용한다
        nats = network_reads.submit(optional_gateways, ec2, "describe_nat_gateways", "NatGateways",  # submit 호출 결과를 nats 값으로 사용한다
                                    "vpc-id", vpc.id) if include_gateways else None  # VPC를 query_inventory 처리에 사용한다
        route_tables, raw_subnets = routes.result(), subnets_read.result()  # route_tables, raw_subnets을 결과에서 나누어 받는다
    else:  # AWS 인벤토리에서 앞 조건에 해당하지 않는 경우를 처리한다
        route_tables = vpc_pages(ec2, "describe_route_tables", "RouteTables", vpc_filter)  # vpc_pages 호출 결과를 route_tables 값으로 사용한다
        raw_subnets = vpc_pages(ec2, "describe_subnets", "Subnets", vpc_filter)  # vpc_pages 호출 결과를 raw_subnets 값으로 사용한다
    tables, subnet_tables, main_table = route_topology(route_tables)  # tables, subnet_tables, main_table를 결과에서 나누어 받는다
    subnets = [  # AWS 인벤토리의 subnets을 정한다
        Subnet(  # AWS 인벤토리에서 Subnet을 호출한다
            id=item["SubnetId"], name=tag(item, "Name"), availability_zone=item["AvailabilityZone"],  # AWS 인벤토리의 ID를 정한다
            state=item["State"], cidrs=cidrs(item), exposure=table.exposure if table else "unknown",  # 조건에 맞춰 상태를 선택한다
            route_table_id=table.id if table else None,  # 조건에 맞춰 경로 표 ID를 선택한다
            default_routes=table.default_routes if table else [], map_public_ip_on_launch=item.get("MapPublicIpOnLaunch"),  # 조건에 맞춰 기본 경로 목록을 선택한다
        )  # query_inventory의 인수 구성을 마친다
        for item in raw_subnets  # AWS 인벤토리에서 항목을 하나씩 처리한다
        for table in [subnet_tables.get(item["SubnetId"], main_table)]  # AWS 인벤토리에서 표를 하나씩 처리한다
    ]  # query_inventory의 값 구성을 마친다
    if observed is None:  # 관측 값이 있는지 확인한다
        instances = instances_in_vpc(ec2, vpc.id)  # instances_in_vpc 호출 결과를 인스턴스 목록 값으로 사용한다
        if include_status_checks:  # include_status_checks 조건에 따라 AWS 인벤토리 처리를 나눈다
            collect_instance_status(ec2, instances)  # AWS 인벤토리에서 collect_instance_status을 호출한다
    elif checks is not None:  # 검사 목록 값이 있는지 확인한다
        checks.result()  # AWS 인벤토리에서 result을 호출한다

    internet_gateways, nat_gateways = [], []  # internet_gateways, nat_gateways을 결과에서 나누어 받는다
    if include_gateways:  # include_gateways 조건에 따라 AWS 인벤토리 처리를 나눈다
        gateways, gateway_status["internet_gateways"] = igws.result() if observed is not None else optional_gateways(  # gateways을 관련 항목에 포함한다
            ec2, "describe_internet_gateways", "InternetGateways", "attachment.vpc-id", vpc.id,  # EC2를 관련 항목에 포함한다
        )  # query_inventory의 인수 구성을 마친다
        internet_gateways = [InternetGateway(id=item["InternetGatewayId"], name=tag(item, "Name"),  # AWS 인벤토리의 internet_gateways을 정한다
                                            vpc_id=vpc.id, state=attachment.get("State"))  # 상태 항목을 읽어 VPC ID 값으로 사용한다
                             for item in gateways for attachment in item.get("Attachments", [])  # AWS 인벤토리에서 항목을 하나씩 처리한다
                             if attachment.get("VpcId") == vpc.id]  # VPC ID 값이 비교 기준과 일치하는지 확인한다
        gateways, gateway_status["nat_gateways"] = nats.result() if observed is not None else optional_gateways(  # gateways을 관련 항목에 포함한다
            ec2, "describe_nat_gateways", "NatGateways", "vpc-id", vpc.id,  # EC2를 관련 항목에 포함한다
        )  # query_inventory의 인수 구성을 마친다
        nat_gateways = [NatGateway(id=item["NatGatewayId"], name=tag(item, "Name"), vpc_id=vpc.id,  # AWS 인벤토리의 nat_gateways을 정한다
                                   subnet_id=item.get("SubnetId"), state=item["State"],  # 서브넷 ID를 읽고 키가 없을 때의 처리를 정한다
                                   connectivity_type=item.get("ConnectivityType"),  # ConnectivityType 항목을 읽어 connectivity_type 값으로 사용한다
                                   availability_mode=item.get("AvailabilityMode"))  # 가용 실행 모드를 읽고 키가 없을 때의 처리를 정한다
                        for item in gateways if item.get("VpcId") == vpc.id and item["State"] != "deleted"]  # AWS 인벤토리에서 항목을 하나씩 처리한다
    return AwsInventory(  # AwsInventory 호출 결과를 반환한다
        region=region, project=project, collected_at=datetime.now(UTC), vpc=vpc,  # 현재 시점을 리전 값으로 기록한다
        subnets=sorted(subnets, key=lambda subnet: (subnet.availability_zone, subnet.name or subnet.id, subnet.id)),  # subnets 값을 결정할 조건을 비교한다
        instances=sorted(instances, key=lambda instance: (instance.name or instance.id, instance.id)),  # 인스턴스 목록 값을 결정할 조건을 비교한다
        route_tables=tables, gateway_status=gateway_status,  # AWS 인벤토리의 route_tables을 정한다
        internet_gateways=sorted(internet_gateways, key=lambda item: item.id),  # sorted 호출 결과를 internet_gateways 값으로 사용한다
        nat_gateways=sorted(nat_gateways, key=lambda item: item.id),  # sorted 호출 결과를 nat_gateways 값으로 사용한다
    )  # query_inventory의 인수 구성을 마친다
