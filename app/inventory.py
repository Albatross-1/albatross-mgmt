from datetime import UTC, datetime
from typing import Any, Literal

from botocore.client import BaseClient
from pydantic import BaseModel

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


class Instance(BaseModel):
    id: str
    name: str | None
    subnet_id: str | None
    availability_zone: str | None
    instance_type: str
    private_ip: str | None
    state: str
    role: str | None = None


class AwsInventory(BaseModel):
    source: Literal["aws"] = "aws"
    region: str
    project: str
    collected_at: datetime
    vpc: Vpc | None
    subnets: list[Subnet]
    instances: list[Instance]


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


def route_exposures(route_tables: list[dict[str, Any]]) -> tuple[dict[str, Exposure], Exposure]:
    by_subnet: dict[str, Exposure] = {}
    main_exposure: Exposure = "unknown"
    for table in route_tables:
        has_igw_route = any(
            route.get("State") == "active" and (route.get("GatewayId") or "").startswith("igw-")
            for route in table.get("Routes", [])
        )
        exposure: Exposure = "public" if has_igw_route else "private"
        for association in table.get("Associations", []):
            state = association.get("AssociationState", {}).get("State")
            if state not in (None, "associated"):
                continue
            if association.get("Main"):
                main_exposure = exposure
            if subnet_id := association.get("SubnetId"):
                by_subnet[subnet_id] = exposure
    return by_subnet, main_exposure


def query_inventory(ec2: BaseClient, project: str) -> AwsInventory:
    project_filter = project.translate(str.maketrans({"*": r"\*", "?": r"\?", "\\": r"\\"}))
    project_vpcs = [
        vpc
        for page in ec2.get_paginator("describe_vpcs").paginate(
            Filters=[{"Name": "tag:Project", "Values": [project_filter]}],
        )
        for vpc in page["Vpcs"]
        if tag(vpc, "Project") == project
    ]
    region = ec2.meta.region_name
    if not project_vpcs:
        return AwsInventory(region=region, project=project, collected_at=datetime.now(UTC), vpc=None, subnets=[], instances=[])
    if len(project_vpcs) > 1:
        raise MultipleProjectVpcs

    raw_vpc = project_vpcs[0]
    vpc = Vpc(id=raw_vpc["VpcId"], name=tag(raw_vpc, "Name"), state=raw_vpc["State"], cidrs=cidrs(raw_vpc))
    vpc_filter = {"Name": "vpc-id", "Values": [vpc.id]}
    route_tables = [
        table for page in ec2.get_paginator("describe_route_tables").paginate(Filters=[vpc_filter])
        for table in page["RouteTables"]
    ]
    subnet_exposure, main_exposure = route_exposures(route_tables)
    subnets = [
        Subnet(
            id=item["SubnetId"], name=tag(item, "Name"), availability_zone=item["AvailabilityZone"],
            state=item["State"], cidrs=cidrs(item), exposure=subnet_exposure.get(item["SubnetId"], main_exposure),
        )
        for page in ec2.get_paginator("describe_subnets").paginate(Filters=[vpc_filter])
        for item in page["Subnets"]
    ]
    instance_filters = [
        vpc_filter,
        {"Name": "instance-state-name", "Values": ["pending", "running", "stopping", "stopped", "shutting-down"]},
    ]
    instances = [
        Instance(
            id=item["InstanceId"], name=tag(item, "Name"), subnet_id=item.get("SubnetId"),
            availability_zone=item.get("Placement", {}).get("AvailabilityZone"),
            instance_type=item["InstanceType"], private_ip=item.get("PrivateIpAddress"), state=item["State"]["Name"],
            role=tag(item, "Role"),
        )
        for page in ec2.get_paginator("describe_instances").paginate(Filters=instance_filters)
        for reservation in page["Reservations"]
        for item in reservation["Instances"]
    ]

    return AwsInventory(
        region=region, project=project, collected_at=datetime.now(UTC), vpc=vpc,
        subnets=sorted(subnets, key=lambda subnet: (subnet.availability_zone, subnet.name or subnet.id, subnet.id)),
        instances=sorted(instances, key=lambda instance: (instance.name or instance.id, instance.id)),
    )
