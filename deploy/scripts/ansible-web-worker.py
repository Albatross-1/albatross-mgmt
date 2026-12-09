"""VMware controller for the management Ansible workspace."""

import argparse
import errno
import fcntl
import hashlib
import importlib.util
import ipaddress
import json
import os
import re
import secrets
import signal
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.parse import urlsplit
from uuid import uuid4

from app.ansible_workflow import DeploymentStore, WorkflowError, digest, pinned_source
from app.deployment_console import ConsoleSpool, spool_path
from app.stack_state import WORKER_INDEX, read_state, web_rows, web_state_root, web_state_scope

SCRIPTS = Path(__file__).resolve().parent
SERVICE_STEPS = ("postgresql", "fastapi", "nginx")
SERVICE_TARGETS = {"postgresql": ("db:db_restore", 5432), "fastapi": ("api", 8000), "nginx": ("web", 80)}
CALLBACK_STEPS = ("preflight", "prepare_hosts", "telegraf", "scap", *SERVICE_STEPS, "initial_backup")


def service_hosts(unit, patroni):
    return "db:db_standby" if unit == "postgresql" and patroni else SERVICE_TARGETS[unit][0]


class Blocked(RuntimeError):
    def __init__(self, code, step=None):
        super().__init__(code)
        self.step = step


VAULT_APP_NAME = "albatross_app"
VAULT_FILES = ("workloads.vault.yml", "vault-password")


def vault_ready(config):
    """Vault 한 쌍이 있거나, 둘 다 없고 자동 생성 대상일 때만 가동을 허용한다."""
    files = [Path(config[key]) for key in ("vault", "vault_password")]
    if all(path.is_file() for path in files):
        return True
    return config.get("vault_generate") is True and not any(os.path.lexists(path) for path in files)


def command(arguments, *, timeout=45, env=None, capture=True):
    return subprocess.run(
        arguments, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, timeout=timeout, env=env, check=True,
    ).stdout


def read_json(arguments, **options):
    return json.loads(command(arguments, **options))


def materialize(root, files):
    root.mkdir()
    root.chmod(0o755)
    for name, content in files.items():
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("Invalid source path")
        destination = root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(content, encoding="utf-8")
    for folder in root.rglob("*"):
        folder.chmod(0o755 if folder.is_dir() else 0o644)


def replace_profile(path, content):
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(content.encode())
            file.flush()
            os.fsync(file.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def load_source(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    # These deploy scripts also run directly and import their sibling modules.
    sys.path.insert(0, str(path.parent))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.pop(0)
    return module


class Stack:
    def __init__(self, worker, stack_id, configuration=None):
        self.worker = worker
        self.id = stack_id
        self.config = configuration if configuration is not None else worker.config["stacks"][stack_id]
        self.terraform = Path(self.config["terraform_root"])
        self.device = self.config["vpn_device"]
        self.transport = self.config.get("management_transport", "vpn")
        if self.transport not in {"ssm", "vpn"}:
            raise ValueError("Unsupported management transport")
        self.project = self.config["project"]
        self.region = self.config["region"]
        self.network = ipaddress.IPv4Network(self.config["vpc_cidr"])
        self.known_hosts = ""
        self.environment = {
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "HOME": self.config.get("aws_home", worker.config["controller_home"]),
            "AWS_CONFIG_FILE": self.config["aws_config"],
            "AWS_SHARED_CREDENTIALS_FILE": self.config["aws_credentials"],
            "AWS_REGION": self.region,
            "AWS_DEFAULT_REGION": self.region,
            "AWS_EC2_METADATA_DISABLED": "true",
            "AWS_PROFILE": self.config.get("aws_profile", "default"),
        }

    @contextmanager
    def reserve(self, wait=0):
        lock_path = Path(self.config["execution_lock"])
        try:
            descriptor = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o660)
            os.fchown(descriptor, *(int(part) for part in self.worker.uid.split(":")))
        except FileExistsError:
            descriptor = os.open(lock_path, os.O_RDWR | os.O_NOFOLLOW)
        with os.fdopen(descriptor, "r+b") as lock:
            deadline = time.monotonic() + wait
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise Blocked("terraform_busy") from None
                    time.sleep(0.2)
            manual_lock = self.worker.ops / "inventory" / f".deploy-example-services-{self.id}.lock"
            with manual_lock.open("a+b") as manual:
                try:
                    fcntl.flock(manual, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise Blocked("deployment_busy") from None
                yield

    def as_controller(self, *arguments):
        return ["runuser", "-u", self.worker.config["controller_user"], "--", "env",
                *(f"{name}={value}" for name, value in self.environment.items()), *arguments]

    def aws(self, service, operation, *arguments):
        try:
            return read_json(self.as_controller("aws", service, operation, *arguments,
                                                "--region", self.region, "--output", "json", "--no-cli-pager",
                                                "--no-cli-auto-prompt", "--cli-connect-timeout", "5", "--cli-read-timeout", "10"))
        except (subprocess.SubprocessError, OSError, ValueError):
            raise Blocked("aws_lookup_failed") from None

    def state(self):
        if (self.terraform / ".terraform.tfstate.lock.info").exists():
            raise Blocked("terraform_busy")
        state = (self.terraform / "terraform.tfstate").read_bytes()
        if json.loads(state).get("lineage") != self.config["lineage"]:
            raise Blocked("terraform_scope")
        if binding := self.config.get("web_binding"):
            try:
                current = next(row for row in web_rows(self.worker.ops) if row["stack_id"] == self.id)
                identity = ("state_source", "terraform_lineage", "vpc_id", "region", "project", "vpc_owner")
                if (any(current.get(key) != binding.get(key) for key in identity)
                        or web_state_scope(current, self.worker.roots).vpc_id != self.config["vpc_id"]):
                    raise ValueError("Selected VPC changed")
            except (OSError, KeyError, TypeError, ValueError, StopIteration, AttributeError):
                raise Blocked("terraform_scope") from None
        return state

    def outputs(self):
        state = self.state()
        outputs = read_json(self.as_controller("terraform", f"-chdir={self.terraform}", "output", "-json"))
        if not outputs:
            raise Blocked("terraform_outputs_missing")
        values = {name: item["value"] for name, item in outputs.items()}
        scope = values.get("management_env", {})
        vpc, endpoint = values.get("vpc_id"), values.get("client_vpn_id")
        if scope.get("AWS_REGION") != self.region or scope.get("MGMT_AWS_PROJECT") != self.project:
            raise Blocked("terraform_scope")
        if not isinstance(vpc, str) or not re.fullmatch(r"vpc-[a-f0-9]{8,17}", vpc):
            raise Blocked("terraform_outputs_missing")
        if self.config.get("vpc_id") and vpc != self.config["vpc_id"]:
            raise Blocked("terraform_scope")
        if self.transport == "vpn" and (
            not isinstance(endpoint, str) or not re.fullmatch(r"cvpn-endpoint-[a-f0-9]{8,17}", endpoint)
        ):
            raise Blocked("vpn_output_missing")
        vpcs = self.aws("ec2", "describe-vpcs", "--vpc-ids", vpc).get("Vpcs", [])
        if (len(vpcs) != 1 or vpcs[0].get("VpcId") != vpc or vpcs[0].get("CidrBlock") != str(self.network)
                or not self.tagged(vpcs[0]) or (self.config.get("vpc_owner") and
                                               self.config["vpc_owner"] != vpcs[0].get("OwnerId"))):
            raise Blocked("terraform_scope")
        return state, outputs, vpc, endpoint

    def tagged(self, resource):
        return any(tag["Key"] == "Project" and tag["Value"] == self.project for tag in resource.get("Tags", []))

    def live_nodes(self, *, include_standby=False, vpc=None):
        roles = "db,db_restore,api,web"
        if include_standby:
            roles += ",db_standby"
        response = self.aws(
            "ec2", "describe-instances", "--filters", f"Name=tag:Project,Values={self.project}",
            f"Name=tag:Role,Values={roles}",
            "Name=instance-state-name,Values=pending,running,stopping,stopped,shutting-down",
            *([f"Name=vpc-id,Values={vpc}"] if vpc else []),
        )
        return {node["InstanceId"]: node for group in response["Reservations"] for node in group["Instances"]}

    def patroni_members(self, vpc, database):
        _, outputs, bound_vpc, _ = self.outputs()
        try:
            architecture = outputs["target_architecture"]["value"]
            witness = architecture["etcd_witness_id"]
            addresses = architecture["etcd_members"]
            address = str(ipaddress.IPv4Address(addresses["witness"]))
            if (bound_vpc != vpc or len(database) != 2 or witness in database
                    or not re.fullmatch(r"i-[a-f0-9]{8,17}", witness)
                    or len(addresses) != 3 or ipaddress.IPv4Address(address) not in self.network
                    or set(addresses.values()) != {address, *database.values()}):
                raise ValueError("Unexpected database membership")
            lookup = self.aws("ec2", "describe-instances", "--instance-ids", witness)
            node, = [item for group in lookup["Reservations"] for item in group["Instances"]]
            if (node.get("InstanceId") != witness or node.get("VpcId") != vpc or not self.tagged(node)
                    or node.get("PrivateIpAddress") != address or node.get("State", {}).get("Name") != "running"
                    or not any(tag["Key"] == "Role" and tag["Value"] == "etcd" for tag in node.get("Tags", []))):
                raise ValueError("Unexpected witness instance")
        except (KeyError, TypeError, ValueError):
            raise Blocked("database_bootstrap_topology", "postgresql") from None
        return witness, {**database, witness: address}

    def active_database(self, outputs, targets):
        if any(role == "db_standby" for _, role in targets.values()):
            # The original inventory host stays in db. The Ansible probes find the current writer.
            return next(node for node, (_, role) in targets.items() if role == "db")
        recovery = outputs.get("database_recovery", {}).get("value")
        if not recovery:
            return next(node for node, (_, role) in targets.items() if role == "db")
        hostname = outputs["db_hostname"]["value"].rstrip(".") + "."
        result = self.aws("route53", "list-resource-record-sets", "--hosted-zone-id", recovery["hosted_zone_id"],
                          "--start-record-name", hostname, "--start-record-type", "A", "--max-items", "1")
        records = result["ResourceRecordSets"]
        if records and records[0]["Name"] == hostname and records[0]["Type"] == "A":
            values = [record["Value"] for record in records[0]["ResourceRecords"]]
            active = [node for node, (address, role) in targets.items() if role in {"db", "db_restore"} and address in values]
            if len(active) == len(values) == 1:
                return active[0]
        raise Blocked("database_target_unavailable")

    def refresh_profile(self, vpc, endpoint):
        endpoints = self.aws("ec2", "describe-client-vpn-endpoints", "--client-vpn-endpoint-ids", endpoint)
        listed = endpoints.get("ClientVpnEndpoints", [])
        if len(listed) != 1:
            raise Blocked("vpn_scope")
        item = listed[0]
        hostname = f"{endpoint}.prod.clientvpn.{self.region}.amazonaws.com"
        if (
            item.get("VpcId") != vpc or item.get("ClientVpnEndpointId") != endpoint or not self.tagged(item)
            or item.get("TransportProtocol") != "tcp" or item.get("VpnPort") != 443 or item.get("SplitTunnel") is not True
            or item.get("DnsName", "").removeprefix("*.") != hostname
        ):
            raise Blocked("vpn_scope")
        if item.get("Status", {}).get("Code") != "available":
            raise Blocked("vpn_pending")
        routes = self.aws("ec2", "describe-client-vpn-routes", "--client-vpn-endpoint-id", endpoint).get("Routes", [])
        rules = self.aws("ec2", "describe-client-vpn-authorization-rules", "--client-vpn-endpoint-id",
                         endpoint).get("AuthorizationRules", [])
        if not any(route.get("DestinationCidr") == str(self.network) and route.get("Status", {}).get("Code") == "active"
                   for route in routes) or not any(
            rule.get("DestinationCidr") == str(self.network) and rule.get("Status", {}).get("Code") == "active"
            for rule in rules
        ):
            raise Blocked("vpn_pending")
        profile = Path(self.config["vpn_profile"])
        old = profile.read_text(encoding="utf-8")
        remote = re.findall(r"^remote\s+(\S+)\s+(\d+)\s*$", old, re.M)
        if (
            len(remote) != 1 or remote[0][1] != "443"
            or not re.search(rf"^dev\s+{re.escape(self.device)}\s*$", old, re.M)
            or not re.search(r"^proto\s+tcp(?:-client)?\s*$", old, re.M)
            or not re.search(r"^remote-cert-tls\s+server\s*$", old, re.M)
        ):
            raise Blocked("vpn_profile_invalid")
        updated = re.sub(r"^remote[ \t]+[^\n]+", f"remote {hostname} 443", old, flags=re.M)
        managed = ('pull-filter ignore "route "', 'pull-filter ignore "redirect-gateway"')
        updated = "\n".join(line for line in updated.splitlines() if
                            line not in (*managed, "route-nopull") and not line.startswith("route "))
        updated += "\n" + "\n".join((*managed, f"route {self.network.network_address} {self.network.netmask}")) + "\n"
        service = f"openvpn-client@albatross-{self.id}.service"
        if updated != old:
            backup = profile.with_suffix(".conf.previous")
            replace_profile(backup, old)
            replace_profile(profile, updated)
            try:
                command(["systemctl", "restart", service], capture=False)
            except subprocess.SubprocessError:
                replace_profile(profile, old)
                command(["systemctl", "restart", service], capture=False)
                raise Blocked("vpn_start_failed") from None
        elif subprocess.run(["systemctl", "is-active", "--quiet", service]).returncode:
            command(["systemctl", "start", service], capture=False)
        return hostname, remote[0][0] != hostname

    def inventory(self, outputs, vpc, root, *, action="observe"):
        try:
            files = self.worker.sync.deployment_files(outputs, self.worker.ops, include_loki=action == "start")
            inventory = json.loads(files["deployment.json"])
            groups = inventory["all"]["children"]
            for url in inventory["all"]["vars"].get("loki_push_urls", []):
                if ipaddress.IPv4Address(urlsplit(url).hostname) not in self.network:
                    raise ValueError("Loki is outside the registered VPC")
            targets = {}
            if len(groups.get("db", {}).get("hosts", {})) != 1 or any(
                not groups.get(role, {}).get("hosts") for role in ("api", "web")
            ):
                raise ValueError("Missing workload")
            for role, group in groups.items():
                for node_id, host in group["hosts"].items():
                    address = host["ansible_host"]
                    if ipaddress.IPv4Address(address) not in self.network or host["ansible_port"] != 22:
                        raise ValueError("Invalid SSH path")
                    host["ansible_private_key_file"] = "/credentials/ssh"
                    host["ansible_ssh_common_args"] = (
                        "-o StrictHostKeyChecking=yes -o UserKnownHostsFile=/runtime/known-hosts "
                        f"-o GlobalKnownHostsFile=/dev/null -o HostKeyAlias={node_id} "
                        "-o IdentitiesOnly=yes -o BatchMode=yes -o ForwardAgent=no"
                    )
                    targets[node_id] = (address, role)
        except (AttributeError, KeyError, TypeError, ValueError):
            raise Blocked("inventory_configuration_invalid") from None
        stopped = self.stopped_targets(targets, vpc)
        if stopped and action == "start":
            raise Blocked("ec2_stopped")
        for group in groups.values():
            hosts = group["hosts"]
            for node_id in stopped.intersection(hosts):
                del hosts[node_id]
        contents = root / "deployment.json"
        contents.write_text(json.dumps(inventory), encoding="utf-8")
        contents.chmod(0o644)
        return targets, stopped

    def stopped_targets(self, targets, vpc):
        include_standby = any(role == "db_standby" for _, role in targets.values())
        live = self.live_nodes(include_standby=include_standby, vpc=vpc)
        if targets.keys() != live.keys() or any(
            node.get("VpcId") != vpc or not self.tagged(node) or node.get("PrivateIpAddress") != targets[node_id][0]
            or not any(tag["Key"] == "Role" and tag["Value"] == targets[node_id][1] for tag in node.get("Tags", []))
            for node_id, node in live.items()
        ):
            raise Blocked("inventory_mismatch")
        states = {node_id: node.get("State", {}).get("Name") for node_id, node in live.items()}
        if set(states.values()) - {"running", "stopped"}:
            raise Blocked("ec2_state_changing")
        return {node_id for node_id, state in states.items() if state == "stopped"}

    def enroll(self, vpc, targets, root):
        location = root / "known-hosts"
        try:
            if self.known_hosts:
                location.write_text(self.known_hosts, encoding="utf-8")
            keys, _ = self.worker.enrollment.enroll_host_keys(
                location, region=self.region, project=self.project, vpc_id=vpc,
                targets=targets, environment=self.environment,
            )
            # Keep keys for the current EC2 identities across observation cycles.
            keys = keys or self.known_hosts
            self.known_hosts = "".join(line + "\n" for line in keys.splitlines() if line.split()[0] in targets)
            location.write_text(self.known_hosts, encoding="utf-8")
            location.chmod(0o644)
        except (OSError, ValueError) as exc:
            raise Blocked("ssh_keys_unavailable") from exc

    def verify_routes(self, targets):
        deadline = time.monotonic() + 90
        addresses = [address for address, _ in targets.values()]
        while time.monotonic() < deadline:
            ready = True
            for address in addresses:
                try:
                    route = read_json(["ip", "-j", "route", "get", address])
                    ready = ready and bool(route) and route[0].get("dev") == self.device
                except (subprocess.SubprocessError, OSError, ValueError):
                    ready = False
            if ready:
                for address in addresses:
                    try:
                        with socket.create_connection((address, 22), timeout=2):
                            pass
                    except OSError:
                        ready = False
                        break
            if ready:
                return
            time.sleep(3)
        raise Blocked("vpn_private_ssh_unreachable")

    @contextmanager
    def connections(self, vpc, targets, root):
        if self.transport == "vpn":
            self.verify_routes(targets)
            self.enroll(vpc, targets, root)
            yield {}
            return

        transport = self.worker.ssm
        try:
            with transport.Forwarding(self, root) as forwards:
                forwards.wait_online(targets)
                keys = {parts[0]: " ".join(parts[1:]) for line in self.known_hosts.splitlines()
                        if len(parts := line.split()) == 3 and parts[0] in targets}
                if missing := targets.keys() - keys.keys():
                    keys.update(forwards.read_host_keys(missing))
                self.known_hosts = "".join(f"{node} {keys[node]}\n" for node in sorted(targets))
                known_hosts = root / "known-hosts"
                known_hosts.write_text(self.known_hosts, encoding="utf-8")
                known_hosts.chmod(0o644)
                yield forwards.start(targets)
        except transport.TransportError as exc:
            raise Blocked(str(exc), "transport") from None


class Worker:
    def __init__(self, config):
        self.config = config
        self.ops = Path(config["ops"])
        self.console = Path(config["console_dir"])
        self.workspace = DeploymentStore(config["workspace_state"])
        workspace_id = hashlib.sha256(str(Path(config["workspace_state"]).resolve()).encode()).hexdigest()
        self.container_scope = f"io.albatross.ansible-workspace={workspace_id}"
        self.source = Path(config["ansible_source"])
        self.worktree = config.get("worktree") is True
        self.revision = config.get("source_revision", "")
        if self.worktree:
            checkout = self.source.resolve(strict=True).parent.parent
            if self.source != checkout / "ansible/deployment":
                raise ValueError("The Ansible worktree must be inside the team checkout")
            git = ("git", "-c", f"safe.directory={checkout}", "-C", str(checkout))
            commit = command((*git, "rev-parse", "--verify", "HEAD^{commit}")).decode().strip()
            self.probes = {
                name: command((*git, "show", f"{commit}:ansible/deployment/{name}")).decode()
                for name in ("verify-example-deployment.yml", "callback_plugins/albatross_progress.py",
                             "tasks/read-patroni-db-role.yml")
            }
        self.sync = load_source("terraform_sync", SCRIPTS.parent / "sync-terraform.py")
        self.enrollment = load_source("ssh_enrollment", SCRIPTS.parent / "ssh_enrollment.py")
        self.ssm = load_source("ssm_transport", SCRIPTS / "ssm-transport.py")
        self.releases = load_source("github_release_assets", SCRIPTS / "github-release-assets.py")
        self.uid = config["container_uid"]
        os.chown(self.workspace.path, *(int(part) for part in self.uid.split(":")))
        self.workspace.path.chmod(0o660)
        self.docker = config["docker"]
        self.image = config["ansible_image"]
        self.manual_stacks = {key: Stack(self, key) for key in config["stacks"]}
        self.stacks = dict(self.manual_stacks)
        self.automatic = config.get("automatic")
        self.roots = {"workspace": self.ops / "terraform"}
        if self.automatic:
            self.roots["checkout"] = Path(self.automatic["checkout"]) / "terraform"
        scopes = list(self.stacks.values())
        for index, stack in enumerate(scopes):
            for other in scopes[index + 1:]:
                if stack.network.overlaps(other.network) or stack.device == other.device or stack.project == other.project:
                    raise ValueError("Ansible stack VPN scopes overlap")

    def web_configuration(self, row):
        scope = web_state_scope(row, self.roots)
        root = web_state_root(row, self.roots)
        outputs = read_state(root)["outputs"]
        hosts = outputs["deployment_inventory"]["value"]["all"]["children"]
        users = {host.get("ansible_user") for group in hosts.values() for host in group["hosts"].values()}
        if users == {"ec2-user"}:
            distribution, release = "Amazon", "2023"
        elif users == {"ubuntu"}:
            distribution, release = "Ubuntu", "24.04"
        else:
            raise ValueError("Unsupported inventory OS")
        automatic = self.automatic
        recovery = self.ops.resolve() / "recovery"
        credentials = recovery / row["stack_id"]
        project_credentials = recovery / scope.project
        # Prefer stack-specific inputs, even if only one of the files was supplied.
        has_stack_input = any(os.path.lexists(credentials / name) for name in VAULT_FILES)
        has_project_input = any(os.path.lexists(project_credentials / name) for name in VAULT_FILES)
        generate = True
        if not has_stack_input and has_project_input:
            credentials, generate = project_credentials, False
        vault_name, password_name = VAULT_FILES
        aws = Path(automatic["aws_home"])
        run_dir = Path(automatic["run_dir"]) / scope.lineage
        if run_dir.exists() and run_dir.resolve() != run_dir:
            raise ValueError("Invalid Terraform execution directory")
        try:
            run_dir.mkdir(mode=0o700)
            os.chown(run_dir, *(int(part) for part in self.uid.split(":")))
        except FileExistsError:
            pass
        return {
            "web_binding": row, "project": scope.project, "region": scope.region, "vpc_id": scope.vpc_id,
            "vpc_owner": scope.account, "vpc_cidr": scope.cidr, "lineage": scope.lineage, "terraform_root": str(root),
            "execution_lock": str(run_dir / "execution.lock"), "vpn_device": "", "management_transport": "ssm",
            "distribution": distribution, "release": release, "ssh_key": str(self.ops / "ssh/team-terraform"),
            "vault": str(credentials / vault_name), "vault_password": str(credentials / password_name),
            "vault_generate": generate,
            "aws_home": str(aws), "aws_config": str(aws / "config"),
            "aws_credentials": str(aws / "credentials"), "aws_profile": automatic["aws_profile"],
        }

    def refresh_stacks(self, jobs):
        if not self.automatic:
            return
        try:
            rows = web_rows(self.ops)
        except (OSError, KeyError, TypeError, ValueError):
            rows = []
        dynamic = {}
        for row in rows:
            name = row.get("stack_id", "")
            if (not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", name)
                    or name in self.manual_stacks or not row.get("configuration_id")):
                continue
            try:
                config = self.web_configuration(row)
                if any(s.config["lineage"] == config["lineage"] for s in [*self.manual_stacks.values(), *dynamic.values()]):
                    continue
                existing = self.stacks.get(name)
                dynamic[name] = existing if existing and existing.config == config else Stack(self, name, config)
            except (OSError, KeyError, TypeError, ValueError, AttributeError):
                continue
        for name, job in jobs.items():
            if name in self.stacks and not job.done():
                dynamic[name] = self.stacks[name]
        self.stacks = {**self.manual_stacks, **dynamic}
        revision = self.revision or digest({})
        rows = {name: {"revision": revision, "worktree": self.worktree,
                       "lineage": s.config["lineage"], "vpc_id": s.config["vpc_id"],
                       "can_start": Path(s.config["ssh_key"]).is_file() and vault_ready(s.config)}
                for name, s in dynamic.items() if "web_binding" in s.config}
        path = Path(self.config["workspace_state"]) / WORKER_INDEX
        with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as output:
            pending = Path(output.name)
            try:
                json.dump({"version": 1, "observed_at": time.time(), "stacks": rows}, output)
                output.flush()
                os.fchown(output.fileno(), *(int(part) for part in self.uid.split(":")))
                output.close()
                pending.replace(path)
            finally:
                pending.unlink(missing_ok=True)

    @staticmethod
    def bind(source, destination, writable=False):
        return ["-v", f"{source}:{destination}:{'rw' if writable else 'ro'}"]

    def container(self, name, network, files, env, mounts, entry, args):
        launch = [
            self.docker, "run", "--rm", "--pull", "never", "--name", name, "--network", network,
            "--user", self.uid, "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--security-opt", "label=disable", "--pids-limit", "120", "--memory", "768m", "--cpus", "2",
            "--log-driver", "none", "--label", "io.albatross.ansible-web=1",
            "--label", self.container_scope,
            "--tmpfs", "/tmp:rw,nosuid,nodev,mode=1777,size=384m",
            "-w", "/input", "-e", "HOME=/tmp", "-e", "PYTHONDONTWRITEBYTECODE=1",
            "-e", "ANSIBLE_CONFIG=/trusted/ansible.cfg", "-e", "ANSIBLE_NOCOLOR=1",
            *self.bind(files, "/input"), *self.bind(SCRIPTS / "web-deploy-ansible.cfg", "/trusted/ansible.cfg"),
        ]
        for key, value in env.items():
            launch.extend(("-e", f"{key}={value}"))
        for mount in mounts:
            launch.extend(self.bind(*mount))
        return [*launch, "--entrypoint", entry, self.image, *args]

    def remove_container(self, name):
        subprocess.run([self.docker, "rm", "-f", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)

    def remove_abandoned_containers(self):
        containers = command([self.docker, "ps", "-aq", "--filter", f"label={self.container_scope}"]).decode()
        for ident in containers.splitlines():
            if re.fullmatch(r"[0-9a-f]{12,64}", ident):
                self.remove_container(ident)

    def ensure_vault(self, run, stack, *, first_start):
        """Prepare one Vault pair for the first deployment and reuse existing credentials."""
        vault, password = Path(stack.config["vault"]), Path(stack.config["vault_password"])
        if vault.is_file() and password.is_file():
            return False
        directory = vault.parent
        if (stack.config.get("vault_generate") is not True or not first_start
                or password.parent != directory or os.path.lexists(vault) or os.path.lexists(password)
                or self.workspace.has_successful_start(stack.id, run["run_id"])):
            raise Blocked("credentials_missing")

        owner = tuple(int(part) for part in self.uid.split(":"))
        values = {
            "db_app_name": VAULT_APP_NAME, "db_app_role": VAULT_APP_NAME,
            "db_app_password": secrets.token_hex(24), "api_secret_key": secrets.token_hex(32),
            "api_first_superuser": "admin@example.com", "api_first_superuser_password": secrets.token_hex(24),
            "api_uv_binary": "/assets/uv", "telegraf_binary": "/assets/telegraf",
        }
        try:
            if directory.resolve() != directory:
                raise Blocked("credentials_missing")
            directory.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(prefix=".vault-", dir=directory.parent) as temporary:
                work = Path(temporary)
                os.chown(work, *owner)
                for name, content in ((password.name, secrets.token_hex(32) + "\n"),
                                      (vault.name, json.dumps(values, indent=2) + "\n")):
                    target = work / name
                    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(fd, "w", encoding="utf-8") as output:
                        output.write(content)
                    os.chown(target, *owner)
                container = f"albatross-vault-{run['run_id']}"
                launch = self.container(container, "none", work, {}, [(work, "/vault", True)], "ansible-vault",
                                        ["encrypt", f"/vault/{vault.name}", "--vault-password-file", f"/vault/{password.name}"])
                try:
                    command(launch)
                finally:
                    self.remove_container(container)
                if not (work / vault.name).read_bytes().startswith(b"$ANSIBLE_VAULT;"):
                    raise Blocked("vault_generation_failed")
                # One rename publishes both files and preserves any nonempty destination.
                try:
                    work.rename(directory)
                except OSError as exc:
                    if exc.errno in {errno.EEXIST, errno.ENOTEMPTY, errno.ENOTDIR}:
                        raise Blocked("credentials_missing") from None
                    raise
        except (OSError, subprocess.SubprocessError):
            raise Blocked("vault_generation_failed") from None
        return True

    @staticmethod
    def patroni_certificates(work, vpc, topology):
        # Use an explicit profile: some host OpenSSL defaults already add CA extensions.
        config = work / "openssl.cnf"
        config.write_text(
            "[req]\ndistinguished_name = identity\n[identity]\n[ca]\n"
            "basicConstraints = critical,CA:TRUE\nkeyUsage = critical,keyCertSign,cRLSign\n",
            encoding="utf-8",
        )
        openssl = "/usr/bin/openssl"
        command([openssl, "req", "-config", str(config), "-x509", "-extensions", "ca",
                 "-newkey", "rsa:2048", "-nodes", "-keyout", str(work / "ca.key"),
                 "-out", str(work / "ca.pem"), "-days", "825", "-subj", "/CN=Albatross " + vpc])
        certificates = {}
        for member, address in sorted(topology.items()):
            ext = work / "extensions"
            ext.write_text(f"subjectAltName=IP:{address}\nextendedKeyUsage=serverAuth,clientAuth\n",
                           encoding="utf-8")
            command([openssl, "req", "-config", str(config), "-newkey", "rsa:2048", "-nodes",
                     "-keyout", str(work / "node.key"), "-out", str(work / "node.csr"), "-subj", "/CN=" + member])
            command([openssl, "x509", "-req", "-in", str(work / "node.csr"),
                     "-CA", str(work / "ca.pem"), "-CAkey", str(work / "ca.key"),
                     "-set_serial", "0x" + secrets.token_hex(16), "-days", "825",
                     "-extfile", str(ext), "-out", str(work / "node.pem")])
            certificates[member] = {"cert": (work / "node.pem").read_text(), "key": (work / "node.key").read_text()}
        # The CA signing key stays in the controller's temporary directory.
        return {"albatross_etcd_ca": (work / "ca.pem").read_text(),
                "albatross_etcd_certificates": certificates}

    def patroni_bundle(self, run, stack, topology):
        parent = Path(stack.config["vault"]).parent
        directory = parent / f"db-ha-{run['vpc_id']}"
        manifest = json.dumps(topology, sort_keys=True)
        bundle = directory / "cluster.yml"
        try:
            if parent.resolve(strict=True) != parent:
                raise ValueError("Unexpected credential directory")
            if os.path.lexists(directory):
                if (directory.resolve(strict=True) != directory or bundle.resolve(strict=True) != bundle
                        or (directory / "members.json").read_text() != manifest):
                    raise Blocked("database_bootstrap_topology", "postgresql")
                return bundle
            owner = tuple(int(part) for part in self.uid.split(":"))
            with TemporaryDirectory(prefix=".db-ha-", dir=parent) as temporary:
                work = Path(temporary)
                os.chown(work, *owner)
                values = {
                    **self.patroni_certificates(work, run["vpc_id"], topology),
                    "albatross_pg_admin_password": secrets.token_hex(24),
                    "albatross_pg_replication_password": secrets.token_hex(24),
                    "albatross_patroni_rest_password": secrets.token_hex(24),
                }
                # The staging directory is removed if anything fails. Only the manifest and encrypted vars are published.
                publish = work / "ready"
                publish.mkdir(mode=0o700)
                os.chown(publish, *owner)
                for name, content in (("cluster.yml", json.dumps(values)), ("members.json", manifest)):
                    target = publish / name
                    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(fd, "w", encoding="utf-8") as output:
                        output.write(content)
                    os.chown(target, *owner)
                container = f"albatross-db-ha-vault-{run['run_id']}"
                launch = self.container(
                    container, "none", publish, {},
                    [(publish, "/vault", True), (stack.config["vault_password"], "/credentials/password")],
                    "ansible-vault", ["encrypt", "/vault/cluster.yml", "--vault-password-file", "/credentials/password"],
                )
                try:
                    command(launch)
                finally:
                    self.remove_container(container)
                if not (publish / "cluster.yml").read_bytes().startswith(b"$ANSIBLE_VAULT;"):
                    raise Blocked("database_bootstrap_credentials", "postgresql")
                publish.rename(directory)
        except (OSError, ValueError, subprocess.SubprocessError):
            raise Blocked("database_bootstrap_credentials", "postgresql") from None
        return bundle

    def bootstrap_patroni(self, run, stack, root, targets, record):
        database = {node: address for node, (address, role) in targets.items() if role in {"db", "db_standby"}}
        observations = [json.loads((root / "progress" / f"patroni-{node}.json").read_bytes()) for node in database]
        if all(item["installed"] for item in observations):
            return
        if not (root / "source" / "deploy-patroni-bootstrap.yml").is_file():
            raise Blocked("database_bootstrap_source", "postgresql")
        directory = root / "db-ha"
        directory.mkdir(mode=0o700)
        vpc = run["vpc_id"]
        record("postgresql", "running", "database_bootstrap_started")
        witness, members = stack.patroni_members(vpc, database)
        bundle = self.patroni_bundle(run, stack, members)

        inventory = json.loads((root / "deployment.json").read_bytes())
        groups = inventory["all"]["children"]
        database_groups = {role: groups[role] for role in ("db", "db_standby")}
        primary = next(iter(database_groups["db"]["hosts"].values()))
        ssh_args = re.sub(r"HostKeyAlias=i-[a-f0-9]+", f"HostKeyAlias={witness}", primary["ansible_ssh_common_args"])
        inventory["all"]["children"] = {
            **database_groups,
            "etcd_bootstrap": {"hosts": {witness: {
                **primary, "ansible_host": members[witness], "ansible_port": 22,
                "ansible_ssh_common_args": ssh_args, "albatross_node_id": witness,
            }}},
        }
        original_keys = stack.known_hosts
        try:
            with stack.connections(vpc, {witness: (members[witness], "etcd")}, directory) as ports:
                if ports:
                    inventory["all"]["children"]["etcd_bootstrap"]["hosts"][witness]["ansible_port"] = ports[witness]
                path = directory / "known-hosts"
                path.write_bytes((root / "known-hosts").read_bytes() + path.read_bytes())
                path = directory / "inventory.json"
                path.write_text(json.dumps(inventory), encoding="utf-8")
                # The runner uses the Compose UID, which differs from this root service.
                path.chmod(0o644)
                if self.exec_playbook(run, stack, root, "deploy-patroni-bootstrap.yml", variables={
                    "albatross_db_cluster": vpc, "albatross_etcd_members": members,
                }, cluster_bundle=bundle) != 0:
                    raise Blocked("database_bootstrap_failed", "postgresql")
        finally:
            stack.known_hosts = original_keys
        record("postgresql", "succeeded", "database_bootstrap_ready")

    def exec_playbook(self, run, stack, root, dispatch, tag=None, on_tick=None, variables=None, cluster_bundle=None):
        snapshot = root / "source"
        probes = root / "probes" if (root / "probes").is_dir() else snapshot
        deployment = dispatch == "deploy.yml"
        bootstrap = dispatch == "deploy-patroni-bootstrap.yml"
        needs_vault = deployment or bootstrap or (dispatch == "/trusted/verify.yml" and tag != "identity")
        inventory = root / "db-ha" / "inventory.json" if bootstrap else root / "deployment.json"
        known_hosts = root / "db-ha" / "known-hosts" if bootstrap else root / "known-hosts"
        if dispatch == "/trusted/verify.yml" and tag != "identity" and (root / "active-db.json").exists():
            inventory = root / "active-db.json"
        mounts = [
            (inventory, "/runtime/deployment.json"), (known_hosts, "/runtime/known-hosts"),
            (stack.config["ssh_key"], "/credentials/ssh"), (root / "progress", "/runtime/progress", True),
            (probes / "callback_plugins", "/trusted/callback_plugins"),
            (probes / "verify-example-deployment.yml", "/trusted/verify.yml"),
            (SCRIPTS / "example-service-lifecycle.yml", "/trusted/lifecycle.yml"),
        ]
        patroni_probe = probes / "tasks" / "read-patroni-db-role.yml"
        if patroni_probe.is_file():
            mounts.append((patroni_probe, "/trusted/tasks/read-patroni-db-role.yml"))
        vault_args = []
        if needs_vault:
            recovery = Path(stack.config["vault"])
            password = Path(stack.config["vault_password"])
            if not recovery.is_file() or not password.is_file():
                raise Blocked("credentials_missing")
            mounts.extend(((recovery, "/credentials/vars"), (password, "/credentials/password")))
            vault_args = ["--vault-password-file", "/credentials/password", "-e", "@/credentials/vars"]
        if bootstrap:
            mounts.append((cluster_bundle, "/credentials/cluster.yml"))
            vault_args.extend(("-e", "@/credentials/cluster.yml"))
        uv_binary = "/usr/local/bin/uv"
        telegraf_binary = None
        if deployment:
            artifacts = Path(self.config["artifacts"])
            if (override_uv := artifacts / "uv").is_file():
                uv_binary = "/assets/uv"
                mounts.append((override_uv, uv_binary))
            override_telegraf = artifacts / "telegraf"
            if (snapshot / "deploy-observability.yml").is_file() and override_telegraf.is_file():
                telegraf_binary = "/assets/telegraf"
                mounts.append((override_telegraf, telegraf_binary))
            if not self.config.get("github_releases") and not (root / "github.sock").is_socket():
                web, api = Path(self.config["web_build"]), Path(self.config["api_source"])
                if not (web / "index.html").is_file() or not (api / "uv.lock").is_file():
                    raise Blocked("artifacts_missing")
                mounts.extend(((web, "/assets/web"), (api, "/assets/api")))
        release_socket = root / "github.sock"
        if deployment and release_socket.is_socket():
            mounts.append((release_socket, "/runtime/github.sock"))
        env = {}
        if deployment:
            env = {
                "ANSIBLE_CALLBACK_PLUGINS": "/trusted/callback_plugins", "ANSIBLE_CALLBACKS_ENABLED": "albatross_progress",
                "ALBATROSS_PROGRESS_DIR": "/runtime/progress", "ALBATROSS_PROGRESS_RUN_ID": run["run_id"],
                "ALBATROSS_PROGRESS_VPC_ID": run["vpc_id"], "ALBATROSS_PROGRESS_INVENTORY_SET": stack.project,
            }
        extra = {
            "api_source_dir": "/assets/api", "web_build_dir": "/assets/web",
            "api_uv_binary": uv_binary,
            "albatross_expected_distribution": stack.config["distribution"],
            "albatross_expected_release": stack.config["release"],
            **(variables or {}),
        }
        if telegraf_binary:
            extra["telegraf_binary"] = telegraf_binary
        if deployment and release_socket.is_socket():
            extra["github_release_socket"] = "/runtime/github.sock"
        arguments = [
            "-i", "/runtime/deployment.json", dispatch, *vault_args, "-e", json.dumps(extra),
        ]
        if deployment:
            local_inventory = root / "controller-inventory.json"
            local_inventory.write_text(json.dumps({"all": {"hosts": {"localhost": {
                "ansible_connection": "local", "ansible_remote_tmp": "/tmp/ansible-local-task",
                "ansible_python_interpreter": "{{ ansible_playbook_python }}",
            }}}}), encoding="utf-8")
            local_inventory.chmod(0o644)
            mounts.append((local_inventory, "/runtime/controller-inventory.json"))
            arguments[:0] = ["-i", "/runtime/controller-inventory.json"]
        if tag:
            arguments.extend(("--tags", tag))
        name = f"albatross-ansible-deploy-{run['run_id']}"
        launch = self.container(name, "host", snapshot, env, mounts, "ansible-playbook", arguments)
        log_dir = Path(self.config["workspace_state"]) / "playbook-logs"
        log_dir.mkdir(mode=0o700, exist_ok=True)
        with NamedTemporaryFile(
            dir=log_dir, prefix=f"{run['run_id']}-", suffix=".log", buffering=0, delete=False,
        ) as log:
            log.write(f"playbook={dispatch}\n".encode())
            process = None
            try:
                with subprocess.Popen(launch, stdin=subprocess.DEVNULL, stdout=log,
                                      stderr=subprocess.STDOUT) as process:
                    try:
                        timeout = self.releases.DOWNLOAD_WINDOW if deployment or bootstrap else 150
                        deadline = time.monotonic() + timeout
                        while process.poll() is None:
                            if on_tick:
                                on_tick()
                            try:
                                process.wait(timeout=1)
                            except subprocess.TimeoutExpired:
                                if time.monotonic() >= deadline:
                                    raise Blocked("ansible_timeout") from None
                        if on_tick:
                            on_tick()
                    finally:
                        self.remove_container(name)
                return process.returncode
            finally:
                exit_code = process.returncode if process is not None else "unavailable"
                log.write(f"\nexit_code={exit_code}\n".encode())

    @contextmanager
    def prepare(self, run, stack, root, record):
        record("source", "running", "source_check")
        if self.worktree:
            materialize(root / "probes", self.probes)
            files = run.get("source_files") or self.probes
        else:
            try:
                files = pinned_source(self.source, self.revision)
            except WorkflowError as exc:
                raise Blocked(exc.code) from None
        materialize(root / "source", files)
        progress = root / "progress"
        progress.mkdir()
        os.chown(progress, *(int(part) for part in self.uid.split(":")))
        record("source", "succeeded", "source_verified")

        record("terraform", "running", "terraform_check")
        state, outputs, vpc, endpoint = stack.outputs()
        run["vpc_id"] = vpc
        if run.get("state_digest") and hashlib.sha256(state).hexdigest() != run["state_digest"]:
            raise Blocked("terraform_state_changed")
        record("terraform", "succeeded", "terraform_verified", vpc=vpc, vpn=endpoint)

        if stack.transport == "vpn":
            record("vpn", "running", "vpn_check")
            hostname, changed = stack.refresh_profile(vpc, endpoint)
            try:
                with socket.create_connection((f"mgmt-{uuid4().hex}.{hostname}", 443), timeout=8):
                    pass
            except OSError:
                raise Blocked("vpn_public_443_unreachable") from None
            record("vpn", "succeeded", "vpn_profile_refreshed" if changed else "vpn_tcp_443_verified")

        record("inventory", "running", "inventory_check")
        action = run.get("action", "observe")
        targets, stopped = stack.inventory(outputs, vpc, root, action=action)
        running = {node: target for node, target in targets.items() if node not in stopped}
        if stack.transport == "ssm" and running:
            record("transport", "running", "ssm_check")
        connections = stack.connections(vpc, running, root) if running else nullcontext({})
        with connections as ports:
            inventory_file = root / "deployment.json"
            inventory = json.loads(inventory_file.read_bytes())
            groups = inventory["all"]["children"]
            if ports:
                for group in groups.values():
                    for ident, host in group["hosts"].items():
                        host["ansible_port"] = ports[ident]
                        host["ansible_ssh_common_args"] += " -o HostName=127.0.0.1"
                inventory_file.write_text(json.dumps(inventory), encoding="utf-8")
                record("transport", "succeeded", "ssm_transport_verified")
            if stack.state() != state:
                raise Blocked("terraform_state_changed")
            if running:
                record("inventory", "succeeded", "ssm_ssh_verified" if ports else "vpn_private_22_verified")
                record("ssh", "running", "ssh_check")
                if not Path(stack.config["ssh_key"]).is_file():
                    raise Blocked("credentials_missing")
                if self.exec_playbook(run, stack, root, "/trusted/verify.yml", tag="identity") != 0:
                    raise Blocked("ssh_or_os_unverified")
                record("ssh", "succeeded", "ssh_and_os_verified")
            else:
                record("inventory", "succeeded", "ec2_stopped")

            # Stop and degraded observation check each reachable DB without resolving the writer.
            if action == "stop" or stopped:
                db = next(node for node, (_, role) in targets.items() if role == "db")
            else:
                db = stack.active_database(outputs, targets)
            if targets[db][1] == "db_restore":
                groups["db"]["hosts"] = {db: groups["db_restore"]["hosts"][db]}
                path = root / "active-db.json"
                path.write_text(json.dumps(inventory), encoding="utf-8")
                path.chmod(0o644)
            yield state, targets, db, stopped
            if stopped and stack.stopped_targets(targets, vpc) != stopped:
                raise Blocked("ec2_state_changing")

    @contextmanager
    def prepare_release(self, root):
        settings = self.config.get("github_releases")
        if not settings:
            local_web = (Path(self.config["web_build"]) / "index.html").is_file()
            local_api = (Path(self.config["api_source"]) / "uv.lock").is_file()
            if local_web or local_api:
                yield
                return
            settings = {"public": True}
        try:
            assets = self.releases.PrivateReleaseAssets(settings)
            uid, gid = (int(part) for part in self.uid.split(":"))
            with self.releases.release_socket(root / "github.sock", assets, uid, gid):
                yield
        except self.releases.ReleaseError as exc:
            raise Blocked(str(exc), "source") from None

    def service(self, run, stack, root, unit, action, db, *, patroni=False):
        hosts, port = service_hosts(unit, patroni), SERVICE_TARGETS[unit][1]
        if unit == "postgresql":
            if patroni:
                unit = "patroni"
            elif action == "start":
                hosts = db
        if self.exec_playbook(run, stack, root, "/trusted/lifecycle.yml", variables={
            "lifecycle_hosts": hosts, "lifecycle_unit": unit, "lifecycle_port": port, "lifecycle_action": action,
        }) != 0:
            raise Blocked(f"{action}_verification_failed")

    def inspect_services(self, run, stack, root, targets, db, stopped):
        required = []
        observed = []
        workload_units = []
        patroni = any(role == "db_standby" for _, role in targets.values())
        for unit in SERVICE_STEPS:
            roles = set(service_hosts(unit, patroni).split(":"))
            nodes = [node for node, (_, role) in targets.items() if role in roles and node not in stopped]
            if not nodes:
                continue
            observed_unit = "patroni" if patroni and unit == "postgresql" else unit
            self.service(run, stack, root, unit, "observe", db, patroni=patroni)
            for node in nodes:
                snapshot = json.loads((root / "progress" / f"{observed_unit}-{node}.json").read_bytes())
                observed.append(snapshot)
                if observed_unit != "patroni":
                    workload_units.append(snapshot)
                if patroni or unit != "postgresql" or node == db:
                    required.append(snapshot)
        # The v2 database cluster can already be running before the application is first deployed.
        first_start = not stopped and bool(workload_units) and all(
            not service["installed"] and service["unit"] in {"inactive", "failed"} and not service["listening"]
            for service in workload_units
        )
        installed = all(service["installed"] for service in required)
        if all(service["unit"] in {"inactive", "failed"} and not service["listening"] for service in observed):
            state = "stopped" if stopped or any(service["installed"] for service in observed) else "not_deployed"
        elif not stopped and installed and all(service["unit"] == "active" and service["listening"] for service in required):
            state = "running"
        else:
            state = "partial"
        return state, installed, first_start

    def start(self, run, stack, root, targets, db, record, *, installed, rolling_update=False):
        vpc = run["vpc_id"]
        ident = run["run_id"]
        patroni = any(role == "db_standby" for _, role in targets.values())
        if not installed:
            if targets[db][1] != "db":
                raise Blocked("database_target_unavailable")
            consumed = 0
            failed_step = None

            def follow_checkpoints():
                nonlocal consumed, failed_step
                try:
                    callback = json.loads((root / "progress" / f"{ident}.json").read_bytes())
                except (OSError, ValueError):
                    return
                if callback.get("vpc_id") != vpc or callback.get("run_id") != ident:
                    return
                for event in callback.get("events", [])[consumed:]:
                    phase, status = event.get("step"), event.get("status")
                    if phase in CALLBACK_STEPS and status in ("running", "succeeded", "failed", "skipped"):
                        if status == "failed" and failed_step is None:
                            failed_step = phase
                        record(phase, status, "ansible_" + status)
                consumed = len(callback.get("events", []))

            if patroni:
                self.bootstrap_patroni(run, stack, root, targets, record)
                self.service(run, stack, root, "postgresql", "start", db, patroni=True)
            if self.exec_playbook(
                run, stack, root, "deploy.yml", on_tick=follow_checkpoints,
                variables={"albatross_rolling_update": True} if rolling_update else None,
            ) != 0:
                raise Blocked("playbook_failed", failed_step or "deployment")

        self.verify_services(run, stack, root, db, record, start=installed, patroni=patroni)

    def verify_services(self, run, stack, root, db, record, *, start=False, patroni=False):
        for unit in SERVICE_STEPS:
            step = unit + "_verify"
            record(step, "running", "service_check")
            if start:
                self.service(run, stack, root, unit, "start", db, patroni=patroni)
            if self.exec_playbook(run, stack, root, "/trusted/verify.yml", tag=unit) != 0:
                raise Blocked("service_verification_failed")
            record(step, "succeeded", unit + "_verified")

    def stop(self, run, stack, root, db, record, *, patroni, running_roles):
        for unit in reversed(SERVICE_STEPS):
            step = unit + "_stop"
            if running_roles.isdisjoint(service_hosts(unit, patroni).split(":")):
                record(step, "skipped", "ec2_stopped")
                continue
            record(step, "running", "stop_check")
            self.service(run, stack, root, unit, "stop", db, patroni=patroni)
            record(step, "succeeded", "stop_verified")

    def deploy(self, run):
        ident = run["run_id"]
        stack = self.stacks[run["stack_id"]]
        spool = ConsoleSpool(spool_path(self.console, stack.id))
        new_spool = not spool.path.exists()
        spool.initialize()
        if new_spool:
            os.chown(spool.path, *(int(part) for part in self.uid.split(":")))
        spool.append("run", tool="ansible", run_id=ident, status="running", exit_code=None)

        def record(event_step, status, code, **scope):
            self.workspace.record(ident, event_step, status, code, **scope)
            spool.append("log", tool="ansible", run_id=ident, stream="stdout",
                         text=f"{code} · {event_step} · {status} · {ident} · {run['source_revision']}")

        step = "source"
        failure = None
        outcome = "deployment_succeeded"

        def checkpoint(event_step, status, code, **scope):
            nonlocal step
            step = event_step
            record(event_step, status, code, **scope)

        try:
            worktree = getattr(self, "worktree", False)
            if worktree:
                files = run.get("source_files")
                verified = (run["source_kind"] == "worktree" and isinstance(files, dict)
                            and digest(files) == run["source_revision"])
            else:
                verified = run["source_kind"] == "release" and run["source_revision"] == self.revision
            if not verified:
                raise Blocked("source_changed")
            with stack.reserve(wait=12), TemporaryDirectory(prefix="albatross-deploy-") as temporary:
                root = Path(temporary)
                with self.prepare(run, stack, root, checkpoint) as (state, targets, db, stopped):
                    patroni = any(role == "db_standby" for _, role in targets.values())
                    checkpoint("deployment", "running", "service_check")
                    observed, installed, first_start = self.inspect_services(run, stack, root, targets, db, stopped)
                    if run["action"] == "stop":
                        if observed in {"stopped", "not_deployed"}:
                            outcome = "already_stopped"
                            service_state = observed
                        else:
                            running_roles = {role for node, (_, role) in targets.items() if node not in stopped}
                            self.stop(run, stack, root, db, checkpoint, patroni=patroni, running_roles=running_roles)
                            service_state = "stopped"
                    else:
                        if observed == "running":
                            self.verify_services(run, stack, root, db, checkpoint, patroni=patroni)
                            outcome = "already_running"
                        else:
                            if self.ensure_vault(run, stack, first_start=first_start):
                                checkpoint("deployment", "running", "vault_generated")
                            checkpoint("deployment", "running", "playbook_started")
                            with self.prepare_release(root):
                                self.start(
                                    run, stack, root, targets, db, checkpoint,
                                    installed=installed and not worktree, rolling_update=not first_start,
                                )
                        service_state = "running"
                    if stack.state() != state:
                        raise Blocked("terraform_state_changed")
                self.workspace.observe(stack.id, hashlib.sha256(state).hexdigest(), run["vpc_id"],
                                       service_state, "ec2_stopped" if stopped else "services_observed")
                record("deployment", "succeeded", outcome, finished="succeeded")
                if outcome != "deployment_succeeded":
                    display = "이미 가동 중 · 서비스 변경 없음" if outcome == "already_running" else "이미 중지됨 · 변경 없음"
                    spool.append("log", tool="ansible", run_id=ident, stream="stdout", text=display)
        except Blocked as exc:
            step = exc.step or step
            failure = str(exc)
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
            failure = f"{step}_unavailable"
        if failure:
            record(step, "failed", failure, finished="failed")
        spool.append("run", tool="ansible", run_id=ident, status="failed" if failure else "succeeded",
                     exit_code=1 if failure else 0)

    def observe(self, stack):
        run = {"run_id": str(uuid4())}
        try:
            with stack.reserve():
                state = stack.state()
        except (Blocked, OSError, ValueError):
            return
        code = "services_observed"
        try:
            vpc_id = stack.config.get("vpc_id")
            if vpc_id:
                _, _, run["vpc_id"], _ = stack.outputs()
            if not stack.live_nodes(vpc=vpc_id):
                service_state, code = "absent", "no_workload_targets"
            else:
                with TemporaryDirectory(prefix="albatross-observe-") as temporary:
                    root = Path(temporary)
                    with self.prepare(run, stack, root, lambda *args, **kwargs: None) as (_, targets, db, stopped):
                        service_state, _, _ = self.inspect_services(run, stack, root, targets, db, stopped)
                        if stopped:
                            code = "ec2_stopped"
        except Blocked as exc:
            service_state, code = "unknown", str(exc)
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
            service_state, code = "unknown", "observation_failed"
        try:
            with stack.reserve():
                if stack.state() == state and not self.workspace.active(stack.id):
                    self.workspace.observe(stack.id, hashlib.sha256(state).hexdigest(), run.get("vpc_id"),
                                           service_state, code)
        except (Blocked, OSError, ValueError):
            return


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    config = json.loads(args.config.read_bytes())
    state = Path(config["workspace_state"])
    os.chown(state, *(int(part) for part in config["container_uid"].split(":")))
    state.chmod(0o2770)
    with (state / "worker.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        worker = Worker(config)
        worker.remove_abandoned_containers()
        worker.workspace.interrupted()
        stopped = False

        def stop(_signum, _frame):
            nonlocal stopped
            stopped = True

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        with ThreadPoolExecutor(max_workers=max(4, len(worker.stacks))) as pool:
            jobs = {}
            observing = set()
            next_observation = dict.fromkeys(worker.stacks, 0)
            next_refresh = 0
            while not stopped:
                if time.monotonic() >= next_refresh:
                    worker.refresh_stacks(jobs)
                    next_refresh = time.monotonic() + 5
                for name in jobs.keys() - worker.stacks.keys():
                    if jobs[name].done():
                        jobs.pop(name).result()
                        observing.discard(name)
                        next_observation.pop(name, None)
                for name, stack in worker.stacks.items():
                    job = jobs.get(name)
                    if job and not job.done():
                        continue
                    if job:
                        job.result()
                        jobs.pop(name)
                        if name in observing:
                            observing.remove(name)
                            next_observation[name] = time.monotonic() + 30
                    if run := worker.workspace.claim_deployment(name):
                        jobs[name] = pool.submit(worker.deploy, run)
                        next_observation[name] = 0
                    elif time.monotonic() >= next_observation.get(name, 0):
                        jobs[name] = pool.submit(worker.observe, stack)
                        observing.add(name)
                time.sleep(0.4)



if __name__ == "__main__":
    main()
