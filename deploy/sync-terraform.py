import argparse
import json
import os
import re
import shlex
import stat
import subprocess
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from ssh_enrollment import EnrollmentError, enroll_host_keys


def checked(value: str, pattern: str, field: str) -> str:
    if not re.fullmatch(pattern, value):
        raise ValueError(f"Invalid Terraform output field: {field}")
    return value


def aws_environment(ops: Path, profile: str | None) -> dict[str, str]:
    environment = os.environ.copy()
    for variable, filename in {"AWS_CONFIG_FILE": "config", "AWS_SHARED_CREDENTIALS_FILE": "credentials"}.items():
        path = ops / "aws" / filename
        if path.is_file():
            environment.setdefault(variable, str(path))
    if profile is not None:
        environment["AWS_PROFILE"] = profile
    return environment


def add_loki_inventory(values: dict, inventory: dict, region: str, project: str) -> None:
    topology = values.get("target_architecture") or {}
    inventory_vars = inventory["all"]["vars"]
    urls = topology.get("loki_push_urls", inventory_vars.get("loki_push_urls", []))
    if not isinstance(urls, list):
        raise ValueError("Invalid Loki endpoints in the Terraform outputs")
    if not urls:
        return

    az_pattern = re.escape(region) + r"[a-z]"
    monitors = {}
    for zone, monitor in topology.get("monitoring", {}).items():
        az = region + zone if re.fullmatch(r"[a-z]", zone) else zone
        address = str(IPv4Address(monitor["ip"]))
        if az in monitors or address in monitors.values():
            raise ValueError("Ambiguous Loki availability zone in the Terraform outputs")
        monitors[checked(az, az_pattern, "Loki AZ")] = address

    if not monitors:
        # Older configurations can describe a monitor directly in the instance outputs.
        for node in values["instances"].values():
            if node["role"] != "monitoring":
                continue
            az = checked(node["availability_zone"], az_pattern, "Loki AZ")
            address = str(IPv4Address(node["private_ip"]))
            if az in monitors or address in monitors.values():
                raise ValueError("Ambiguous Loki availability zone in the Terraform outputs")
            monitors[az] = address

    private_networks = (IPv4Network("10.0.0.0/8"), IPv4Network("172.16.0.0/12"), IPv4Network("192.168.0.0/16"))
    addresses = set()
    for url in urls:
        try:
            address = IPv4Address(urlsplit(url).hostname or "")
        except (AttributeError, TypeError, ValueError):
            raise ValueError("Invalid Loki endpoint in the Terraform outputs") from None
        if (url != f"http://{address}:3100/loki/api/v1/push"
                or not any(address in network for network in private_networks)
                or (monitors and str(address) not in monitors.values())):
            raise ValueError("Invalid Loki endpoint in the Terraform outputs")
        addresses.add(str(address))

    inventory_vars["loki_push_urls"] = sorted(set(urls))
    # 모니터링이 한 대(target-v2의 AZ B)면 모든 노드가 AZ와 상관없이 그 Loki로 로그를 보낸다.
    single = next(iter(monitors.values())) if len(monitors) == 1 else None
    instances = {node["id"]: (name, node["availability_zone"]) for name, node in values["instances"].items()}
    for group in inventory["all"]["children"].values():
        for node_id, host in group["hosts"].items():
            name, az = instances[node_id]
            address = single or monitors.get(checked(az, az_pattern, "AZ"))
            if address in addresses:
                host["albatross_loki"] = {"host": name, "az": az, "project": project, "domain": f"http://{address}:3100"}


def deployment_files(outputs: dict, ops: Path, *, include_loki: bool = True) -> dict[str, str]:
    values = {key: output["value"] for key, output in outputs.items()}
    scope = values["management_env"]
    region = checked(scope["AWS_REGION"], r"[a-z]{2}(?:-[a-z0-9]+)+-[0-9]+", "AWS_REGION")
    project = checked(scope["MGMT_AWS_PROJECT"], r"[a-z][a-z0-9-]{1,22}", "MGMT_AWS_PROJECT")
    alb = values["alb"]
    edge_name = checked(alb["name"], r"[a-zA-Z0-9-]{1,32}", "alb.name")
    paths = alb["probe_paths"]
    if not isinstance(paths, list) or not 1 <= len(paths) <= 4:
        raise ValueError("Invalid Terraform output field: alb.probe_paths")
    for path in paths:
        checked(path, r"/(?!/)[a-zA-Z0-9/._~-]{0,254}", "alb.probe_paths")

    inventory = values["deployment_inventory"]
    inventory_vars = inventory["all"]["vars"]
    inventory_vars.pop("albatross_loki", None)
    checked(inventory_vars["db_hostname"], r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}", "db_hostname")
    for cidr in inventory_vars["db_app_networks"]:
        IPv4Network(cidr)
    # 이전 Terraform 출력에서 폐기한 선택 필드는 새 인벤토리에 복사하지 않는다.
    audited = {key: {k: v for k, v in node.items() if k != "scap"}
               for key, node in values["audit_nodes"].items()}
    exported_ids = set()
    for group in inventory["all"]["children"].values():
        group.get("vars", {}).pop("albatross_loki", None)
        for node_id, host in group["hosts"].items():
            host.pop("albatross_loki", None)
            checked(node_id, r"i-[a-f0-9]+", "instance ID")
            node = audited[node_id]
            host.pop("albatross_scap", None)
            if (
                node_id in exported_ids or host["albatross_node_id"] != node_id
                or host["ansible_host"] != node["address"] or host["ansible_user"] != node["ssh_user"]
            ):
                raise ValueError("Deployment and CCE inventories refer to different instances")
            IPv4Address(node["address"])
            checked(node["ssh_user"], r"[A-Za-z_][A-Za-z0-9_.-]{0,31}", "ssh_user")
            host["ansible_port"] = node["ssh_port"]
            host["ansible_private_key_file"] = str(ops / "ssh/node_key")
            host["ansible_ssh_common_args"] = shlex.join([
                "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={ops / 'inventory/ssh-known-hosts'}",
                "-o", f"HostKeyAlias={node_id}", "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
                "-o", "PreferredAuthentications=publickey", "-o", "ForwardAgent=no",
            ])
            exported_ids.add(node_id)
    topology = values.get("target_architecture")
    audit_only_ids = set()
    if topology:
        audit_only_ids.add(topology["etcd_witness_id"])
        audit_only_ids.update(node["id"] for node in topology["monitoring"].values())
        if topology["db_writer_host"] != inventory_vars["db_hostname"]:
            raise ValueError("Patroni writer DNS differs from the deployment inventory")
    if exported_ids & audit_only_ids or (exported_ids | audit_only_ids) != audited.keys():
        raise ValueError("The deployment and CCE inventories must come from the same Terraform state")

    service_nodes = [node for node in values["instances"].values()
                     if node["role"] in {"web", "api", "db", "db_standby"}]
    required_roles = {(node["availability_zone"], node["role"]) for node in service_nodes}
    deployed_roles = {(node["availability_zone"], node["role"]) for node in service_nodes if node["id"] in exported_ids}
    if missing := required_roles - deployed_roles:
        missing_roles = ", ".join(f"{zone}/{role}" for zone, role in sorted(missing))
        raise EnrollmentError(f"Missing an SSH user for deployment in {missing_roles}.")
    if topology:
        db_zones = {zone for zone, role in deployed_roles if role in {"db", "db_standby"}}
        if len(db_zones) != 2 or any(
            {zone for zone, node_role in deployed_roles if node_role == role} != db_zones for role in ("web", "api")
        ):
            raise ValueError("Patroni, Web and API must use the same two availability zones")
    recovery = values.get("database_recovery") or {}
    if missing_restore := set(recovery.get("restore_ids", [])) - exported_ids:
        raise EnrollmentError(f"Missing an SSH user for PostgreSQL recovery on {', '.join(sorted(missing_restore))}.")
    if include_loki:
        add_loki_inventory(values, inventory, region, project)
    else:
        inventory_vars.pop("loki_push_urls", None)

    environment = [
        f"AWS_REGION={region}", f"MGMT_AWS_PROJECT={project}",
        "MGMT_AUDIT_NODES_FILE=/etc/albatross/terraform-audit.json",
        f"MGMT_ALB_PROBE_NAME={edge_name}", f"MGMT_ALB_PROBE_PATHS='{json.dumps(paths, separators=(',', ':'))}'",
    ]
    if alb["protocol"] == "HTTP":
        dns = checked(alb["dns_name"], r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}", "alb.dns_name")
        environment.append(f"MGMT_ALB_PROBE_ORIGIN=http://{dns}")
    elif alb["protocol"] != "HTTPS":
        raise ValueError("Unsupported ALB protocol")

    def encoded(data):
        return json.dumps(data, ensure_ascii=False, indent=2) + "\n"

    return {
        "deployment.json": encoded(inventory),
        "terraform-audit.json": encoded(audited),
        "database-recovery.json": encoded(recovery),
        "terraform.env": "\n".join(environment) + "\n",
    }


def sync(terraform: Path, ops: Path, *, enroll_ssh: bool = False, aws_profile: str | None = None) -> int:
    import fcntl

    environment = aws_environment(ops, aws_profile)
    directory = ops / "inventory"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (directory / ".terraform-sync.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        result = subprocess.run(
            ["terraform", f"-chdir={terraform}", "output", "-json"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, env=environment,
        )
        outputs = json.loads(result.stdout)
        files = deployment_files(outputs, ops)
        enrolled = 0
        known_hosts = directory / "ssh-known-hosts"
        if enroll_ssh:
            scope = outputs["management_env"]["value"]
            vpc_id = checked(outputs["vpc_id"]["value"], r"vpc-[a-f0-9]+", "VPC ID")
            groups = json.loads(files["deployment.json"])["all"]["children"]
            targets = {
                node_id: (host["ansible_host"], role)
                for role, group in groups.items() for node_id, host in group["hosts"].items()
            }
            keys, enrolled = enroll_host_keys(
                known_hosts, region=scope["AWS_REGION"], project=scope["MGMT_AWS_PROJECT"],
                vpc_id=vpc_id, targets=targets, environment=environment,
            )
            if keys is not None:
                files = {"ssh-known-hosts": keys, **files}
        with TemporaryDirectory(dir=directory, prefix=".terraform-sync-") as temporary:
            staged = Path(temporary)
            for name, content in files.items():
                (staged / name).write_text(content, encoding="utf-8")
            if "ssh-known-hosts" in files and known_hosts.exists():
                (staged / "ssh-known-hosts").chmod(stat.S_IMODE(known_hosts.stat().st_mode))
            for name in files:
                (staged / name).replace(directory / name)
        return enrolled


def main() -> None:
    root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Sync applied Terraform outputs into the MGMT inventory directory")
    parser.add_argument("--terraform-dir", type=Path, required=True, help="Applied Terraform stack directory")
    parser.add_argument("--ops-dir", type=Path, default=root / "ops")
    parser.add_argument("--enroll-ssh", action="store_true", help="Enroll first-boot EC2 SSH host keys from AWS console output")
    parser.add_argument("--aws-profile", help="Use this AWS profile for Terraform and host key enrollment")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        enrolled = sync(args.terraform_dir.resolve(), args.ops_dir.resolve(), enroll_ssh=args.enroll_ssh, aws_profile=args.aws_profile)
    except EnrollmentError as error:
        parser.exit(1, f"{error}\n")
    except subprocess.CalledProcessError:
        parser.exit(1, "Terraform output failed. Check the Terraform workspace, state and credentials.\n")
    except (OSError, KeyError, ValueError, TypeError, AttributeError) as error:
        parser.exit(1, f"Could not sync Terraform outputs ({type(error).__name__}). Check that the stack is applied with this repo's outputs and the ops path is writable.\n")
    print(f"Terraform deployment, audit, recovery and Compose settings are in {args.ops_dir.resolve() / 'inventory'}")
    if args.enroll_ssh:
        print(f"Enrolled SSH host keys for {enrolled} new EC2 instances.")


if __name__ == "__main__":
    main()
