"""Bind release-owned Compose files to a release without moving VM data."""

import argparse
import json
from pathlib import Path
import sys


RELEASE_PATHS = ("deploy/ansible/files", "deploy/monitoring", "deploy/scripts", "db/sql")
STATE_PATHS = {
    "/etc/albatross", "/run/aws", "/run/git-auth", "/run/audit-auth", "/run/secrets/db_password",
    "/run/secrets/console-auth", "/srv/audit-checkout", "/srv/team-terraform", "/run/terraform-targets.json",
    "/srv/terraform/amazon", "/srv/terraform/ubuntu", "/var/lib/albatross-terraform",
    "/var/lib/albatross-ansible-web", "/run/recovery", "/opt/albatross/team-terraform.pub",
}
STATE_SETTINGS = {
    "api": ("AWS_PROFILE", "MGMT_DB_NAME", "MGMT_DB_USER"),
    "postgres": ("POSTGRES_DB", "POSTGRES_USER"),
    "worker": ("MGMT_DB_NAME", "MGMT_DB_USER"),
}
SANDBOX_DIRECTORY = "/run/albatross-terraform"
IMAGES = {"gateway": "MGMT_FE_IMAGE", "api": "MGMT_API_IMAGE", "schema": "MGMT_API_IMAGE",
          "worker": "MGMT_WORKER_IMAGE", "personal-recovery": "MGMT_API_IMAGE",
          "personal-recovery-ingress": "MGMT_FE_IMAGE", "db-recovery": "MGMT_API_IMAGE"}


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def release_overlay(config, checkout, root, ops, pins):
    # The original project directory resolves the user's relative overrides and source mounts.
    # Substitute only paths belonging to the published Compose implementation.
    updated = {}
    for name, service in config["services"].items():
        changes = {}
        if name in IMAGES:
            changes["image"] = pins[IMAGES[name]]
        for volume in service.get("volumes", []):
            if volume["type"] != "bind":
                continue
            source = Path(volume["source"])
            if source.is_relative_to(ops) or not source.is_relative_to(checkout):
                continue
            relative = source.relative_to(checkout)
            if any(relative.is_relative_to(path) for path in RELEASE_PATHS):
                bundled = root / relative
                if not bundled.exists():
                    raise ValueError(f"릴리스 파일을 찾을 수 없습니다. {relative}")
                changes.setdefault("volumes", []).append({**volume, "source": str(bundled)})
        if changes:
            updated[name] = changes
    return {"services": updated}


def missing_mounts(config, *, before_sandbox=False):
    missing = []
    for name, service in config["services"].items():
        for volume in service.get("volumes", ()):
            if volume["type"] != "bind":
                continue
            source, target = volume["source"], volume["target"]
            if before_sandbox and (name, source, target) == ("api", SANDBOX_DIRECTORY, SANDBOX_DIRECTORY):
                continue
            if not Path(source).exists():
                missing.append((source, name, target))
    return missing


def verify_continuity(config, previous):
    for container in previous:
        name = container["service"]
        if name not in STATE_SETTINGS:
            continue
        if name not in config["services"]:
            raise ValueError(f"기존 관리 서비스가 릴리스에서 빠졌습니다. {name}")
        service = config["services"][name]
        mounts = {volume["target"]: volume for volume in service.get("volumes", [])}
        for volume in container["mounts"]:
            target = volume["Destination"]
            if volume["Type"] != "bind" or target not in STATE_PATHS:
                continue
            new = mounts.get(target, {})
            if new.get("type") != "bind" or Path(new["source"]).resolve() != Path(volume["Source"]).resolve():
                raise ValueError(f"기존 VM의 운영 마운트가 달라졌습니다. {name} {target}")
        current = dict(setting.split("=", 1) for setting in container["environment"] if "=" in setting)
        for key in STATE_SETTINGS[name]:
            if key in current and current[key] != service.get("environment", {}).get(key):
                raise ValueError(f"기존 VM의 운영 설정이 달라졌습니다. {name} {key}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    overlay = commands.add_parser("overlay")
    for key in ("config", "checkout", "root", "ops", "pins", "output"):
        overlay.add_argument(f"--{key}", type=Path, required=True)
    verify = commands.add_parser("verify")
    for key in ("config", "previous"):
        verify.add_argument(f"--{key}", type=Path, required=True)
    mounts = commands.add_parser("check-mounts")
    mounts.add_argument("--before-sandbox", action="store_true")
    args = parser.parse_args()
    try:
        if args.action == "check-mounts":
            absent = missing_mounts(json.load(sys.stdin), before_sandbox=args.before_sandbox)
            for source, service, target in absent:
                print(f"마운트 원본이 없습니다. {source} ({service} → {target})", file=sys.stderr)
            return 1 if absent else 0
        config = load(args.config)
        if args.action == "overlay":
            pins = dict(line.split("=", 1) for line in args.pins.read_text().splitlines() if line)
            data = release_overlay(config, args.checkout, args.root, args.ops, pins)
            args.output.write_text(json.dumps(data) + "\n", encoding="utf-8")
        else:
            verify_continuity(config, load(args.previous))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
