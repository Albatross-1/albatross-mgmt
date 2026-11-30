from ipaddress import IPv4Address
from typing import Literal

from pydantic import BaseModel

from .audit_models import NodeSettings


class VmwareNode(BaseModel):
    id: str
    name: str
    address: IPv4Address


class VmwareInventory(BaseModel):
    source: Literal["vmware"] = "vmware"
    nodes: list[VmwareNode]


class ScrapeTarget(BaseModel):
    targets: list[str]
    labels: dict[str, str]


def inventory_from(nodes: dict[str, NodeSettings]) -> VmwareInventory:
    return VmwareInventory(nodes=[
        VmwareNode(id=node_id, name=node.name, address=node.address)
        for node_id, node in sorted(nodes.items(), key=lambda pair: (pair[1].name, pair[0]))
    ])


def scrape_targets(nodes: dict[str, NodeSettings], project: str) -> list[ScrapeTarget]:
    return [
        ScrapeTarget(targets=[f"{node.address}:9273"], labels={"instance_id": node_id, "project": project})
        for node_id, node in nodes.items()
    ]
