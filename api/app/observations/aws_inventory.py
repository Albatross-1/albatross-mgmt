from botocore.client import BaseClient

from ..inventory import VpcInventory, find_vpc, instances_in_vpc
from .cache import ObservationCache


vpc_observations = ObservationCache[tuple[BaseClient, str, str | None], VpcInventory](capacity=32, ttl=4)


def observe_vpc_inventory(ec2: BaseClient, project: str, vpc_id: str | None) -> VpcInventory:
    def load() -> VpcInventory:
        vpc = find_vpc(ec2, project, vpc_id)
        return VpcInventory(vpc, tuple(instances_in_vpc(ec2, vpc.id)) if vpc else ())

    return vpc_observations.read((ec2, project, vpc_id), load)
