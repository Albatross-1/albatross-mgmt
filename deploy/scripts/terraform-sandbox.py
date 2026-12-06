#!/usr/bin/env python3
"""Run a Terraform subprocess with an explicit view of the selected stack."""

import argparse
import array
import json
import os
from pathlib import Path
import runpy
import select
import socket
import stat
import struct
import subprocess
import threading


ENVIRONMENT = {
    "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_REGION",
    "AWS_DEFAULT_REGION", "TF_VAR_project", "TF_VAR_aws_region", "TF_VAR_aws_account_id",
}
STATE_FILES = {"terraform.tfstate", "terraform.tfstate.backup", ".terraform.tfstate.lock.info"}
COMMANDS = {"init", "plan", "show", "apply", "destroy"}
FD_COUNT = 8


def mount_paths(settings):
    if settings.fixture_root:
        return {settings.fixture_root: settings.fixture_root}
    deploy = settings.deploy
    helpers = runpy.run_path(str(deploy / "scripts/compose_settings.py"))
    env_file = deploy / ".env"
    environment = helpers["read"](env_file)
    ops = helpers["ops_path"](env_file, environment)
    return {
        Path("/srv/team-terraform"): ops / "terraform",
        Path("/opt/albatross/team-terraform-source"): deploy.parent / "terraform",
        Path("/opt/albatross/team-terraform.pub"): ops / "ssh/team-terraform.pub",
        **{Path(container): deploy / (helpers["value"](environment.get(variable, "")) or ops / relative)
           for container, variable, relative in (
               ("/srv/terraform/amazon", "MGMT_TERRAFORM_AMAZON_HOST", "terraform/amazon"),
               ("/srv/terraform/ubuntu", "MGMT_TERRAFORM_UBUNTU_HOST", "terraform/ubuntu"),
               ("/var/lib/albatross-terraform", "MGMT_TERRAFORM_RUN_HOST", "terraform/runs"),
           )},
    }


def mounted_path(container_path, descriptor, mounts):
    path = Path(container_path)
    for destination, host in mounts.items():
        if path.is_relative_to(destination):
            relative = path.relative_to(destination)
            candidate = host.resolve(strict=True) / relative
            resolved = candidate.resolve(strict=True)
            if candidate != resolved or not os.path.samestat(os.stat(resolved), os.fstat(descriptor)):
                break
            return str(resolved)
    raise ValueError("Terraform path differs from its Compose bind mount")


def sandbox(settings, args, descriptors, request):
    mounts = mount_paths(settings)
    locations = [mounted_path(path, descriptor, mounts)
                 for path, descriptor in zip(request["paths"], descriptors[:4], strict=True)]
    command = [
        settings.bwrap, "--unshare-all", "--share-net", "--die-with-parent", "--new-session", "--cap-drop", "ALL",
        "--dev", "/dev", "--tmpfs", "/tmp", "--dir", "/home/albatross",
        "--ro-bind", settings.terraform, "/bin/terraform", "--ro-bind", settings.ca, "/etc/ssl/certs/ca-certificates.crt",
        "--ro-bind", "/etc/resolv.conf", "/etc/resolv.conf",
    ]
    for source, destination in zip(locations, ("/work", "/state", "/exchange", "/cache"), strict=True):
        command.extend(("--bind", source, destination))
    state = descriptors[1]
    for name in os.listdir(state):
        mode = os.stat(name, dir_fd=state, follow_symlinks=False).st_mode
        if name in STATE_FILES and stat.S_ISREG(mode):
            continue
        if stat.S_ISDIR(mode):
            command.extend(("--tmpfs", f"/state/{name}"))
        elif stat.S_ISREG(mode):
            command.extend(("--ro-bind", "/dev/null", f"/state/{name}"))
        else:
            raise ValueError("Unexpected file in Terraform state directory")
    if request["key"]:
        path = "/opt/albatross/team-terraform.pub"
        command.extend(("--ro-bind", mounted_path(path, descriptors[4], mounts), path))
    return [*command, "--chdir", "/work", "--", "/bin/terraform", *args]


def handle(connection, settings):
    descriptors = array.array("i")
    with connection:
        try:
            peer = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
            if struct.unpack("3i", peer)[1] != os.getuid():
                return
            connection.settimeout(10)
            payload, ancillary, flags, _ = connection.recvmsg(32_768, socket.CMSG_SPACE(FD_COUNT * descriptors.itemsize))
            for level, kind, data in ancillary:
                if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                    descriptors.frombytes(data[:len(data) - len(data) % descriptors.itemsize])
            if flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC) or len(descriptors) != FD_COUNT:
                raise ValueError
            request = json.loads(payload)
            arguments = request["args"]
            if not arguments or arguments[0] not in COMMANDS:
                raise ValueError
            command = sandbox(settings, arguments, descriptors, request)
            environment = {key: value for key, value in request["env"].items() if key in ENVIRONMENT}
            environment.update(HOME="/home/albatross", PATH="/bin", TF_DATA_DIR="/work/.albatross-terraform",
                               TF_CLI_CONFIG_FILE="/dev/null", TF_PLUGIN_CACHE_DIR="/cache", TF_WORKSPACE="default",
                               TF_IN_AUTOMATION="1", TF_INPUT="0", AWS_EC2_METADATA_DISABLED="true")
            if arguments[0] in {"init", "show"}:
                for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
                    environment.pop(key, None)
            with subprocess.Popen(
                command, env=environment, stdin=subprocess.DEVNULL,
                stdout=descriptors[6], stderr=descriptors[7],
            ) as process:
                while process.poll() is None:
                    if select.select([connection], [], [], 0.1)[0]:
                        process.terminate()
                        try:
                            process.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            process.kill()
                        break
                connection.sendall(str(process.wait()).encode())
        except (OSError, ValueError, TypeError, KeyError):
            try:
                connection.sendall(b"125")
            except OSError:
                pass
        finally:
            for descriptor in descriptors:
                os.close(descriptor)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--socket", type=Path, required=True)
    locations = parser.add_mutually_exclusive_group(required=True)
    locations.add_argument("--deploy", type=Path)
    locations.add_argument("--fixture-root", type=Path)
    parser.add_argument("--terraform", default="/usr/local/bin/terraform")
    parser.add_argument("--bwrap", default="/usr/bin/bwrap")
    parser.add_argument("--ca", default="/etc/ssl/certs/ca-certificates.crt")
    args = parser.parse_args()
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
        args.socket.unlink(missing_ok=True)
        listener.bind(str(args.socket))
        args.socket.chmod(0o600)
        listener.listen(8)
        while True:
            connection, _ = listener.accept()
            threading.Thread(target=handle, args=(connection, args), daemon=True).start()


if __name__ == "__main__":
    main()
