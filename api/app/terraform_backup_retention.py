"""Identify DB backups that a web destroy preserves and a later Plan can reuse."""

import json
import re
from dataclasses import dataclass

from botocore.config import Config
from botocore.exceptions import ClientError

BUCKET_NAME = re.compile(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]")
RETAINED_BUCKET_VARIABLE = "albatross_retained_db_backup_bucket"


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


def registered_backup_bucket(state: dict, project: str, region: str) -> str | None:
    output = (state.get("outputs", {}).get("database_recovery") or {}).get("value")
    if not isinstance(output, dict) or (output.get("backup_project"), output.get("backup_region")) != (project, region):
        return None
    name = output.get("backup_bucket")
    return name if isinstance(name, str) and BUCKET_NAME.fullmatch(name) else None


def retained_bucket_exists(session, bucket: str, region: str) -> bool:
    options = Config(connect_timeout=5, read_timeout=5, retries={"total_max_attempts": 2})
    owner = session.client("sts", region_name=region, config=options).get_caller_identity()["Account"]
    s3 = session.client("s3", region_name=region, config=options)
    try:
        response = s3.head_bucket(Bucket=bucket, ExpectedBucketOwner=owner)
    except ClientError as exc:
        metadata = exc.response["ResponseMetadata"]
        # S3 reports a bucket's region even when access is denied. Only an absent bucket can be replaced.
        if metadata["HTTPStatusCode"] == 404 and not metadata.get("HTTPHeaders", {}).get("x-amz-bucket-region"):
            return False
        raise
    observed_region = response.get("BucketRegion") or response["ResponseMetadata"]["HTTPHeaders"].get("x-amz-bucket-region")
    if observed_region != region:
        raise ValueError("Retained bucket is outside the stack region")
    return True


def backup_retention(state: dict, project: str, region: str) -> BackupRetention:
    registered = registered_backup_bucket(state, project, region)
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
        tagged = (resource["name"] == "database"
                  and (name.startswith(f"{project}-db-") or tags.get("AlbatrossDatabaseBackup") == "true")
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
