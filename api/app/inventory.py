from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from botocore.client import BaseClient
from botocore.exceptions import (
    BotoCoreError, ClientError, ConnectionClosedError, ConnectTimeoutError, EndpointConnectionError, ReadTimeoutError,
)
from pydantic import BaseModel, Field

from .stacks import DatabaseEndpoint

Exposure = Literal["public", "private", "unknown"]


class Vpc(BaseModel):
    id: str
    name: str | None
    state: str
    cidrs: list[str]


class Subnet(BaseModel):
    id: str
    name: str | None
    availability_zone: str
    state: str
    cidrs: list[str]
    exposure: Exposure
    route_table_id: str | None = None
    default_routes: list[DefaultRoute] = Field(default_factory=list)
    map_public_ip_on_launch: bool | None = None


class DefaultRoute(BaseModel):
    destination: str
    target_type: str | None
    target_id: str | None
    state: str | None


class RouteTable(BaseModel):
    id: str
    main: bool
    default_routes: list[DefaultRoute]
    exposure: Exposure


class InternetGateway(BaseModel):
    id: str
    name: str | None
    vpc_id: str
    state: str | None


class NatGateway(BaseModel):
    id: str
    name: str | None
    vpc_id: str
    subnet_id: str | None
    state: str
    connectivity_type: str | None
    availability_mode: str | None = None


class AwsStatusChecks(BaseModel):
    status: Literal["observed", "unavailable", "permission_denied", "not_applicable"]
    system: str | None = None
    instance: str | None = None


class Instance(BaseModel):
    id: str
    name: str | None
    subnet_id: str | None
    availability_zone: str | None
    instance_type: str
    private_ip: str | None
    state: str
    role: str | None = None
    aws_status_checks: AwsStatusChecks | None = None


class AwsInventory(BaseModel):
    source: Literal["aws"] = "aws"
    region: str
    project: str
    collected_at: datetime
    vpc: Vpc | None
    subnets: list[Subnet]
    instances: list[Instance]
    stack_id: str | None = None
    route_tables: list[RouteTable] = Field(default_factory=list)
    internet_gateways: list[InternetGateway] = Field(default_factory=list)
    nat_gateways: list[NatGateway] = Field(default_factory=list)
    gateway_status: dict[str, Literal["observed", "unavailable", "not_collected"]] = Field(default_factory=dict)
    database_endpoint: DatabaseEndpoint | None = None


class MultipleProjectVpcs(Exception):
    pass


def tag(resource: dict[str, Any], key: str) -> str | None:
    return next(
        (item["Value"] for item in resource.get("Tags", [])
         if item["Key"] == key and item.get("Value", "").strip()),
        None,
    )


def cidrs(resource: dict[str, Any]) -> list[str]:
    blocks = [resource["CidrBlock"]] if resource.get("CidrBlock") else []
    for prefix in ("CidrBlock", "Ipv6CidrBlock"):
        blocks.extend(
            entry[prefix]
            for entry in resource.get(f"{prefix}AssociationSet", [])
            if entry.get(f"{prefix}State", {}).get("State") == "associated" and entry.get(prefix)
        )
    return list(dict.fromkeys(blocks))


def default_route(route: dict, destination: str) -> DefaultRoute:
    targets = {
        "NatGatewayId": "nat_gateway", "EgressOnlyInternetGatewayId": "egress_only_internet_gateway",
        "TransitGatewayId": "transit_gateway", "NetworkInterfaceId": "network_interface",
        "InstanceId": "instance", "VpcPeeringConnectionId": "vpc_peering", "GatewayId": "gateway",
        "VpcEndpointId": "vpc_endpoint", "LocalGatewayId": "local_gateway", "CoreNetworkArn": "core_network",
    }
    target_type, target_id = next(((kind, route[key]) for key, kind in targets.items() if route.get(key)), (None, None))
    if target_type == "gateway" and target_id.startswith("igw-"):
        target_type = "internet_gateway"
    return DefaultRoute(destination=destination, target_type=target_type, target_id=target_id, state=route.get("State"))


def route_topology(raw_tables: list[dict]) -> tuple[list[RouteTable], dict[str, RouteTable | None], RouteTable | None]:
    tables, by_subnet, main = [], {}, None
    for raw in raw_tables:
        raw_associations = raw.get("Associations", [])
        associations = [association for association in raw_associations
                        if association.get("AssociationState", {}).get("State") in (None, "associated")]
        routes = []
        raw_routes = raw.get("Routes", [])
        for route in raw_routes:
            destination = route.get("DestinationCidrBlock") or route.get("DestinationIpv6CidrBlock")
            if destination in {"0.0.0.0/0", "::/0"}:
                routes.append(default_route(route, destination))
        public = any(route.get("State") == "active" and (route.get("GatewayId") or "").startswith("igw-")
                     for route in raw_routes)
        table = RouteTable(id=raw["RouteTableId"], main=any(item.get("Main") for item in associations),
                           default_routes=routes, exposure="public" if public else "private")
        tables.append(table)
        if table.main:
            main = table
        for association in raw_associations:
            state = association.get("AssociationState", {}).get("State")
            if state in {"associating", "disassociating"} and (subnet_id := association.get("SubnetId")):
                by_subnet.setdefault(subnet_id, None)
        for association in associations:
            if subnet_id := association.get("SubnetId"):
                by_subnet[subnet_id] = table
    return sorted(tables, key=lambda table: table.id), by_subnet, main


def optional_gateways(ec2: BaseClient, operation: str, key: str, filter_name: str, vpc_id: str) -> tuple[list[dict], str]:
    filter_argument = "Filter" if operation == "describe_nat_gateways" else "Filters"
    try:
        return [item for page in ec2.get_paginator(operation).paginate(
            **{filter_argument: [{"Name": filter_name, "Values": [vpc_id]}]},
        ) for item in page[key]], "observed"
    except (ConnectionClosedError, ConnectTimeoutError, EndpointConnectionError, ReadTimeoutError):
        return [], "unavailable"
    except ClientError as exc:
        code = exc.response["Error"]["Code"]
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
        if status != 429 and status < 500 and code not in {
            "UnauthorizedOperation", "AccessDenied", "AccessDeniedException", "RequestLimitExceeded", "Throttling",
        }:
            raise
        return [], "unavailable"


def find_project_vpc(ec2: BaseClient, project: str) -> Vpc | None:
    project_filter = project.translate(str.maketrans({"*": r"\*", "?": r"\?", "\\": r"\\"}))
    project_vpcs = [
        vpc
        for page in ec2.get_paginator("describe_vpcs").paginate(
            Filters=[{"Name": "tag:Project", "Values": [project_filter]}],
        )
        for vpc in page["Vpcs"]
        if tag(vpc, "Project") == project
    ]
    if not project_vpcs:
        return None
    if len(project_vpcs) > 1:
        raise MultipleProjectVpcs

    return to_vpc(project_vpcs[0])


def to_vpc(resource: dict) -> Vpc:
    return Vpc(id=resource["VpcId"], name=tag(resource, "Name"), state=resource["State"], cidrs=cidrs(resource))


def describe_vpc(ec2: BaseClient, vpc_id: str) -> dict | None:
    try:
        return next((item for item in ec2.describe_vpcs(VpcIds=[vpc_id])["Vpcs"] if item["VpcId"] == vpc_id), None)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "InvalidVpcID.NotFound":
            return None
        raise


def find_vpc(ec2: BaseClient, project: str, vpc_id: str | None = None) -> Vpc | None:
    if vpc_id is None:
        return find_project_vpc(ec2, project)
    resource = describe_vpc(ec2, vpc_id)
    return to_vpc(resource) if resource else None


def instances_in_vpc(ec2: BaseClient, vpc_id: str) -> list[Instance]:
    filters = [
        {"Name": "vpc-id", "Values": [vpc_id]},
        {"Name": "instance-state-name", "Values": ["pending", "running", "stopping", "stopped", "shutting-down"]},
    ]
    return [
        Instance(
            id=item["InstanceId"], name=tag(item, "Name"), subnet_id=item.get("SubnetId"),
            availability_zone=item.get("Placement", {}).get("AvailabilityZone"),
            instance_type=item["InstanceType"], private_ip=item.get("PrivateIpAddress"), state=item["State"]["Name"],
            role=tag(item, "Role"),
        )
        for page in ec2.get_paginator("describe_instances").paginate(Filters=filters)
        for reservation in page["Reservations"]
        for item in reservation["Instances"]
    ]


def collect_instance_status(ec2: BaseClient, instances: list[Instance]) -> None:
    running = []
    for node in instances:
        if node.state == "running":
            running.append(node)
        else:
            node.aws_status_checks = AwsStatusChecks(status="not_applicable")
    for offset in range(0, len(running), 100):
        batch = running[offset:offset + 100]
        checks = {}
        failure = "unavailable"
        try:
            replies = ec2.get_paginator("describe_instance_status").paginate(
                InstanceIds=[node.id for node in batch], IncludeAllInstances=True,
            )
            checks = {item["InstanceId"]: item for page in replies for item in page.get("InstanceStatuses", [])}
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in {
                "UnauthorizedOperation", "AccessDenied", "AccessDeniedException",
            }:
                failure = "permission_denied"
        except BotoCoreError:
            pass
        for node in batch:
            item = checks.get(node.id, {})
            if item.get("InstanceState", {}).get("Name", "running") != "running":
                node.aws_status_checks = AwsStatusChecks(status="not_applicable")
                continue
            system = item.get("SystemStatus", {}).get("Status")
            instance = item.get("InstanceStatus", {}).get("Status")
            node.aws_status_checks = AwsStatusChecks(
                status="observed" if system or instance else failure, system=system, instance=instance,
            )


@dataclass(frozen=True)
class VpcInventory:
    vpc: Vpc | None
    instances: tuple[Instance, ...]


network_reads = ThreadPoolExecutor(max_workers=16, thread_name_prefix="aws-inventory")


def vpc_pages(ec2: BaseClient, operation: str, key: str, vpc_filter: dict) -> list[dict]:
    return [item for page in ec2.get_paginator(operation).paginate(Filters=[vpc_filter]) for item in page[key]]


def query_inventory(ec2: BaseClient, project: str, *, include_gateways: bool = False,
                    include_status_checks: bool = False, vpc_id: str | None = None,
                    observed: VpcInventory | None = None) -> AwsInventory:
    region = ec2.meta.region_name
    vpc = observed.vpc if observed is not None else find_vpc(ec2, project, vpc_id)
    gateway_status = dict.fromkeys(("internet_gateways", "nat_gateways"), "not_collected")
    if not vpc:
        return AwsInventory(region=region, project=project, collected_at=datetime.now(UTC), vpc=None, subnets=[],
                            instances=[], gateway_status=gateway_status)
    vpc_filter = {"Name": "vpc-id", "Values": [vpc.id]}
    # Registered views share a VPC observation. Independent network lookups can
    # start together without modifying the shared compute snapshot.
    if observed is not None:
        routes = network_reads.submit(vpc_pages, ec2, "describe_route_tables", "RouteTables", vpc_filter)
        subnets_read = network_reads.submit(vpc_pages, ec2, "describe_subnets", "Subnets", vpc_filter)
        instances = [node.model_copy() for node in observed.instances]
        checks = network_reads.submit(collect_instance_status, ec2, instances) if include_status_checks else None
        igws = network_reads.submit(optional_gateways, ec2, "describe_internet_gateways", "InternetGateways",
                                    "attachment.vpc-id", vpc.id) if include_gateways else None
        nats = network_reads.submit(optional_gateways, ec2, "describe_nat_gateways", "NatGateways",
                                    "vpc-id", vpc.id) if include_gateways else None
        route_tables, raw_subnets = routes.result(), subnets_read.result()
    else:
        route_tables = vpc_pages(ec2, "describe_route_tables", "RouteTables", vpc_filter)
        raw_subnets = vpc_pages(ec2, "describe_subnets", "Subnets", vpc_filter)
    tables, subnet_tables, main_table = route_topology(route_tables)
    subnets = [
        Subnet(
            id=item["SubnetId"], name=tag(item, "Name"), availability_zone=item["AvailabilityZone"],
            state=item["State"], cidrs=cidrs(item), exposure=table.exposure if table else "unknown",
            route_table_id=table.id if table else None,
            default_routes=table.default_routes if table else [], map_public_ip_on_launch=item.get("MapPublicIpOnLaunch"),
        )
        for item in raw_subnets
        for table in [subnet_tables.get(item["SubnetId"], main_table)]
    ]
    if observed is None:
        instances = instances_in_vpc(ec2, vpc.id)
        if include_status_checks:
            collect_instance_status(ec2, instances)
    elif checks is not None:
        checks.result()

    internet_gateways, nat_gateways = [], []
    if include_gateways:
        gateways, gateway_status["internet_gateways"] = igws.result() if observed is not None else optional_gateways(
            ec2, "describe_internet_gateways", "InternetGateways", "attachment.vpc-id", vpc.id,
        )
        internet_gateways = [InternetGateway(id=item["InternetGatewayId"], name=tag(item, "Name"),
                                            vpc_id=vpc.id, state=attachment.get("State"))
                             for item in gateways for attachment in item.get("Attachments", [])
                             if attachment.get("VpcId") == vpc.id]
        gateways, gateway_status["nat_gateways"] = nats.result() if observed is not None else optional_gateways(
            ec2, "describe_nat_gateways", "NatGateways", "vpc-id", vpc.id,
        )
        nat_gateways = [NatGateway(id=item["NatGatewayId"], name=tag(item, "Name"), vpc_id=vpc.id,
                                   subnet_id=item.get("SubnetId"), state=item["State"],
                                   connectivity_type=item.get("ConnectivityType"),
                                   availability_mode=item.get("AvailabilityMode"))
                        for item in gateways if item.get("VpcId") == vpc.id and item["State"] != "deleted"]
    return AwsInventory(
        region=region, project=project, collected_at=datetime.now(UTC), vpc=vpc,
        subnets=sorted(subnets, key=lambda subnet: (subnet.availability_zone, subnet.name or subnet.id, subnet.id)),
        instances=sorted(instances, key=lambda instance: (instance.name or instance.id, instance.id)),
        route_tables=tables, gateway_status=gateway_status,
        internet_gateways=sorted(internet_gateways, key=lambda item: item.id),
        nat_gateways=sorted(nat_gateways, key=lambda item: item.id),
    )
