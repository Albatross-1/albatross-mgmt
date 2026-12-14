#!/usr/bin/python3.12
from base64 import urlsafe_b64decode
from contextlib import ExitStack
import importlib.util
import ipaddress
import json
from pathlib import Path
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from urllib.request import urlopen

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

# Keep the old standalone receiver usable with its original sibling files.
TOOLS = Path(__file__).with_name("install-node.py").parent
if not (TOOLS / "install-node.py").is_file():
    TOOLS = Path(__file__).resolve().parents[3] / "api/deploy/delivery/files"
sys.path.insert(0, str(TOOLS))
from release_archive import MAX_BYTES, unpack


WORKER_ENV = Path("/etc/albatross/ansible-web.env")
INSTALLER = TOOLS / "install-node.py"
ARCHIVE = TOOLS / "release_archive.py"
ISSUER = "https://token.actions.githubusercontent.com"
REPOSITORIES = {
    "web": ("Albatross-1/example-fe", "1471434278"),
    "api": ("Albatross-1/example-be", "1471434694"),
}


def line(message):
    try:
        print(message, flush=True)
    except BrokenPipeError:
        pass


def load_worker():
    environment = dict(line.split("=", 1) for line in WORKER_ENV.read_text().splitlines()
                       if line.startswith(("ALBATROSS_ANSIBLE_WORKER=", "ALBATROSS_ANSIBLE_CONFIG=", "PYTHONPATH=")))
    source = Path(environment["ALBATROSS_ANSIBLE_WORKER"])
    config = json.loads(Path(environment["ALBATROSS_ANSIBLE_CONFIG"]).read_text())
    sys.path[:0] = [str(source.parents[2]), *environment.get("PYTHONPATH", "").split(":")]
    spec = importlib.util.spec_from_file_location("deployment_worker", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    enroll = module.load_source("ssh_enrollment", source.parent.parent / "ssh_enrollment.py")
    ssm = module.load_source("ssm_transport", source.with_name("ssm-transport.py"))
    releases = module.load_source("github_release_assets", source.with_name("github-release-assets.py"))
    return module, SimpleNamespace(config=config, ops=Path(config["ops"]), enrollment=enroll, ssm=ssm, releases=releases)


def base64url(value):
    return urlsafe_b64decode(value + b"=" * (-len(value) % 4))


def verify_workflow(source, role, revision):
    token = source.readline(16385).rstrip(b"\n")
    try:
        if not re.fullmatch(rb"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", token):
            raise ValueError
        header, payload, signature = token.split(b".")
        headers = json.loads(base64url(header))
        if headers["alg"] != "RS256":
            raise ValueError
        with urlopen(ISSUER + "/.well-known/jwks", timeout=8) as response:
            keys = json.loads(response.read(256_000))["keys"]
        key = next(key for key in keys if key["kid"] == headers["kid"] and key["kty"] == "RSA")
        exponent, modulus = (int.from_bytes(base64url(key[field].encode()), "big") for field in ("e", "n"))
        public_key = rsa.RSAPublicNumbers(exponent, modulus).public_key()
        public_key.verify(base64url(signature), header + b"." + payload, padding.PKCS1v15(), hashes.SHA256())
        claims = json.loads(base64url(payload))
        repository, repository_id = REPOSITORIES[role]
        expected = {
            "iss": ISSUER, "aud": "albatross-example-deploy",
            "repository": repository, "repository_id": repository_id, "repository_visibility": "public",
            "ref": "refs/heads/main", "event_name": "push", "sha": revision, "workflow_sha": revision,
            "workflow_ref": f"{repository}/.github/workflows/deploy-example.yml@refs/heads/main",
            "runner_environment": "self-hosted",
        }
        now = int(time.time())
        if any(claims.get(key) != value for key, value in expected.items()):
            raise ValueError
        if not all(type(claims[k]) is int for k in ("iat", "nbf", "exp")):
            raise ValueError
        if not (now - 900 <= claims["iat"] <= now + 30 and claims["nbf"] <= now + 30 < claims["exp"] + 60):
            raise ValueError
    except Exception:
        raise ValueError("GitHub push workflow identity could not be verified") from None


def checked(args, seconds, input_text=None):
    input_options = {"stdin": subprocess.DEVNULL} if input_text is None else {"input": input_text}
    result = subprocess.run(args, check=True, timeout=seconds, **input_options,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return result.stdout.strip()


class Node:
    def __init__(self, stack, node, address, account, known_hosts, port=None):
        self.stack = stack.id
        self.id = node
        self.address = address
        self.distribution = {"Amazon": "Amazon Linux", "Ubuntu": "Ubuntu"}[stack.config["distribution"]]
        self.endpoint = f"{account}@{address}"
        self.options = [
            "-F", "/dev/null", "-i", stack.config["ssh_key"],
            "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={known_hosts}",
            "-o", "GlobalKnownHostsFile=/dev/null", "-o", f"HostKeyAlias={node}",
            "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes", "-o", "ForwardAgent=no",
            "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=3",
        ]
        if port:
            self.options += ["-o", "HostName=127.0.0.1", "-o", f"Port={port}"]
        self.remote = None

    def ssh(self, arguments, timeout=60, input_text=None):
        return checked(["ssh", *self.options, self.endpoint, shlex.join(arguments)], timeout, input_text)

    def upload(self, payload):
        self.remote = self.ssh(["mktemp", "-d", "/tmp/albatross-release.XXXXXXXX"])
        if not re.fullmatch(r"/tmp/albatross-release\.[A-Za-z0-9]{8}", self.remote):
            self.remote = None
            raise ValueError("Unexpected node staging path")
        inputs = [str(INSTALLER), str(ARCHIVE)]
        if payload is not None:
            inputs.append(str(payload))
        checked(["scp", *self.options, "-r", *inputs,
                 f"{self.endpoint}:{self.remote}/"], 120)

    def perform(self, action, role, revision, input_text=None):
        timeout = 830 if action == "prepare" and role == "api" else 100
        try:
            return self.ssh(["sudo", "-n", "/usr/bin/python3", f"{self.remote}/{INSTALLER.name}",
                             action, role, revision, self.address, self.id, self.distribution, self.remote],
                            timeout, input_text)
        except (subprocess.SubprocessError, OSError) as error:
            diagnostic = getattr(error, "stderr", None)
            detail = diagnostic.strip() if isinstance(diagnostic, str) else ""
            if not re.fullmatch(r"Node [a-z]+ failed \((?:[A-Za-z0-9_]+|Nginx login verification: [A-Za-z, ]+)\)", detail):
                detail = type(error).__name__
            raise RuntimeError(f"{self.stack} {self.id} {action} failed: {detail}") from error

    def cleanup(self):
        if self.remote:
            try:
                self.ssh(["sudo", "-n", "/usr/bin/rm", "-rf", "--", self.remote], 15)
            except (OSError, subprocess.SubprocessError):
                line(f"{self.stack} {self.id}: remote staging cleanup failed")


def running_nodes(stack, role, directory, locks):
    state = json.loads(stack.state())
    if not state.get("resources"):
        line(f"{stack.id}: no provisioned stack")
        return []
    _, outputs, vpc, _ = stack.outputs()
    hosts = outputs["deployment_inventory"]["value"]["all"]["children"][role]["hosts"]
    live = {node: item for node, item in stack.live_nodes().items()
            if any(tag["Key"] == "Role" and tag["Value"] == role for tag in item.get("Tags", []))}
    if set(live) != set(hosts):
        raise ValueError(f"{stack.id}: AWS and Terraform inventory disagree")
    targets = {}
    for node, host in hosts.items():
        item = live[node]
        address = host["ansible_host"]
        account = host["ansible_user"]
        if (node != host["albatross_node_id"] or not re.fullmatch(r"i-[a-f0-9]{8,17}", node)
                or item["VpcId"] != vpc or not stack.tagged(item)
                or item["PrivateIpAddress"] != address or ipaddress.IPv4Address(address) not in stack.network
                or account not in {"ec2-user", "ubuntu"}):
            raise ValueError(f"{stack.id}: target identity mismatch")
        if item["State"]["Name"] == "running":
            targets[node] = (address, role)
    if not targets:
        line(f"{stack.id}: no running {role} EC2")
        return []
    directory.mkdir(mode=0o700)
    ports = locks.enter_context(stack.connections(vpc, targets, directory))
    return [
        Node(stack, node, address, hosts[node]["ansible_user"], directory / "known-hosts", ports.get(node))
        for node, (address, _) in sorted(targets.items())
    ]


def deploy(role, revision, directory, payload, module, worker):
    nodes = []
    active = []
    changed = []
    with ExitStack() as locks:
        stacks = []
        for stack_id in sorted(worker.config["stacks"]):
            stack = module.Stack(worker, stack_id)
            locks.enter_context(stack.reserve(wait=900))
            stacks.append(stack)
        for stack in stacks:
            nodes.extend(running_nodes(stack, role, directory / stack.id, locks))
        try:
            for node in nodes:
                node.upload(payload)
                if node.perform("probe", role, revision) == "active":
                    active.append(node)
                else:
                    line(f"{node.stack} {node.id}: {role} service is stopped")
            if active and payload is None:
                release = worker.releases.PrivateReleaseAssets(worker.config["github_releases"])
                selected = release.resolve(role, revision)
                for node in active:
                    node.perform("download", role, revision, json.dumps(release.download(selected)))
            for node in active:
                node.perform("prepare", role, revision)
            for node in active:
                changed.append(node)
                node.perform("activate", role, revision)
                line(f"{node.stack} {node.id} {node.address}: {role} {revision} verified")
        except BaseException:
            for node in reversed(changed):
                try:
                    node.perform("rollback", role, revision)
                    line(f"{node.stack} {node.id}: previous release restored")
                except (RuntimeError, OSError):
                    line(f"{node.stack} {node.id}: rollback failed")
            raise
        else:
            if role == "api":
                for node in changed:
                    try:
                        node.perform("complete", role, revision)
                    except RuntimeError:
                        line(f"{node.stack} {node.id}: old release cleanup deferred")
        finally:
            for node in nodes:
                node.cleanup()
    if not active:
        line(f"No running {role} services were eligible for deployment.")


def main():
    role, revision = sys.argv[1:]
    if role not in {"web", "api"} or not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise ValueError("Invalid release identification")
    verify_workflow(sys.stdin.buffer, role, revision)
    with tempfile.TemporaryDirectory(prefix="albatross-push-") as temporary:
        directory = Path(temporary)
        module, worker = load_worker()
        if worker.config.get("github_releases"):
            if len(sys.stdin.buffer.read(MAX_BYTES + 1)) > MAX_BYTES:
                raise ValueError("Compressed artifact exceeds size limit")
            payload = None
        else:
            payload = unpack(sys.stdin.buffer, role, directory)
        deploy(role, revision, directory, payload, module, worker)


def interrupted(_, __):
    raise RuntimeError("Release interrupted")


if __name__ == "__main__":
    for termination in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(termination, interrupted)
    try:
        main()
    except (ValueError, RuntimeError) as error:
        line(f"Deployment failed: {error}")
        sys.exit(1)
    except Exception as error:
        line(f"Deployment failed ({type(error).__name__})")
        sys.exit(1)
