import json
import os
from datetime import UTC, datetime
from typing import IO
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from .core.http import no_cache
from .database_settings import database_dsn
from .service_lifecycle import guard_terraform
from .stacks import selected_stack
from .terraform_configurations import (
    APPROVAL as CONFIGURATION_APPROVAL, DEFAULT, ConfigurationPlan, ConfigurationPlanRequest, catalog_source,
)
from .core.origin import ORIGIN_MESSAGES, OriginConfigurationError, permits_operation
from .terraform_destroy_backup import SKIP_STEP, check_skip, patroni_state
from .terraform_execution import ExecutionError, Operation, SOURCE, TerraformExecutor, load_runner
from .terraform_runs import TerraformEvent, TerraformRunDetail, TerraformRunStore
from .terraform_variables import APPROVED_PLAN_EVIDENCE, EditableVariables, VariablePlanPreview, VariablePlanRequest

router = APIRouter(prefix="/api/stacks/{stack_id}/terraform")

ERROR_MESSAGES = {
    **ORIGIN_MESSAGES,
    "runner_disabled": "이 관리 주소에 Terraform 실행기를 설정하세요.",
    "target_unregistered": "이 스택의 Terraform 실행 대상이 등록되지 않았습니다.",
    "configuration_changed": "등록된 Terraform 구성과 파일이 일치하지 않습니다.",
    "configuration_not_found": "선택한 Terraform 구성 폴더를 찾을 수 없습니다.",
    "configuration_unavailable": "Terraform 구성 폴더와 파일 또는 사용할 수 있는 로컬 state 설정을 확인하세요.",
    "configuration_init_failed": "Terraform 구성의 모듈과 공급자를 준비하지 못했습니다.",
    "configuration_unsafe": "웹 실행에서 지원하는 공급자, 로컬 모듈, Terraform 블록만 사용하세요.",
    "external_vpc_protected": "연결한 기존 VPC를 변경하거나 관리 대상으로 가져올 수 없습니다.",
    "connected_vpc_destroy_protected": "기존 VPC에 연결한 Terraform 작업 폴더에서는 웹 인프라 삭제를 사용할 수 없습니다.",
    "stack_observation_only": "이 VPC는 관측 전용입니다. 호환 Terraform 구성을 연결하세요.",
    "configuration_scope": "VPC의 프로젝트 태그와 리전이 등록된 스택과 일치해야 합니다.",
    "sandbox_unavailable": "VM의 Terraform 격리 실행기를 확인하세요.",
    "sandbox_aws_unavailable": "VM의 AWS 로그인 상태를 확인하세요.",
    "state_changed": "등록된 Terraform 상태가 없거나 변경되었습니다.",
    "state_busy": "이 Terraform 상태에서 다른 작업이 진행 중입니다.",
    "service_busy": "이 스택의 서비스 가동 또는 중지가 진행 중입니다.",
    "failover_demo_busy": "이 VPC의 장애 시연이 끝난 뒤 인프라를 변경하세요.",
    "service_state_unavailable": "이 스택의 Ansible 실행 대기열을 확인할 수 없습니다. 배포 실행기 설정을 확인하세요.",
    "plan_not_found": "이 스택의 계획을 찾을 수 없습니다. 다시 조회하세요.",
    "plan_expired": "계획이 만료되었습니다. 다시 생성하세요.",
    "plan_not_ready": "승인할 수 있는 계획이 준비되지 않았습니다.",
    "plan_approval_required": "이 스택은 저장된 계획을 검토하고 승인한 뒤 적용할 수 있습니다.",
    "variable_editing_disabled": "이 스택에는 Terraform 변수 편집이 등록되지 않았습니다.",
    "revision_conflict": "편집 기준이 변경되었습니다. 변수를 다시 조회하세요.",
    "stale_plan": "계획 작성 후 설정이나 상태가 변경되었습니다. 계획을 다시 생성하세요.",
    "request_conflict": "요청 식별자가 다른 실행에 사용되었습니다.",
    "backup_skip_unavailable": "백업 없이 삭제할 수 있는 실패 기록이 아닙니다. 인프라 삭제를 다시 실행해 DB 백업을 시도하세요.",
    "backup_skip_name_mismatch": "입력한 이름이 선택한 스택의 이름과 다릅니다.",
    "runner_error": "Terraform 실행기 설정과 관리 데이터베이스를 확인하세요.",
}
HTTP_STATUS = {
    "state_busy": 409, "plan_not_found": 404, "plan_expired": 410, "configuration_not_found": 404,
    "service_busy": 409, "failover_demo_busy": 409, "service_state_unavailable": 409,
    "connected_vpc_destroy_protected": 409, "backup_skip_unavailable": 409, "backup_skip_name_mismatch": 422,
    "plan_not_ready": 409, "request_conflict": 409,
    "plan_approval_required": 409, "variable_editing_disabled": 404, "revision_conflict": 409, "stale_plan": 409,
}


class ApplyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID


class SkipBackup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    failed_run_id: UUID
    stack_name: str


class DestroyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    skip_backup: SkipBackup | None = None


class EmptyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


def error(code: str) -> HTTPException:
    return HTTPException(HTTP_STATUS.get(code, 503), detail={"code": code, "message": ERROR_MESSAGES[code]},
                         headers={"Cache-Control": "no-store"})


def same_origin(request: Request):
    try:
        allowed = permits_operation(request, "x-albatross-terraform")
    except OriginConfigurationError as exc:
        raise error(str(exc)) from None
    if not allowed:
        raise HTTPException(403, detail={"code": "TERRAFORM_ORIGIN_DENIED", "message": "등록된 관리 화면에서 실행하세요."})


def runner_and_store(stack_id: str) -> tuple[TerraformExecutor, TerraformRunStore]:
    stack = selected_stack(stack_id)
    if os.getenv("MGMT_ENV") != "prod":
        raise error("runner_disabled")
    try:
        runner = load_runner(stack)
        runner.verified_state()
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
    except ExecutionError as exc:
        lock.close()
        raise error(exc.code) from None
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
                 background: BackgroundTasks, *, approval: str | None = None,
                 failed_backup_run: UUID | None = None) -> TerraformRunDetail:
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
        failure = check_skip(runner, store, failed_backup_run) if failed_backup_run else None
        now = datetime.now(UTC)
        events = [TerraformEvent(seq=1, source=SOURCE, step=operation, status="queued", observed_at=now,
                                 evidence=approval)]
        if failure:
            # 승인한 시점에 사유와 실패한 실행을 함께 남긴다.
            events.append(TerraformEvent(seq=2, source=SOURCE, step=SKIP_STEP, status="succeeded", observed_at=now,
                                         evidence=failure, aws_id=str(failed_backup_run)))
        run = TerraformRunDetail(
            run_id=run_id, stack_id=stack_id, source=SOURCE, external_run_id=str(run_id),
            revision=runner.verified_state().digest, status="queued", updated_at=now,
            events=events,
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
    destroy_code = None
    backs_up_database = False
    try:
        runner, store = runner_and_store(stack_id)
        try:
            active = runner.applied_configuration()
            variable_editing_enabled = runner.target.variable_editing_enabled and (
                active is None or active.configuration_id == DEFAULT
            )
            pending_work = runner.has_pending_work(store)
            if not runner.target.terraform_only:
                backs_up_database = patroni_state(json.loads((runner.root / "terraform.tfstate").read_bytes()))
            with runner.reserve():
                if pending_work:
                    runner.reconcile(store)
                try:
                    guard_terraform(runner, destroy=True)
                except ExecutionError as exc:
                    if exc.code != "connected_vpc_destroy_protected":
                        raise
                    destroy_code = exc.code
        except ExecutionError as exc:
            raise error(exc.code) from None
        except (OSError, ValueError, TypeError):
            raise error("runner_error") from None
    except HTTPException as exc:
        if exc.status_code == 404:
            raise
        code = exc.detail["code"]
        busy = code in {"state_busy", "service_busy", "failover_demo_busy"}
        return {"stack_id": stack_id, "enabled": busy, "busy": busy, "destroy_allowed": False,
                "variable_editing_enabled": variable_editing_enabled, "code": code, "message": exc.detail["message"]}
    return {"stack_id": stack_id, "enabled": True, "busy": False,
            "variable_editing_enabled": variable_editing_enabled,
            "destroy_allowed": destroy_code is None, "destroy_code": destroy_code,
            "destroy_message": ERROR_MESSAGES[destroy_code] if destroy_code else None,
            "preserves_database_backup": not runner.target.terraform_only, "backs_up_database": backs_up_database}


@router.post("/apply", status_code=202, response_model=TerraformRunDetail,
             dependencies=[Depends(same_origin), Depends(no_cache)])
def apply(stack_id: str, body: ApplyRequest, background: BackgroundTasks):
    runner, store = runner_and_store(stack_id)
    active = runner.applied_configuration()
    if (runner.target.terraform_only or runner.target.variable_editing_enabled
            or (active and active.configuration_id != DEFAULT) or catalog_source()):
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
        background.add_task(runner.prepare_configuration_plan, lock, stored, store)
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


@router.post("/destroy", status_code=202, response_model=TerraformRunDetail,
             dependencies=[Depends(same_origin), Depends(no_cache)])
def destroy(stack_id: str, background: BackgroundTasks, body: DestroyRequest | None = None):
    runner, store = runner_and_store(stack_id)
    skip = body.skip_backup if body else None
    if skip and runner.target.terraform_only:
        raise error("backup_skip_unavailable")
    if skip and skip.stack_name != selected_stack(stack_id).display_name:
        raise error("backup_skip_name_mismatch")
    return schedule_run(runner, store, uuid4(), "destroy", background,
                        failed_backup_run=skip.failed_run_id if skip else None)
