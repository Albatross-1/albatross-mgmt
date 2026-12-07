from contextlib import closing
from datetime import UTC, datetime
from typing import Literal

import boto3
import psycopg
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import AwareDatetime, BaseModel, Field

from .database_settings import database_dsn
from .db_cutover import CutoverError, RecoveryConfig
from .db_recovery import latest_backup
from .stacks import StackConfig
from .terraform_runs import TerraformRunStore
from .terraform_topology import verified_dashboard_state


class BackupDestination(BaseModel):
    bucket_name: str
    region: str
    configured_source_instance_id: str


class ObservedBackup(BaseModel):
    backup_id: str
    source_instance_id: str
    created_at: datetime | None
    observed_at: datetime
    evidence: Literal["s3_manifest"] = "s3_manifest"


class BackupSchedule(BaseModel):
    status: Literal["active", "inactive"]
    on_calendar: str | None = Field(default=None, min_length=1, max_length=160)
    enabled: bool
    next_run_at: AwareDatetime | None = None
    observed_at: AwareDatetime


class BackupScheduleObservation(BackupSchedule):
    vpc_id: str
    source_instance_id: str


class DatabaseBackup(BaseModel):
    stack_id: str
    status: Literal["verified", "no_backup", "not_configured", "unavailable"]
    vpc_id: str | None = None
    destination: BackupDestination | None = None
    latest_backup: ObservedBackup | None = None
    schedule: BackupSchedule | None = None


def read_backup_schedule(stack: StackConfig, backup: RecoveryConfig) -> BackupSchedule | None:
    if stack.database_backup_schedule_file is None:
        return None
    try:
        with stack.database_backup_schedule_file.open("rb") as record:
            observed = BackupScheduleObservation.model_validate_json(record.read(4096))
    except (OSError, ValueError):
        return None
    if observed.vpc_id != backup.vpc_id or observed.source_instance_id != backup.primary_id:
        return None
    return BackupSchedule.model_validate(observed.model_dump(exclude={"vpc_id", "source_instance_id"}))


def read_database_backup(stack: StackConfig) -> DatabaseBackup:
    verified = verified_dashboard_state(stack)
    result = DatabaseBackup(stack_id=stack.stack_id, status="unavailable")
    if verified is None:
        return result
    _, state = verified
    settings = state.get("outputs", {}).get("database_recovery", {}).get("value")
    if not settings:
        result.status = "not_configured"
        return result

    try:
        backup = RecoveryConfig.model_validate(settings)
    except ValueError:
        return result
    if stack.project != backup.backup_project or stack.region != backup.backup_region or not backup.vpc_id:
        return result
    managed_ids = {
        (resource["type"], item["attributes"]["id"])
        for resource in state["resources"]
        if resource["mode"] == "managed" and resource["type"] in {"aws_vpc", "aws_instance", "aws_s3_bucket"}
        for item in resource["instances"] if not item.get("deposed") and item["attributes"].get("id")
    }
    retained = state["outputs"].get("retained_database_backup_bucket", {}).get("value")
    linked = ("aws_s3_bucket", backup.backup_bucket) in managed_ids or retained == backup.backup_bucket
    if not {("aws_vpc", backup.vpc_id), ("aws_instance", backup.primary_id)} <= managed_ids:
        if not linked:
            result.status = "not_configured"
        return result
    if not linked:
        # A failed destroy can detach the bucket while both the VPC and DB are still managed.
        try:
            preserved = (not retained and backup.backup_bucket in
                         TerraformRunStore(database_dsn()).retained_backup_buckets(stack.stack_id, incomplete_only=True))
        except (psycopg.Error, ValueError):
            return result
        if not preserved:
            result.status = "not_configured"
            return result
    result.vpc_id = backup.vpc_id
    result.destination = BackupDestination(bucket_name=backup.backup_bucket, region=backup.backup_region,
                                           configured_source_instance_id=backup.primary_id)
    result.schedule = read_backup_schedule(stack, backup)
    instances = state.get("outputs", {}).get("instances", {}).get("value") or {}
    enrolled_sources = {backup.primary_id}
    for instance in instances.values():
        if instance.get("role") == "db_standby" and ("aws_instance", instance.get("id")) in managed_ids:
            enrolled_sources.add(instance["id"])

    try:
        s3 = boto3.client("s3", region_name=backup.backup_region, config=Config(
            connect_timeout=3, read_timeout=5, retries={"mode": "standard", "total_max_attempts": 2},
        ))
        with closing(s3):
            observed = latest_backup(s3, backup, enrolled_sources=enrolled_sources)
    except CutoverError:
        result.status = "no_backup"
        return result
    except (BotoCoreError, ClientError, ValueError):
        return result

    result.status = "verified"
    result.latest_backup = ObservedBackup(backup_id=observed.backup_id, source_instance_id=observed.source_instance_id,
                                          created_at=observed.created_at, observed_at=datetime.now(UTC))
    return result
