import logging
from datetime import UTC, datetime
from threading import Lock
from time import monotonic
from typing import Literal

from botocore.exceptions import BotoCoreError, ClientError
from pydantic import AwareDatetime, BaseModel, Field

from .stacks import legacy_stack, load_stack_registry


logger = logging.getLogger(__name__)
CACHE_SECONDS = 60
EC2_LIVE_STATES = {"pending", "running", "stopping", "stopped", "shutting-down"}
NAT_LIVE_STATES = {"pending", "available", "deleting"}


class ResourceCounts(BaseModel):
    vpcs: int
    subnets: int
    ec2_running: int
    ec2_other: int
    nat_gateways: int
    load_balancers: int


class RegionResourceSummary(BaseModel):
    region: str
    collected_at: AwareDatetime
    status: Literal["ready", "unavailable"]
    counts: ResourceCounts | None


class ResourceSummary(BaseModel):
    regions: list[RegionResourceSummary] = Field(default_factory=list)


region_cache: dict[str, tuple[float, RegionResourceSummary]] = {}
region_cache_lock = Lock()


def resource_regions() -> list[str]:
    registry = load_stack_registry()
    if registry:
        return sorted({stack.region for stack in registry.stacks})
    stack = legacy_stack()
    return [stack.region] if stack else []


def resources(client, operation: str, field: str, **filters):
    for page in client.get_paginator(operation).paginate(PaginationConfig={"PageSize": 100}, **filters):
        yield from page.get(field, [])


def count_resources(ec2, elbv2) -> ResourceCounts:
    reservations = resources(ec2, "describe_instances", "Reservations",
                             Filters=[{"Name": "instance-state-name", "Values": sorted(EC2_LIVE_STATES)}])
    running, other = 0, 0
    for reservation in reservations:
        for instance in reservation.get("Instances", []):
            state = instance["State"]["Name"]
            if state == "running":
                running += 1
            elif state in EC2_LIVE_STATES:
                other += 1
    nat = resources(ec2, "describe_nat_gateways", "NatGateways",
                    Filter=[{"Name": "state", "Values": sorted(NAT_LIVE_STATES)}])
    return ResourceCounts(
        vpcs=sum(1 for _ in resources(ec2, "describe_vpcs", "Vpcs")),
        subnets=sum(1 for _ in resources(ec2, "describe_subnets", "Subnets")),
        ec2_running=running,
        ec2_other=other,
        nat_gateways=sum(1 for gateway in nat if gateway["State"] in NAT_LIVE_STATES),
        load_balancers=sum(1 for _ in resources(elbv2, "describe_load_balancers", "LoadBalancers")),
    )


def region_summary(region: str, ec2_client, elb_client) -> RegionResourceSummary:
    with region_cache_lock:
        cached = region_cache.get(region)
        if cached and cached[0] > monotonic():
            return cached[1]
        try:
            counts = count_resources(ec2_client(region), elb_client(region))
        except (BotoCoreError, ClientError, KeyError, TypeError, ValueError) as exc:
            logger.warning("AWS resource summary unavailable in %s (%s)", region, type(exc).__name__)
            counts = None
        result = RegionResourceSummary(region=region, collected_at=datetime.now(UTC),
                                       status="ready" if counts is not None else "unavailable", counts=counts)
        region_cache[region] = (monotonic() + CACHE_SECONDS, result)
        return result
