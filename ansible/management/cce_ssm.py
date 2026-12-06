"""Publish enrolled CCE targets and open SSH over SSM only when a worker connects."""

from collections import defaultdict
import ipaddress
import json
from pathlib import Path, PurePosixPath
import re
import select
import socket
from socketserver import BaseRequestHandler, TCPServer, ThreadingMixIn
from tempfile import TemporaryDirectory
from threading import Thread
import time
from uuid import UUID

from stack_state import ACCOUNT, VPC, owned_scope, read_state, state_root, web_rows, web_state_scope


INSTANCE = re.compile(r"i-[a-f0-9]{8}(?:[a-f0-9]{9})?")
STACK = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
REGION = re.compile(r"[a-z]{2}(?:-[a-z0-9]+)+-[0-9]+")
HOST_KEY = re.compile(r"ssh-ed25519 [A-Za-z0-9+/]+={0,2}")
SSH_USERS = {"Amazon Linux": "ec2-user", "Ubuntu": "ubuntu", "Rocky Linux": "rocky"}
ROUTE_AGE = 90


def legacy_state_scope(args, row, workspace):
    try:
        targets = json.loads((workspace / "targets.json").read_bytes())
    except FileNotFoundError:
        return None
    if not isinstance(targets, list) or not all(isinstance(target, dict) for target in targets):
        raise ValueError("Invalid CCE Terraform target registry")
    matches = [target for target in targets if target.get("stack_id") == row["stack_id"]]
    if not matches:
        return None
    target, = matches
    account = target.get("workload_aws_account_id") or target.get("aws_account_id") or row.get("vpc_owner")
    if not account:
        return None
    if not ACCOUNT.fullmatch(account) or row.get("vpc_owner") not in (None, account):
        raise ValueError("CCE Terraform account changed")
    if (target["region"], target["project"]) != (row["region"], row["project"]):
        raise ValueError("CCE Terraform target does not match the registered stack")
    if args.state and args.stack == row["stack_id"]:
        root = args.state.parent
    else:
        mounted = PurePosixPath(target["root"])
        if mounted.parent != PurePosixPath("/srv/team-terraform"):
            return None
        root = state_root({"workspace": workspace}, f"workspace:{mounted.name}")
    scope = owned_scope(read_state(root))
    if (scope.lineage, scope.region, scope.project, scope.account) != (
        str(UUID(target["lineage"])), row["region"], row["project"], account,
    ):
        raise ValueError("CCE Terraform state does not match the registered target")
    return scope


def registered_vpc(args, row):
    original, owner = row.get("vpc_id"), row.get("vpc_owner")
    workspace = args.ops / "terraform"
    if row.get("vpc_mode"):
        local_root = workspace / row["stack_id"]
        state_file = local_root / "terraform.tfstate"
        if original and not row.get("state_source"):
            if not row.get("configuration_id") or not state_file.is_file() or not any(
                resource["mode"] == "managed" and resource["type"] == "aws_vpc"
                for resource in read_state(local_root)["resources"]
            ):
                return original, owner, row.get("vpc_project")
        roots = {"workspace": workspace}
        if args.checkout:
            roots["checkout"] = args.checkout / "terraform"
        if not original and (not state_file.is_file() or not read_state(local_root)["outputs"]):
            return None
        scope = web_state_scope(row, roots, follow_vpc_replacement=True)
        return scope.vpc_id, scope.account, scope.project

    scope = legacy_state_scope(args, row, workspace)
    if scope:
        return scope.vpc_id, scope.account, scope.project
    if not original:
        root = args.state.parent if args.state and args.stack == row["stack_id"] else workspace / row["stack_id"]
        scope = owned_scope(read_state(root))
        if (scope.region, scope.project) != (row["region"], row["project"]):
            raise ValueError("CCE Terraform scope does not match the registered stack")
        return scope.vpc_id, scope.account, scope.project
    return original, owner, row.get("vpc_project") or row["project"]


def resolve_stacks(args, rows):
    registered, resolved, claimed = defaultdict(set), {}, defaultdict(set)
    identities = set()
    for row in rows:
        stack_id, region = row.get("stack_id", ""), row.get("region", "")
        if (not isinstance(stack_id, str) or not STACK.fullmatch(stack_id)
                or not isinstance(region, str) or not REGION.fullmatch(region)):
            continue
        if args.region and args.region != region:
            continue
        if stack_id in identities:
            raise ValueError("Duplicate CCE stack registration")
        identities.add(stack_id)
        original = row.get("vpc_id")
        if original:
            if not isinstance(original, str) or not VPC.fullmatch(original):
                continue
            registered[region, original].add(stack_id)
        try:
            scope = registered_vpc(args, row)
        except (OSError, KeyError, TypeError, ValueError) as error:
            print(f"{stack_id}: CCE enrollment pending ({type(error).__name__})", flush=True)
            continue
        if scope:
            resolved[stack_id] = row, scope
            claimed[region, scope[0]].add(stack_id)

    for stack_id, (row, scope) in resolved.items():
        key = (row["region"], scope[0])
        owners = registered.get(key, claimed[key])
        if not args.stack or args.stack == stack_id:
            yield row, scope, owners == {stack_id}


def tag(item, name):
    return next((entry["Value"] for entry in item.get("Tags", []) if entry["Key"] == name), None)


def discover(controller, vpc, owner=None, project=None):
    vpcs = controller.aws("ec2", "describe-vpcs", "--vpc-ids", vpc)["Vpcs"]
    if len(vpcs) != 1:
        raise ValueError("CCE VPC lookup is ambiguous")
    observed = vpcs[0]
    account = observed.get("OwnerId", "")
    if (observed.get("VpcId") != vpc or observed.get("State") != "available"
            or not ACCOUNT.fullmatch(account) or owner not in (None, account)
            or project not in (None, tag(observed, "Project"))):
        raise ValueError("CCE VPC lookup does not match the registration")

    response = controller.aws("ec2", "describe-instances", "--filters",
                              f"Name=vpc-id,Values={vpc}", "Name=instance-state-name,Values=running")
    candidates = {}
    for reservation in response["Reservations"]:
        if reservation.get("OwnerId") != account:
            continue
        for item in reservation["Instances"]:
            node = item.get("InstanceId", "")
            if (item.get("VpcId") != vpc or not INSTANCE.fullmatch(node)
                    or item.get("State", {}).get("Name") != "running" or not item.get("PrivateIpAddress")):
                continue
            candidates[node] = {
                "name": (tag(item, "Name") or node)[:256],
                "address": str(ipaddress.IPv4Address(item["PrivateIpAddress"])), "ssh_port": 22,
            }
    nodes = {}
    ids = sorted(candidates)
    for start in range(0, len(ids), 50):
        members = ids[start:start + 50]
        response = controller.aws("ssm", "describe-instance-information", "--filters",
                                  "Key=InstanceIds,Values=" + ",".join(members))
        for item in response["InstanceInformationList"]:
            node = item.get("InstanceId")
            ssh_user = SSH_USERS.get(item.get("PlatformName"))
            if node in members and ssh_user and item.get("PingStatus") == "Online":
                nodes[node] = {**candidates[node], "ssh_user": ssh_user}
    return nodes


class SshRelay(BaseRequestHandler):
    def handle(self):
        server = self.server
        if time.monotonic() >= server.valid_until:
            return
        try:
            with TemporaryDirectory(dir=server.work) as temporary:
                with server.forwarding(server.controller, Path(temporary)) as forward:
                    ports = forward.start({server.node: (None, None)})
                    with socket.create_connection(("127.0.0.1", ports[server.node]), timeout=5) as upstream:
                        self.transfer(upstream)
        except (OSError, RuntimeError):
            return

    def transfer(self, upstream):
        self.request.settimeout(20)
        upstream.settimeout(20)
        peers = {self.request: upstream, upstream: self.request}
        while peers:
            ready, _, _ = select.select(peers, [], [], 300)
            if not ready:
                return
            for stream in ready:
                data = stream.recv(65536)
                peer = peers[stream]
                if data:
                    peer.sendall(data)
                else:
                    del peers[stream]
                    peer.shutdown(socket.SHUT_WR)


class Connection(ThreadingMixIn, TCPServer):
    daemon_threads = True

    def __init__(self, path, work, node, controller, forwarding):
        self.path, self.work, self.node = path, work, node
        self.controller, self.forwarding = controller, forwarding
        self.valid_until = time.monotonic() + ROUTE_AGE
        self.address_family = socket.AF_UNIX
        path.unlink(missing_ok=True)
        super().__init__(str(path), SshRelay)
        self.path.chmod(0o660)
        self.thread = Thread(target=self.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        self.thread.start()

    def close(self):
        self.shutdown()
        self.server_close()
        self.path.unlink(missing_ok=True)


def registry(args):
    try:
        static = json.loads((args.ops / "inventory/stacks.json").read_bytes())["stacks"]
    except FileNotFoundError:
        static = []
    web = web_rows(args.ops)
    if not isinstance(static, list) or not all(isinstance(row, dict) for row in static):
        raise ValueError("Invalid CCE stack registry")
    return static, web


def refresh(args, controller_for, forwarding, publish, connections, keys):
    static, web = registry(args)
    publish(args.publication / "cce-web-stacks.json", {"stacks": web})
    stacks, routes = {}, set()
    for row, (vpc, owner, project), exclusive in resolve_stacks(args, (*static, *web)):
        stack_id, region = row["stack_id"], row["region"]
        entry = stacks[stack_id] = {
            "registered_vpc_id": row.get("vpc_id"), "vpc_id": vpc, "region": region, "project": row["project"],
            "terraform_lineage": row.get("terraform_lineage"), "conflict": not exclusive,
            "nodes": {}, "observed_at": time.time(),
        }
        if not exclusive:
            print(f"{stack_id}: CCE VPC is already claimed by another stack", flush=True)
            continue
        try:
            controller = controller_for(row)
            nodes = discover(controller, vpc, owner, project)
            missing = sorted(node for node in nodes if (region, vpc, node) not in keys)
            for start in range(0, len(missing), 50):
                batch = missing[start:start + 50]
                try:
                    with forwarding(controller, args.work) as probe:
                        found = probe.read_host_keys(batch, allow_partial=True)
                except (OSError, RuntimeError):
                    found = {}
                keys.update({(region, vpc, node): key for node, key in found.items()
                             if node in batch and HOST_KEY.fullmatch(key)})
            targets = {}
            for node, settings in nodes.items():
                identity = (region, vpc, node)
                if identity in routes or identity not in keys:
                    continue
                if identity not in connections:
                    path = args.publication / f"cce-{region}-{node}.sock"
                    connections[identity] = Connection(path, args.work, node, controller, forwarding)
                connections[identity].valid_until = time.monotonic() + ROUTE_AGE
                targets[node] = {**settings, "ssm": {
                    "region": region, "vpc_id": vpc, "node_id": node, "host_key": keys[identity],
                }}
                routes.add(identity)
            entry.update(nodes=targets, observed_at=time.time())
        except (OSError, KeyError, TypeError, ValueError, RuntimeError) as error:
            print(f"{stack_id}: CCE enrollment pending ({type(error).__name__})", flush=True)
    publish(args.publication / "cce-targets.json", {"version": 1, "stacks": stacks})
    for identity in connections.keys() - routes:
        connections.pop(identity).close()
    for identity in keys.keys() - routes:
        keys.pop(identity)


def supervise(args, stop, controller_for, forwarding, publish):
    connections, keys = {}, {}
    try:
        while not stop.is_set():
            try:
                refresh(args, controller_for, forwarding, publish, connections, keys)
            except (OSError, KeyError, TypeError, ValueError) as error:
                print(f"CCE enrollment unavailable ({type(error).__name__})", flush=True)
                publish(args.publication / "cce-targets.json", {"version": 1, "stacks": {}})
            stop.wait(25)
    finally:
        (args.publication / "cce-targets.json").unlink(missing_ok=True)
        (args.publication / "cce-web-stacks.json").unlink(missing_ok=True)
        for connection in connections.values():
            connection.close()
