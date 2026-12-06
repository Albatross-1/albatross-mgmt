"""Link a web VPC to the local Terraform state that owns it."""

import ipaddress
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from time import time
from uuid import UUID


DIRECTORY = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}"
REFERENCE = rf"^(workspace|checkout):{DIRECTORY}$"
VPC = re.compile(r"vpc-[a-f0-9]{8}(?:[a-f0-9]{9})?")
ACCOUNT = re.compile(r"[0-9]{12}")
PROJECT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")


@dataclass(frozen=True)
class StateScope:
    lineage: str
    region: str
    project: str
    vpc_id: str
    account: str
    cidr: str


def api_roots(registry: Path) -> dict[str, Path]:
    roots = {"workspace": registry.parent}
    if checkout := os.getenv("MGMT_TERRAFORM_CONFIGURATIONS_DIR"):
        roots["checkout"] = Path(checkout)
    return roots


def state_root(roots, reference: str) -> Path:
    if not re.fullmatch(REFERENCE, reference):
        raise ValueError("Invalid Terraform state reference")
    kind, name = reference.split(":", 1)
    if kind not in roots:
        raise ValueError("Terraform state root is unavailable")
    root = roots[kind] / name
    if not root.is_absolute() or root.resolve(strict=True) != root or not root.is_dir():
        raise ValueError("Invalid Terraform state directory")
    return root


def read_state(root: Path) -> dict:
    state = root / "terraform.tfstate"
    data = root / ".terraform"
    backend = data / "terraform.tfstate"
    if (data.is_symlink() or backend.is_symlink() or backend.exists()
            or state.is_symlink() or not state.is_file() or state.stat().st_nlink != 1):
        raise ValueError("Only the registered local Terraform state is supported")
    value = json.loads(state.read_bytes())
    if value["version"] != 4 or type(value["serial"]) is not int or value["serial"] < 0:
        raise ValueError("Invalid Terraform state")
    UUID(value["lineage"])
    return value


def owned_scope(state: dict) -> StateScope:
    outputs = state["outputs"]
    scope = outputs["management_env"]["value"]
    region, project = scope["AWS_REGION"], scope["MGMT_AWS_PROJECT"]
    vpc_id = outputs["vpc_id"]["value"]
    vpcs = [instance["attributes"] for resource in state["resources"]
            if resource["mode"] == "managed" and resource["type"] == "aws_vpc"
            for instance in resource["instances"]]
    if len(vpcs) != 1:
        raise ValueError("Expected exactly one managed VPC")
    vpc, = vpcs
    account = vpc["owner_id"]
    tags = vpc.get("tags_all") or vpc.get("tags") or {}
    if (not re.fullmatch(r"[a-z][a-z0-9-]{1,31}", region) or not PROJECT.fullmatch(project)
            or not VPC.fullmatch(vpc_id) or not ACCOUNT.fullmatch(account)
            or vpc["id"] != vpc_id or tags.get("Project") != project
            or not re.fullmatch(r"arn:aws(?:-[a-z0-9-]+)?:" + f"ec2:{region}:{account}:vpc/{vpc_id}", vpc["arn"])):
        raise ValueError("Terraform VPC ownership does not match")
    return StateScope(str(UUID(state["lineage"])), region, project, vpc_id, account,
                      str(ipaddress.IPv4Network(vpc["cidr_block"])))


def local_states(roots):
    for kind, base in roots.items():
        if not base.is_dir():
            continue
        for directory in base.iterdir():
            reference = f"{kind}:{directory.name}"
            try:
                root = state_root(roots, reference)
                if not any(path.is_file() and not path.is_symlink() and path.name.endswith((".tf", ".tf.json"))
                           for path in root.iterdir()):
                    continue
                yield reference, owned_scope(read_state(root))
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                continue


def matches_vpc(scope: StateScope, region: str, vpc: dict) -> bool:
    project = next((tag["Value"] for tag in vpc.get("Tags", ()) if tag["Key"] == "Project"), None)
    return (region, vpc.get("VpcId"), vpc.get("OwnerId"), project, vpc.get("State")) == (
        scope.region, scope.vpc_id, scope.account, scope.project, "available",
    )


def web_state_root(row: dict, roots) -> Path:
    reference = row.get("state_source") or f"workspace:{row['stack_id']}"
    return state_root(roots, reference)


def web_state_scope(row: dict, roots, *, follow_vpc_replacement: bool = False) -> StateScope:
    scope = owned_scope(read_state(web_state_root(row, roots)))
    if (scope.lineage, scope.region, scope.project) != (row["terraform_lineage"], row["region"], row["project"]):
        raise ValueError("Registered Terraform state scope changed")
    if row.get("vpc_id") and (scope.account != row.get("vpc_owner")
                              or (not follow_vpc_replacement and scope.vpc_id != row["vpc_id"])):
        raise ValueError("Registered Terraform VPC changed")
    return scope


def web_rows(ops: Path) -> list[dict]:
    try:
        rows = json.loads((ops / "terraform/web-stacks.json").read_bytes())["stacks"]
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError("Invalid web stack list")
        return rows
    except FileNotFoundError:
        return []


WORKER_INDEX = "vpc-runtimes.json"


def deployment_binding(directory: str | None, stack_id: str) -> dict | None:
    if not directory:
        return None
    try:
        document = json.loads((Path(directory) / WORKER_INDEX).read_bytes())
        age = time() - document["observed_at"]
        entry = document["stacks"].get(stack_id)
        if (document["version"] == 1 and 0 <= age <= 60 and isinstance(entry, dict)
                and re.fullmatch(r"[0-9a-f]{64}", entry.get("revision", ""))
                and VPC.fullmatch(entry.get("vpc_id", ""))):
            return entry
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        pass
    return None
