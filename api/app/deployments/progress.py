"""해당 VPC에서 기록한 서비스 작업의 진행 상태를 반환한다."""  # 작업 진행률 모듈의 책임을 문서화한다

import os  # 작업 진행률에 필요한 os 모듈을 불러온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from fastapi import Query, Response, APIRouter  # fastapi에서 Query 등 3개 이름을 가져온다
from ..core.http import error  # core.http에서 error을 가져온다
from ..operations import OperationRuns, read_operation_runs  # operations에서 OperationRuns, read_operation_runs을 가져온다


router = APIRouter()  # 작업 진행률 요청을 묶을 라우터를 만든다


@router.get("/api/operations/runs", response_model=OperationRuns)  # 작업 진행률의 GET 요청을 아래 함수에 연결한다
def operation_runs(response: Response, vpc_id: str = Query(min_length=1)) -> OperationRuns:  # 작업 진행률에서 runs 경로의 GET 요청을 처리한다
    response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
    location = os.getenv("MGMT_ANSIBLE_PROGRESS_DIR", "").strip()  # location을 MGMT_ANSIBLE_PROGRESS_DIR에서 읽는다
    try:  # 작업 진행률 작업 중 발생할 예외를 이 범위에서 처리한다
        runs = read_operation_runs(Path(location), vpc_id) if location else []  # 조건에 맞춰 실행 목록을 선택한다
    except OSError:  # 작업 진행률에서 OSError을 받아 처리한다
        raise error(503, "OPERATION_RUNS_UNAVAILABLE", "Ansible 실행 진행 기록을 읽지 못했습니다.") from None  # 작업 진행률 처리를 중단하고 OPERATION_RUNS_UNAVAILABLE 오류를 알린다
    return OperationRuns(runs=runs)  # OperationRuns 호출 결과를 반환한다
