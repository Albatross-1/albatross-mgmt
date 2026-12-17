"""사용자가 선택한 스택의 Terraform 이력 조회 요청을 처리한다."""

from uuid import UUID
from fastapi import Query, Response, APIRouter
from ..core.http import error, mode
from ..database_settings import database_dsn
from ..stacks import selected_stack
from .repository import TerraformRunDetail, TerraformRunStore, TerraformRuns


router = APIRouter()


def terraform_history(stack_id: str) -> TerraformRunStore:
    if mode() != "prod":
        raise error(409, "TERRAFORM_HISTORY_DISABLED", "운영 Terraform 이력은 prod 환경에서 연결됩니다.")
    selected_stack(stack_id)
    try:
        return TerraformRunStore(database_dsn())
    except ValueError as exc:
        raise error(503, "TERRAFORM_HISTORY_UNAVAILABLE", str(exc)) from None


@router.get("/api/stacks/{stack_id}/terraform/runs", response_model=TerraformRuns)
def terraform_runs(stack_id: str, response: Response, limit: int = Query(default=25, ge=1, le=100)) -> TerraformRuns:
    response.headers["Cache-Control"] = "no-store"
    return TerraformRuns(runs=terraform_history(stack_id).list(stack_id, limit))


@router.get("/api/stacks/{stack_id}/terraform/runs/{run_id}", response_model=TerraformRunDetail)
def terraform_run(stack_id: str, run_id: UUID, response: Response) -> TerraformRunDetail:
    run = terraform_history(stack_id).detail(stack_id, run_id)
    if run is None:
        raise error(404, "TERRAFORM_RUN_NOT_FOUND", "이 스택에서 Terraform 실행을 찾지 못했습니다.")
    response.headers["Cache-Control"] = "no-store"
    return run
