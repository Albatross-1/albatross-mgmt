"""Move supported settings from older Compose installations into deploy/.env."""

import argparse
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from uuid import uuid4


ASSIGNMENT = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")
PROMETHEUS_SSM_PUBLICATION = Path("/run/albatross-prometheus-ssm")
IMAGES = {
    "MGMT_FE_IMAGE": "ghcr.io/albatross-1/albatross-mgmt-web:latest",
    "MGMT_API_IMAGE": "ghcr.io/albatross-1/albatross-mgmt-api:latest",
    "MGMT_WORKER_IMAGE": "ghcr.io/albatross-1/albatross-mgmt-api:latest",
}
ANSIBLE_KEYS = {
    "MGMT_ANSIBLE_WEB_STATE_HOST", "MGMT_ANSIBLE_WEB_STACKS",
    "MGMT_ANSIBLE_DEPLOY_REVISION", "MGMT_ANSIBLE_WORKTREE_DIR",
}
TERRAFORM_KEYS = {
    "MGMT_TERRAFORM_TARGETS_HOST", "MGMT_TERRAFORM_RUN_HOST",
    "MGMT_TERRAFORM_AMAZON_HOST", "MGMT_TERRAFORM_UBUNTU_HOST",
    "MGMT_TERRAFORM_BROWSER_ORIGIN",
}


def entries(text):
    return {match[1]: match[2].strip() for line in text.splitlines()
            if (match := ASSIGNMENT.fullmatch(line))}


def value(raw):
    if len(raw) > 1 and raw[0] in "'\"":
        closing = raw.find(raw[0], 1)
        if closing != -1:
            return raw[1:closing]
    return re.split(r"\s+#", raw, maxsplit=1)[0].strip()


def read(path):
    return entries(path.read_text(encoding="utf-8")) if path and path.is_file() else {}


def ops_path(path, settings):
    configured = os.environ.get("MGMT_OPS_DIR") or value(settings.get("MGMT_OPS_DIR", "./ops"))
    return (path.parent / configured).resolve()


def existing_aws_profile(ops):
    aws = ops / "aws"
    login_home = aws / "login-home"
    if login_home.is_symlink() or login_home.is_dir():
        return "albatross-team"
    for filename in ("config", "credentials"):
        path = aws / filename
        if path.is_file() and re.search(r"(?m)^\s*\[default\][ \t]*$",
                                        path.read_text(encoding="utf-8-sig")):
            return "default"
    return None


def aws_profile_change(path, settings):
    if not value(settings.get("AWS_PROFILE", "")):
        if profile := existing_aws_profile(ops_path(path, settings)):
            return {"AWS_PROFILE": profile}
    return {}


def monitoring_mount_change(settings):
    key = "MGMT_PROMETHEUS_SSM_HOST"
    if key not in settings and key not in os.environ and (PROMETHEUS_SSM_PUBLICATION / "status.json").is_file():
        return {key: str(PROMETHEUS_SSM_PUBLICATION)}
    return {}


def manages_monitoring(settings):
    host = os.environ.get("MGMT_PROMETHEUS_SSM_HOST", settings.get("MGMT_PROMETHEUS_SSM_HOST"))
    url = os.environ.get("MGMT_PROMETHEUS_URL", settings.get("MGMT_PROMETHEUS_URL", ""))
    return (host is None and not value(url)) or (
        host is not None and value(host) == str(PROMETHEUS_SSM_PUBLICATION)
    )


def monitoring_settings(path, settings):
    ops = ops_path(path, settings)
    api_gid = os.environ.get("MGMT_GID") or value(settings.get("MGMT_GID", "")) or "1000"
    profile = (os.environ.get("AWS_PROFILE") or value(settings.get("AWS_PROFILE", ""))
               or existing_aws_profile(ops) or "albatross-team")
    aws_home = ops / "aws"
    if profile == "albatross-team":
        aws_home /= "login-home"
        profile = "albatross"
    return {"ops": str(ops), "api_gid": int(api_gid), "aws_home": str(aws_home), "aws_profile": profile}


def write_private(path, content):
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(content)
            file.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def sync_telegram_file(path, settings):
    """Only the API sees this existing read-only directory. Never render secrets in Compose."""
    target = ops_path(path, settings) / "secrets/console-auth/telegram.json"
    token = value(settings.get("TELEGRAM_BOT_TOKEN", "")).strip()
    chat = value(settings.get("TELEGRAM_CHAT_ID", "")).strip()
    if not token and not chat and not target.exists():
        return
    payload = {"token": token, "chat": chat, "prefix": value(settings.get("TELEGRAM_SSM_PREFIX", "")).strip()}
    if target.is_symlink() or target.parent.is_symlink() or target.parent.parent.is_symlink():
        raise ValueError("Telegram 설정 파일의 경로를 확인하세요.")
    if target.exists():
        try:
            current = json.loads(target.read_text(encoding="utf-8"))
            if not isinstance(current, dict) or not current.pop("generation", None) or current.keys() != payload.keys():
                raise ValueError
        except ValueError:
            raise ValueError("기존 telegram.json이 자동 생성 파일인지 확인하세요.") from None
        if not token and not chat:
            target.unlink()
            return
        if current == payload and target.stat().st_mode & 0o777 == 0o600:
            return
    if token or chat:
        # Bind approval to a random generation, never a digest of the secret.
        write_private(target, json.dumps({**payload, "generation": str(uuid4())}))


def write_changes(path, old, changes, remove=()):
    updated = [line for line in old.splitlines()
               if not ((match := ASSIGNMENT.fullmatch(line)) and (match[1] in changes or match[1] in remove))]
    updated.extend(f"{key}={raw}" for key, raw in changes.items())
    backup = path.with_name(".env.before-single-compose")
    if not backup.exists():
        write_private(backup, old)
    write_private(path, "\n".join(updated) + "\n")


def update(path, args):
    old = path.read_text(encoding="utf-8")
    settings = entries(old)
    ops = ops_path(path, settings)
    incoming = {}

    for key, raw in read(args.legacy_images or path.with_name(".env.images")).items():
        if key in IMAGES and value(raw) not in ("", IMAGES[key]):
            incoming[key] = raw

    for legacy, keys in (
        (args.legacy_ansible or ops / "ansible-team.env", ANSIBLE_KEYS),
        (args.legacy_terraform, TERRAFORM_KEYS),
    ):
        incoming.update({key: raw for key, raw in read(legacy).items() if key in keys and value(raw)})

    if value(settings.get("MGMT_PROMETHEUS_SSM", "")) == "1":
        incoming["MGMT_PROMETHEUS_SSM_HOST"] = "/run/albatross-prometheus-ssm"
    if value(settings.get("MGMT_TERRAFORM_TARGETS_HOST", incoming.get("MGMT_TERRAFORM_TARGETS_HOST", ""))):
        incoming["MGMT_TERRAFORM_TARGETS_FILE"] = "/run/terraform-targets.json"
        incoming["MGMT_TERRAFORM_RUN_DIR"] = "/var/lib/albatross-terraform"

    changes = {key: raw for key, raw in incoming.items() if key not in settings}
    if "MGMT_IMAGE_TAG" not in settings:
        changes["MGMT_IMAGE_TAG"] = "latest"
    changes.update(aws_profile_change(path, settings))
    changes.update(monitoring_mount_change(settings))
    profiles = value(settings.get("COMPOSE_PROFILES", "")).split(",")
    profiles = [profile.strip() for profile in profiles if profile.strip()]
    remove = settings.keys() & {
        "MGMT_HTTP_BIND", "MGMT_PERSONAL_RECOVERY", "MGMT_PROMETHEUS_SSM",
        "MGMT_TERRAFORM_CONFIGURATIONS_HOST", "MGMT_TERRAFORM_WORKTREE_HOST",
    }
    recovery = args.personal_recovery
    if recovery is None and "COMPOSE_PROFILES" not in settings:
        if value(settings.get("MGMT_PERSONAL_RECOVERY", "")) == "1":
            recovery = "true"
    if recovery is not None:
        if recovery == "false" and "personal-recovery" in profiles and "MGMT_GATEWAY_PORT" in settings:
            remove.add("MGMT_GATEWAY_PORT")
        profiles = [profile for profile in profiles if profile != "personal-recovery"]
        if recovery == "true":
            profiles.append("personal-recovery")
        new_profiles = ",".join(profiles)
        if "COMPOSE_PROFILES" not in settings or new_profiles != value(settings["COMPOSE_PROFILES"]):
            changes["COMPOSE_PROFILES"] = new_profiles

    if "personal-recovery" in profiles:
        if "MGMT_PERSONAL_BACKEND_PORT" in settings and "MGMT_GATEWAY_PORT" not in settings:
            changes["MGMT_GATEWAY_PORT"] = value(settings["MGMT_PERSONAL_BACKEND_PORT"])
        if "MGMT_PERSONAL_BACKEND_PORT" in settings:
            remove.add("MGMT_PERSONAL_BACKEND_PORT")

    if (changes or remove) and not args.check:
        write_changes(path, old, changes, remove)
    return len(changes) + len(remove)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=Path(".env"))
    parser.add_argument("--legacy-images", type=Path)
    parser.add_argument("--legacy-ansible", type=Path)
    parser.add_argument("--legacy-terraform", type=Path)
    parser.add_argument("--personal-recovery", choices=("true", "false"))
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--ops-path", action="store_true")
    parser.add_argument("--aws-profile-only", action="store_true")
    parser.add_argument("--runtime-defaults", action="store_true")
    parser.add_argument("--monitoring-settings", action="store_true")
    parser.add_argument("--manages-monitoring", action="store_true")
    args = parser.parse_args()
    if args.ops_path:
        print(ops_path(args.file.resolve(), read(args.file)))
    elif args.monitoring_settings:
        path = args.file.resolve()
        print(json.dumps(monitoring_settings(path, read(path))))
    elif args.manages_monitoring:
        raise SystemExit(0 if manages_monitoring(read(args.file)) else 1)
    elif args.aws_profile_only or args.runtime_defaults:
        path = args.file.resolve()
        old = path.read_text(encoding="utf-8")
        settings = entries(old)
        changes = aws_profile_change(path, settings)
        if args.runtime_defaults:
            changes.update(monitoring_mount_change(settings))
            if not args.check:
                sync_telegram_file(path, settings)
        if changes and not args.check:
            write_changes(path, old, changes)
        print(len(changes))
    else:
        print(update(args.file, args))


if __name__ == "__main__":
    main()
