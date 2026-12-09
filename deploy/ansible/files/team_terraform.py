"""Prepare a local Terraform target after the operator connects AWS."""

import ipaddress
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from .stacks import load_stack_registry

ROOT = Path("/srv/team-terraform")
REGISTRY = ROOT / "targets.json"
SOURCE = Path("/opt/albatross/team-terraform-source")
PUBLIC_KEY = Path("/opt/albatross/team-terraform.pub")
UBUNTU_AMI = "/aws/service/canonical/ubuntu/server/noble/stable/current/amd64/hvm/ebs-gp3/ami-id"
UBUNTU_V2 = "target-v2-ubuntu"
PROFILES = {
    "amazon": (40, "ec2-user", "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"),
    "ubuntu": (91, "ubuntu", UBUNTU_AMI),
    UBUNTU_V2: (92, "ubuntu", UBUNTU_AMI),
}
AWS_CONFIG = Config(connect_timeout=5, read_timeout=10, retries={"total_max_attempts": 2})
STACK_TEMPLATE_SUFFIXES = (".tf", ".tf.json", ".tftpl", ".py", ".yml")
STACK_TEMPLATE_FILES = {".terraform.lock.hcl"}


def enabled() -> bool:
    return os.getenv("MGMT_TERRAFORM_TARGETS_FILE") == str(REGISTRY)


def write_json(path: Path, data) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as pending:
        name = Path(pending.name)
        try:
            pending.write((json.dumps(data, indent=2) + "\n").encode())
            pending.close()
            name.replace(path)
        finally:
            name.unlink(missing_ok=True)


def stack_inputs(session, stack, account: str) -> dict | None:
    network, user, image_parameter = PROFILES[stack.stack_id]
    ec2 = session.client("ec2", region_name=stack.region, config=AWS_CONFIG)
    if ec2.describe_vpcs(Filters=[{"Name": "tag:Project", "Values": [stack.project]}])["Vpcs"]:
        return None

    instance_type = "t3.small"
    offerings = ec2.describe_instance_type_offerings(
        LocationType="availability-zone",
        Filters=[{"Name": "instance-type", "Values": [instance_type]}],
    )["InstanceTypeOfferings"]
    available = {item["Location"] for item in offerings}
    zones = ec2.describe_availability_zones(
        Filters=[{"Name": "zone-type", "Values": ["availability-zone"]},
                 {"Name": "state", "Values": ["available"]}],
    )["AvailabilityZones"]
    candidates = sorted({item["ZoneName"] for item in zones} & available)
    if len(candidates) < 2:
        raise ValueError("Two supported availability zones are required")
    preferred = [stack.region + "a", stack.region + "c"]
    first, second = (preferred if set(preferred) <= set(candidates) else candidates[:2])
    zone_names = {"a": first, "c": second}
    roles = [("web", "a"), ("web", "c"), ("api", "a"), ("api", "c"), ("db", "a")]
    target_architecture = {}
    if stack.stack_id == UBUNTU_V2:
        witness = sorted(({item["ZoneName"] for item in zones} & available) - {first, second})
        if not witness:
            raise ValueError("Ubuntu v2 needs a third availability zone for the etcd witness")
        roles.append(("db_standby", "c"))
        target_architecture = {
            "witness_availability_zone": witness[0],
            "witness_db_cidr": f"10.{network}.22.0/24",
            "monitoring_cidrs": {"a": f"10.{network}.30.0/24", "c": f"10.{network}.31.0/24"},
            "witness_instance_type": instance_type,
        }
    ami = session.client("ssm", region_name=stack.region, config=AWS_CONFIG).get_parameter(
        Name=image_parameter,
    )["Parameter"]["Value"]
    if not re.fullmatch(r"ami-[0-9a-f]+", ami):
        raise ValueError("Invalid image identifier")

    # Public ingress stays closed until the operator specifies allowed client addresses.
    edge = os.environ.get("MGMT_TEAM_EDGE_IPV4_CIDRS") or "192.0.2.1/32"
    networks = [str(ipaddress.IPv4Network(value.strip())) for value in edge.split(",")]
    if "0.0.0.0/0" in networks:
        raise ValueError("An explicit restricted client CIDR is required")
    return {
        "aws_account_id": account,
        "aws_region": stack.region,
        "project": stack.project,
        "vpc_cidr": f"10.{network}.0.0/16",
        "internal_domain": f"{stack.stack_id}.albatross.test",
        "zones": {
            key: {
                "availability_zone": zone_name,
                "public_cidr": f"10.{network}.{index}.0/24",
                "app_cidr": f"10.{network}.{10 + index}.0/24",
                "db_cidr": f"10.{network}.{20 + index}.0/24",
            }
            for index, (key, zone_name) in enumerate(zone_names.items())
        },
        "instances": {
            f"{role}-{zone}": {
                "role": role, "zone": zone, "ami_id": ami, "instance_type": instance_type, "ssh_user": user,
            }
            for role, zone in roles
        },
        "ssh_public_key": PUBLIC_KEY.read_text().strip(),
        "edge_ipv4_cidrs": networks,
        "enable_nat": True,
        "nat_availability_mode": "regional",
        "enable_ssm_management": True,
        "client_vpn": None,
        **({"target_architecture": {**target_architecture, "ami_id": ami}}
           if target_architecture else {}),
    }


def ignore_local_files(directory: str, names: list[str]) -> set[str]:
    ignored = set()
    root = Path(directory)
    for name in names:
        path = root / name
        template = not name.startswith(".") and (path.is_dir() or name.endswith(STACK_TEMPLATE_SUFFIXES))
        team_defaults = root.parent == SOURCE and name == "team.auto.tfvars"
        boot_asset = (
            root.name == "telegraf" and name in {"setup.sh", "sync.sh", "service-health.sh", "telegraf.conf"}
            or root.name == "templates" and root.parent.name == "telegraf" and name.endswith(".conf")
        )
        if path.is_symlink() or not (template or team_defaults or boot_asset or name in STACK_TEMPLATE_FILES):
            ignored.add(name)
    return ignored


def prepare_stack(stack, inputs: dict) -> dict:
    root = ROOT / stack.stack_id
    if root.exists() or root.is_symlink():
        # An interruption between the final rename and registry update leaves an intact copy.
        saved = json.loads((root / "terraform.tfvars.json").read_bytes())
        if any(saved[key] != inputs[key] for key in ("aws_region", "project")):
            raise ValueError("The existing target uses a different region or project")
        state = json.loads((root / "terraform.tfstate").read_bytes())
        if state.get("resources"):
            raise ValueError("An existing state needs explicit registration")
        lineage = state["lineage"]
    else:
        with tempfile.TemporaryDirectory(dir=ROOT) as staging:
            work = Path(staging) / stack.stack_id
            shutil.copytree(SOURCE / stack.stack_id, work, ignore=ignore_local_files)
            write_json(work / "terraform.tfvars.json", inputs)
            subprocess.run(
                ["terraform", "init", "-backend=false", "-input=false", "-no-color", "-lockfile=readonly"],
                cwd=work, env={"PATH": os.environ["PATH"], "HOME": os.environ["HOME"], "TF_IN_AUTOMATION": "1",
                               "TF_CLI_CONFIG_FILE": os.devnull},
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=600, check=True,
            )
            lineage = str(uuid4())
            write_json(work / "terraform.tfstate", {
                "version": 4, "terraform_version": "1.17.2", "serial": 0,
                "lineage": lineage, "outputs": {}, "resources": [],
            })
            work.rename(root)

    return {
        "stack_id": stack.stack_id, "project": stack.project, "region": stack.region, "root": str(root),
        "lineage": lineage, "workload_aws_account_id": inputs["aws_account_id"], "variable_editing_enabled": True,
    }


def prepare_targets(account: str) -> dict[str, str]:
    registry = load_stack_registry()
    if registry is None:
        return {}
    targets = json.loads(REGISTRY.read_bytes())
    session = boto3.Session()
    results = {}
    for stack in registry.stacks:
        if stack.stack_id not in PROFILES:
            continue
        current = next((item for item in targets if item["stack_id"] == stack.stack_id), None)
        if current:
            if (current["project"], current["region"]) != (stack.project, stack.region):
                results[stack.stack_id] = "different_scope"
                continue
            if current["root"] == str(ROOT / stack.stack_id) and "variable_editing_enabled" not in current:
                # Targets from the first team installer predate the dashboard plan and approval setting.
                current["variable_editing_enabled"] = True
                write_json(REGISTRY, targets)
            results[stack.stack_id] = "ready"
            continue
        try:
            inputs = stack_inputs(session, stack, account)
            if inputs is None:
                results[stack.stack_id] = "existing_resources"
                continue
            target = prepare_stack(stack, inputs)
            write_json(REGISTRY, [*targets, target])
            targets.append(target)
            results[stack.stack_id] = "ready"
        except (BotoCoreError, ClientError, OSError, ValueError, subprocess.SubprocessError, KeyError) as exc:
            results[stack.stack_id] = (
                "aws_lookup_failed" if isinstance(exc, (BotoCoreError, ClientError)) else "setup_failed"
            )
    return results
