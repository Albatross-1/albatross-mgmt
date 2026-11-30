import hashlib
import json
import re

from .stacks import ExpectedLink, ExpectedResource, ExpectedTopology, StackConfig
from .terraform_execution import ExecutionError, load_runner

OBSERVABLE_IDS = {
    "aws_vpc": r"vpc-[0-9a-f]+",
    "aws_subnet": r"subnet-[0-9a-f]+",
    "aws_route_table": r"rtb-[0-9a-f]+",
    "aws_nat_gateway": r"nat-[0-9a-f]+",
    "aws_instance": r"i-[0-9a-f]+",
    "aws_lb": r"arn:[a-z0-9-]+:elasticloadbalancing:[a-z0-9-]+:[0-9]+:loadbalancer/app/[A-Za-z0-9/-]+",
    "aws_lb_target_group": r"arn:[a-z0-9-]+:elasticloadbalancing:[a-z0-9-]+:[0-9]+:targetgroup/[A-Za-z0-9/-]+",
}


def topology_from_state(stack_id: str, revision: str, state: dict) -> ExpectedTopology:
    resources: dict[str, ExpectedResource] = {}
    associations = set()
    for resource in state["resources"]:
        if resource["mode"] != "managed":
            continue
        kind = resource["type"]
        for instance in resource["instances"]:
            if instance.get("deposed"):
                continue
            attributes = instance["attributes"]
            if kind == "aws_route_table_association":
                if attributes.get("subnet_id") and attributes.get("route_table_id"):
                    associations.add((attributes["subnet_id"], attributes["route_table_id"]))
            elif kind in OBSERVABLE_IDS:
                aws_id = attributes.get("id")
                if not isinstance(aws_id, str) or not re.fullmatch(OBSERVABLE_IDS[kind], aws_id):
                    raise ValueError("Unrecognized managed resource ID")
                resources[aws_id] = ExpectedResource(key=aws_id, kind=kind, enabled=True, aws_id=aws_id)
    links = [
        ExpectedLink(from_key=subnet, to_key=table, kind="subnet_route_table")
        for subnet, table in sorted(associations)
        if subnet in resources and table in resources
    ]
    return ExpectedTopology(source="terraform-state", stack_id=stack_id, revision=revision,
                            resources=list(resources.values()), links=links)


def verified_dashboard_state(stack: StackConfig) -> tuple[str, dict] | None:
    try:
        runner = load_runner(stack)
        if not runner.target.aws_account_id:
            return None
        digest = runner.verify_configuration()
        snapshot = (runner.root / "terraform.tfstate").read_bytes()
        if hashlib.sha256(snapshot).hexdigest() != digest:
            return None
        return runner.target.configuration_sha256, json.loads(snapshot)
    except (ExecutionError, OSError, ValueError, KeyError, TypeError):
        return None


def dashboard_topology(stack: StackConfig) -> ExpectedTopology | None:
    verified = verified_dashboard_state(stack)
    if verified is None:
        return None
    revision, state = verified
    try:
        return topology_from_state(stack.stack_id, revision, state)
    except (AttributeError, ValueError, KeyError, TypeError):
        return None
