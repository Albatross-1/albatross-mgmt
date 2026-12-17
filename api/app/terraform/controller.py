"""사용자가 선택한 스택의 Terraform 이력 조회 요청을 처리한다."""  # 실행 이력 모듈의 책임을 문서화한다

from uuid import UUID  # uuid에서 UUID를 가져온다
from fastapi import Query, Response, APIRouter  # fastapi에서 Query 등 3개 이름을 가져온다
from ..core.http import error, mode  # core.http에서 error, mode를 가져온다
from ..database_settings import database_dsn  # database_settings에서 database_dsn을 가져온다
from ..stacks import selected_stack  # stacks에서 selected_stack을 가져온다
from .repository import TerraformRunDetail, TerraformRunStore, TerraformRuns  # repository에서 TerraformRunDetail 등 3개 이름을 가져온다


router = APIRouter()  # 실행 이력 요청을 묶을 라우터를 만든다


def terraform_history(stack_id: str) -> TerraformRunStore:  # 운영 스택인지 검증한 뒤 Terraform 이력 저장소를 연다
    if mode() != "prod":  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
        raise error(409, "TERRAFORM_HISTORY_DISABLED", "운영 Terraform 이력은 prod 환경에서 연결됩니다.")  # 실행 이력 처리를 중단하고 TERRAFORM_HISTORY_DISABLED 오류를 알린다
    selected_stack(stack_id)  # 실행 이력에서 selected_stack을 호출한다
    try:  # 실행 이력 작업 중 발생할 예외를 이 범위에서 처리한다
        return TerraformRunStore(database_dsn())  # TerraformRunStore 호출 결과를 반환한다
    except ValueError as exc:  # 실행 이력에서 ValueError을 받아 처리한다
        raise error(503, "TERRAFORM_HISTORY_UNAVAILABLE", str(exc)) from None  # 실행 이력 처리를 중단하고 TERRAFORM_HISTORY_UNAVAILABLE 오류를 알린다


@router.get("/api/stacks/{stack_id}/terraform/runs", response_model=TerraformRuns)  # 실행 이력의 GET 요청을 아래 함수에 연결한다
def terraform_runs(stack_id: str, response: Response, limit: int = Query(default=25, ge=1, le=100)) -> TerraformRuns:  # 지정한 스택에서 최근 실행한 Terraform 작업을 조회한다
    response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
    return TerraformRuns(runs=terraform_history(stack_id).list(stack_id, limit))  # TerraformRuns 호출 결과를 반환한다


@router.get("/api/stacks/{stack_id}/terraform/runs/{run_id}", response_model=TerraformRunDetail)  # 실행 이력의 GET 요청을 아래 함수에 연결한다
def terraform_run(stack_id: str, run_id: UUID, response: Response) -> TerraformRunDetail:  # 실행 이력에서 run_id 경로의 GET 요청을 처리한다
    run = terraform_history(stack_id).detail(stack_id, run_id)  # terraform_history 호출 결과를 실행 값으로 사용한다
    if run is None:  # 실행 값이 있는지 확인한다
        raise error(404, "TERRAFORM_RUN_NOT_FOUND", "이 스택에서 Terraform 실행을 찾지 못했습니다.")  # 실행 이력 처리를 중단하고 TERRAFORM_RUN_NOT_FOUND 오류를 알린다
    response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
    return run  # 실행을 호출부에 반환한다
