#!/usr/bin/env python3
"""기존 Unix 소켓과 스택 잠금을 유지하면서 관리 VM에서 Terraform을 실행한다."""

import argparse
import array
import json
import os
from pathlib import Path
import runpy
import select
import socket
import signal
import struct
import subprocess
import tempfile
import threading


ENVIRONMENT = {
    "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_REGION",
    "AWS_DEFAULT_REGION", "TF_VAR_project", "TF_VAR_aws_region", "TF_VAR_aws_account_id",
}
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


def reconnect_provider_cache(data_dir, cache):
    """기존 스택의 /cache 링크만 현재 스택 전용 캐시로 연결한다."""
    providers = data_dir / "providers"
    if not providers.is_dir():
        return
    for link in providers.glob("*/*/*/*/*"):
        if not link.is_symlink():
            continue
        previous = link.readlink()
        if not previous.is_relative_to("/cache"):
            continue
        relative = link.relative_to(providers)
        if previous != Path("/cache") / relative:
            raise ValueError("Unexpected provider link")
        # 체크아웃의 상위 경로가 바뀌어도 링크를 유지하도록 상대 경로로 바꾼다.
        with tempfile.TemporaryDirectory(dir=link.parent) as tmp:
            replacement = Path(tmp) / "host"
            replacement.symlink_to(os.path.relpath(cache / relative, link.parent))
            replacement.replace(link)


def host_command(settings, args, descriptors, request):
    mounts = mount_paths(settings)
    work, state, exchange, cache = (
        Path(mounted_path(path, descriptor, mounts))
        for path, descriptor in zip(request["paths"], descriptors[:4], strict=True)
    )
    # 이전 API도 같은 경로 토큰을 보낸다. 사용자 변수나 HCL 본문은 치환하지 않는다.
    plan = str(exchange / "plan")
    paths = {
        "-state=/state/terraform.tfstate": f"-state={state / 'terraform.tfstate'}",
        "-out=/exchange/plan": f"-out={plan}",
        "/exchange/plan": plan,
    }
    command = [settings.terraform, *(paths.get(arg, arg) for arg in args)]
    data_dir = work / ".albatross-terraform"
    reconnect_provider_cache(data_dir, cache)
    env = {key: value for key, value in request["env"].items() if key in ENVIRONMENT}
    env.update(HOME=str(Path.home()), PATH=f"{os.defpath}:/usr/local/bin:{Path.home()}/.local/bin",
               TF_DATA_DIR=str(data_dir), TF_CLI_CONFIG_FILE="/dev/null", TF_PLUGIN_CACHE_DIR=str(cache),
               TF_WORKSPACE="default", TF_IN_AUTOMATION="1", TF_INPUT="0", AWS_EC2_METADATA_DISABLED="true")
    if settings.ca:
        env["SSL_CERT_FILE"] = settings.ca
    if args[0] in {"init", "show"}:
        for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
            env.pop(key, None)
    elif request["key"] and "TF_VAR_project" in env:
        # 등록된 Albatross 구성만 팀 공개 키를 사용한다. 사용자 tfvars가 우선한다.
        key = Path(mounted_path("/opt/albatross/team-terraform.pub", descriptors[4], mounts))
        env["TF_VAR_ssh_public_key_file"] = str(key)
        if (work / "team-defaults.tf").is_file():
            env["TF_VAR_ssh_public_key"] = key.read_text().strip()
    return command, work, env


def stop_group(process):
    # 웹 연결이 끊기면 Terraform이 시작한 로컬 자식 프로세스도 정리한다.
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
    except ProcessLookupError:
        return
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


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
            command, work, environment = host_command(settings, arguments, descriptors, request)
            with subprocess.Popen(
                command, cwd=work, env=environment, stdin=subprocess.DEVNULL, start_new_session=True,
                stdout=descriptors[6], stderr=descriptors[7],
            ) as process:
                while process.poll() is None:
                    if select.select([connection], [], [], 0.1)[0]:
                        stop_group(process)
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
    parser.add_argument("--ca")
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
