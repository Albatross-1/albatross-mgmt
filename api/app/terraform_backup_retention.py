"""Find the managed DB backup records to detach during a web destroy."""

import json
import re
from dataclasses import dataclass

BUCKET_NAME = re.compile(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]")


@dataclass(frozen=True)
class BackupRetention:
    buckets: frozenset[str]
    backup_addresses: frozenset[str]
    other_addresses: frozenset[str]


def instance_address(resource: dict, instance: dict) -> str:
    address = f"{resource['type']}.{resource['name']}"
    if module := resource.get("module"):
        address = f"{module}.{address}"
    if (index := instance.get("index_key")) is not None:
        # Terraform parses the quoted index as HCL, including interpolation escapes.
        if isinstance(index, str):
            index = index.replace("${", "$${").replace("%{", "%%{")
        address += f"[{json.dumps(index, ensure_ascii=False)}]"
    return address


def backup_retention(state: dict, project: str, region: str) -> BackupRetention:
    output = (state.get("outputs", {}).get("database_recovery") or {}).get("value")
    registered = (
        output.get("backup_bucket")
        if isinstance(output, dict) and output.get("backup_project") == project and output.get("backup_region") == region
        else None
    )
    entries = [
        (resource, instance, instance.get("attributes") or {})
        for resource in state["resources"] if resource["mode"] == "managed"
        for instance in resource["instances"]
    ]
    buckets = set()
    for resource, _, attributes in entries:
        if resource["type"] != "aws_s3_bucket":
            continue
        name = attributes.get("id")
        if not isinstance(name, str) or not BUCKET_NAME.fullmatch(name):
            continue
        tags = attributes.get("tags_all") or attributes.get("tags") or {}
        # A previous partial destroy can remove the recovery output while leaving the tagged bucket.
        tagged = (resource["name"] == "database" and name.startswith(f"{project}-db-")
                  and tags.get("Project") == project and tags.get("Name") == f"{project}-database-backups")
        if name == registered or tagged:
            buckets.add(name)

    backups, others = set(), set()
    for resource, instance, attributes in entries:
        kind = resource["type"]
        address = instance_address(resource, instance)
        if kind == "aws_s3_bucket":
            keep = attributes.get("id") in buckets
        elif kind.startswith("aws_s3_bucket_") or kind in {"aws_s3_object", "aws_s3_object_copy"}:
            keep = attributes.get("bucket") in buckets
        else:
            keep = False
        (backups if keep else others).add(address)

    return BackupRetention(frozenset(buckets), frozenset(backups), frozenset(others))
