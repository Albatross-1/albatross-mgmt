from ipaddress import IPv4Address  # ipaddress에서 IPv4Address을 가져온다
from typing import Literal  # typing에서 Literal을 가져온다

from pydantic import BaseModel  # pydantic에서 BaseModel을 가져온다

from .audit_models import NodeSettings  # audit_models에서 NodeSettings을 가져온다


class VmwareNode(BaseModel):  # VMware 서버 요청이나 응답에서 VmwareNode를 검증할 기준을 정한다
    id: str  # ID 필드의 자료형을 지정한다
    name: str  # 이름 필드의 자료형을 지정한다
    address: IPv4Address  # 주소 필드의 자료형을 지정한다


class VmwareInventory(BaseModel):  # VMware 서버 요청이나 응답에서 VmwareInventory를 검증할 기준을 정한다
    source: Literal["vmware"] = "vmware"  # VMware 서버의 원본을 정한다
    nodes: list[VmwareNode]  # 노드 목록 필드의 자료형을 지정한다


class ScrapeTarget(BaseModel):  # VMware 서버 요청이나 응답에서 ScrapeTarget을 검증할 기준을 정한다
    targets: list[str]  # 대상 목록 필드의 자료형을 지정한다
    labels: dict[str, str]  # 라벨 목록 필드의 자료형을 지정한다


def inventory_from(nodes: dict[str, NodeSettings]) -> VmwareInventory:  # VMware 서버의 inventory_from 결과를 VmwareInventory 형식으로 반환한다
    return VmwareInventory(nodes=[  # VmwareInventory 호출 결과를 반환한다
        VmwareNode(id=node_id, name=node.name, address=node.address)  # VMware 서버에서 VmwareNode를 호출한다
        for node_id, node in sorted(nodes.items(), key=lambda pair: (pair[1].name, pair[0]))  # VMware 서버에서 node_id, node를 하나씩 처리한다
    ])  # inventory_from의 값 구성을 마친다


def scrape_targets(nodes: dict[str, NodeSettings], project: str) -> list[ScrapeTarget]:  # VMware 서버의 scrape_targets 결과를 list[ScrapeTarget] 형식으로 반환한다
    return [  # VMware 서버 처리 결과를 호출부에 반환한다
        ScrapeTarget(targets=[f"{node.address}:9273"], labels={"instance_id": node_id, "project": project})  # VMware 서버에서 ScrapeTarget을 호출한다
        for node_id, node in nodes.items()  # VMware 서버에서 node_id, node를 하나씩 처리한다
    ]  # scrape_targets의 값 구성을 마친다
