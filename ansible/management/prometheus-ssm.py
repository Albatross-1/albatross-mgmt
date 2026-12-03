"""Expose read-only, stack- and AZ-scoped observability queries over SSM."""

import argparse
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
import http.client
from http.server import BaseHTTPRequestHandler
import importlib.util
import ipaddress
import json
import os
from pathlib import Path
import re
import signal
from socketserver import ThreadingUnixStreamServer
import subprocess
from tempfile import NamedTemporaryFile, TemporaryDirectory
from threading import Event, Lock, Thread
import time
from urllib.parse import urlsplit


MAX_RESPONSE = 16 * 1024 * 1024
ZONES = ("a", "c")
SSM_PATH = Path(__file__).with_name("ssm-transport.py")
if not SSM_PATH.is_file():
    SSM_PATH = Path(__file__).resolve().parents[2] / "deploy/scripts/ssm-transport.py"
spec = importlib.util.spec_from_file_location("prometheus_ssm_transport", SSM_PATH)
ssm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ssm)


class Unavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class Service:
    name: str
    port: int
    paths: frozenset[str]
    probe: str
    socket_suffix: str = ""


PROMETHEUS = Service(
    "prometheus", 9090, frozenset({"/-/ready", "/api/v1/query", "/api/v1/query_range", "/api/v1/targets"}),
    "/api/v1/query?query=vector%281%29",
)
LOKI = Service("loki", 3100, frozenset({"/ready", "/loki/api/v1/query_range"}), "/ready", "-loki")


@dataclass(frozen=True)
class Scope:
    stack: str
    project: str
    region: str
    account: str
    lineage: str


def unique_entry(path, stack, key=None):
    document = json.loads(path.read_bytes())
    rows = document[key] if key else document
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise Unavailable("stack_registration_mismatch")
    matches = [row for row in rows if row.get("stack_id") == stack]
    if len(matches) != 1:
        raise Unavailable("stack_registration_missing_or_ambiguous")
    return matches[0]


def registered_scope(ops, stack):
    entry = unique_entry(ops / "inventory/stacks.json", stack, "stacks")
    target = unique_entry(ops / "terraform/targets.json", stack)
    account = target.get("workload_aws_account_id", target.get("aws_account_id"))
    if not isinstance(account, str) or not re.fullmatch(r"[0-9]{12}", account):
        raise Unavailable("stack_registration_mismatch")
    scope = Scope(stack, entry["project"], entry["region"], account, target["lineage"])
    if (not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", scope.project)
            or not re.fullmatch(r"[a-z]{2}(?:-[a-z0-9]+)+-[0-9]+", scope.region)
            or not isinstance(scope.lineage, str) or not scope.lineage
            or (scope.project, scope.region) != (target["project"], target["region"])):
        raise Unavailable("stack_registration_mismatch")
    return scope


def aws_error(message, fallback):
    message = message.lower()
    if any(text in message for text in (
        "session has expired", "expiredtoken", "unable to locate credentials",
        "no credentials", "reauthenticate", "profile (albatross) could not be found",
    )):
        return "aws_login_required"
    if any(text in message for text in ("accessdenied", "unauthorizedoperation", "not authorized")):
        return "permission_denied"
    return fallback


@dataclass(frozen=True)
class Controller:
    """Supply the established web-console AWS session to the shared SSM transport."""

    scope: Scope
    executable: str
    home: Path
    profile: str

    def as_controller(self, executable, *arguments):
        return [
            "/usr/bin/env",
            f"HOME={self.home}",
            f"AWS_CONFIG_FILE={self.home / 'config'}",
            f"AWS_SHARED_CREDENTIALS_FILE={self.home / 'credentials'}",
            "AWS_EC2_METADATA_DISABLED=true",
            "AWS_CLI_AUTO_PROMPT=off",
            self.executable if executable == "aws" else executable,
            "--profile", self.profile, "--region", self.scope.region,
            "--cli-connect-timeout", "5", "--cli-read-timeout", "10", *arguments,
        ]

    def aws(self, service, operation, *arguments):
        try:
            result = subprocess.run(
                self.as_controller("aws", service, operation, *arguments, "--no-cli-pager", "--output", "json"),
                capture_output=True, text=True, timeout=16, check=False,
            )
            if result.returncode:
                raise Unavailable(aws_error(result.stderr, "aws_lookup_failed"))
            return json.loads(result.stdout)
        except (OSError, subprocess.TimeoutExpired, ValueError):
            raise Unavailable("aws_lookup_failed") from None


def state_outputs(path, scope):
    if not path.exists():
        return None, None
    if path.with_name(".terraform.tfstate.lock.info").exists():
        raise Unavailable("terraform_busy")
    state = json.loads(path.read_bytes())
    if state.get("lineage") != scope.lineage:
        raise Unavailable("terraform_scope_mismatch")
    outputs = state.get("outputs", {})
    vpc = outputs.get("vpc_id", {}).get("value")
    if vpc is None:
        return None, None
    environment = outputs.get("management_env", {}).get("value") or {}
    if (environment.get("AWS_REGION"), environment.get("MGMT_AWS_PROJECT")) != (scope.region, scope.project):
        raise Unavailable("terraform_scope_mismatch")
    if not isinstance(vpc, str) or not re.fullmatch(r"vpc-[a-f0-9]{8,17}", vpc):
        raise Unavailable("terraform_scope_mismatch")
    architecture = outputs.get("target_architecture", {}).get("value") or {}
    if not isinstance(architecture, dict) or ("monitoring" in architecture and not isinstance(architecture["monitoring"], dict)):
        raise Unavailable("terraform_scope_mismatch")
    return vpc, architecture.get("monitoring")


def tagged(resource, key, value):
    return any(tag.get("Key") == key and tag.get("Value") == value for tag in resource.get("Tags", []))


@dataclass(frozen=True)
class Target:
    controller: Controller
    vpc: str
    instance: str


def discover(controller, path):
    scope = controller.scope
    if not (controller.home / "config").is_file():
        raise Unavailable("aws_login_required")
    if controller.aws("sts", "get-caller-identity").get("Account") != scope.account:
        raise Unavailable("aws_account_mismatch")
    pinned_vpc, monitoring = state_outputs(path, scope)
    response = controller.aws("ec2", "describe-vpcs", "--filters", f"Name=tag:Project,Values={scope.project}")
    seen = [vpc["VpcId"] for vpc in response["Vpcs"] if tagged(vpc, "Project", scope.project)]
    if pinned_vpc and pinned_vpc not in seen:
        raise Unavailable("terraform_vpc_mismatch")
    if not seen:
        raise Unavailable("vpc_not_created")
    if pinned_vpc is None and len(seen) != 1:
        raise Unavailable("vpc_ambiguous")
    selected = pinned_vpc or seen[0]
    response = controller.aws(
        "ec2", "describe-instances", "--filters",
        f"Name=vpc-id,Values={selected}", f"Name=tag:Project,Values={scope.project}",
        "Name=tag:Role,Values=monitoring", "Name=instance-state-name,Values=pending,running,stopping,stopped",
    )
    nodes = [node for group in response["Reservations"] for node in group["Instances"]
             if node.get("VpcId") == selected and tagged(node, "Project", scope.project)
             and tagged(node, "Role", "monitoring")]

    def select(zone):
        match = [node for node in nodes if node.get("Placement", {}).get("AvailabilityZone") == scope.region + zone]
        if not match:
            return None, "monitor_missing", None
        if len(match) != 1:
            return None, "monitor_ambiguous", None
        node, = match
        instance, address = node.get("InstanceId", ""), node.get("PrivateIpAddress", "")
        if (not re.fullmatch(r"i-[a-f0-9]{8,17}", instance)
                or not isinstance(address, str)
                or not ipaddress.IPv4Address(address).is_private):
            return None, "monitor_identity_mismatch", None
        if monitoring is not None and monitoring.get(zone) != {"id": instance, "ip": address}:
            return None, "terraform_monitor_mismatch", None
        if node["State"]["Name"] != "running":
            return None, "monitor_pending" if node["State"]["Name"] == "pending" else "monitor_not_running", instance
        return Target(controller, selected, instance), None, instance

    entries = {}
    for zone in ZONES:
        try:
            entries[zone] = select(zone)
        except (KeyError, TypeError, ValueError):
            entries[zone] = (None, "monitor_identity_mismatch", None)
    return selected, entries


def request(port, path, limit=MAX_RESPONSE):
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=8)) as upstream:
        upstream.request("GET", path, headers={"Accept": "application/json"})
        response = upstream.getresponse()
        payload = response.read(limit + 1)
        if len(payload) > limit:
            raise ValueError("Observability response too large")
        return response.status, response.getheader("Content-Type", "application/json"), payload


class QueryHandler(BaseHTTPRequestHandler):
    def address_string(self):
        return "local"

    def log_message(self, *_):
        pass

    def setup(self):
        self.request.settimeout(10)
        super().setup()

    def do_GET(self):
        try:
            origin = urlsplit(self.path)
            if origin.scheme or origin.netloc or origin.fragment or origin.path not in self.server.paths:
                self.send_error(404)
                return
            if not self.server.active():
                self.send_error(503)
                return
            status, content_type, payload = request(self.server.upstream, self.path)
        except (OSError, ValueError, http.client.HTTPException):
            self.send_error(502)
            return
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class ZoneConnection(Thread):
    def __init__(self, stack, zone, service, publication, work, stop):
        super().__init__(daemon=True, name=f"{service.name}-{stack}-{zone}")
        self.stack = stack
        self.zone = zone
        self.service = service
        self.publication = publication
        self.work = work
        self.stop = stop
        self.changed = Event()
        self.lock = Lock()
        self.target = None
        self.socket = None
        self.status = {}
        self.update(None, "discovery_pending", None)

    def report(self, state, reason, instance, socket=None):
        self.status = {"state": state, "reason": reason, "checked_at": now(),
                       "socket": socket, "instance_id": instance}

    def update(self, target, reason, instance):
        with self.lock:
            if target is None:
                state = "connecting" if reason in {"discovery_pending", "terraform_busy", "monitor_pending"} else "unavailable"
                self.report(state, reason, instance)
            elif target != self.target:
                self.report("connecting", "opening_ssm", instance)
            if target != self.target:
                self.target = target
                self.changed.set()

    def snapshot(self):
        with self.lock:
            return dict(self.status)

    def current(self, target):
        with self.lock:
            return not self.stop.is_set() and self.target == target

    def result(self, target, state, reason=None, socket=None):
        with self.lock:
            if self.target == target:
                self.report(state, reason, target.instance, socket)

    def connected(self, target, port, process):
        with ThreadingUnixStreamServer(str(self.socket), QueryHandler, bind_and_activate=False) as server:
            server.upstream = port
            server.active = lambda: self.current(target)
            server.paths = self.service.paths
            server.daemon_threads = True
            server.server_bind()
            self.socket.chmod(0o660)
            server.server_activate()
            serving = Thread(target=server.serve_forever, daemon=True)
            serving.start()
            try:
                while self.current(target):
                    if process.poll() is not None:
                        raise Unavailable("ssm_forward_exited")
                    try:
                        code, _, payload = request(port, self.service.probe, limit=4096)
                        if code != 200:
                            raise Unavailable(f"{self.service.name}_not_ready")
                        if self.service == PROMETHEUS:
                            response = json.loads(payload)
                            if not isinstance(response, dict) or response.get("status") != "success":
                                raise Unavailable("prometheus_not_ready")
                    except (OSError, ValueError, http.client.HTTPException):
                        raise Unavailable(f"{self.service.name}_unreachable") from None
                    self.result(target, "ready", socket=self.socket.name)
                    self.changed.wait(8)
            finally:
                server.shutdown()

    def connect(self, target):
        self.socket = self.publication / (
            f"{self.stack}-{target.controller.scope.region}{self.zone}{self.service.socket_suffix}.sock"
        )
        self.socket.unlink(missing_ok=True)
        try:
            with TemporaryDirectory(dir=self.work) as work:
                with ssm.Forwarding(target.controller, Path(work)) as forward:
                    try:
                        port = forward.start({target.instance: None}, self.service.port)[target.instance]
                        process, _ = forward.processes[target.instance]
                        self.connected(target, port, process)
                    except ssm.TransportError as error:
                        attempt = forward.processes.get(target.instance)
                        reason = str(error)
                        if attempt is not None:
                            reason = aws_error(attempt[1].read_text(encoding="utf-8", errors="replace"), reason)
                        self.result(target, "unavailable", reason)
                    except Unavailable as error:
                        self.result(target, "unavailable", str(error))
        finally:
            self.socket.unlink(missing_ok=True)

    def run(self):
        while not self.stop.is_set():
            with self.lock:
                self.changed.clear()
                target = self.target
            if target is not None:
                try:
                    self.connect(target)
                except OSError:
                    self.result(target, "unavailable", "socket_or_transport_error")
            self.changed.wait(4)


def publish(path, payload):
    data = json.dumps(payload, separators=(",", ":")) + "\n"
    try:
        if path.read_text(encoding="utf-8") == data:
            return
    except FileNotFoundError:
        pass
    with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        name = Path(temporary.name)
        try:
            temporary.write(data.encode())
            temporary.close()
            name.chmod(0o640)
            name.replace(path)
        finally:
            name.unlink(missing_ok=True)


def supervise(args, stop):
    zones = {
        zone: tuple(ZoneConnection(args.stack, zone, service, args.publication, args.work, stop)
                    for service in (PROMETHEUS, LOKI))
        for zone in ZONES
    }
    connections = [connection for pair in zones.values() for connection in pair]
    for connection in connections:
        connection.start()
    vpc = None
    region = args.region
    next_lookup = 0
    try:
        while not stop.is_set():
            publish(args.publication / "status.json", {"version": 1, "stacks": {args.stack: {
                "vpc_id": vpc, "region": region,
                "zones": {region + name: {**prometheus.snapshot(), "loki": loki.snapshot()}
                          for name, (prometheus, loki) in zones.items()},
            }}})
            if time.monotonic() >= next_lookup:
                failure = None
                try:
                    scope = registered_scope(args.ops, args.stack)
                    if scope.region != region:
                        raise Unavailable("stack_registration_mismatch")
                    controller = Controller(scope, args.aws, args.aws_home, args.aws_profile)
                    vpc, targets = discover(controller, args.state)
                except Unavailable as error:
                    failure = str(error)
                except (OSError, KeyError, TypeError, ValueError):
                    failure = "scope_data_unavailable"
                if failure:
                    vpc = None
                    targets = {name: (None, failure, None) for name in ZONES}
                for name, pair in zones.items():
                    for connection in pair:
                        connection.update(*targets[name])
                next_lookup = time.monotonic() + 30
            stop.wait(2)
    finally:
        stop.set()
        for connection in connections:
            connection.changed.set()
        for connection in connections:
            connection.join()
        (args.publication / "status.json").unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ops", type=Path, required=True)
    parser.add_argument("--publication", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--stack", default="amazon", choices=["amazon"])
    parser.add_argument("--region", default="ap-northeast-2", choices=["ap-northeast-2"])
    parser.add_argument("--aws", default="aws")
    parser.add_argument("--aws-home", type=Path)
    parser.add_argument("--aws-profile", default="albatross")
    parser.add_argument("--state", type=Path)
    args = parser.parse_args()
    args.aws_home = args.aws_home or args.ops / "aws/login-home"
    args.state = args.state or args.ops / "terraform" / args.stack / "terraform.tfstate"
    stop = Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    supervise(args, stop)


if __name__ == "__main__":
    main()
