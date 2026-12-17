"""현재 스택의 DB 복구 상태와 감시 기록을 구분해 조회한다."""

import os
from pathlib import Path
from fastapi import Response, APIRouter
from ..core.http import error, mode
from ..recovery_status import (
    WATCH_FILENAME,
    RecoveryStatus,
    RecoveryWatch,
    read_recovery_status,
    read_recovery_watch,
)
from ..stacks import StackConfig, StackSelection
from ..core.scope import aws_scope


router = APIRouter()


@router.get("/api/database/recovery", response_model=RecoveryStatus | None)
def database_recovery(response: Response, stack: StackSelection, vpc_id: str | None = None) -> RecoveryStatus | None:
    if mode() != "prod":
        raise error(409, "RECOVERY_DISABLED", "운영 DB 복구 상태는 prod 환경에서 연결됩니다.")
    region, project = aws_scope(stack)
    response.headers["Cache-Control"] = "no-store"
    location = recovery_status_location(stack)
    if not location:
        return None
    try:
        status = read_recovery_status(location)
    except (OSError, ValueError):
        raise error(503, "RECOVERY_STATUS_UNAVAILABLE", "DB 복구 실행 기록을 읽지 못했습니다.") from None
    return status if status and (status.region, status.project) == (region, project) and (vpc_id is None or status.vpc_id == vpc_id) else None


@router.get("/api/database/recovery-watch", response_model=RecoveryWatch | None)
def database_recovery_watch(response: Response, stack: StackSelection, vpc_id: str | None = None) -> RecoveryWatch | None:
    if mode() != "prod":
        raise error(409, "RECOVERY_DISABLED", "운영 DB 복구 감시 상태는 prod 환경에서 연결됩니다.")
    region, project = aws_scope(stack)
    response.headers["Cache-Control"] = "no-store"
    location = recovery_status_location(stack)
    if not location:
        return None
    try:
        watch = read_recovery_watch(location.with_name(WATCH_FILENAME))
    except (OSError, ValueError):
        raise error(503, "RECOVERY_WATCH_UNAVAILABLE", "DB 복구 감시 기록을 읽지 못했습니다.") from None
    return watch if watch and (watch.region, watch.project) == (region, project) and (vpc_id is None or watch.vpc_id == vpc_id) else None


def recovery_status_location(stack: StackConfig | None) -> Path | None:
    if stack and not stack.legacy:
        return stack.recovery_status_file
    location = os.getenv("MGMT_DB_RECOVERY_STATUS_FILE")
    return Path(location) if location else None
