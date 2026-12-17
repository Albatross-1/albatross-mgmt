"""해당 VPC에서 기록한 서비스 작업의 진행 상태를 반환한다."""

import os
from pathlib import Path
from fastapi import Query, Response, APIRouter
from ..core.http import error
from ..operations import OperationRuns, read_operation_runs


router = APIRouter()


@router.get("/api/operations/runs", response_model=OperationRuns)
def operation_runs(response: Response, vpc_id: str = Query(min_length=1)) -> OperationRuns:
    response.headers["Cache-Control"] = "no-store"
    location = os.getenv("MGMT_ANSIBLE_PROGRESS_DIR", "").strip()
    try:
        runs = read_operation_runs(Path(location), vpc_id) if location else []
    except OSError:
        raise error(503, "OPERATION_RUNS_UNAVAILABLE", "Ansible 실행 진행 기록을 읽지 못했습니다.") from None
    return OperationRuns(runs=runs)
