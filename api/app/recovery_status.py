from datetime import datetime  # datetime에서 datetime를 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from tempfile import NamedTemporaryFile  # tempfile에서 NamedTemporaryFile를 가져온다
from typing import Literal  # typing에서 Literal을 가져온다
from uuid import UUID  # uuid에서 UUID를 가져온다

from pydantic import BaseModel  # pydantic에서 BaseModel을 가져온다


RecoveryPhase = Literal["restoring", "switching_dns", "dns_active", "dns_observed", "restore_failed", "dns_failed"]  # 지정한 위치에서 복구 단계를 읽는다
WatchPhase = Literal["waiting", "fenced", "completed", "failed"]  # 지정한 위치에서 WatchPhase를 읽는다
WATCH_FILENAME = "database-recovery-watch.json"  # 복구 상태의 WATCH_FILENAME를 정한다


class RecoveryTarget(BaseModel):  # 복구 상태 요청이나 응답에서 RecoveryTarget을 검증할 기준을 정한다
    region: str  # 리전 필드의 자료형을 지정한다
    project: str  # 프로젝트 필드의 자료형을 지정한다
    vpc_id: str  # VPC ID 필드의 자료형을 지정한다
    primary_id: str  # Primary ID 필드의 자료형을 지정한다
    target_id: str  # 대상 ID 필드의 자료형을 지정한다
    updated_at: datetime  # 수정 시각 필드의 자료형을 지정한다


class RecoveryStatus(RecoveryTarget):  # 복구 상태 관련 데이터와 동작을 RecoveryStatus 클래스에 모은다
    backup_id: str  # 백업 ID 필드의 자료형을 지정한다
    incident_id: UUID | None = None  # 사고 ID 값이 아직 없음을 나타낸다
    backup_created_at: datetime | None = None  # 백업 생성 시각 값이 아직 없음을 나타낸다
    endpoint: str  # 엔드포인트 필드의 자료형을 지정한다
    phase: RecoveryPhase  # 단계 필드의 자료형을 지정한다
    hosted_zone_id: str | None = None  # hosted_zone_id 값이 아직 없음을 나타낸다
    change_id: str | None = None  # 변경 ID 값이 아직 없음을 나타낸다


class RecoveryWatch(RecoveryTarget):  # 복구 상태 관련 데이터와 동작을 RecoveryWatch 클래스에 모은다
    phase: WatchPhase  # 단계 필드의 자료형을 지정한다


def read_recovery_status(path: Path) -> RecoveryStatus | None:  # 복구 상태에서 복구 상태를 읽는다
    try:  # 복구 상태 작업 중 발생할 예외를 이 범위에서 처리한다
        return RecoveryStatus.model_validate_json(path.read_bytes())  # model_validate_json 호출 결과를 반환한다
    except FileNotFoundError:  # 복구 상태에서 FileNotFoundError을 받아 처리한다
        return None  # 복구 상태 결과가 없음을 반환한다


def read_recovery_watch(path: Path) -> RecoveryWatch | None:  # 복구 상태에서 recovery_watch을 읽는다
    try:  # 복구 상태 작업 중 발생할 예외를 이 범위에서 처리한다
        return RecoveryWatch.model_validate_json(path.read_bytes())  # model_validate_json 호출 결과를 반환한다
    except FileNotFoundError:  # 복구 상태에서 FileNotFoundError을 받아 처리한다
        return None  # 복구 상태 결과가 없음을 반환한다


def write_recovery_status(path: Path, status: RecoveryStatus):  # 복구 상태에서 복구 상태를 기록한다
    write_status(path, status)  # 복구 상태에서 write_status을 호출한다


def write_recovery_watch(path: Path, status: RecoveryWatch):  # 복구 상태에서 recovery_watch을 기록한다
    write_status(path, status)  # 복구 상태에서 write_status을 호출한다


def write_status(path: Path, status: RecoveryTarget):  # 복구 상태에서 상태를 기록한다
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:  # 복구 상태 처리 후 자원을 정리할 수 있게 범위를 정한다
        temporary = Path(handle.name)  # Path 호출 결과를 temporary 값으로 사용한다
        try:  # 복구 상태 작업 중 발생할 예외를 이 범위에서 처리한다
            handle.write(status.model_dump_json())  # handle를 기록한다
            handle.write("\n")  # handle를 기록한다
            handle.close()  # handle를 닫는다
            temporary.replace(path)  # 복구 상태에서 replace를 호출한다
        finally:  # 복구 상태 성공 여부와 관계없이 마무리한다
            temporary.unlink(missing_ok=True)  # 처리에 사용한 temporary 파일을 삭제한다
