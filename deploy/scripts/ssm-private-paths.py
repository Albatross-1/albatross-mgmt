"""Route existing private SSH and Telegraf addresses to registered SSM sessions."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import fcntl
import importlib.util
import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import select
import signal
import socket
from socketserver import BaseRequestHandler, ThreadingTCPServer
import subprocess
from tempfile import NamedTemporaryFile, TemporaryDirectory
from threading import Event, Thread
from types import SimpleNamespace


PORTS = (22, 9273)
SCRIPT_DIR = Path(__file__).resolve().parent


def run(*args, input_text=None):
    return subprocess.run(args, input=input_text, text=True, check=True, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=12).stdout


def load_worker(path):
    spec = importlib.util.spec_from_file_location("private_paths_worker", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bridge(docker, name):
    data, = json.loads(run(docker, "network", "inspect", name))
    if data["Driver"] != "bridge":
        raise ValueError("Management network must be a Docker bridge")
    network, = (row for row in data["IPAM"]["Config"] if ":" not in row["Subnet"])
    ip = ipaddress.IPv4Address(network["Gateway"])
    subnet = ipaddress.IPv4Network(network["Subnet"])
    options = data.get("Options") or {}
    device = options.get("com.docker.network.bridge.name", "br-" + data["Id"][:12])
    if ip not in subnet or not re.fullmatch(r"[A-Za-z0-9_.-]{1,15}", device):
        raise ValueError("Invalid Docker bridge address")
    if not any(address.get("local") == str(ip)
               for info in json.loads(run("ip", "-j", "addr", "show", "dev", device))
               for address in info.get("addr_info", [])):
        raise ValueError("Docker bridge address is not present on the host")
    return device, ip, subnet


def registered_targets(stack):
    state = stack.state()
    if not json.loads(state).get("resources"):
        return state, {}, {}, set()
    first, outputs, vpc, _ = stack.outputs()
    if first != state:
        return None
    expected = {
        node: (host["ansible_host"], role)
        for role, groups in outputs["deployment_inventory"]["value"]["all"]["children"].items()
        if role in {"web", "api", "db", "db_restore", "db_standby"}
        for node, host in groups["hosts"].items()
    }
    include_standby = any(role == "db_standby" for _, role in expected.values())
    found = stack.live_nodes(include_standby=include_standby)
    topology = outputs.get("target_architecture", {}).get("value") or {}
    if topology:
        audit_nodes = outputs["audit_nodes"]["value"]
        extra_roles = {topology["etcd_witness_id"]: "etcd"}
        extra_roles.update({node["id"]: "monitoring" for node in topology["monitoring"].values()})
        if expected.keys() & extra_roles.keys():
            raise ValueError("CCE-only and service deployment identities overlap")
        for node_id, role in extra_roles.items():
            audit = audit_nodes[node_id]
            if audit["ssh_port"] != 22:
                raise ValueError("Unexpected SSH port for an audit-only instance")
            expected[node_id] = (audit["address"], role)
        response = stack.aws("ec2", "describe-instances", "--instance-ids", *sorted(extra_roles))
        extras = {node["InstanceId"]: node for group in response["Reservations"] for node in group["Instances"]}
        if extras.keys() != extra_roles.keys():
            raise ValueError("Audit-only AWS identities differ from Terraform")
        found.update(extras)
    targets = {}
    for ident, record in found.items():
        address = record["PrivateIpAddress"]
        role = next((tag["Value"] for tag in record["Tags"] if tag["Key"] == "Role"), None)
        if (record["VpcId"] != vpc or not stack.tagged(record) or expected.get(ident) != (address, role)
                or not re.fullmatch(r"i-[0-9a-f]{8,17}", ident)
                or ipaddress.IPv4Address(address) not in stack.network):
            raise ValueError("Private route identity differs from Terraform and EC2")
        if record["State"]["Name"] == "running":
            targets[ident] = (address, role)
    if stack.state() != first:
        return None
    return state, outputs, targets, set(expected)


def replace_inventory(path, content, owner):
    with NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(content)
            file.close()
            os.chown(temporary, owner.pw_uid, owner.pw_gid)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def publish_inventory(stack, state, outputs, targets, enrolled, ssm, runtime):
    owner = pwd.getpwnam(stack.worker.config["controller_user"])
    inventory = stack.worker.ops / "inventory"
    folder = inventory / f"class-{stack.id}"
    folder.mkdir(mode=0o700, exist_ok=True)
    os.chown(folder, owner.pw_uid, owner.pw_gid)
    known_hosts = inventory / "ssh-known-hosts"
    with (inventory / ".hybrid-ssh-enrollment.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        os.fchown(lock.fileno(), owner.pw_uid, owner.pw_gid)
        old = known_hosts.read_text(encoding="utf-8") if known_hosts.exists() else ""
        found = {parts[0] for line in old.splitlines() if len(parts := line.split()) == 3
                 and parts[1] == "ssh-ed25519"}
        missing = {node: addr for node, addr in targets.items() if node not in found}
        keys = ssm.Forwarding(stack, runtime).read_host_keys(missing) if missing else {}
        if stack.state() != state:
            return False
        if keys:
            additions = "".join(f"{node} {keys[node]}\n" for node in sorted(keys))
            old = (old.rstrip("\n") + "\n" if old else "") + additions
            replace_inventory(known_hosts, old, owner)
        scoped = "".join(line + "\n" for line in old.splitlines() if line.split() and line.split()[0] in enrolled)
        for filename, key, empty in (
            ("audit-aws.json", "audit_nodes", {}),
            ("deployment.json", "deployment_inventory", {"all": {"children": {}}}),
            ("database-recovery.json", "database_recovery", {}),
        ):
            value = json.dumps(outputs.get(key, {}).get("value") or empty, ensure_ascii=False, indent=2) + "\n"
            path = folder / filename
            if not path.exists() or path.read_text(encoding="utf-8") != value:
                replace_inventory(path, value, owner)
        scoped_hosts = folder / "ssh-known-hosts"
        if not scoped_hosts.exists() or scoped_hosts.read_text(encoding="utf-8") != scoped:
            replace_inventory(scoped_hosts, scoped, owner)
        return enrolled <= (found | keys.keys())


class ContainerForward(ThreadingTCPServer):
    daemon_threads = True

    def __init__(self, gateway, subnet, port):
        self.allowed = subnet
        self.upstream = port
        super().__init__((str(gateway), 0), ForwardRequest)

    def verify_request(self, request, client_address):
        return ipaddress.IPv4Address(client_address[0]) in self.allowed


class ForwardRequest(BaseRequestHandler):
    def handle(self):
        try:
            with socket.create_connection(("127.0.0.1", self.server.upstream), timeout=5) as upstream:
                self.request.settimeout(20)
                upstream.settimeout(20)
                paths = {self.request: upstream, upstream: self.request}
                while paths:
                    readable, _, _ = select.select(list(paths), [], [], 300)
                    if not readable:
                        return
                    for source in readable:
                        destination = paths[source]
                        data = source.recv(65536)
                        if data:
                            destination.sendall(data)
                        else:
                            del paths[source]
                            destination.shutdown(socket.SHUT_WR)
        except OSError:
            pass


class NodePaths:
    def __init__(self, ssm, stack, node, target, gateway, subnet, runtime):
        self.target = target
        self.endpoints = []
        self.forwards = []
        self.resources = ExitStack()
        try:
            ports = (22,) if target[1] in {"etcd", "monitoring"} else PORTS
            for port in ports:
                work = Path(self.resources.enter_context(TemporaryDirectory(dir=runtime)))
                forward = self.resources.enter_context(ssm.Forwarding(stack, work))
                self.forwards.append(forward)
                local = forward.start({node: target}, port, private_address=port == 9273)[node]
                server = ContainerForward(gateway, subnet, local)
                thread = Thread(target=server.serve_forever, daemon=True)
                thread.start()
                self.resources.callback(self.close_server, server, thread)
                self.endpoints.append((target[0], port, local, server.server_address[1]))
        except BaseException:
            self.resources.close()
            raise

    @staticmethod
    def close_server(server, thread):
        server.shutdown()
        server.server_close()
        thread.join()

    def healthy(self):
        return all(process.poll() is None for forward in self.forwards for process, _ in forward.processes.values())

    def close(self):
        self.resources.close()


def close_paths(paths):
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(NodePaths.close, paths))


def endpoints(stacks):
    return [entry for nodes in stacks.values() for node in nodes.values() for entry in node.endpoints]


class Routes:
    def __init__(self, table):
        if not re.fullmatch(r"albatross_ssm(?:_[a-z0-9]+)?", table):
            raise ValueError("Invalid private route table name")
        self.table = table
        self.created = False

    def replace(self, records, device, gateway, subnet):
        prefix = f"ip {self.table}"
        rules = [f"delete table {prefix}"] if self.created else []
        rules.extend((f"add table {prefix}",
                      f"add chain {prefix} ssm_out {{ type nat hook output priority -105; policy accept; }}",
                      f"add chain {prefix} ssm_in {{ type nat hook prerouting priority -105; policy accept; }}"))
        for addr, port, local, relay in sorted(records):
            rules.append(f"add rule {prefix} ssm_out ip daddr {addr} tcp dport {port} counter redirect to :{local}")
            rules.append(f'add rule {prefix} ssm_in iifname "{device}" ip saddr {subnet} ip daddr {addr} '
                         f"tcp dport {port} counter dnat to {gateway}:{relay}")
        run("nft", "-f", "-", input_text="\n".join(rules) + "\n")
        self.created = True

    def close(self):
        if self.created:
            run("nft", "delete", "table", "ip", self.table)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", required=True, type=Path)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--bridge", default="albatross-mgmt_default")
    parser.add_argument("--table", default="albatross_ssm")
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--publish-inventory", action="store_true")
    args = parser.parse_args()
    cfg = json.loads(args.config.read_bytes())
    worker = load_worker(args.worker)
    ssm = worker.load_source("private_path_ssm", SCRIPT_DIR / "ssm-transport.py")
    holder = SimpleNamespace(config=cfg, ops=Path(cfg["ops"]))
    stacks = [worker.Stack(holder, key) for key, value in sorted(cfg["stacks"].items())
              if value.get("management_transport") == "ssm"]
    routes = Routes(args.table)
    routes.created = subprocess.run(["nft", "list", "table", "ip", args.table],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    stopping = Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stopping.set())

    active = {}
    published = {}
    device, gateway, subnet = bridge(cfg["docker"], args.bridge)
    routes.replace([], device, gateway, subnet)
    try:
        while not stopping.is_set():
            network = bridge(cfg["docker"], args.bridge)
            if network != (device, gateway, subnet):
                device, gateway, subnet = network
                routes.replace([], device, gateway, subnet)
                close_paths(node for nodes in active.values() for node in nodes.values())
                active.clear()
            for stack in stacks:
                previous = active.get(stack.id, {})
                opened = {}
                try:
                    snapshot = registered_targets(stack)
                    if snapshot is None:
                        continue
                    state, outputs, targets, enrolled = snapshot
                    kept = {node: path for node, path in previous.items()
                            if targets.get(node) == path.target and path.healthy()}
                    missing = targets.keys() - kept.keys()
                    if args.publish_inventory and published.get(stack.id) != state:
                        if publish_inventory(stack, state, outputs, targets, enrolled, ssm, args.runtime):
                            published[stack.id] = state
                    if not missing and kept.keys() == previous.keys():
                        continue
                    with ThreadPoolExecutor(max_workers=6) as pool:
                        pending = {node: pool.submit(NodePaths, ssm, stack, node, targets[node], gateway, subnet,
                                                     args.runtime) for node in missing}
                        for node, future in pending.items():
                            try:
                                opened[node] = future.result()
                            except (worker.Blocked, OSError, subprocess.SubprocessError, ssm.TransportError) as exc:
                                print(f"{stack.id}: SSM routes pending for {node} ({exc})", flush=True)
                    current = {**kept, **opened}
                    routes.replace(endpoints({**active, stack.id: current}), device, gateway, subnet)
                    active[stack.id] = current
                    opened = {}
                    close_paths(path for node, path in previous.items() if node not in kept)
                    print(f"{stack.id}: {len(current)}/{len(targets)} registered SSM nodes", flush=True)
                except worker.Blocked as exc:
                    if str(exc) != "terraform_busy":
                        print(f"{stack.id}: source temporarily unavailable ({exc})", flush=True)
                except (OSError, ValueError, KeyError, subprocess.SubprocessError, ssm.TransportError) as exc:
                    close_paths(opened.values())
                    print(f"{stack.id}: private routes unavailable ({type(exc).__name__})", flush=True)
            stopping.wait(12)
    finally:
        try:
            routes.close()
        finally:
            close_paths(node for nodes in active.values() for node in nodes.values())


if __name__ == "__main__":
    main()
