"""현재 스택의 DB 복구 상태와 감시 기록을 구분해 조회한다."""  # DB 복구 모듈의 책임을 문서화한다

import os  # DB 복구에 필요한 os 모듈을 불러온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from fastapi import Response, APIRouter  # fastapi에서 Response, APIRouter을 가져온다
from ..core.http import error, mode  # core.http에서 error, mode를 가져온다
from ..recovery_status import (  # recovery_status 모듈에서 DB 복구에 필요한 이름을 가져온다
    WATCH_FILENAME,  # WATCH_FILENAME를 관련 항목에 포함한다
    RecoveryStatus,  # 복구 상태를 관련 항목에 포함한다
    RecoveryWatch,  # RecoveryWatch을 관련 항목에 포함한다
    read_recovery_status,  # read_recovery_status을 관련 항목에 포함한다
    read_recovery_watch,  # read_recovery_watch을 관련 항목에 포함한다
)  # DB 복구의 인수 구성을 마친다
from ..stacks import StackConfig, StackSelection  # stacks에서 StackConfig, StackSelection을 가져온다
from ..core.scope import aws_scope  # core.scope에서 aws_scope를 가져온다


router = APIRouter()  # DB 복구 요청을 묶을 라우터를 만든다


@router.get("/api/database/recovery", response_model=RecoveryStatus | None)  # DB 복구의 GET 요청을 아래 함수에 연결한다
def database_recovery(response: Response, stack: StackSelection, vpc_id: str | None = None) -> RecoveryStatus | None:  # DB 복구에서 recovery 경로의 GET 요청을 처리한다
    if mode() != "prod":  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
        raise error(409, "RECOVERY_DISABLED", "운영 DB 복구 상태는 prod 환경에서 연결됩니다.")  # DB 복구 처리를 중단하고 RECOVERY_DISABLED 오류를 알린다
    region, project = aws_scope(stack)  # 리전, 프로젝트를 결과에서 나누어 받는다
    response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
    location = recovery_status_location(stack)  # recovery_status_location 호출 결과를 location 값으로 사용한다
    if not location:  # location 조건이 성립하지 않는 경우를 처리한다
        return None  # DB 복구 결과가 없음을 반환한다
    try:  # DB 복구 작업 중 발생할 예외를 이 범위에서 처리한다
        status = read_recovery_status(location)  # read_recovery_status 호출 결과를 상태 값으로 사용한다
    except (OSError, ValueError):  # DB 복구에서 OSError, ValueError을 받아 처리한다
        raise error(503, "RECOVERY_STATUS_UNAVAILABLE", "DB 복구 실행 기록을 읽지 못했습니다.") from None  # DB 복구 처리를 중단하고 RECOVERY_STATUS_UNAVAILABLE 오류를 알린다
    return status if status and (status.region, status.project) == (region, project) and (vpc_id is None or status.vpc_id == vpc_id) else None  # DB 복구의 조건 충족 여부를 반환한다


@router.get("/api/database/recovery-watch", response_model=RecoveryWatch | None)  # DB 복구의 GET 요청을 아래 함수에 연결한다
def database_recovery_watch(response: Response, stack: StackSelection, vpc_id: str | None = None) -> RecoveryWatch | None:  # DB 복구에서 recovery-watch 경로의 GET 요청을 처리한다
    if mode() != "prod":  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
        raise error(409, "RECOVERY_DISABLED", "운영 DB 복구 감시 상태는 prod 환경에서 연결됩니다.")  # DB 복구 처리를 중단하고 RECOVERY_DISABLED 오류를 알린다
    region, project = aws_scope(stack)  # 리전, 프로젝트를 결과에서 나누어 받는다
    response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
    location = recovery_status_location(stack)  # recovery_status_location 호출 결과를 location 값으로 사용한다
    if not location:  # location 조건이 성립하지 않는 경우를 처리한다
        return None  # DB 복구 결과가 없음을 반환한다
    try:  # DB 복구 작업 중 발생할 예외를 이 범위에서 처리한다
        watch = read_recovery_watch(location.with_name(WATCH_FILENAME))  # read_recovery_watch 호출 결과를 watch 값으로 사용한다
    except (OSError, ValueError):  # DB 복구에서 OSError, ValueError을 받아 처리한다
        raise error(503, "RECOVERY_WATCH_UNAVAILABLE", "DB 복구 감시 기록을 읽지 못했습니다.") from None  # DB 복구 처리를 중단하고 RECOVERY_WATCH_UNAVAILABLE 오류를 알린다
    return watch if watch and (watch.region, watch.project) == (region, project) and (vpc_id is None or watch.vpc_id == vpc_id) else None  # DB 복구의 조건 충족 여부를 반환한다


def recovery_status_location(stack: StackConfig | None) -> Path | None:  # DB 복구의 recovery_status_location 결과를 Path | None 형식으로 반환한다
    if stack and not stack.legacy:  # 스택 조건이 성립하지 않는 경우를 처리한다
        return stack.recovery_status_file  # stack.recovery_status_file를 호출부에 반환한다
    location = os.getenv("MGMT_DB_RECOVERY_STATUS_FILE")  # location을 MGMT_DB_RECOVERY_STATUS_FILE에서 읽는다
    return Path(location) if location else None  # Path 호출 결과를 반환한다
