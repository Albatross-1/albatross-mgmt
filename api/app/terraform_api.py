import os
from datetime import UTC, datetime
from typing import IO
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict

from .database_settings import database_dsn
from .service_lifecycle import guard_terraform
from .stacks import selected_stack
from .terraform_configurations import APPROVAL as CONFIGURATION_APPROVAL, DEFAULT, ConfigurationPlan, ConfigurationPlanRequest
from .terraform_execution import ExecutionError, Operation, Preview, SOURCE, TerraformExecutor, configured_origin, load_runner
from .terraform_runs import TerraformEvent, TerraformRunDetail, TerraformRunStore
from .terraform_variables import APPROVED_PLAN_EVIDENCE, EditableVariables, VariablePlanPreview, VariablePlanRequest

router = APIRouter(prefix="/api/stacks/{stack_id}/terraform")

ERROR_MESSAGES = {
    "runner_disabled": "이 관리 주소에 Terraform 실행기를 설정하세요.",
    "target_unregistered": "이 스택의 Terraform 실행 대상이 등록되지 않았습니다.",
    "configuration_changed": "등록된 Terraform 구성과 파일이 일치하지 않습니다.",
    "configuration_not_found": "선택한 Terraform 구성 폴더를 찾을 수 없습니다.",
    "configuration_unavailable": "Terraform 구성 폴더와 파일 또는 사용할 수 있는 로컬 state 설정을 확인하세요.",
    "configuration_init_failed": "Terraform 구성의 모듈과 공급자를 준비하지 못했습니다.",
    "state_changed": "등록된 Terraform 상태가 없거나 변경되었습니다.",
    "aws_credentials": "실행기의 AWS 자격 증명을 확인하세요.",
    "aws_account_mismatch": "실행기의 AWS 계정이 등록 대상과 일치하지 않습니다.",
    "state_busy": "이 Terraform 상태에서 다른 작업이 진행 중입니다.",
    "service_busy": "이 스택의 서비스 가동 또는 중지가 진행 중입니다.",
    "service_stop_required": "이 스택의 서비스를 중지하고 확인한 뒤 인프라를 삭제하세요.",
    "service_state_unavailable": "등록된 서버의 서비스 중지 상태를 확인한 뒤 인프라를 삭제할 수 있습니다.",
    "plan_not_found": "이 스택의 계획을 찾을 수 없습니다. 다시 조회하세요.",
    "plan_expired": "계획이 만료되었습니다. 다시 생성하세요.",
    "plan_not_ready": "승인할 수 있는 계획이 준비되지 않았습니다.",
    "plan_approval_required": "이 스택은 저장된 계획을 검토하고 승인한 뒤 적용할 수 있습니다.",
    "variable_editing_disabled": "이 스택에는 Terraform 변수 편집이 등록되지 않았습니다.",
    "revision_conflict": "편집 기준이 변경되었습니다. 변수를 다시 조회하세요.",
    "stale_plan": "계획 작성 후 설정이나 상태가 변경되었습니다. 계획을 다시 생성하세요.",
    "request_conflict": "요청 식별자가 다른 실행에 사용되었습니다.",
    "runner_error": "Terraform 실행기 설정과 관리 데이터베이스를 확인하세요.",
}
HTTP_STATUS = {
    "state_busy": 409, "plan_not_found": 404, "plan_expired": 410, "configuration_not_found": 404,
    "service_busy": 409, "service_stop_required": 409, "service_state_unavailable": 409,
    "plan_not_ready": 409, "request_conflict": 409,
    "plan_approval_required": 409, "variable_editing_disabled": 404, "revision_conflict": 409, "stale_plan": 409,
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
    except OSError:
        raise error("runner_error") from None
    try:
        runner.reconcile(store)
    except (OSError, ValueError, TypeError):
        lock.close()
        raise error("runner_error") from None
    except BaseException:
        lock.close()
        raise
    return lock


def existing_run(store: TerraformRunStore, stack_id: str, run_id: UUID, operation: Operation, approval: str | None):
    run = store.detail(stack_id, run_id)
    if run and (run.source != SOURCE or not run.events or run.events[0].step != operation
                or run.events[0].evidence != approval):
        raise error("request_conflict")
    return run


def schedule_run(runner: TerraformExecutor, store: TerraformRunStore, run_id: UUID, operation: Operation,
                 background: BackgroundTasks, *, approval: str | None = None) -> TerraformRunDetail:
    stack_id = runner.target.stack_id
    previous = existing_run(store, stack_id, run_id, operation, approval)
    if previous:
        return previous
    lock = reserve(runner, store)
    try:
        previous = existing_run(store, stack_id, run_id, operation, approval)
        if previous:
            lock.close()
            return previous
        guard_terraform(runner, destroy=operation == "destroy")
        if approval == APPROVED_PLAN_EVIDENCE:
            runner.verify_variable_plan(run_id, runner.verified_state())
        elif approval == CONFIGURATION_APPROVAL:
            runner.verify_configuration_plan(run_id, runner.verified_state())
        elif operation == "destroy":
            preview, _ = runner.read_preview(run_id)
            if preview.status != "ready" or not preview.resources:
                raise ExecutionError("plan_not_ready")
        now = datetime.now(UTC)
        run = TerraformRunDetail(
            run_id=run_id, stack_id=stack_id, source=SOURCE, external_run_id=str(run_id),
            revision=runner.target.configuration_sha256, status="queued", updated_at=now,
            events=[TerraformEvent(seq=1, source=SOURCE, step=operation, status="queued", observed_at=now,
                                   evidence=approval)],
        )
        # A client-generated UUID is scoped to a single request. A cross-stack
        # collision is rejected by the history store's immutable run identity.
        try:
            store.record(run)
        except ValueError:
            raise error("request_conflict") from None
        background.add_task(runner.execute, lock, store, run, operation, approval)
        return run
    except ExecutionError as exc:
        lock.close()
        raise error(exc.code) from None
    except (OSError, ValueError, TypeError):
        lock.close()
        raise error("runner_error") from None
    except BaseException:
        lock.close()
        raise


@router.get("/execution", dependencies=[Depends(no_cache)])
def execution_status(stack_id: str):
    variable_editing_enabled = False
    destroy_message = None
    try:
        runner, store = runner_and_store(stack_id)
        try:
            active = runner.applied_configuration()
            variable_editing_enabled = runner.target.variable_editing_enabled and (
                active is None or active.configuration_id == DEFAULT
            )
            pending_work = runner.has_pending_work(store)
            with runner.reserve():
                if pending_work:
                    runner.reconcile(store)
            try:
                guard_terraform(runner, destroy=True, preview_only=True)
            except ExecutionError as exc:
                if exc.code not in {"service_stop_required", "service_state_unavailable"}:
                    raise
                destroy_message = ERROR_MESSAGES[exc.code]
        except ExecutionError as exc:
            raise error(exc.code) from None
        except (OSError, ValueError, TypeError):
            raise error("runner_error") from None
    except HTTPException as exc:
        if exc.status_code == 404:
            raise
        code = exc.detail["code"]
        busy = code in {"state_busy", "service_busy"}
        return {"stack_id": stack_id, "enabled": busy, "busy": busy, "destroy_allowed": False,
                "variable_editing_enabled": variable_editing_enabled, "message": exc.detail["message"]}
    return {"stack_id": stack_id, "enabled": True, "busy": False,
            "variable_editing_enabled": variable_editing_enabled,
            "destroy_allowed": destroy_message is None, "destroy_message": destroy_message}


@router.post("/apply", status_code=202, response_model=TerraformRunDetail,
             dependencies=[Depends(same_origin), Depends(no_cache)])
def apply(stack_id: str, body: ApplyRequest, background: BackgroundTasks):
    runner, store = runner_and_store(stack_id)
    active = runner.applied_configuration()
    if runner.target.variable_editing_enabled or (active and active.configuration_id != DEFAULT):
        raise error("plan_approval_required")
    return schedule_run(runner, store, body.request_id, "apply", background)


@router.get("/variables", response_model=EditableVariables, dependencies=[Depends(no_cache)])
def terraform_variables(stack_id: str):
    runner, _ = runner_and_store(stack_id)
    try:
        return runner.editable_variables()
    except ExecutionError as exc:
        raise error(exc.code) from None
    except (OSError, ValueError, TypeError):
        raise error("runner_error") from None


@router.post("/plans", status_code=202, response_model=VariablePlanPreview,
             dependencies=[Depends(same_origin), Depends(no_cache)])
def prepare_variable_plan(stack_id: str, body: VariablePlanRequest, background: BackgroundTasks):
    runner, store = runner_and_store(stack_id)
    if not runner.target.variable_editing_enabled:
        raise error("variable_editing_disabled")
    lock = reserve(runner, store)
    try:
        guard_terraform(runner)
        stored = runner.open_variable_draft(body, uuid4())
        previous = runner.stored_variable_plan()
        if previous and previous.draft == body:
            try:
                ready = runner.verify_variable_plan(previous.preview.plan_id, stored.state)
            except ExecutionError:
                pass
            else:
                lock.close()
                return ready.preview
        runner.invalidate_variable_plan()
        runner.write_variable_plan(stored)
        background.add_task(runner.prepare_variable_plan, lock, stored)
        return stored.preview
    except ExecutionError as exc:
        lock.close()
        raise error(exc.code) from None
    except (OSError, ValueError, TypeError):
        lock.close()
        raise error("runner_error") from None
    except BaseException:
        lock.close()
        raise


@router.get("/plans/{plan_id}", response_model=VariablePlanPreview, dependencies=[Depends(no_cache)])
def variable_plan(stack_id: str, plan_id: UUID):
    runner, store = runner_and_store(stack_id)
    try:
        stored = runner.read_variable_plan(plan_id)
        if stored.preview.status == "planning":
            with reserve(runner, store):
                stored = runner.read_variable_plan(plan_id)
        return stored.preview
    except HTTPException as exc:
        if exc.status_code != 409:
            raise
        return stored.preview
    except ExecutionError as exc:
        raise error(exc.code) from None
    except (OSError, ValueError, TypeError):
        raise error("runner_error") from None


@router.post("/plans/{plan_id}/confirm", status_code=202, response_model=TerraformRunDetail,
             dependencies=[Depends(same_origin), Depends(no_cache)])
def confirm_variable_plan(stack_id: str, plan_id: UUID, _body: EmptyRequest, background: BackgroundTasks):
    runner, store = runner_and_store(stack_id)
    if not runner.target.variable_editing_enabled:
        raise error("variable_editing_disabled")
    return schedule_run(runner, store, plan_id, "apply", background, approval=APPROVED_PLAN_EVIDENCE)


@router.get("/configurations", dependencies=[Depends(no_cache)])
def terraform_configurations(stack_id: str):
    runner, _ = runner_and_store(stack_id)
    try:
        return runner.configurations()
    except (OSError, ValueError, TypeError):
        raise error("configuration_unavailable") from None


@router.post("/configuration-plans", status_code=202, response_model=ConfigurationPlan,
             dependencies=[Depends(same_origin), Depends(no_cache)])
def prepare_configuration_plan(stack_id: str, body: ConfigurationPlanRequest, background: BackgroundTasks):
    runner, store = runner_and_store(stack_id)
    lock = reserve(runner, store)
    try:
        guard_terraform(runner)
        stored = runner.open_configuration_draft(body.configuration_id, uuid4())
        runner.invalidate_configuration_plan()
        runner.write_configuration_plan(stored)
        background.add_task(runner.prepare_configuration_plan, lock, stored)
        return stored.preview
    except ExecutionError as exc:
        lock.close()
        raise error(exc.code) from None
    except (OSError, ValueError, TypeError):
        lock.close()
        raise error("configuration_unavailable") from None
    except BaseException:
        lock.close()
        raise


@router.get("/configuration-plans/{plan_id}", response_model=ConfigurationPlan, dependencies=[Depends(no_cache)])
def configuration_plan(stack_id: str, plan_id: UUID):
    runner, store = runner_and_store(stack_id)
    try:
        stored = runner.read_configuration_plan(plan_id)
        if stored.preview.status == "planning":
            try:
                with reserve(runner, store):
                    stored = runner.read_configuration_plan(plan_id)
            except HTTPException as exc:
                if exc.status_code != 409:
                    raise
        return stored.preview
    except ExecutionError as exc:
        raise error(exc.code) from None
    except (OSError, ValueError, TypeError):
        raise error("runner_error") from None


@router.post("/configuration-plans/{plan_id}/confirm", status_code=202, response_model=TerraformRunDetail,
             dependencies=[Depends(same_origin), Depends(no_cache)])
def confirm_configuration_plan(stack_id: str, plan_id: UUID, _body: EmptyRequest, background: BackgroundTasks):
    runner, store = runner_and_store(stack_id)
    return schedule_run(runner, store, plan_id, "apply", background, approval=CONFIGURATION_APPROVAL)


@router.post("/destroy-plans", status_code=202, response_model=Preview,
             dependencies=[Depends(same_origin), Depends(no_cache)])
def prepare_destroy(stack_id: str, _body: EmptyRequest, background: BackgroundTasks):
    runner, store = runner_and_store(stack_id)
    lock = reserve(runner, store)
    try:
        guard_terraform(runner, destroy=True, preview_only=True)
        preview = Preview(plan_id=uuid4(), status="planning")
        runner.invalidate_preview()
        runner.write_preview(preview)
        background.add_task(runner.prepare_destroy, lock, preview.plan_id)
        return preview
    except ExecutionError as exc:
        lock.close()
        raise error(exc.code) from None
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
