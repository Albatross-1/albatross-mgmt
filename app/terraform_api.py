import os
from datetime import UTC, datetime
from typing import IO
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict

from .database_settings import database_dsn
from .stacks import selected_stack
from .terraform_execution import ExecutionError, Operation, Preview, SOURCE, TerraformExecutor, configured_origin, load_runner
from .terraform_runs import TerraformEvent, TerraformRunDetail, TerraformRunStore

router = APIRouter(prefix="/api/stacks/{stack_id}/terraform")

ERROR_MESSAGES = {
    "runner_disabled": "이 관리 주소에 Terraform 실행기를 설정하세요.",
    "target_unregistered": "이 스택의 Terraform 실행 대상이 등록되지 않았습니다.",
    "configuration_changed": "등록된 Terraform 구성과 파일이 일치하지 않습니다.",
    "state_changed": "등록된 Terraform 상태가 없거나 변경되었습니다.",
    "aws_credentials": "실행기의 AWS 자격 증명을 확인하세요.",
    "aws_account_mismatch": "실행기의 AWS 계정이 등록 대상과 일치하지 않습니다.",
    "state_busy": "이 Terraform 상태에서 다른 작업이 진행 중입니다.",
    "plan_not_found": "이 스택의 삭제 계획을 찾을 수 없습니다. 다시 조회하세요.",
    "plan_expired": "삭제 계획이 만료되었습니다. 다시 조회하세요.",
    "plan_not_ready": "삭제할 리소스가 포함된 계획이 준비되지 않았습니다.",
    "request_conflict": "요청 식별자가 다른 실행에 사용되었습니다.",
    "runner_error": "Terraform 실행기 설정과 관리 데이터베이스를 확인하세요.",
}
HTTP_STATUS = {
    "state_busy": 409, "plan_not_found": 404, "plan_expired": 410,
    "plan_not_ready": 409, "request_conflict": 409,
}


class ApplyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID


class EmptyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


def no_cache(response: Response):
    response.headers["Cache-Control"] = "no-store"


def error(code: str) -> HTTPException:
    return HTTPException(HTTP_STATUS.get(code, 503), detail={"code": code, "message": ERROR_MESSAGES[code]},
                         headers={"Cache-Control": "no-store"})


def same_origin(request: Request):
    try:
        origin = configured_origin()
    except (ExecutionError, ValueError):
        raise error("runner_disabled") from None
    if (
        request.headers.getlist("origin") != [origin]
        or request.headers.getlist("host") != [urlsplit(origin).netloc]
        or request.headers.getlist("x-albatross-terraform") != ["1"]
        or request.headers.get("sec-fetch-site") not in (None, "same-origin")
        or request.headers.get("content-type", "").split(";")[0].strip() != "application/json"
    ):
        raise HTTPException(403, detail={"code": "TERRAFORM_ORIGIN_DENIED", "message": "등록된 관리 화면에서 실행하세요."})


def runner_and_store(stack_id: str) -> tuple[TerraformExecutor, TerraformRunStore]:
    stack = selected_stack(stack_id)
    if os.getenv("MGMT_ENV") != "prod":
        raise error("runner_disabled")
    try:
        runner = load_runner(stack)
        runner.verify_configuration()
        return runner, TerraformRunStore(database_dsn())
    except ExecutionError as exc:
        raise error(exc.code) from None
    except (OSError, ValueError, TypeError):
        raise error("configuration_changed") from None


def reserve(runner: TerraformExecutor, store: TerraformRunStore) -> IO[bytes]:
    try:
        lock = runner.reserve()
    except ExecutionError as exc:
        raise error(exc.code) from None
    try:
        runner.reconcile(store)
    except BaseException:
        lock.close()
        raise
    return lock


def existing_run(store: TerraformRunStore, stack_id: str, run_id: UUID, operation: Operation):
    run = store.detail(stack_id, run_id)
    if run and (run.source != SOURCE or not run.events or run.events[0].step != operation):
        raise error("request_conflict")
    return run


def schedule_run(runner: TerraformExecutor, store: TerraformRunStore, run_id: UUID, operation: Operation,
                 background: BackgroundTasks) -> TerraformRunDetail:
    stack_id = runner.target.stack_id
    previous = existing_run(store, stack_id, run_id, operation)
    if previous:
        return previous
    lock = reserve(runner, store)
    try:
        previous = existing_run(store, stack_id, run_id, operation)
        if previous:
            lock.close()
            return previous
        if operation == "destroy":
            preview, _ = runner.read_preview(run_id)
            if preview.status != "ready" or not preview.resources:
                raise ExecutionError("plan_not_ready")
        now = datetime.now(UTC)
        run = TerraformRunDetail(
            run_id=run_id, stack_id=stack_id, source=SOURCE, external_run_id=str(run_id),
            revision=runner.target.configuration_sha256, status="queued", updated_at=now,
            events=[TerraformEvent(seq=1, source=SOURCE, step=operation, status="queued", observed_at=now)],
        )
        # A client-generated UUID is scoped to a single request. A cross-stack
        # collision is rejected by the history store's immutable run identity.
        try:
            store.record(run)
        except ValueError:
            raise error("request_conflict") from None
        background.add_task(runner.execute, lock, store, run, operation)
        return run
    except ExecutionError as exc:
        lock.close()
        raise error(exc.code) from None
    except BaseException:
        lock.close()
        raise


@router.get("/execution", dependencies=[Depends(no_cache)])
def execution_status(stack_id: str):
    try:
        runner, store = runner_and_store(stack_id)
        if runner.has_pending_work(store):
            with reserve(runner, store):
                pass
    except HTTPException as exc:
        if exc.status_code == 404:
            raise
        code = exc.detail["code"]
        return {"stack_id": stack_id, "enabled": code == "state_busy", "busy": code == "state_busy",
                "message": exc.detail["message"]}
    return {"stack_id": stack_id, "enabled": True, "busy": False}


@router.post("/apply", status_code=202, response_model=TerraformRunDetail,
             dependencies=[Depends(same_origin), Depends(no_cache)])
def apply(stack_id: str, body: ApplyRequest, background: BackgroundTasks):
    runner, store = runner_and_store(stack_id)
    return schedule_run(runner, store, body.request_id, "apply", background)


@router.post("/destroy-plans", status_code=202, response_model=Preview,
             dependencies=[Depends(same_origin), Depends(no_cache)])
def prepare_destroy(stack_id: str, _body: EmptyRequest, background: BackgroundTasks):
    runner, store = runner_and_store(stack_id)
    lock = reserve(runner, store)
    try:
        preview = Preview(plan_id=uuid4(), status="planning")
        runner.invalidate_preview()
        runner.write_preview(preview)
        background.add_task(runner.prepare_destroy, lock, preview.plan_id)
        return preview
    except BaseException:
        lock.close()
        raise


@router.get("/destroy-plans/{plan_id}", response_model=Preview, dependencies=[Depends(no_cache)])
def destroy_plan(stack_id: str, plan_id: UUID):
    runner, store = runner_and_store(stack_id)
    try:
        preview, _ = runner.read_preview(plan_id)
        if preview.status == "planning":
            with reserve(runner, store):
                preview, _ = runner.read_preview(plan_id)
    except HTTPException as exc:
        if exc.status_code != 409:
            raise
    except ExecutionError as exc:
        raise error(exc.code) from None
    return preview


@router.post("/destroy-plans/{plan_id}/confirm", status_code=202, response_model=TerraformRunDetail,
             dependencies=[Depends(same_origin), Depends(no_cache)])
def confirm_destroy(stack_id: str, plan_id: UUID, _body: EmptyRequest, background: BackgroundTasks):
    runner, store = runner_and_store(stack_id)
    return schedule_run(runner, store, plan_id, "destroy", background)
