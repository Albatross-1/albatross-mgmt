"""Expose read-only, stack- and AZ-scoped observability queries over SSM."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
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
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory
from threading import Event, Lock, Thread
import time
from urllib.parse import urlsplit

if not Path(__file__).with_name("stack_state.py").is_file():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "api/app"))
from stack_state import ACCOUNT, PROJECT, VPC, web_rows, web_state_root, web_state_scope


MAX_RESPONSE = 16 * 1024 * 1024
LEGACY_ZONES = ("a", "c")
STACK_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
REGION = re.compile(r"[a-z]{2}(?:-[a-z0-9]+)+-[0-9]+")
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
            or not REGION.fullmatch(scope.region)
            or not isinstance(scope.lineage, str) or not scope.lineage
            or (scope.project, scope.region) != (target["project"], target["region"])):
        raise Unavailable("stack_registration_mismatch")
    return scope


def aws_error(message, fallback):
    message = message.lower()
    if any(text in message for text in (
        "session has expired", "expiredtoken", "unable to locate credentials",
        "no credentials", "reauthenticate",
    )) or re.search(r"profile \([^)]+\) could not be found", message):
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
    monitoring = architecture.get("monitoring")
    if not monitoring:
        instances = outputs.get("instances", {}).get("value") or {}
        if not isinstance(instances, dict) or not all(isinstance(node, dict) for node in instances.values()):
            raise Unavailable("terraform_scope_mismatch")
        from_instances = {}
        for node in instances.values():
            if node.get("role") == "monitoring":
                az = node["availability_zone"]
                if az in from_instances:
                    raise Unavailable("terraform_monitor_mismatch")
                from_instances[az] = {"id": node["id"], "ip": node["private_ip"]}
        monitoring = from_instances or monitoring
    return vpc, monitoring


def tagged(resource, key, value):
    return any(tag.get("Key") == key and tag.get("Value") == value for tag in resource.get("Tags", []))


@dataclass(frozen=True)
class Target:
    controller: Controller
    vpc: str
    instance: str


def monitored_zones(region, monitoring):
    if monitoring is None:
        return {region + suffix: None for suffix in LEGACY_ZONES}
    zones = {}
    for name, expected in monitoring.items():
        az = region + name if re.fullmatch(r"[a-z]", name) else name
        if (not re.fullmatch(re.escape(region) + r"[a-z]", az)
                or az in zones or not isinstance(expected, dict)):
            raise Unavailable("terraform_scope_mismatch")
        zones[az] = expected
    return zones


def discover(controller, pinned_vpc, monitoring, *, web=False):
    scope = controller.scope
    if not any((controller.home / name).is_file() for name in ("config", "credentials")):
        raise Unavailable("aws_login_required")
    if web:
        response = controller.aws("ec2", "describe-vpcs", "--vpc-ids", pinned_vpc)
        if not any(vpc.get("VpcId") == pinned_vpc and vpc.get("OwnerId") == scope.account
                   for vpc in response["Vpcs"]):
            raise Unavailable("terraform_vpc_mismatch")
    else:
        if controller.aws("sts", "get-caller-identity").get("Account") != scope.account:
            raise Unavailable("aws_account_mismatch")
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

    def select(az, expected):
        match = [node for node in nodes if node.get("Placement", {}).get("AvailabilityZone") == az]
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
        if expected is not None and expected != {"id": instance, "ip": address}:
            return None, "terraform_monitor_mismatch", None
        if node["State"]["Name"] != "running":
            return None, "monitor_pending" if node["State"]["Name"] == "pending" else "monitor_not_running", instance
        return Target(controller, selected, instance), None, instance

    zones = monitored_zones(scope.region, monitoring)
    if web and monitoring is None:
        discovered = {az: None for node in nodes if isinstance(az := node.get("Placement", {}).get("AvailabilityZone"), str)
                      and re.fullmatch(re.escape(scope.region) + r"[a-z]", az)}
        zones = discovered or zones
    entries = {}
    for az, expected in zones.items():
        try:
            entries[az] = select(az, expected)
        except (KeyError, TypeError, ValueError):
            entries[az] = (None, "monitor_identity_mismatch", None)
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
    def __init__(self, stack, zone, service, publication, work):
        super().__init__(daemon=True, name=f"{service.name}-{stack}-{zone}")
        self.stack = stack
        self.zone = zone
        self.service = service
        self.publication = publication
        self.work = work
        self.stop = Event()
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
        name = f"{self.stack}-{self.zone}{self.service.socket_suffix}.sock"
        self.socket = self.publication / name
        if len(os.fsencode(self.socket)) >= 108:
            self.socket = self.publication / f"{sha256(name.encode()).hexdigest()[:32]}.sock"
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

    def close(self):
        self.stop.set()
        self.changed.set()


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


def web_monitor(args, row, region):
    roots = {"workspace": args.ops / "terraform"}
    if args.checkout:
        roots["checkout"] = args.checkout / "terraform"
    vpc = row.get("vpc_id")
    if row.get("state_source") or row["vpc_mode"] == "new":
        path = web_state_root(row, roots)
        owned = web_state_scope(row, roots)
        scope = Scope(row["stack_id"], owned.project, region, owned.account, owned.lineage)
        vpc, monitoring = state_outputs(path / "terraform.tfstate", scope)
    else:
        if not isinstance(vpc, str) or not VPC.fullmatch(vpc):
            raise Unavailable("vpc_not_created")
        scope = Scope(row["stack_id"], "", region, "", row["terraform_lineage"])
        controller = Controller(scope, args.aws, args.aws_home, args.aws_profile)
        vpcs = controller.aws("ec2", "describe-vpcs", "--vpc-ids", vpc)["Vpcs"]
        item = next((item for item in vpcs if item.get("VpcId") == vpc), None)
        if not item:
            raise Unavailable("terraform_vpc_mismatch")
        owner = item.get("OwnerId", "")
        project = next((tag["Value"] for tag in item.get("Tags", []) if tag["Key"] == "Project"), "")
        if (not ACCOUNT.fullmatch(owner) or not PROJECT.fullmatch(project)
                or row.get("vpc_owner") not in (None, owner) or row.get("vpc_project") not in (None, project)):
            raise Unavailable("stack_registration_mismatch")
        scope = Scope(row["stack_id"], project, region, owner, row["terraform_lineage"])
        monitoring = None
    controller = Controller(scope, args.aws, args.aws_home, args.aws_profile)
    selected, targets = discover(controller, vpc, monitoring, web=True)
    return selected, targets, scope.project


def lookup_routes(args):
    try:
        registered = json.loads((args.ops / "inventory/stacks.json").read_bytes())["stacks"]
    except (OSError, KeyError, TypeError, ValueError):
        return {}
    if not isinstance(registered, list):
        return {}

    try:
        dynamic = web_rows(args.ops)
    except (OSError, KeyError, TypeError, ValueError):
        dynamic = []
    static_ids = {row.get("stack_id") for row in registered if isinstance(row, dict)}
    registered = [*registered, *(row for row in dynamic if isinstance(row, dict) and row.get("stack_id") not in static_ids)]
    routes = {}
    for row in registered:
        if not isinstance(row, dict):
            continue
        stack_id, region = row.get("stack_id", ""), row.get("region", "")
        if (not isinstance(stack_id, str) or not STACK_ID.fullmatch(stack_id)
                or not isinstance(region, str) or not REGION.fullmatch(region)
                or (args.stack and stack_id != args.stack) or (args.region and region != args.region)):
            continue
        state = args.state or args.ops / "terraform" / stack_id / "terraform.tfstate"
        vpc, failure, project = None, None, row.get("project")
        zones = monitored_zones(region, None)
        try:
            if row.get("vpc_mode"):
                vpc, targets, project = web_monitor(args, row, region)
            else:
                scope = registered_scope(args.ops, stack_id)
                pinned_vpc, monitoring = state_outputs(state, scope)
                zones = monitored_zones(scope.region, monitoring)
                controller = Controller(scope, args.aws, args.aws_home, args.aws_profile)
                vpc, targets = discover(controller, pinned_vpc, monitoring)
        except Unavailable as error:
            failure = str(error)
        except (OSError, KeyError, TypeError, ValueError):
            failure = "scope_data_unavailable"
        if failure:
            targets = {az: (None, failure, None) for az in zones}
        routes[stack_id] = (region, vpc, targets, project)
    return routes


def supervise(args, stop):
    routes, connections = {}, {}
    lookup, next_lookup = None, 0
    with ThreadPoolExecutor(max_workers=1) as executor:
        try:
            while not stop.is_set():
                if lookup is not None and lookup.done():
                    routes = lookup.result()
                    targets = {(stack, az): target for stack, (_, _, zones, _) in routes.items() for az, target in zones.items()}
                    retired = [connection for key in connections.keys() - targets.keys()
                               for connection in connections.pop(key)]
                    for connection in retired:
                        connection.close()
                    for connection in retired:
                        connection.join()
                    for key, target in targets.items():
                        if key not in connections:
                            connections[key] = tuple(ZoneConnection(*key, service, args.publication, args.work)
                                                     for service in (PROMETHEUS, LOKI))
                            for connection in connections[key]:
                                connection.start()
                        for connection in connections[key]:
                            connection.update(*target)
                    lookup, next_lookup = None, time.monotonic() + 30
                if lookup is None and time.monotonic() >= next_lookup:
                    lookup = executor.submit(lookup_routes, args)
                stacks = {}
                for stack, (region, vpc, zones, project) in routes.items():
                    statuses = {}
                    for az in zones:
                        prometheus, loki = connections[stack, az]
                        statuses[az] = {**prometheus.snapshot(), "loki": loki.snapshot()}
                    stacks[stack] = {"vpc_id": vpc, "region": region, "project": project, "zones": statuses}
                publish(args.publication / "status.json", {"version": 1, "stacks": stacks})
                stop.wait(1)
        finally:
            pairs = [connection for pair in connections.values() for connection in pair]
            for connection in pairs:
                connection.close()
            for connection in pairs:
                connection.join()
            (args.publication / "status.json").unlink(missing_ok=True)


def main():
    from cce_ssm import supervise as supervise_cce

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ops", type=Path, required=True)
    parser.add_argument("--publication", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--stack")
    parser.add_argument("--region")
    parser.add_argument("--aws", default="aws")
    parser.add_argument("--aws-home", type=Path)
    parser.add_argument("--aws-profile", default="albatross")
    parser.add_argument("--state", type=Path)
    parser.add_argument("--checkout", type=Path, default=os.getenv("ALBATROSS_STACK_CHECKOUT"))
    args = parser.parse_args()
    if args.stack and not STACK_ID.fullmatch(args.stack):
        parser.error("--stack must be an existing stack identifier")
    if args.region and not REGION.fullmatch(args.region):
        parser.error("--region must be an AWS region name")
    if args.state and not args.stack:
        parser.error("--state requires --stack")
    args.aws_home = args.aws_home or args.ops / "aws/login-home"
    stop = Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())

    def cce_controller(row):
        scope = Scope(row["stack_id"], row["project"], row["region"], "", "")
        return Controller(scope, args.aws, args.aws_home, args.aws_profile)

    cce = Thread(target=supervise_cce, args=(args, stop, cce_controller, ssm.Forwarding, publish), daemon=True)
    cce.start()
    try:
        supervise(args, stop)
    finally:
        stop.set()
        cce.join(timeout=5)


if __name__ == "__main__":
    main()
