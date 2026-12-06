"""Prepare the read-only audit source and an authorized local SSH identity."""

import argparse
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

# Use the same dotenv handling as the team installer.
SETTINGS_PATH = Path(__file__).resolve().parents[5] / "deploy" / "scripts"
sys.path.insert(0, str(SETTINGS_PATH))
from compose_settings import ASSIGNMENT, entries, value, write_private


STACK_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,127}")


def git(repo, *args):
    return subprocess.run(
        ["git", "-c", "protocol.file.allow=always", "-C", str(repo), *args],
        text=True, capture_output=True, stdin=subprocess.DEVNULL, timeout=90, check=False,
    )


def require_git(repo, *args):
    result = git(repo, *args)
    if result.returncode:
        raise ValueError("CCE Git 경로와 승인된 리비전을 확인하세요.")
    return result.stdout.strip()


def public_key(raw):
    parts = raw.strip().split()
    if len(parts) < 2 or not parts[0].startswith(("ssh-", "ecdsa-")):
        raise ValueError("Terraform 또는 VM의 SSH 공개 키 형식을 확인하세요.")
    return tuple(parts[:2])


def check_applied_keys(states, key):
    expected = set()
    for state in states:
        data = json.loads(state.read_text(encoding="utf-8"))
        resources = data.get("resources", [])
        pairs = {}
        used = set()
        for resource in resources:
            for instance in resource.get("instances", []):
                attrs = instance.get("attributes") or {}
                name = attrs.get("key_name")
                if resource.get("type") == "aws_key_pair" and name and attrs.get("public_key"):
                    pairs[name] = public_key(attrs["public_key"])
                if resource.get("type") == "aws_instance" and attrs.get("id") and name:
                    used.add(name)
        if used - pairs.keys():
            raise ValueError("등록된 EC2의 공개 키를 확인할 수 있는 적용 완료 Terraform 상태 파일이 필요합니다.")
        expected.update(pairs[name] for name in used)
    if not expected:
        raise ValueError("적용된 EC2와 공개 키가 기록된 Terraform 상태 파일을 지정하세요.")
    if expected != {key}:
        raise ValueError("VM의 CCE SSH 키가 Terraform에 기록된 EC2 공개 키와 일치하지 않습니다.")


def backup_then_write(path, content):
    backup = path.with_name(f"{path.name}.before-cce")
    if not backup.exists():
        write_private(backup, path.read_text(encoding="utf-8"))
    write_private(path, content)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--ops", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--states", required=True)
    parser.add_argument("--stack-map", required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if not os.getuid():
        raise ValueError("CCE 준비는 운영 중인 관리 콘솔의 일반 운영자 계정으로 실행하세요.")

    source = args.checkout.resolve()
    revision = require_git(source, "rev-parse", "--verify", "--end-of-options", f"{args.revision}^{{commit}}")
    require_git(source, "cat-file", "-e", f"{revision}:ansible/audit/files/cce_checks.py")
    old_env = args.env_file.read_text(encoding="utf-8")
    settings = entries(old_env)
    configured_ids = (
        int(value(settings.get("MGMT_UID", str(os.getuid())))),
        int(value(settings.get("MGMT_GID", str(os.getgid())))),
    )
    if configured_ids != (os.getuid(), os.getgid()):
        raise ValueError("관리 콘솔의 MGMT_UID/GID와 같은 운영자 계정에서 실행하세요.")

    registry_path = args.ops / "inventory/stacks.json"
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    mapping = json.loads(args.stack_map)
    stack_ids = [stack["stack_id"] for stack in registry["stacks"]]
    web_registry = args.ops / "terraform/web-stacks.json"
    web_ids = [stack["stack_id"] for stack in json.loads(web_registry.read_text(encoding="utf-8"))["stacks"]] if web_registry.is_file() else []
    if not (stack_ids or web_ids) or set(mapping) - set(stack_ids):
        raise ValueError("SSM 게시 디렉터리 매핑은 등록된 스택 ID만 사용해야 합니다.")
    ssm_dir = value(settings.get("MGMT_PROMETHEUS_SSM_HOST", ""))
    auto_cce = bool(ssm_dir) and (Path(ssm_dir) / "cce-targets.json").is_file()
    registry_changed = False
    for stack in registry["stacks"]:
        publisher = mapping.get(stack["stack_id"], stack["stack_id"])
        if not STACK_ID.fullmatch(publisher):
            raise ValueError("SSM 인벤토리 ID 형식을 확인하세요.")
        if not stack.get("audit_nodes_file") and (not auto_cce or stack["stack_id"] in mapping):
            stack["audit_nodes_file"] = f"class-{publisher}/audit-aws.json"
            registry_changed = True

    key_name = value(settings.get("MGMT_AUDIT_SSH_KEY", "/run/audit-auth/node_key"))
    if not re.fullmatch(r"/run/audit-auth/[a-zA-Z0-9_.-]+", key_name) or Path(key_name).name in (".", ".."):
        raise ValueError("MGMT_AUDIT_SSH_KEY에는 /run/audit-auth 아래의 단일 파일 이름을 지정하세요.")
    key = args.ops / "ssh" / Path(key_name).name
    original_key = key if key.is_file() else args.ops / "ssh/team-terraform"
    if not original_key.is_file():
        raise ValueError("Terraform에 등록한 워크로드 SSH 키 파일을 VM에 준비하세요.")
    try:
        derived = subprocess.run(
            ["ssh-keygen", "-y", "-P", "", "-f", str(original_key)],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10, check=True,
        ).stdout
    except subprocess.SubprocessError:
        raise ValueError("VM의 SSH 키는 운영자만 읽을 수 있어야 하며 무인 실행이 가능해야 합니다.") from None
    states = [Path(path) for path in json.loads(args.states)] or sorted((args.ops / "terraform").glob("*/terraform.tfstate"))
    check_applied_keys(states, public_key(derived))

    audit_repo = (args.env_file.parent / value(
        settings.get("MGMT_AUDIT_REPO_DIR", str(args.ops / "ansible"))
    )).resolve()
    if audit_repo == source or audit_repo in source.parents:
        raise ValueError("점검 소스를 쓸 별도 MGMT_AUDIT_REPO_DIR을 지정하세요.")
    ref = f"refs/tags/albatross-cce-{revision}"
    has_git = (audit_repo / ".git").is_dir() or (audit_repo / ".git").is_file()
    pinned = has_git and git(audit_repo, "rev-parse", "--verify", ref).stdout.strip() == revision
    has_revision = has_git and git(audit_repo, "cat-file", "-e", f"{revision}^{{commit}}").returncode == 0
    key_changed = not key.is_file() or stat.S_IMODE(key.stat().st_mode) != 0o600
    env_changed = (value(settings.get("MGMT_AUDIT_REVISION", "")) != revision
                   or value(settings.get("MGMT_STACKS_FILE", "")) != "/etc/albatross/stacks.json")
    if not args.check:
        audit_repo.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not has_git:
            require_git(audit_repo, "init", "--quiet")
        if not has_revision:
            require_git(audit_repo, "fetch", "--no-tags", "--no-write-fetch-head", source.as_uri(), revision)
        if not pinned:
            require_git(audit_repo, "update-ref", ref, revision)
        if not key.is_file():
            write_private(key, original_key.read_text(encoding="utf-8"))
        if key_changed:
            key.chmod(0o600)
        if registry_changed:
            backup_then_write(registry_path, json.dumps(registry, ensure_ascii=False, indent=2) + "\n")
        if env_changed:
            prepared = {"MGMT_AUDIT_REVISION": revision, "MGMT_STACKS_FILE": "/etc/albatross/stacks.json"}
            env_lines = [line for line in old_env.splitlines()
                         if not ((match := ASSIGNMENT.fullmatch(line)) and match[1] in prepared)]
            env_lines.extend(f"{key}={raw}" for key, raw in prepared.items())
            backup_then_write(args.env_file, "\n".join(env_lines) + "\n")
    print(json.dumps({"changed": not pinned or not has_revision or key_changed or registry_changed or env_changed,
                      "revision": revision, "stacks": [*stack_ids, *web_ids]}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"CCE 준비를 완료하지 못했습니다. {error}")
