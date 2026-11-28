from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal
from uuid import UUID

from pydantic import BaseModel


RecoveryPhase = Literal["restoring", "switching_dns", "dns_active", "dns_observed", "restore_failed", "dns_failed"]
WatchPhase = Literal["waiting", "fenced", "completed", "failed"]
WATCH_FILENAME = "database-recovery-watch.json"


class RecoveryTarget(BaseModel):
    region: str
    project: str
    vpc_id: str
    primary_id: str
    target_id: str
    updated_at: datetime


class RecoveryStatus(RecoveryTarget):
    backup_id: str
    incident_id: UUID | None = None
    backup_created_at: datetime | None = None
    endpoint: str
    phase: RecoveryPhase
    hosted_zone_id: str | None = None
    change_id: str | None = None


class RecoveryWatch(RecoveryTarget):
    phase: WatchPhase


def read_recovery_status(path: Path) -> RecoveryStatus | None:
    try:
        return RecoveryStatus.model_validate_json(path.read_bytes())
    except FileNotFoundError:
        return None


def read_recovery_watch(path: Path) -> RecoveryWatch | None:
    try:
        return RecoveryWatch.model_validate_json(path.read_bytes())
    except FileNotFoundError:
        return None


def write_recovery_status(path: Path, status: RecoveryStatus):
    write_status(path, status)


def write_recovery_watch(path: Path, status: RecoveryWatch):
    write_status(path, status)


def write_status(path: Path, status: RecoveryTarget):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(status.model_dump_json())
            handle.write("\n")
            handle.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
