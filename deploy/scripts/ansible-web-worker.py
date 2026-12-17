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
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager, nullcontext
from datetime import datetime
from functools import partial
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.parse import urlsplit
from uuid import uuid4

from app.ansible_workflow import (
    BACKUP_REASONS, DELIVERY_SECONDS, INSTANCE_ID, ROLE_ACTION, MISSING_OBJECT, STOP_BACKUP_STEP, TEAM_VERSION,
    BackupError, BackupSkipped,
    DeploymentStore, WorkflowError, action_allowed, aws_backup_error, backups_disabled, create_backup, digest,
    ec2_checks_ok, last_stop_backup, manual_start_allowed, pinned_source, registered_backup_bucket, scoped_instance,
    shown_backup,
)
from app.deployment_console import ConsoleSpool, DashboardConsole, relay_command, spool_path
from app.stack_state import WORKER_INDEX, read_state, web_rows, web_state_root, web_state_scope

SCRIPTS = Path(__file__).resolve().parent
SERVICE_STEPS = ("postgresql", "fastapi", "nginx")
SERVICE_TARGETS = {"postgresql": ("db:db_restore", 5432), "fastapi": ("api", 8000), "nginx": ("web", 80)}
CALLBACK_STEPS = ("preflight", "prepare_hosts", "telegraf", "scap", *SERVICE_STEPS, "initial_backup")
SERVICE_OPERATION_TIMEOUT = 8 * 60
APP_PLAYBOOK = "/opt/albatross/image-deploy/delivery/deploy.yml"
# 서비스 중지 전 DB 백업에 따로 주는 시간. 위의 작업 시간에서 빼지 않는다.
STOP_BACKUP_TIMEOUT = 5 * 60
DB_ROLES = {"db", "db_standby"}
AWS_ERROR = re.compile(r"An error occurred \(([\w.]+)\)")
WORKLOAD_PREPARATION = "prepare-example-workloads.yml"
OBSERVATION_PLAYBOOK_TIMEOUT = 150


def service_hosts(unit, patroni):
    return "db:db_standby" if unit == "postgresql" and patroni else SERVICE_TARGETS[unit][0]


class Blocked(RuntimeError):
    def __init__(self, code, step=None):
        super().__init__(code)
        self.step = step


def remaining_playbook_time(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise Blocked("ansible_timeout")
    return remaining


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
        if self.config.get("management_transport") != "ssm":
            raise ValueError("Ansible requires SSM management transport")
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
        vpc = values.get("vpc_id")
        if scope.get("AWS_REGION") != self.region or scope.get("MGMT_AWS_PROJECT") != self.project:
            raise Blocked("terraform_scope")
        if not isinstance(vpc, str) or not re.fullmatch(r"vpc-[a-f0-9]{8,17}", vpc):
            raise Blocked("terraform_outputs_missing")
        if self.config.get("vpc_id") and vpc != self.config["vpc_id"]:
            raise Blocked("terraform_scope")
        vpcs = self.aws("ec2", "describe-vpcs", "--vpc-ids", vpc).get("Vpcs", [])
        if (len(vpcs) != 1 or vpcs[0].get("VpcId") != vpc or vpcs[0].get("CidrBlock") != str(self.network)
                or not self.tagged(vpcs[0]) or (self.config.get("vpc_owner") and
                                               self.config["vpc_owner"] != vpcs[0].get("OwnerId"))):
            raise Blocked("terraform_scope")
        # Keep the output shape for independently installed SSM and release helpers.
        return state, outputs, vpc, None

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

    def inventory(self, outputs, vpc, root, *, action="observe", only=None):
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
        if only is None:
            stopped = self.stopped_targets(targets, vpc)
        else:
            if only not in targets:
                raise Blocked("target_unregistered")
            targets = {only: targets[only]}
            stopped = set()
            for group in groups.values():
                group["hosts"] = {ident: host for ident, host in group["hosts"].items() if ident == only}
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

    @contextmanager
    def connections(self, _vpc, targets, root):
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


class BackupAws:
    """공통 백업 절차가 쓰는 AWS 요청을 호스트의 AWS CLI로 보낸다. 호스트 Python에는 boto3가 없다."""

    def __init__(self, stack):
        self.stack = stack

    def call(self, *arguments, missing=()):
        """표준 출력을 반환한다. missing에 있는 AWS 오류는 대상이 없는 것으로 보고 None을 반환한다."""
        try:
            done = subprocess.run(
                self.stack.as_controller("aws", *arguments, "--region", self.stack.region, "--output", "json",
                                         "--no-cli-pager", "--no-cli-auto-prompt",
                                         "--cli-connect-timeout", "5", "--cli-read-timeout", "10"),
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=45, check=False,
            )
        except (OSError, subprocess.SubprocessError):
            raise BackupError("backup_aws_unavailable") from None
        if done.returncode == 0:
            return done.stdout
        found = AWS_ERROR.search(done.stderr.decode(errors="replace"))
        code = found[1] if found else None
        if code in missing:
            return None
        raise BackupError(aws_backup_error(code))

    def instances(self, nodes):
        found = json.loads(self.call("ec2", "describe-instances", "--instance-ids", *nodes))
        return {node["InstanceId"]: (node["State"]["Name"], node.get("LaunchTime"))
                for group in found["Reservations"] for node in group["Instances"]}

    def online(self, nodes):
        listed = json.loads(self.call("ssm", "describe-instance-information",
                                      "--filters", "Key=InstanceIds,Values=" + ",".join(nodes)))
        return {node["InstanceId"] for node in listed["InstanceInformationList"] if node.get("PingStatus") == "Online"}

    def send(self, nodes, script, seconds):
        return json.loads(self.call(
            "ssm", "send-command", "--instance-ids", *nodes, "--document-name", "AWS-RunShellScript",
            "--timeout-seconds", str(DELIVERY_SECONDS), "--comment", "Albatross stop backup",
            "--parameters", json.dumps({"commands": [script], "executionTimeout": [str(seconds)]}),
        ))["Command"]["CommandId"]

    def reply(self, command_id, node):
        found = self.call("ssm", "get-command-invocation", "--command-id", command_id, "--instance-id", node,
                          missing={"InvocationDoesNotExist"})
        return None if found is None else json.loads(found)

    def bucket_exists(self, bucket):
        owner = json.loads(self.call("sts", "get-caller-identity"))["Account"]
        return self.call("s3api", "head-bucket", "--bucket", bucket, "--expected-bucket-owner", owner,
                         missing=MISSING_OBJECT) is not None

    def stored_backup(self, bucket, identity):
        manifest = self.call("s3", "cp", f"s3://{bucket}/backups/{identity}/manifest.json", "-", missing=MISSING_OBJECT)
        dump = self.call("s3api", "head-object", "--bucket", bucket, "--key", f"backups/{identity}/data.dump",
                         missing=MISSING_OBJECT)
        if manifest is None or dump is None or len(manifest) > 16_384:
            raise BackupError("backup_unverified")
        return json.loads(manifest), json.loads(dump)["ContentLength"]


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
                if stack.network.overlaps(other.network) or stack.project == other.project:
                    raise ValueError("Ansible stack scopes overlap")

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
            "execution_lock": str(run_dir / "execution.lock"), "management_transport": "ssm",
            "distribution": distribution, "release": release, "ssh_key": str(self.ops / "ssh/team-terraform"),
            "vault": str(credentials / vault_name), "vault_password": str(credentials / password_name),
            "vault_generate": generate,
            "aws_home": str(aws), "aws_config": str(aws / "config"),
            "aws_credentials": str(aws / "credentials"), "aws_profile": automatic["aws_profile"],
        }

    def observe_console_release(self):
        # team-compose replaces this marker only after the candidate passes its health and image checks.
        releases = self.ops / "releases"
        active = releases / "active-compose.json"
        try:
            stat = active.stat()
            key = (stat.st_ino, stat.st_mtime_ns)
            if key == getattr(self, "_release_marker", None):
                return
            if not active.is_file() or active.is_symlink() or stat.st_size > 65536:
                return
            version = json.loads(active.read_bytes())["version"]
            if not TEAM_VERSION.fullmatch(version):
                return
            path = releases / version / "release.json"
            if not path.is_file() or path.resolve() != path or path.stat().st_size > 16384:
                return
            manifest = json.loads(path.read_bytes())
            if active.stat().st_ino != stat.st_ino:
                return
            self.workspace.record_console_release(version, manifest)
            self._release_marker = key
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
            # Missing or incompatible metadata must not stop deployment or recovery.
            return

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
            "api_uv_binary": "/assets/uv",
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
            return False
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
        return True

    def exec_playbook(self, run, stack, root, dispatch, tag=None, on_tick=None, variables=None, cluster_bundle=None):
        snapshot = root / "source"
        probes = root / "probes" if (root / "probes").is_dir() else snapshot
        deployment = dispatch == "deploy.yml"
        bootstrap = dispatch == "deploy-patroni-bootstrap.yml"
        preparation = dispatch == WORKLOAD_PREPARATION
        backup = dispatch == "backup-db.yml"
        needs_assets = deployment or preparation
        verification = dispatch == "/trusted/verify.yml"
        needs_vault = needs_assets or backup or bootstrap or (verification and tag != "identity")
        inventory = root / "db-ha" / "inventory.json" if bootstrap else root / "deployment.json"
        known_hosts = root / "db-ha" / "known-hosts" if bootstrap else root / "known-hosts"
        if verification and tag != "identity" and (root / "active-db.json").exists():
            inventory = root / "active-db.json"
        mounts = [
            (inventory, "/runtime/deployment.json"), (known_hosts, "/runtime/known-hosts"),
            (stack.config["ssh_key"], "/credentials/ssh"), (root / "progress", "/runtime/progress", True),
        ]
        if dispatch == APP_PLAYBOOK:
            mounts.append((root / "delivery.json", "/runtime/delivery.json"))
        else:
            mounts.extend([
                (probes / "callback_plugins", "/trusted/callback_plugins"),
                (probes / "verify-example-deployment.yml", "/trusted/verify.yml"),
                (SCRIPTS / "example-service-lifecycle.yml", "/trusted/lifecycle.yml"),
            ])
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
        if needs_assets:
            artifacts = Path(self.config["artifacts"])
            if (override_uv := artifacts / "uv").is_file():
                uv_binary = "/assets/uv"
                mounts.append((override_uv, uv_binary))
            if not self.config.get("github_releases") and not (root / "github.sock").is_socket():
                web, api = Path(self.config["web_build"]), Path(self.config["api_source"])
                if not (web / "index.html").is_file() or not (api / "uv.lock").is_file():
                    raise Blocked("artifacts_missing")
                mounts.extend(((web, "/assets/web"), (api, "/assets/api")))
        release_socket = root / "github.sock"
        if needs_assets and release_socket.is_socket():
            mounts.append((release_socket, "/runtime/github.sock"))
        publish = run.get("publish_console")
        if publish and (preparation or backup or verification and tag):
            # Concurrent playbooks must redact each process's output independently.
            spool = ConsoleSpool(spool_path(self.console, stack.id))
            publish = DashboardConsole(spool, run["run_id"], tool="ansible").publish
        env = {"PYTHONUNBUFFERED": "1"} if publish else {}
        if deployment:
            env.update({
                "ANSIBLE_CALLBACK_PLUGINS": "/trusted/callback_plugins", "ANSIBLE_CALLBACKS_ENABLED": "albatross_progress",
                "ALBATROSS_PROGRESS_DIR": "/runtime/progress", "ALBATROSS_PROGRESS_RUN_ID": run["run_id"],
                "ALBATROSS_PROGRESS_VPC_ID": run["vpc_id"], "ALBATROSS_PROGRESS_INVENTORY_SET": stack.project,
                "ALBATROSS_PROGRESS_WORKLOADS_PREPARED": "1" if (variables or {}).get("albatross_workloads_prepared") else "0",
            })
        extra = {
            "api_source_dir": "/assets/api", "web_build_dir": "/assets/web",
            "api_uv_binary": uv_binary,
            "albatross_expected_distribution": stack.config["distribution"],
            "albatross_expected_release": stack.config["release"],
            **(variables or {}),
        }
        if needs_assets and release_socket.is_socket():
            extra["github_release_socket"] = "/runtime/github.sock"
        arguments = [
            "-i", "/runtime/deployment.json", dispatch, *vault_args, "-e", json.dumps(extra),
        ]
        if needs_assets:
            local_inventory = root / (f"controller-inventory-{tag}.json" if preparation else "controller-inventory.json")
            local_inventory.write_text(json.dumps({"all": {"hosts": {"localhost": {
                "ansible_connection": "local", "ansible_remote_tmp": "/tmp/ansible-local-task",
                "ansible_python_interpreter": "{{ ansible_playbook_python }}",
            }}}}), encoding="utf-8")
            local_inventory.chmod(0o644)
            mounts.append((local_inventory, "/runtime/controller-inventory.json"))
            arguments[:0] = ["-i", "/runtime/controller-inventory.json"]
        if tag:
            arguments.extend(("--tags", tag))
        if publish:
            arguments.insert(0, "-v")
        name = f"albatross-ansible-deploy-{run['run_id']}"
        if preparation:
            name += f"-prepare-{tag}"
        elif backup:
            name += "-initial-backup"
        elif verification and tag:
            name += f"-{tag}"
        launch = self.container(name, "host", snapshot, env, mounts, "ansible-playbook", arguments)
        log_dir = Path(self.config["workspace_state"]) / "playbook-logs"
        log_dir.mkdir(mode=0o700, exist_ok=True)
        deadline = run.get("deadline")
        if deadline is None:
            deadline = time.monotonic() + OBSERVATION_PLAYBOOK_TIMEOUT
        remaining_playbook_time(deadline)

        def wait_for_playbook(process):
            while process.poll() is None:
                if on_tick:
                    on_tick()
                remaining = remaining_playbook_time(deadline)
                try:
                    process.wait(timeout=min(1, remaining))
                except subprocess.TimeoutExpired:
                    continue
            if on_tick:
                on_tick()
            return process.returncode

        with NamedTemporaryFile(
            dir=log_dir, prefix=f"{run['run_id']}-", suffix=".log", buffering=0, delete=False,
        ) as log:
            log.write(f"playbook={dispatch}\n".encode())
            exit_code = "unavailable"
            try:
                exit_code = relay_command(launch, publish, wait=wait_for_playbook, stdin=subprocess.DEVNULL,
                                          output={"stdout": log, "stderr": log})
                return exit_code
            finally:
                try:
                    self.remove_container(name)
                finally:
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
        state, outputs, vpc, _ = stack.outputs()
        run["vpc_id"] = vpc
        if run.get("state_digest") and hashlib.sha256(state).hexdigest() != run["state_digest"]:
            raise Blocked("terraform_state_changed")
        record("terraform", "succeeded", "terraform_verified", vpc=vpc)

        record("inventory", "running", "inventory_check")
        action = run.get("action", "observe")
        targets, stopped = stack.inventory(outputs, vpc, root, action=action)
        running = {node: target for node, target in targets.items() if node not in stopped}
        if running:
            record("transport", "running", "ssm_check")
        connections = stack.connections(vpc, running, root) if running else nullcontext({})
        with connections as ports:
            inventory_file = root / "deployment.json"
            inventory = json.loads(inventory_file.read_bytes())
            groups = inventory["all"]["children"]
            if running:
                for group in groups.values():
                    for ident, host in group["hosts"].items():
                        host["ansible_port"] = ports[ident]
                        host["ansible_ssh_common_args"] += " -o HostName=127.0.0.1"
                inventory_file.write_text(json.dumps(inventory), encoding="utf-8")
                record("transport", "succeeded", "ssm_transport_verified")
            if stack.state() != state:
                raise Blocked("terraform_state_changed")
            if running:
                record("inventory", "succeeded", "ssm_ssh_verified")
                record("ssh", "running", "ssh_check")
                if not Path(stack.config["ssh_key"]).is_file():
                    raise Blocked("credentials_missing")
                if action == "start":
                    hosts = self.inspection_targets(targets, stopped)
                    self.observe_lifecycle(run, stack, root, hosts, verify_identity=True)
                    run["lifecycle_observed"] = True
                elif self.exec_playbook(run, stack, root, "/trusted/verify.yml", tag="identity") != 0:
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

    @staticmethod
    def inspection_targets(targets, stopped):
        patroni = any(role == "db_standby" for _, role in targets.values())
        hosts = {}
        for unit in SERVICE_STEPS:
            roles = set(service_hosts(unit, patroni).split(":"))
            observed_unit = "patroni" if patroni and unit == "postgresql" else unit
            hosts.update({
                node: {"unit": observed_unit, "port": SERVICE_TARGETS[unit][1]}
                for node, (_, role) in targets.items() if role in roles and node not in stopped
            })
        return hosts

    def observe_lifecycle(self, run, stack, root, hosts, *, verify_identity=False):
        if self.exec_playbook(
            run, stack, root, "/trusted/lifecycle.yml", variables={
                "lifecycle_hosts": "all" if verify_identity else list(hosts),
                "lifecycle_targets": hosts,
                "lifecycle_action": "observe",
                **({"lifecycle_verify_identity": True} if verify_identity else {}),
            },
        ) != 0:
            raise Blocked("ssh_or_os_unverified" if verify_identity else "observe_verification_failed")

    def inspect_services(self, run, stack, root, targets, db, stopped):
        hosts = self.inspection_targets(targets, stopped)
        if hosts and not run.get("lifecycle_observed"):
            self.observe_lifecycle(run, stack, root, hosts)

        required = []
        observed = []
        workload_units = []
        for node, host in hosts.items():
            unit = host["unit"]
            snapshot = json.loads((root / "progress" / f"{unit}-{node}.json").read_bytes())
            observed.append(snapshot)
            if unit != "patroni":
                workload_units.append(snapshot)
            if unit != "postgresql" or node == db:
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

    def prepare_first_start(self, run, stack, root, targets, record):
        def prepare(role, step):
            if self.exec_playbook(
                run, stack, root, WORKLOAD_PREPARATION, tag=role,
                variables={"albatross_prepare_role": role, "albatross_workload_staging": True,
                           "albatross_ssh_verified": True},
            ) != 0:
                raise Blocked("playbook_failed", step)

        record("prepare_hosts", "running", "ansible_running")
        with ThreadPoolExecutor(max_workers=3) as workers:
            api = workers.submit(prepare, "api", "fastapi")
            web = workers.submit(prepare, "web", "nginx")

            def check_monitoring():
                web.result()
                prepare("metrics", "telegraf")

            monitoring = workers.submit(check_monitoring)
            bootstrapped = self.bootstrap_patroni(run, stack, root, targets, record)
            api.result()
            monitoring.result()
        record("prepare_hosts", "succeeded", "ansible_succeeded")
        record("telegraf", "succeeded", "ansible_succeeded")
        return bootstrapped

    def backup_deployment(self, run, stack, root):
        try:
            if self.exec_playbook(run, stack, root, "backup-db.yml") != 0:
                raise Blocked("playbook_failed")
        except Blocked as exc:
            raise Blocked(str(exc), "initial_backup") from exc
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
            raise Blocked("initial_backup_unavailable", "initial_backup") from exc

    def retry_initial_backup(self, run, stack, root, record):
        retry_of = run.get("retry_of")
        if not retry_of:
            return
        previous = self.workspace.deployments(stack.id, retry_of)
        if previous["vpc_id"] != run["vpc_id"]:
            return
        backups = [event["status"] for event in previous["events"] if event["step"] == "initial_backup"]
        if backups and backups[-1] in {"running", "failed"}:
            record("initial_backup", "running", "ansible_running")
            self.backup_deployment(run, stack, root)
            record("initial_backup", "succeeded", "ansible_succeeded")

    def prepare_postgres_activity(self, run, stack, root):
        # 이전 배포본은 수집기가 없다. 지원하는 스냅샷에서만 DB 기동 전에 설정을 배치한다.
        playbook = "prepare-postgres-activity.yml"
        if not (root / "source" / playbook).is_file():
            return False
        # 수집 전용 플레이북의 실패만 경고한다. 서비스 가동과 실제 응답 검증은 계속 수행한다.
        if self.exec_playbook(run, stack, root, playbook) != 0:
            if publish := run.get("publish_console"):
                publish("stderr", "PostgreSQL 로그 수집 준비 실패 · 서비스 가동과 검증은 계속합니다.")
        return True

    def start(self, run, stack, root, targets, db, record, *, installed, rolling_update=False):
        patroni = any(role == "db_standby" for _, role in targets.values())
        if installed:
            if self.exec_playbook(run, stack, root, "prepare-hosts.yml", tag="timezone") != 0:
                raise Blocked("playbook_failed", "prepare_hosts")
            if patroni:
                self.prepare_postgres_activity(run, stack, root)
            self.verify_services(run, stack, root, db, record, start=True, patroni=patroni)
            return
        if targets[db][1] != "db":
            raise Blocked("database_target_unavailable")

        activity_prepared = False
        cold_start = patroni and not rolling_update and (root / "source" / WORKLOAD_PREPARATION).is_file()
        if patroni:
            if cold_start:
                bootstrapped = self.prepare_first_start(run, stack, root, targets, record)
            else:
                bootstrapped = self.bootstrap_patroni(run, stack, root, targets, record)
            if bootstrapped:
                # 새 클러스터는 Patroni를 처음 시작하기 전에 이미 수집기를 준비했다.
                activity_prepared = True
            else:
                activity_prepared = self.prepare_postgres_activity(run, stack, root)
                self.service(run, stack, root, "postgresql", "start", db, patroni=True)

        variables = {"albatross_rolling_update": True} if rolling_update else {}
        if activity_prepared:
            variables["albatross_activity_prepared"] = True
        if cold_start:
            variables["albatross_workloads_prepared"] = True
        inventory = json.loads((root / "deployment.json").read_bytes()) if cold_start else {}
        separate_backup = bool(inventory.get("all", {}).get("vars", {}).get("backup_bucket"))
        if separate_backup:
            variables["albatross_run_initial_backup_separately"] = True

        vpc = run["vpc_id"]
        ident = run["run_id"]
        consumed = 0
        failed_step = None
        backup_job = None

        def deploy_and_verify(workers):
            nonlocal backup_job

            def begin_backup():
                record("initial_backup", "running", "ansible_running")
                return workers.submit(self.backup_deployment, run, stack, root)

            def follow_checkpoints():
                nonlocal consumed, failed_step, backup_job
                try:
                    callback = json.loads((root / "progress" / f"{ident}.json").read_bytes())
                except (OSError, ValueError):
                    return
                if callback.get("vpc_id") != vpc or callback.get("run_id") != ident:
                    return
                for event in callback.get("events", [])[consumed:]:
                    phase, status = event.get("step"), event.get("status")
                    if cold_start and phase in ("prepare_hosts", "telegraf"):
                        continue
                    if separate_backup and phase == "initial_backup":
                        continue
                    if phase in CALLBACK_STEPS and status in ("running", "succeeded", "failed", "skipped"):
                        if status == "failed" and failed_step is None:
                            failed_step = phase
                        record(phase, status, "ansible_" + status)
                    if separate_backup and backup_job is None and phase == "fastapi" and status == "succeeded":
                        backup_job = begin_backup()
                consumed = len(callback.get("events", []))

            if self.exec_playbook(
                run, stack, root, "deploy.yml", on_tick=follow_checkpoints, variables=variables or None,
            ) != 0:
                raise Blocked("playbook_failed", failed_step or "deployment")
            if separate_backup and backup_job is None:
                # Preserve the backup when Ansible succeeded without publishing live checkpoints.
                backup_job = begin_backup()
            self.verify_services(run, stack, root, db, record, patroni=patroni)

        if not separate_backup:
            deploy_and_verify(None)
            return

        with ThreadPoolExecutor(max_workers=1) as workers:
            failure = None
            try:
                deploy_and_verify(workers)
            except (Blocked, OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
                failure = exc
            if backup_job is not None:
                try:
                    backup_job.result()
                except Blocked as exc:
                    record("initial_backup", "failed", str(exc))
                    if failure is None:
                        failure = exc
                else:
                    record("initial_backup", "succeeded", "ansible_succeeded")
            if failure is not None:
                raise failure

    def verify_services(self, run, stack, root, db, record, *, start=False, patroni=False):
        def verify(unit):
            step = unit + "_verify"
            try:
                if self.exec_playbook(run, stack, root, "/trusted/verify.yml", tag=unit) != 0:
                    raise Blocked("service_verification_failed")
            except Blocked as exc:
                raise Blocked(str(exc), exc.step or step) from exc
            except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
                raise Blocked(f"{step}_unavailable", step) from exc

        # 기존 서비스의 기동과 DB 검증에는 순서가 필요하다.
        for unit in SERVICE_STEPS if start else SERVICE_STEPS[:1]:
            step = unit + "_verify"
            record(step, "running", "service_check")
            if start:
                self.service(run, stack, root, unit, "start", db, patroni=patroni)
            verify(unit)
            record(step, "succeeded", unit + "_verified")
        if start:
            return

        # FastAPI와 Nginx가 확인하는 노드가 달라 DB 확인 후 두 검증을 함께 실행한다.
        failures = []
        checks = SERVICE_STEPS[1:]
        with ThreadPoolExecutor(max_workers=len(checks)) as workers:
            jobs = {}
            for unit in checks:
                record(unit + "_verify", "running", "service_check")
                jobs[workers.submit(verify, unit)] = unit
            for job in as_completed(jobs):
                unit = jobs[job]
                step = unit + "_verify"
                try:
                    job.result()
                except Blocked as exc:
                    record(step, "failed", str(exc))
                    failures.append(exc)
                else:
                    record(step, "succeeded", unit + "_verified")
        if failures:
            raise failures[0]

    @staticmethod
    def record_stop_backup(run, record, status, code, saved=None):
        """중지 전 백업 결과를 실행 이벤트와 콘솔에 남긴다."""
        record(STOP_BACKUP_STEP, status, code, **({"backup": saved} if saved else {}))
        if not (publish := run.get("publish_console")):
            return
        if saved:
            created = datetime.fromisoformat(saved["backup_at"]) if saved["backup_at"] else None
            label = "앞선 중지의 DB 백업 유지" if code == "earlier_backup_kept" else "중지 전 DB 백업 확인"
            publish("stdout", f"{label} · {shown_backup(saved['backup_id'], created)}")
        elif status == "failed":
            publish("stderr", f"중지 전 백업 실패: {BACKUP_REASONS[code]}")
            publish("stderr", "이 상태로는 인프라 삭제가 막힙니다. 서비스 가동 후 다시 중지하세요.")

    def earlier_stop_backup(self, run, stack):
        """이어진 중지에서 앞서 확인한 백업. 확인한 시각을 유지해 그 뒤의 EC2 재시작을 삭제할 때 걸러낸다."""
        earlier = [item for item in self.workspace.deployments(stack.id) if item["run_id"] != run["run_id"]]
        found = last_stop_backup(earlier)
        return found and {"backup_id": found["backup_id"], "backup_at": found.get("backup_at"),
                          "verified_at": found.get("verified_at") or found["observed_at"]}

    def backup_before_stop(self, run, stack, targets, state, record, *, api_active):
        """FastAPI가 멈춘 뒤 Patroni DB를 S3에 백업한다. 실패해도 예외를 내지 않아 중지가 이어진다."""
        record(STOP_BACKUP_STEP, "running", "backup_running")
        publish = run.get("publish_console")
        started = time.monotonic()
        saved = None
        try:
            values = json.loads(state)
            if backups_disabled(values):
                raise BackupSkipped("backup_disabled")
            backup = create_backup(
                BackupAws(stack), stack.project, sorted(node for node, (_, role) in targets.items() if role in DB_ROLES),
                registered_backup_bucket(values, stack.project, stack.region), False,
                lambda text: publish and publish("stdout", text),
                limit=STOP_BACKUP_TIMEOUT - DELIVERY_SECONDS, clock=time.monotonic, pause=time.sleep,
            )
            saved = {"backup_id": backup.backup_id, "backup_at": backup.created_at and backup.created_at.isoformat()}
            status, code = "succeeded", "backup_verified"
        except BackupSkipped as reason:
            status, code = "skipped", str(reason)
        except BackupError as exc:
            status, code = "failed", exc.code
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            status, code = "failed", "backup_error"
        finally:
            run["deadline"] += time.monotonic() - started
        # FastAPI가 이미 멈춰 있었다면 앞선 중지 뒤로 앱이 쓴 데이터가 없다.
        if status == "failed" and not api_active and (earlier := self.earlier_stop_backup(run, stack)):
            if publish:
                publish("stderr", f"새 DB 백업 실패: {BACKUP_REASONS[code]}")
            status, code, saved = "succeeded", "earlier_backup_kept", earlier
        self.record_stop_backup(run, record, status, code, saved)

    def report_stopped_backup(self, run, stack, state, record):
        """이미 중지된 Patroni 스택에서는 앞선 중지의 백업이 남아 있는지만 알린다."""
        if backups_disabled(json.loads(state)):
            self.record_stop_backup(run, record, "skipped", "backup_disabled")
        elif earlier := self.earlier_stop_backup(run, stack):
            self.record_stop_backup(run, record, "succeeded", "earlier_backup_kept", earlier)
        else:
            self.record_stop_backup(run, record, "failed", "stop_backup_missing")

    @staticmethod
    def api_active(root):
        snapshots = [json.loads(path.read_bytes()) for path in (root / "progress").glob("fastapi-*.json")]
        return any(item["listening"] or item["unit"] not in {"inactive", "failed"} for item in snapshots)

    def stop(self, run, stack, root, db, record, *, patroni, running_roles, backup=None):
        for unit in reversed(SERVICE_STEPS):
            if unit == "postgresql" and backup:
                # 새 쓰기를 막은 뒤, DB를 멈추기 전에 백업한다.
                backup()
            step = unit + "_stop"
            if running_roles.isdisjoint(service_hosts(unit, patroni).split(":")):
                record(step, "skipped", "ec2_stopped")
                continue
            record(step, "running", "stop_check")
            self.service(run, stack, root, unit, "stop", db, patroni=patroni)
            record(step, "succeeded", "stop_verified")

    def deliver_app(self, run, stack, root, checkpoint):
        role = run["action"].removeprefix("update_")
        revision = run["source_revision"]
        if role not in ("web", "api") or not re.fullmatch("[a-f0-9]{40}", revision):
            raise Blocked("source_changed")
        checkpoint("terraform", "running", "terraform_check")
        state, outputs, vpc, _ = stack.outputs()
        if (run["vpc_id"] != vpc or hashlib.sha256(state).hexdigest() != run["state_digest"]
                or not stack.config.get("web_binding")):
            raise Blocked("terraform_state_changed")
        # Only open SSM and mount SSH for the selected service. No DB, Vault, or start play.
        targets, stopped = stack.inventory(outputs, vpc, root)
        selected = {node: pair for node, pair in targets.items() if pair[1] == role}
        if not selected or stopped.intersection(selected):
            raise Blocked("ec2_stopped")
        checkpoint("inventory", "succeeded", "inventory_verified")
        checkpoint("source", "running", "release_download")
        try:
            asset = self.releases.PrivateReleaseAssets({"public": True}).for_role(role, revision)
        except self.releases.ReleaseError as exc:
            raise Blocked(str(exc)) from None
        manifest = root / "delivery.json"
        manifest.write_text(json.dumps(asset), encoding="utf-8")
        manifest.chmod(0o400)
        os.chown(manifest, *(int(part) for part in self.uid.split(":")))
        materialize(root / "source", {})
        (root / "progress").mkdir()
        os.chown(root / "progress", *(int(part) for part in self.uid.split(":")))
        with stack.connections(vpc, selected, root) as ports:
            inventory = root / "deployment.json"
            hosts = json.loads(inventory.read_bytes())["all"]["children"][role]["hosts"]
            if set(hosts) != set(selected) or set(ports) != set(selected) or stack.state() != state:
                raise Blocked("inventory_mismatch")
            limited = {}
            for node, host in hosts.items():
                limited[node] = {key: host[key] for key in (
                    "ansible_host", "ansible_user", "ansible_private_key_file", "ansible_ssh_common_args")}
                # localhost의 local 연결을 위임 대상에 물려주지 않고 해당 EC2의 SSM 터널로 접속한다.
                limited[node]["ansible_connection"] = "ssh"
                limited[node]["ansible_port"] = ports[node]
                limited[node]["ansible_ssh_common_args"] += " -o HostName=127.0.0.1"
            inventory.write_text(json.dumps({"all": {"children": {role: {"hosts": limited}}}}), encoding="utf-8")
            checkpoint(role, "running", "release_install")
            result = self.exec_playbook(run, stack, root, APP_PLAYBOOK, variables={
                "delivery_id": run["run_id"], "delivery_role": role, "delivery_revision": revision, "delivery_hosts": sorted(limited),
                "delivery_os": {"Amazon": "Amazon Linux", "Ubuntu": "Ubuntu"}[stack.config["distribution"]],
            })
            if result:
                raise Blocked("release_failed")
            if stack.state() != state:
                raise Blocked("terraform_state_changed")
            checkpoint(role, "succeeded", "release_verified")

    def deploy(self, run):
        deadline = time.monotonic() + SERVICE_OPERATION_TIMEOUT
        ident = run["run_id"]
        stack = self.stacks[run["stack_id"]]
        spool = ConsoleSpool(spool_path(self.console, stack.id))
        new_spool = not spool.path.exists()
        spool.initialize()
        if new_spool:
            os.chown(spool.path, *(int(part) for part in self.uid.split(":")))
        console = DashboardConsole(spool, ident, tool="ansible")
        console.append("run", status="running", exit_code=None)
        run = {**run, "deadline": deadline, "publish_console": console.publish}

        def record(event_step, status, code, **scope):
            self.workspace.record(ident, event_step, status, code, **scope)
            console.append("log", stream="stderr" if status == "failed" else "stdout",
                           text=f"{code} · {event_step} · {status}")

        step = "source"
        failure = None
        outcome = "deployment_succeeded"

        def checkpoint(event_step, status, code, **scope):
            nonlocal step
            step = event_step
            if status == "running":
                remaining_playbook_time(run["deadline"])
            record(event_step, status, code, **scope)

        try:
            delivery = run["source_kind"] == "app"
            worktree = getattr(self, "worktree", False)
            if delivery:
                verified = run["action"] in ("update_web", "update_api")
            elif worktree:
                files = run.get("source_files")
                verified = (run["source_kind"] == "worktree" and isinstance(files, dict)
                            and digest(files) == run["source_revision"])
            else:
                verified = run["source_kind"] == "release" and run["source_revision"] == self.revision
            if not verified:
                raise Blocked("source_changed")
            if delivery:
                with stack.reserve(wait=12), TemporaryDirectory(prefix="albatross-app-") as temporary:
                    self.deliver_app(run, stack, Path(temporary), checkpoint)
                    record("deployment", "succeeded", "release_verified", finished="succeeded")
                spool.append("run", tool="ansible", run_id=ident, status="succeeded", exit_code=0)
                return
            if run["action"] not in ("start", "stop"):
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
                            if patroni and observed == "stopped":
                                self.report_stopped_backup(run, stack, state, checkpoint)
                        else:
                            running_roles = {role for node, (_, role) in targets.items() if node not in stopped}
                            backup = partial(
                                self.backup_before_stop, run, stack, targets, state, checkpoint,
                                api_active=self.api_active(root),
                            ) if patroni else None
                            self.stop(run, stack, root, db, checkpoint, patroni=patroni, running_roles=running_roles,
                                      backup=backup)
                            service_state = "stopped"
                    else:
                        if observed == "running":
                            self.verify_services(run, stack, root, db, checkpoint, patroni=patroni)
                            self.retry_initial_backup(run, stack, root, checkpoint)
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
                    remaining_playbook_time(run["deadline"])
                self.workspace.observe(stack.id, hashlib.sha256(state).hexdigest(), run["vpc_id"],
                                       service_state, "ec2_stopped" if stopped else "services_observed")
                recovery_nodes = []
                if stack.config.get("web_binding") and run["action"] == "start":
                    recovery_nodes = [node for node, (_, role) in targets.items() if role in {"web", "api"}]
                record("deployment", "succeeded", outcome, finished="succeeded", recovery_nodes=recovery_nodes)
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

    @staticmethod
    def recovery_instance(stack, run, private_ip):
        result = stack.aws("ec2", "describe-instances", "--instance-ids", run["instance_id"])
        scoped = scoped_instance(result, run["instance_id"], run["account"], run["vpc"], stack.project,
                                 private_ip=private_ip)
        if not scoped or scoped[1] != run["role"]:
            raise Blocked("target_unregistered")
        return scoped

    @staticmethod
    def wait_for_recovery(check, timeout, code):
        deadline = time.monotonic() + timeout
        while True:
            if check():
                return
            if time.monotonic() >= deadline:
                raise Blocked(code)
            time.sleep(4)

    def recover_ec2(self, stack, run, private_ip, record):
        state, _, tags = self.recovery_instance(stack, run, private_ip)
        if not manual_start_allowed(tags):
            raise Blocked("manual_start_disabled")
        instance_id = run["instance_id"]
        if state == "stopped":
            record("ec2_start_requested")
            stack.aws("ec2", "start-instances", "--instance-ids", instance_id)
        elif state not in {"pending", "running"}:
            raise Blocked("ec2_state_changing")
        record("ec2_checks_pending")
        self.wait_for_recovery(
            lambda: ec2_checks_ok(stack.aws("ec2", "describe-instance-status", "--instance-ids", instance_id), instance_id),
            240, "ec2_checks_timeout",
        )
        return "ec2_started" if state == "stopped" else "ec2_already_starting"

    @staticmethod
    def recovery_target_state(stack, target):
        result = stack.aws("elbv2", "describe-target-health", "--target-group-arn", target["arn"],
                           "--targets", f"Id={target['id']},Port={target['port']}")
        matches = [item["TargetHealth"] for item in result.get("TargetHealthDescriptions", [])
                   if item.get("Target", {}).get("Id") == target["id"]
                   and item.get("Target", {}).get("Port") == target["port"]]
        return matches[0].get("State") if len(matches) == 1 else None

    @classmethod
    def recovery_targets_healthy(cls, stack, targets):
        return bool(targets) and all(cls.recovery_target_state(stack, target) == "healthy" for target in targets)

    @classmethod
    def check_recovery_targets(cls, stack, run, private_ip, targets):
        # ELB may still return deregistered targets as unused or draining.
        for target in targets:
            if (target["id"] not in {run["instance_id"], private_ip}
                    or target["port"] != (80 if run["role"] == "web" else 8000)):
                raise Blocked("target_changed")
            state = cls.recovery_target_state(stack, target)
            if state not in {"healthy", "unhealthy"}:
                raise Blocked("target_changed")
            if run["trigger_kind"] == "automatic" and state != "unhealthy":
                raise Blocked("target_changed")

    @staticmethod
    def drill_peers(stack, run, outputs, groups):
        hosts = outputs["deployment_inventory"]["value"]["all"]["children"][run["role"]]["hosts"]
        peers = {value for ident, host in hosts.items() if ident != run["instance_id"]
                 for value in (ident, host["ansible_host"])}
        for group in groups:
            result = stack.aws("elbv2", "describe-target-health", "--target-group-arn", group["arn"])
            if not any(row["Target"]["Id"] in peers and row["Target"]["Port"] == group["port"]
                       and row["TargetHealth"]["State"] == "healthy"
                       for row in result["TargetHealthDescriptions"]):
                return False
        return True

    @staticmethod
    def db_context(stack, run, outputs, groups):
        children = outputs["deployment_inventory"]["value"]["all"]["children"]
        db = {node: host["ansible_host"] for kind in ("db", "db_standby")
              for node, host in children[kind]["hosts"].items()}
        if len(db) != 2 or run["instance_id"] not in db or len(groups) != 1:
            raise Blocked("target_changed")
        stack.patroni_members(run["vpc"], db)
        other = next(node for node in db if node != run["instance_id"])
        peer = stack.aws("ec2", "describe-instances", "--instance-ids", other)
        scoped = scoped_instance(peer, other, run["account"], run["vpc"], stack.project, private_ip=db[other])
        if not scoped or scoped[:2] != ("running", "db" if run["role"] == "db_standby" else "db_standby"):
            raise Blocked("db_not_ready")
        if run["trigger_kind"] == "drill":
            group = groups[0]
            if ({group["id"], group["peer"]} != set(db) or
                    not Worker.db_writer_ok(stack, group)):
                raise Blocked("db_not_ready")
            leader = db[group["id"]]
        else:
            leader = db[other]
        return {"db_peer": db[other], "db_leader": leader}

    @staticmethod
    def db_writer_ok(stack, group):
        rows = stack.aws("elbv2", "describe-target-health", "--target-group-arn", group["arn"])
        health = {row["Target"]["Id"]: row["TargetHealth"]["State"]
                  for row in rows["TargetHealthDescriptions"] if row["Target"]["Port"] == 5432}
        return health == {group["id"]: "healthy", group["peer"]: "unhealthy"}

    def run_drill(self, stack, run, root, outputs, groups, db=None):
        rid = run["run_id"]
        settings = json.loads(run["settings"])
        fault = run["kind"] == "fault"
        policy = self.workspace.recovery_policy(stack.id, run["vpc"], run["instance_id"])
        if (policy["revision"] != settings["revision"] or (not fault and not policy["maintenance"])
                or settings["role"] != run["role"] or settings["kind"] != run["kind"]):
            raise Blocked("auto_policy_changed")
        if not db and (not self.recovery_targets_healthy(stack, groups) or not self.drill_peers(stack, run, outputs, groups)):
            raise Blocked("drill_not_ready")

        def invoke(op):
            report = root / "progress" / "drill-result.json"
            report.unlink(missing_ok=True)
            result = self.exec_playbook(run, stack, root, "/trusted/lifecycle.yml", tag="drill", variables={
                "lifecycle_hosts": "all", "lifecycle_action": "drill", "recovery_role": run["role"],
                "recovery_instance": run["instance_id"], "drill_id": rid, "drill_op": op,
                **(db or {}), "drill_cpu": settings["cpu"], "drill_memory": settings["memory"], "drill_seconds": settings["seconds"],
            })
            if result or not report.is_file():
                raise Blocked("service_result_unknown")
            return json.loads(report.read_bytes())

        save = partial(self.workspace.drill_result, rid)
        cancelled = partial(self.workspace.drill_cancelled, rid)
        if fault:
            sample = invoke("fault")
            datetime.fromisoformat(sample["at"])
            save("service_down", "waiting", sample, sample["at"])
            return
        if cancelled():
            save("cancelled", "stopped")
            return

        def measure(op):
            sample = invoke(op)
            sample["alb"] = self.db_writer_ok(stack, groups[0]) if db else self.recovery_targets_healthy(stack, groups)
            return sample

        def incident(sample):
            return sample["at"] if not sample["service"] or not sample["alb"] or sample["phase"] == "service_failed" else None

        result = "safety"
        baseline = None
        deadline = time.monotonic() + settings["seconds"] + 20
        try:
            baseline = invoke("start")
            baseline["alb"] = True
            if baseline["phase"] == "refused":
                save("insufficient_headroom", "failed")
                return
            save("started", sample=baseline)
            while time.monotonic() < deadline:
                if cancelled():
                    result = "cancelled"
                    break
                sample = measure("poll")
                save("sampling", sample=sample, incident=incident(sample))
                if (incident(sample) or sample["phase"] in ("safety", "service_failed")
                        or sample["cpu"] >= 95 or sample["memory"] >= 82
                        or (not db and not self.drill_peers(stack, run, outputs, groups))):
                    break
                if sample["phase"] == "finished":
                    result = "finished"
                    break
                for _ in range(6):
                    if cancelled():
                        break
                    time.sleep(.4)
        finally:
            # Stop the bounded unit even if a poll or the ALB lookup failed.
            if baseline is None or baseline.get("phase") != "refused":
                final = measure("stop")

        normalized = False
        for attempt in range(4):
            if attempt:
                time.sleep(3)
                final = measure("verify")
            save("checking", sample=final, incident=incident(final))
            if (final["phase"] == "stopped" and not incident(final)
                    and final["memory"] <= min(75, baseline["memory"] + 6)
                    and final["cpu"] <= min(85, baseline["cpu"] + 15)):
                normalized = True
                break
        status = {"finished": "completed", "cancelled": "stopped", "safety": "safety"}[result]
        if not normalized:
            status = "waiting" if incident(final) else "verification_required"
        save(result if normalized else "not_normalized", status)

    def recover_service(self, stack, run, outputs, private_ip, record):
        instance_id, vpc, role = run["instance_id"], run["vpc"], run["role"]
        if self.recovery_instance(stack, run, private_ip)[0] != "running":
            raise Blocked("ec2_state_changing")
        target_groups = json.loads(run["targets"])
        if not target_groups:
            raise Blocked("target_health_unavailable")
        if not Path(stack.config["ssh_key"]).is_file():
            raise Blocked("credentials_missing")
        try:
            probes = self.probes if self.worktree else pinned_source(self.source, self.revision)
        except WorkflowError as exc:
            raise Blocked(exc.code) from None
        record("connecting")
        with TemporaryDirectory(prefix="albatross-recovery-") as temporary:
            root = Path(temporary)
            materialize(root / "probes", probes)
            (root / "source").mkdir()
            progress = root / "progress"
            progress.mkdir()
            os.chown(progress, *(int(part) for part in self.uid.split(":")))
            targets, _ = stack.inventory(outputs, vpc, root, action="recover", only=instance_id)
            if targets[instance_id] != (private_ip, role):
                raise Blocked("target_unregistered")
            with stack.connections(vpc, targets, root) as ports:
                if ports:
                    path = root / "deployment.json"
                    inventory = json.loads(path.read_bytes())
                    host = inventory["all"]["children"][role]["hosts"][instance_id]
                    host["ansible_port"] = ports[instance_id]
                    host["ansible_ssh_common_args"] += " -o HostName=127.0.0.1"
                    path.write_text(json.dumps(inventory), encoding="utf-8")
                if self.exec_playbook(run, stack, root, "/trusted/verify.yml", tag="identity") != 0:
                    raise Blocked("ssh_or_os_unverified")
                if (hashlib.sha256(stack.state()).hexdigest() != run["state_digest"]
                        or self.recovery_instance(stack, run, private_ip)[0] != "running"):
                    raise Blocked("target_changed")
                if not ec2_checks_ok(stack.aws("ec2", "describe-instance-status", "--instance-ids", instance_id), instance_id):
                    raise Blocked("ec2_checks_unhealthy")
                db = None
                if role in ("db", "db_standby"):
                    db = self.db_context(stack, run, outputs, target_groups)
                else:
                    self.check_recovery_targets(stack, run, private_ip, target_groups)
                if run["trigger_kind"] == "drill":
                    record("service_check")
                    return self.run_drill(stack, run, root, outputs, target_groups, db)
                if db:
                    record("patroni_check")
                    result = self.exec_playbook(run, stack, root, "/trusted/lifecycle.yml", tag="drill", variables={
                        "lifecycle_hosts": "all", "lifecycle_action": "drill", "recovery_role": role,
                        "recovery_instance": instance_id, "drill_id": run["run_id"], "drill_op": "join",
                        "drill_cpu": 0, "drill_memory": 0, "drill_seconds": 0, **db,
                    })
                    report = progress / "drill-result.json"
                    if result or not report.is_file():
                        raise Blocked("service_result_unknown")
                    outcome = json.loads(report.read_bytes()).get("code")
                    if outcome not in ("already_healthy", "service_recovered"):
                        raise Blocked("service_result_unknown")
                    return outcome
                record("service_check")
                result = self.exec_playbook(run, stack, root, "/trusted/lifecycle.yml", tag="recovery", variables={
                    "lifecycle_hosts": "all", "lifecycle_action": "recover",
                    "recovery_role": role, "recovery_instance": instance_id,
                    "recovery_automatic": run["trigger_kind"] == "automatic",
                })
                report = progress / "recovery-result.json"
                if not report.is_file():
                    raise Blocked("service_result_unknown")
                outcome = json.loads(report.read_bytes())["code"]
                if result != 0 or outcome not in {"already_healthy", "service_recovered"}:
                    raise Blocked(outcome if outcome in {
                        "unit_unavailable", "service_state_changing", "nginx_config_invalid", "database_not_ready",
                        "service_http_failed", "service_command_failed",
                    } else "service_result_unknown")
        record("target_health_pending")
        self.wait_for_recovery(
            lambda: self.recovery_targets_healthy(stack, target_groups), 120, "target_health_timeout",
        )
        return outcome

    def recover(self, run):
        stack = self.stacks[run["stack"]]
        run_id = run["run_id"]
        stage = "preflight"
        drill = "kind" in run
        if drill:
            run = dict(run, action=ROLE_ACTION.get(run["role"]), trigger_kind="drill")
        update = self.workspace.drill_result if drill else self.workspace.record_recovery

        def record(code):
            nonlocal stage
            update(run_id, code)
            stage = code

        try:
            if drill and run["role"] not in ROLE_ACTION:
                raise Blocked("target_unregistered")
            if not INSTANCE_ID.fullmatch(run["instance_id"]) or not action_allowed(run["role"], run["action"]):
                raise Blocked("target_unregistered")
            with stack.reserve(wait=12):
                if run["trigger_kind"] == "automatic":
                    policy = self.workspace.recovery_policy(stack.id, run["vpc"], run["instance_id"])
                    if policy["maintenance"]:
                        raise Blocked("maintenance_active")
                    if (run["action"] == "start_ec2" or not policy["auto_restart"]
                            or policy["revision"] != run["policy_revision"]):
                        raise Blocked("auto_policy_changed")
                state, outputs, vpc, _ = stack.outputs()
                hosts = outputs["deployment_inventory"]["value"]["all"]["children"][run["role"]]["hosts"]
                if (vpc != run["vpc"] or hashlib.sha256(state).hexdigest() != run["state_digest"]
                        or run["instance_id"] not in hosts):
                    raise Blocked("target_changed")
                if self.workspace.recovery_intent(stack.id, vpc) != "running":
                    raise Blocked("intent_changed")
                if stack.aws("sts", "get-caller-identity").get("Account") != run["account"]:
                    raise Blocked("target_unregistered")
                private_ip = hosts[run["instance_id"]]["ansible_host"]
                if run["action"] == "start_ec2":
                    code = self.recover_ec2(stack, run, private_ip, record)
                else:
                    code = self.recover_service(stack, run, outputs, private_ip, record)
                if not drill:
                    update(run_id, code, "succeeded")
        except (Blocked, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            code = str(exc) if isinstance(exc, Blocked) else "observation_failed"
            uncertain = (code in {"service_result_unknown", "ec2_checks_timeout", "target_health_timeout", "ansible_timeout"}
                         or (stage in {"ec2_start_requested", "ec2_checks_pending", "service_check", "target_health_pending"}
                             and code in {"aws_lookup_failed", "observation_failed"}))
            update(run_id, code, "verification_required" if uncertain or (drill and stage == "service_check") else "failed")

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
                if (stack.state() == state and not self.workspace.active(stack.id)
                        and not self.workspace.recovery_busy(stack.id)):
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
                    worker.observe_console_release()
                    worker.refresh_stacks(jobs)
                    worker.workspace.recovery_heartbeat(worker.stacks, automatic=True, drills=True)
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
                    elif run := worker.workspace.claim_recovery(name):
                        jobs[name] = pool.submit(worker.recover, run)
                        next_observation[name] = 0
                    elif run := worker.workspace.claim_drill(name):
                        jobs[name] = pool.submit(worker.recover, run)
                        next_observation[name] = 0
                    elif time.monotonic() >= next_observation.get(name, 0):
                        jobs[name] = pool.submit(worker.observe, stack)
                        observing.add(name)
                time.sleep(0.4)



if __name__ == "__main__":
    main()
