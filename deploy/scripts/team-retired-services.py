"""Select containers from services removed from a managed Compose release."""

import argparse
import json
from pathlib import Path, PurePosixPath
import re
import sys


PROJECT = "com.docker.compose.project"
SERVICE = "com.docker.compose.service"
CONFIG_FILES = "com.docker.compose.project.config_files"
ONE_OFF = "com.docker.compose.oneoff"
CONTAINER_NUMBER = "com.docker.compose.container-number"

# This narrow fallback covers local monitoring from the v0.1.0–v0.1.3 team
# packages when a Git pull already replaced the former Compose files on disk.
LEGACY_MONITOR_IMAGES = {
    "grafana": "grafana/grafana:13.3.2",
    "prometheus": "prom/prometheus:v3.16.0",
}
LEGACY_BASE = ("compose.yaml", "compose.ghcr.yaml")
LEGACY_OVERLAYS = (
    "compose.ansible.yaml",
    "compose.team.yaml",
    "compose.terraform.yaml",
    "compose.terraform-configurations.yaml",
    "compose.personal-recovery.yaml",
)


def compose_project(config):
    if not isinstance(config, dict):
        raise ValueError("Compose configuration must be a JSON object.")
    name, services = config.get("name"), config.get("services")
    if not isinstance(name, str) or not name or not isinstance(services, dict) or not services:
        raise ValueError("Compose configuration must include a project name and services.")
    return name, set(services)


def legacy_monitor(record, image_config, labels, paths, project, service, directory):
    image = LEGACY_MONITOR_IMAGES.get(service)
    if directory is None or image is None:
        return False
    if image_config.get("Image") not in (image, f"docker.io/{image}", f"index.docker.io/{image}"):
        return False
    number = labels.get(CONTAINER_NUMBER, "")
    if not isinstance(number, str) or not re.fullmatch(r"[1-9][0-9]*", number):
        return False
    if record.get("Name") != f"/{project}-{service}-{number}":
        return False
    base = tuple(str(directory / name) for name in LEGACY_BASE)
    overlays = {str(directory / name) for name in LEGACY_OVERLAYS}
    return paths[:len(base)] == base and len(paths) == len(set(paths)) and set(paths[len(base):]) <= overlays


def retired_containers(previous, candidate, inventory, previous_paths, legacy_directory=None):
    project, old_services = compose_project(previous)
    new_project, new_services = compose_project(candidate)
    if project != new_project:
        raise ValueError("Previous and candidate Compose project names must match.")
    if not isinstance(inventory, list):
        raise ValueError("Container inventory must be a JSON array.")
    if not previous_paths or any(not path.startswith("/") or "," in path for path in previous_paths):
        raise ValueError("Previous Compose paths must be absolute and contain no commas.")
    if legacy_directory is not None and not legacy_directory.is_absolute():
        raise ValueError("Legacy Compose directory must be absolute.")

    retired = set()
    previous_paths = tuple(previous_paths)
    for record in inventory:
        if not isinstance(record, dict):
            continue
        ident, image_config = record.get("Id"), record.get("Config")
        if not isinstance(ident, str) or not re.fullmatch(r"[0-9a-f]{64}", ident) or not isinstance(image_config, dict):
            continue
        labels = image_config.get("Labels")
        if not isinstance(labels, dict) or labels.get(PROJECT) != project:
            continue
        one_off, service, files = labels.get(ONE_OFF), labels.get(SERVICE), labels.get(CONFIG_FILES)
        if not isinstance(one_off, str) or one_off.lower() != "false":
            continue
        if not isinstance(service, str) or service in new_services or not isinstance(files, str):
            continue
        paths = tuple(files.split(","))
        if (service in old_services and paths == previous_paths) or legacy_monitor(
            record, image_config, labels, paths, project, service, legacy_directory
        ):
            retired.add(ident)
    return sorted(retired)


def read_json(path):
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    select = commands.add_parser("select", help="Print exact Docker IDs for retired services.")
    select.add_argument("--previous", type=Path, required=True)
    select.add_argument("--candidate", type=Path, required=True, help="Resolved Compose config with all profiles.")
    select.add_argument("--inventory", type=Path, required=True)
    select.add_argument("--previous-compose-file", action="append", required=True)
    select.add_argument("--legacy-compose-dir", type=PurePosixPath)
    args = parser.parse_args()

    try:
        retired = retired_containers(
            read_json(args.previous), read_json(args.candidate), read_json(args.inventory),
            args.previous_compose_file, args.legacy_compose_dir,
        )
    except (OSError, ValueError) as exc:
        print(f"구형 컨테이너를 확인하지 못했습니다. {exc}", file=sys.stderr)
        return 1
    for ident in retired:
        print(ident)
    return 0


if __name__ == "__main__":
    sys.exit(main())
