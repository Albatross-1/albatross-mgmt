import hashlib
import json
import re

from .nginx_access import nginx_access
from .stacks import ExpectedLink, ExpectedResource, ExpectedTopology, StackConfig
from .terraform_execution import ExecutionError, load_runner

OBSERVABLE_IDS = {
    "aws_vpc": r"vpc-[0-9a-f]+",
    "aws_subnet": r"subnet-[0-9a-f]+",
    "aws_route_table": r"rtb-[0-9a-f]+",
    "aws_nat_gateway": r"nat-[0-9a-f]+",
    "aws_instance": r"i-[0-9a-f]+",
    "aws_lb": r"arn:[a-z0-9-]+:elasticloadbalancing:[a-z0-9-]+:[0-9]+:loadbalancer/(?P<lb_type>app|net|gwy)/[A-Za-z0-9/-]+",
    "aws_lb_target_group": r"arn:[a-z0-9-]+:elasticloadbalancing:[a-z0-9-]+:[0-9]+:targetgroup/[A-Za-z0-9/-]+",
}


def topology_from_state(stack_id: str, revision: str, state: dict, *, terraform_only: bool = False) -> ExpectedTopology:
    resources: dict[str, ExpectedResource] = {}
    associations = set()
    registrations = set()
    routing = {"aws_route53_record": [], "aws_lb": [], "aws_lb_listener": []}
    for resource in state["resources"]:
        if resource["mode"] != "managed":
            continue
        kind = resource["type"]
        for instance in resource["instances"]:
            if instance.get("deposed"):
                continue
            attributes = instance["attributes"]
            if kind in routing:
                routing[kind].append(attributes)
            if kind == "aws_route_table_association":
                if attributes.get("subnet_id") and attributes.get("route_table_id"):
                    associations.add((attributes["subnet_id"], attributes["route_table_id"]))
            elif kind == "aws_lb_target_group_attachment":
                group, target = attributes.get("target_group_arn"), attributes.get("target_id")
                if isinstance(group, str) and isinstance(target, str):
                    registrations.add((group, target))
            elif kind in OBSERVABLE_IDS:
                aws_id = attributes.get("id")
                match = re.fullmatch(OBSERVABLE_IDS[kind], aws_id) if isinstance(aws_id, str) else None
                if match is None:
                    raise ValueError("Unrecognized managed resource ID")
                # The progress check reads application load balancers and their target groups from /api/traffic/alb.
                if kind == "aws_lb" and match["lb_type"] != "app":
                    continue
                if kind == "aws_lb_target_group" and attributes.get("protocol") not in (None, "", "HTTP", "HTTPS"):
                    continue
                resources[aws_id] = ExpectedResource(key=aws_id, kind=kind, enabled=True, aws_id=aws_id)
    links = [
        ExpectedLink(from_key=subnet, to_key=table, kind="subnet_route_table")
        for subnet, table in sorted(associations)
        if subnet in resources and table in resources
    ]
    alb_registrations = [
        (group, target) for group, target in sorted(registrations)
        if group in resources and resources[group].kind == "aws_lb_target_group"
        and target in resources and resources[target].kind == "aws_instance"
    ]
    links.extend(ExpectedLink(from_key=group, to_key=target, kind="alb_target_registration")
                 for group, target in alb_registrations)
    nodes = {key for key, item in resources.items() if item.kind == "aws_instance"}
    try:
        access = nginx_access(state.get("outputs"), nodes, alb_registrations, routing, terraform_only=terraform_only)
    except (AttributeError, ValueError, KeyError, TypeError):
        # A malformed optional link must not take down the infrastructure progress display.
        access = {}
    return ExpectedTopology(source="terraform-state", stack_id=stack_id, revision=revision,
                            resources=list(resources.values()), links=links, nginx_access=access)


def verified_dashboard_state(stack: StackConfig) -> tuple[str, dict] | None:
    try:
        runner = load_runner(stack)
        digest = runner.verified_state().digest
        snapshot = (runner.root / "terraform.tfstate").read_bytes()
        if hashlib.sha256(snapshot).hexdigest() != digest:
            return None
        return digest, json.loads(snapshot)
    except (ExecutionError, OSError, ValueError, KeyError, TypeError):
        return None


def dashboard_topology(stack: StackConfig) -> ExpectedTopology | None:
    verified = verified_dashboard_state(stack)
    if verified is None:
        return None
    revision, state = verified
    try:
        return topology_from_state(stack.stack_id, revision, state, terraform_only=stack.vpc_mode == "terraform")
    except (AttributeError, ValueError, KeyError, TypeError):
        return None
