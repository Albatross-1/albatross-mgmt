import json
import logging  # 운영 작업에 필요한 logging 모듈을 불러온다
from datetime import UTC  # datetime에서 UTC를 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from typing import Annotated, Literal  # typing에서 Annotated, Literal을 가져온다
from uuid import UUID  # uuid에서 UUID를 가져온다

from pydantic import AfterValidator, AwareDatetime, BaseModel, Field, ValidationError  # pydantic에서 AfterValidator 등 5개 이름을 가져온다

logger = logging.getLogger(__name__)  # 모듈 이름으로 운영 작업 로그를 구분한다

UtcDatetime = Annotated[AwareDatetime, AfterValidator(lambda value: value.astimezone(UTC))]  # 지정한 위치에서 UtcDatetime를 읽는다
RunStatus = Literal["running", "succeeded", "failed"]  # 지정한 위치에서 실행 상태를 읽는다
DeployStep = Literal["preflight", "prepare_hosts", "telegraf", "postgresql", "fastapi", "nginx", "initial_backup"]  # 지정한 위치에서 DeployStep을 읽는다
RecoveryStep = Literal["prepare_hosts", "postgresql", "restore"]  # 지정한 위치에서 복구 단계를 읽는다


class OperationEvent(BaseModel):  # 운영 작업 요청이나 응답에서 OperationEvent을 검증할 기준을 정한다
    seq: int = Field(ge=0)  # seq 필드의 허용값과 기본 동작을 지정한다
    step: DeployStep | RecoveryStep  # 단계 필드의 자료형을 지정한다
    status: RunStatus | Literal["skipped"]  # 상태 필드의 자료형을 지정한다
    observed_at: UtcDatetime  # 관측 시각 필드의 자료형을 지정한다
    node_id: str | None  # 노드 ID 필드의 자료형을 지정한다
    evidence: str | None  # 판정 근거 필드의 자료형을 지정한다


class OperationRun(BaseModel):  # 운영 작업 요청이나 응답에서 OperationRun을 검증할 기준을 정한다
    run_id: UUID  # 실행 ID 필드의 자료형을 지정한다
    kind: Literal["deploy", "recovery"]  # 유형 필드의 자료형을 지정한다
    vpc_id: str = Field(min_length=1)  # VPC ID 필드의 허용값과 기본 동작을 지정한다
    inventory_set: str = Field(min_length=1)  # inventory_set 필드의 허용값과 기본 동작을 지정한다
    status: RunStatus  # 상태 필드의 자료형을 지정한다
    updated_at: UtcDatetime  # 수정 시각 필드의 자료형을 지정한다
    incident_id: str | None  # 사고 ID 필드의 자료형을 지정한다
    events: list[OperationEvent]  # 이벤트 목록 필드의 자료형을 지정한다


class OperationRuns(BaseModel):  # 운영 작업 요청이나 응답에서 OperationRuns을 검증할 기준을 정한다
    runs: list[OperationRun]  # 실행 목록 필드의 자료형을 지정한다


def _read_snapshot(raw: bytes) -> OperationRun:
    # 과거 기록에서 폐기된 단계만 빼고 시각과 UUID는 기존 JSON 엄격 모드로 검증한다.
    if b'"scap"' in raw:
        saved = json.loads(raw)
        if isinstance(saved, dict) and isinstance(saved.get("events"), list):
            saved["events"] = [event for event in saved["events"]
                               if not isinstance(event, dict) or event.get("step") != "scap"]
            raw = json.dumps(saved).encode()
    return OperationRun.model_validate_json(raw, strict=True)


def read_operation_runs(directory: Path, vpc_id: str) -> list[OperationRun]:  # 운영 작업에서 operation_runs을 읽는다
    try:  # 운영 작업 작업 중 발생할 예외를 이 범위에서 처리한다
        paths = list(directory.iterdir())  # 운영 작업의 경로 목록을 정한다
    except FileNotFoundError:  # 운영 작업에서 FileNotFoundError을 받아 처리한다
        return []  # 운영 작업 처리 결과를 호출부에 반환한다

    runs = []  # 실행 목록 항목을 모을 빈 공간을 준비한다
    for path in paths:  # 운영 작업에서 경로를 하나씩 처리한다
        if path.suffix != ".json":  # path.suffix 값이 비교 기준과 일치하는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        try:  # 운영 작업 작업 중 발생할 예외를 이 범위에서 처리한다
            run_id = UUID(path.stem)  # UUID 호출 결과를 실행 ID 값으로 사용한다
        except ValueError:  # 운영 작업에서 ValueError을 받아 처리한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        if path.stem != str(run_id) or path.is_symlink() or not path.is_file():  # 심볼릭 링크를 통한 경로 변경을 검사한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        try:  # 운영 작업 작업 중 발생할 예외를 이 범위에서 처리한다
            run = _read_snapshot(path.read_bytes())  # model_validate_json 호출 결과를 실행 값으로 사용한다
        except FileNotFoundError:  # 운영 작업에서 FileNotFoundError을 받아 처리한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        except (ValidationError, json.JSONDecodeError, UnicodeDecodeError):  # 운영 작업에서 ValidationError을 받아 처리한다
            logger.warning("Skipping invalid Ansible progress snapshot %s", run_id)  # 운영 작업 처리 중 확인한 내용을 로그에 남긴다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        if run.run_id == run_id and run.vpc_id == vpc_id:  # 운영 작업의 VPC 식별자 조건을 검사한다
            runs.append(run)  # 실행 목록에 항목을 추가한다

    return sorted(runs, key=lambda run: (run.updated_at, run.run_id), reverse=True)  # sorted 호출 결과를 반환한다
