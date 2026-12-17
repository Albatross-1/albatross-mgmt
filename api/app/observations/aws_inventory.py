from botocore.client import BaseClient  # botocore.client에서 BaseClient을 가져온다

from ..inventory import VpcInventory, find_vpc, instances_in_vpc  # inventory에서 VpcInventory 등 3개 이름을 가져온다
from .cache import ObservationCache  # cache에서 ObservationCache를 가져온다


vpc_observations = ObservationCache[tuple[BaseClient, str, str | None], VpcInventory](capacity=32, ttl=4)  # AWS 인벤토리의 VPC 관측 목록을 정한다


def observe_vpc_inventory(ec2: BaseClient, project: str, vpc_id: str | None) -> VpcInventory:  # AWS 인벤토리에서 VPC 인벤토리를 관측한다
    def load() -> VpcInventory:  # AWS 인벤토리의 load 결과를 VpcInventory 형식으로 반환한다
        vpc = find_vpc(ec2, project, vpc_id)  # find_vpc 호출 결과를 VPC 값으로 사용한다
        return VpcInventory(vpc, tuple(instances_in_vpc(ec2, vpc.id)) if vpc else ())  # VpcInventory 호출 결과를 반환한다

    return vpc_observations.read((ec2, project, vpc_id), load)  # read 호출 결과를 반환한다
