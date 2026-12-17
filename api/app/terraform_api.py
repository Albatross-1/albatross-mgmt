import json  # Terraform 실행 요청에 필요한 json 모듈을 불러온다
import os  # Terraform 실행 요청에 필요한 os 모듈을 불러온다
from contextlib import nullcontext  # 이미 구성한 스택은 등록부를 다시 쓰지 않는다
from datetime import UTC, datetime  # datetime에서 UTC, datetime를 가져온다
from typing import IO  # typing에서 IO를 가져온다
from uuid import UUID, uuid4  # uuid에서 UUID, uuid4를 가져온다

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request  # fastapi에서 APIRouter 등 5개 이름을 가져온다
from pydantic import BaseModel, ConfigDict  # pydantic에서 BaseModel, ConfigDict을 가져온다

from .core.http import no_cache  # core.http에서 no_cache를 가져온다
from .database_settings import database_dsn  # database_settings에서 database_dsn을 가져온다
from .service_lifecycle import guard_terraform  # service_lifecycle에서 guard_terraform을 가져온다
from .stack_registration import bind_first_configuration  # 최초 승인 때만 선택 폴더를 스택에 저장한다
from .stacks import selected_stack  # stacks에서 selected_stack을 가져온다
from .terraform_configurations import (  # terraform_configurations 모듈에서 Terraform 실행 요청에 필요한 이름을 가져온다
    APPROVAL as CONFIGURATION_APPROVAL, DEFAULT, ConfigurationPlan, ConfigurationPlanRequest, catalog_source,  # APPROVAL을 Terraform 실행 요청 처리에 사용한다
)  # Terraform 실행 요청의 인수 구성을 마친다
from .core.origin import ORIGIN_MESSAGES, OriginConfigurationError, permits_operation  # core.origin에서 ORIGIN_MESSAGES 등 3개 이름을 가져온다
from .terraform_destroy_backup import SKIP_STEP, check_skip, patroni_state  # terraform_destroy_backup에서 SKIP_STEP 등 3개 이름을 가져온다
from .terraform_execution import ExecutionError, Operation, SOURCE, TerraformExecutor, load_runner  # terraform_execution에서 ExecutionError 등 5개 이름을 가져온다
from .terraform_runs import TerraformEvent, TerraformRunDetail, TerraformRunStore  # terraform_runs에서 TerraformEvent 등 3개 이름을 가져온다
from .terraform_variables import APPROVED_PLAN_EVIDENCE, EditableVariables, VariablePlanPreview, VariablePlanRequest  # terraform_variables에서 APPROVED_PLAN_EVIDENCE 등 4개 이름을 가져온다

router = APIRouter(prefix="/api/stacks/{stack_id}/terraform")  # Terraform 실행 요청 요청을 묶을 라우터를 만든다

ERROR_MESSAGES = {  # Terraform 실행 요청의 ERROR_MESSAGES을 정한다
    **ORIGIN_MESSAGES,  # ORIGIN_MESSAGES을 Terraform 실행 요청 처리에 사용한다
    "runner_disabled": "이 관리 주소에 Terraform 실행기를 설정하세요.",  # 실행기 비활성 상태 값에 표시할 문구를 연결한다
    "target_unregistered": "이 스택의 Terraform 실행 대상이 등록되지 않았습니다.",  # target_unregistered 값에 표시할 문구를 연결한다
    "configuration_changed": "등록된 Terraform 구성과 파일이 일치하지 않습니다.",  # 구성 변경된 값에 표시할 문구를 연결한다
    "configuration_required": "아직 연결한 Terraform 폴더가 없습니다. 인프라 구성에서 폴더를 선택하고 계획을 확인하세요.",  # 빈 스택에는 삭제할 리소스가 없다
    "configuration_not_found": "선택한 Terraform 구성 폴더를 찾을 수 없습니다.",  # configuration_not_found 값에 표시할 문구를 연결한다
    "configuration_unavailable": "Terraform 구성 폴더와 파일 또는 사용할 수 있는 로컬 state 설정을 확인하세요.",  # configuration_unavailable 항목에 대응하는 값을 지정한다
    "configuration_init_failed": "Terraform 구성의 모듈과 공급자를 준비하지 못했습니다.",  # configuration_init_failed 항목에 대응하는 값을 지정한다
    "configuration_unsafe": "웹 실행에서 지원하는 공급자, 로컬 모듈, Terraform 블록만 사용하세요.",  # configuration_unsafe 값에 표시할 문구를 연결한다
    "external_vpc_protected": "연결한 기존 VPC를 변경하거나 관리 대상으로 가져올 수 없습니다.",  # external_vpc_protected 값에 표시할 문구를 연결한다
    "connected_vpc_destroy_protected": "기존 VPC에 연결한 Terraform 작업 폴더에서는 웹 인프라 삭제를 사용할 수 없습니다.",  # connected_vpc_destroy_protected 값에 표시할 문구를 연결한다
    "stack_observation_only": "이 VPC는 관측 전용입니다. 호환 Terraform 구성을 연결하세요.",  # stack_observation_only 값에 표시할 문구를 연결한다
    "configuration_scope": "VPC의 프로젝트 태그와 리전이 등록된 스택과 일치해야 합니다.",  # 구성 범위 항목에 대응하는 값을 지정한다
    "sandbox_unavailable": "VM의 Terraform 호스트 실행기를 확인하세요.",  # sandbox_unavailable 항목에 대응하는 값을 지정한다
    "sandbox_aws_unavailable": "VM의 AWS 로그인 상태를 확인하세요.",  # sandbox_aws_unavailable 항목에 대응하는 값을 지정한다
    "state_changed": "등록된 Terraform 상태가 없거나 변경되었습니다.",  # 상태 변경된 값에 표시할 문구를 연결한다
    "state_busy": "이 Terraform 상태에서 다른 작업이 진행 중입니다.",  # 상태 작업 진행 여부 값에 표시할 문구를 연결한다
    "service_busy": "이 스택의 서비스 가동 또는 중지가 진행 중입니다.",  # 서비스 작업 진행 여부 값에 표시할 문구를 연결한다
    "failover_demo_busy": "이 VPC의 장애 시연이 끝난 뒤 인프라를 변경하세요.",  # 장애 전환 모의 장애 작업 진행 여부 값에 표시할 문구를 연결한다
    "service_state_unavailable": "이 스택의 Ansible 실행 대기열을 확인할 수 없습니다. 배포 실행기 설정을 확인하세요.",  # service_state_unavailable 값에 표시할 문구를 연결한다
    "plan_not_found": "이 스택의 계획을 찾을 수 없습니다. 다시 조회하세요.",  # plan_not_found 값에 표시할 문구를 연결한다
    "plan_expired": "계획이 만료되었습니다. 다시 생성하세요.",  # plan_expired 값에 표시할 문구를 연결한다
    "plan_not_ready": "승인할 수 있는 계획이 준비되지 않았습니다.",  # 계획 미확인 준비 여부 값에 표시할 문구를 연결한다
    "plan_approval_required": "이 스택은 저장된 계획을 검토하고 승인한 뒤 적용할 수 있습니다.",  # plan_approval_required 값에 표시할 문구를 연결한다
    "variable_editing_disabled": "이 스택에는 Terraform 변수 편집이 등록되지 않았습니다.",  # variable_editing_disabled 값에 표시할 문구를 연결한다
    "revision_conflict": "편집 기준이 변경되었습니다. 변수를 다시 조회하세요.",  # revision_conflict 값에 표시할 문구를 연결한다
    "stale_plan": "계획 작성 후 설정이나 상태가 변경되었습니다. 계획을 다시 생성하세요.",  # 오래된 계획 값에 표시할 문구를 연결한다
    "request_conflict": "요청 식별자가 다른 실행에 사용되었습니다.",  # request_conflict 값에 표시할 문구를 연결한다
    "backup_skip_unavailable": "백업 없이 삭제할 수 있는 실패 기록이 아닙니다. 인프라 삭제를 다시 실행해 DB 백업을 시도하세요.",  # backup_skip_unavailable 값에 표시할 문구를 연결한다
    "backup_skip_name_mismatch": "입력한 이름이 선택한 스택의 이름과 다릅니다.",  # backup_skip_name_mismatch 값에 표시할 문구를 연결한다
    "runner_error": "Terraform 실행기 설정과 관리 데이터베이스를 확인하세요.",  # 실행기 오류 항목에 대응하는 값을 지정한다
}  # Terraform 실행 요청의 처리 범위를 닫는다
HTTP_STATUS = {  # Terraform 실행 요청의 HTTP 상태를 정한다
    "configuration_required": 409,  # 등록만 마친 스택에서 직접 실행 요청을 거절한다
    "state_busy": 409, "plan_not_found": 404, "plan_expired": 410, "configuration_not_found": 404,  # 상태 작업 진행 여부 항목에 대응하는 값을 지정한다
    "service_busy": 409, "failover_demo_busy": 409, "service_state_unavailable": 409,  # 서비스 작업 진행 여부 항목에 대응하는 값을 지정한다
    "connected_vpc_destroy_protected": 409, "backup_skip_unavailable": 409, "backup_skip_name_mismatch": 422,  # connected_vpc_destroy_protected 항목에 대응하는 값을 지정한다
    "plan_not_ready": 409, "request_conflict": 409,  # 계획 미확인 준비 여부 항목에 대응하는 값을 지정한다
    "plan_approval_required": 409, "variable_editing_disabled": 404, "revision_conflict": 409, "stale_plan": 409,  # plan_approval_required 항목에 대응하는 값을 지정한다
}  # Terraform 실행 요청의 처리 범위를 닫는다


class ApplyRequest(BaseModel):  # Terraform 실행 요청 요청이나 응답에서 ApplyRequest을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    request_id: UUID  # 요청 ID 필드의 자료형을 지정한다


class SkipBackup(BaseModel):  # Terraform 실행 요청 요청이나 응답에서 SkipBackup을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    failed_run_id: UUID  # 실패 실행 ID 필드의 자료형을 지정한다
    stack_name: str  # 스택 이름 필드의 자료형을 지정한다


class DestroyRequest(BaseModel):  # Terraform 실행 요청 요청이나 응답에서 DestroyRequest을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    skip_backup: SkipBackup | None = None  # skip_backup 값이 아직 없음을 나타낸다


class EmptyRequest(BaseModel):  # Terraform 실행 요청 요청이나 응답에서 EmptyRequest을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다


def error(code: str) -> HTTPException:  # Terraform 실행 요청의 error 결과를 HTTPException 형식으로 반환한다
    return HTTPException(HTTP_STATUS.get(code, 503), detail={"code": code, "message": ERROR_MESSAGES[code]},  # HTTPException 호출 결과를 반환한다
                         headers={"Cache-Control": "no-store"})  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다


def same_origin(request: Request):  # 요청을 받아 Terraform 실행 요청의 same_origin 작업을 처리한다
    try:  # Terraform 실행 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        allowed = permits_operation(request, "x-albatross-terraform")  # permits_operation 호출 결과를 허용된 값으로 사용한다
    except OriginConfigurationError as exc:  # Terraform 실행 요청에서 OriginConfigurationError을 받아 처리한다
        raise error(str(exc)) from None  # Terraform 실행 요청의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    if not allowed:  # 허용된 조건이 성립하지 않는 경우를 처리한다
        raise HTTPException(403, detail={"code": "TERRAFORM_ORIGIN_DENIED", "message": "등록된 관리 화면에서 실행하세요."})  # Terraform 실행 요청 처리를 중단하고 code 오류를 알린다


def runner_and_store(stack_id: str, *, allow_pending: bool = False) -> tuple[TerraformExecutor, TerraformRunStore]:  # Terraform 실행 요청의 runner_and_store 결과를 tuple[TerraformExecutor, Terrafo 형식으로 반환한다
    stack = selected_stack(stack_id)  # selected_stack 호출 결과를 스택 값으로 사용한다
    if os.getenv("MGMT_ENV") != "prod":  # os.getenv 값이 비교 기준과 일치하는지 확인한다
        raise error("runner_disabled")  # Terraform 실행 요청 처리를 중단하고 runner_disabled 오류를 알린다
    try:  # Terraform 실행 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        runner = load_runner(stack, allow_pending=allow_pending)  # 목록과 계획 경로에만 미구성 스택을 허용한다
        runner.verified_state()  # Terraform 실행 요청에서 verified_state를 호출한다
        return runner, TerraformRunStore(database_dsn())  # Terraform 실행 요청 처리 결과를 호출부에 반환한다
    except ExecutionError as exc:  # Terraform 실행 요청에서 ExecutionError을 받아 처리한다
        raise error(exc.code) from None  # Terraform 실행 요청의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    except (OSError, ValueError, TypeError):  # Terraform 실행 요청에서 OSError, ValueError, TypeError을 받아 처리한다
        raise error("configuration_changed") from None  # Terraform 실행 요청 처리를 중단하고 configuration_changed 오류를 알린다


def reserve(runner: TerraformExecutor, store: TerraformRunStore) -> IO[bytes]:  # Terraform 실행 요청의 reserve 결과를 IO[bytes] 형식으로 반환한다
    try:  # Terraform 실행 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        lock = runner.reserve()  # reserve 호출 결과를 잠금 값으로 사용한다
    except ExecutionError as exc:  # Terraform 실행 요청에서 ExecutionError을 받아 처리한다
        raise error(exc.code) from None  # Terraform 실행 요청의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    except OSError:  # Terraform 실행 요청에서 OSError을 받아 처리한다
        raise error("runner_error") from None  # Terraform 실행 요청 처리를 중단하고 runner_error 오류를 알린다
    try:  # Terraform 실행 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        runner.reconcile(store)  # Terraform 실행 요청에서 reconcile를 호출한다
    except ExecutionError as exc:  # Terraform 실행 요청에서 ExecutionError을 받아 처리한다
        lock.close()  # 잠금을 닫는다
        raise error(exc.code) from None  # Terraform 실행 요청의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    except (OSError, ValueError, TypeError):  # Terraform 실행 요청에서 OSError, ValueError, TypeError을 받아 처리한다
        lock.close()  # 잠금을 닫는다
        raise error("runner_error") from None  # Terraform 실행 요청 처리를 중단하고 runner_error 오류를 알린다
    except BaseException:  # Terraform 실행 요청에서 BaseException을 받아 처리한다
        lock.close()  # 잠금을 닫는다
        raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
    return lock  # 잠금을 호출부에 반환한다


def existing_run(store: TerraformRunStore, stack_id: str, run_id: UUID, operation: Operation, approval: str | None):  # 저장소, 스택 ID를 받아 Terraform 실행 요청의 existing_run 작업을 처리한다
    run = store.detail(stack_id, run_id)  # detail 호출 결과를 실행 값으로 사용한다
    if run and (run.source != SOURCE or not run.events or run.events[0].step != operation  # 실행 값이 비교 기준과 일치하는지 확인한다
                or run.events[0].evidence != approval):  # 앞 조건이 거짓이면 이 조건도 검사한다
        raise error("request_conflict")  # Terraform 실행 요청 처리를 중단하고 request_conflict 오류를 알린다
    return run  # 실행을 호출부에 반환한다


def schedule_run(runner: TerraformExecutor, store: TerraformRunStore, run_id: UUID, operation: Operation,  # 실행기, 저장소를 받아 Terraform 실행 요청의 schedule_run 작업을 처리한다
                 background: BackgroundTasks, *, approval: str | None = None,  # background 값이 아직 없음을 나타낸다
                 failed_backup_run: UUID | None = None) -> TerraformRunDetail:  # 실패 백업 실행 값을 결정할 조건을 비교한다
    stack_id = runner.target.stack_id  # Terraform 실행 요청의 스택 ID를 정한다
    previous = existing_run(store, stack_id, run_id, operation, approval)  # existing_run 호출 결과를 이전 값으로 사용한다
    if previous:  # 이전 조건에 따라 Terraform 실행 요청 처리를 나눈다
        return previous  # 이전을 호출부에 반환한다
    lock = reserve(runner, store)  # reserve 호출 결과를 잠금 값으로 사용한다
    try:  # Terraform 실행 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        previous = existing_run(store, stack_id, run_id, operation, approval)  # existing_run 호출 결과를 이전 값으로 사용한다
        if previous:  # 이전 조건에 따라 Terraform 실행 요청 처리를 나눈다
            lock.close()  # 잠금을 닫는다
            return previous  # 이전을 호출부에 반환한다
        first_approval = runner.target.pending  # 등록만 한 스택은 검토한 구성 Plan으로만 실행할 수 있다
        if first_approval:  # 잠금을 획득한 뒤 저장된 계획의 폴더를 다시 확인한다
            if operation != "apply" or approval != CONFIGURATION_APPROVAL:  # 변수 적용 또는 삭제로 최초 연결을 우회하지 못하게 한다
                raise ExecutionError("configuration_required")  # 구성 Plan 승인이 먼저 필요하다
            reviewed = runner.read_configuration_plan(run_id)  # 제출한 ID의 만료되지 않은 계획을 읽는다
            runner = runner.for_first_folder(reviewed.preview.configuration_id)  # 요청 본문 대신 검토한 폴더 ID를 쓴다
            if reviewed.initial_mode != ("terraform" if runner.target.terraform_only else "new"):  # 계획 후 폴더 유형 변경을 감지한다
                raise ExecutionError("configuration_changed")  # 다른 입력 정책으로 승인하지 않는다
        guard_terraform(runner, destroy=operation == "destroy")  # Terraform 실행 요청에서 guard_terraform을 호출한다
        if approval == APPROVED_PLAN_EVIDENCE:  # approval 값이 비교 기준과 일치하는지 확인한다
            runner.verify_variable_plan(run_id, runner.verified_state())  # Terraform 실행 요청에서 verify_variable_plan을 호출한다
        elif approval == CONFIGURATION_APPROVAL:  # approval 값이 비교 기준과 일치하는지 확인한다
            runner.verify_configuration_plan(run_id, runner.verified_state())  # Terraform 실행 요청에서 verify_configuration_plan을 호출한다
        failure = check_skip(runner, store, failed_backup_run) if failed_backup_run else None  # 조건에 맞춰 실패를 선택한다
        now = datetime.now(UTC)  # 현재 시점을 now 값으로 기록한다
        events = [TerraformEvent(seq=1, source=SOURCE, step=operation, status="queued", observed_at=now,  # Terraform 실행 요청의 이벤트 목록을 정한다
                                 evidence=approval)]  # Terraform 실행 요청의 판정 근거를 정한다
        if failure:  # 실패 조건에 따라 Terraform 실행 요청 처리를 나눈다
            # 승인한 시점에 사유와 실패한 실행을 함께 남긴다.
            events.append(TerraformEvent(seq=2, source=SOURCE, step=SKIP_STEP, status="succeeded", observed_at=now,  # 이벤트 목록에 항목을 추가한다
                                         evidence=failure, aws_id=str(failed_backup_run)))  # Terraform 실행 요청의 판정 근거를 정한다
        run = TerraformRunDetail(  # TerraformRunDetail 호출 결과를 실행 값으로 사용한다
            run_id=run_id, stack_id=stack_id, source=SOURCE, external_run_id=str(run_id),  # Terraform 실행 요청의 실행 ID를 정한다
            revision=runner.verified_state().digest, status="queued", updated_at=now,  # verified_state 호출 결과를 리비전 값으로 사용한다
            events=events,  # Terraform 실행 요청의 이벤트 목록을 정한다
        )  # schedule_run의 인수 구성을 마친다
        # A client-generated UUID is scoped to a single request. A cross-stack
        # collision is rejected by the history store's immutable run identity.
        try:  # Terraform 실행 요청 작업 중 발생할 예외를 이 범위에서 처리한다
            with bind_first_configuration(runner.target) if first_approval else nullcontext():  # 최초 승인에서만 폴더 연결과 이력 저장을 함께 처리한다
                store.record(run)  # 작업 접수 실패 시 미구성으로 돌아간다
        except ValueError:  # Terraform 실행 요청에서 ValueError을 받아 처리한다
            raise error("request_conflict") from None  # Terraform 실행 요청 처리를 중단하고 request_conflict 오류를 알린다
        background.add_task(runner.execute, lock, store, run, operation, approval)  # Terraform 실행 요청에서 add_task을 호출한다
        return run  # 실행을 호출부에 반환한다
    except ExecutionError as exc:  # Terraform 실행 요청에서 ExecutionError을 받아 처리한다
        lock.close()  # 잠금을 닫는다
        raise error(exc.code) from None  # Terraform 실행 요청의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    except (OSError, ValueError, TypeError):  # Terraform 실행 요청에서 OSError, ValueError, TypeError을 받아 처리한다
        lock.close()  # 잠금을 닫는다
        raise error("runner_error") from None  # Terraform 실행 요청 처리를 중단하고 runner_error 오류를 알린다
    except BaseException:  # Terraform 실행 요청에서 BaseException을 받아 처리한다
        lock.close()  # 잠금을 닫는다
        raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다


@router.get("/execution", dependencies=[Depends(no_cache)])  # Terraform 실행 요청의 GET 요청을 아래 함수에 연결한다
def execution_status(stack_id: str):  # Terraform 실행 요청에서 execution 경로의 GET 요청을 처리한다
    variable_editing_enabled = False  # variable_editing_enabled를 거짓으로 설정한다
    destroy_code = None  # destroy_code 값이 아직 없음을 나타낸다
    backs_up_database = False  # backs_up_database를 거짓으로 설정한다
    try:  # Terraform 실행 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        runner, store = runner_and_store(stack_id, allow_pending=True)  # 실행기, 저장소를 결과에서 나누어 받는다
        try:  # Terraform 실행 요청 작업 중 발생할 예외를 이 범위에서 처리한다
            if runner.target.pending:  # 폴더를 고르지 않은 스택에서는 계획만 시작할 수 있다
                with runner.reserve():  # 이미 다른 계획을 만들고 있으면 기존 작업 중 안내를 사용한다
                    if runner.has_pending_work(store):  # 끊긴 계획의 실행 기록을 정리한다
                        runner.reconcile(store)  # 기존 잠금 안에서 처리한다
                return {"stack_id": stack_id, "enabled": True, "busy": False, "variable_editing_enabled": False,  # 폴더 선택을 허용한다
                        "destroy_allowed": False, "destroy_code": "configuration_required",  # 아직 삭제할 인프라가 없다
                        "destroy_message": ERROR_MESSAGES["configuration_required"], "preserves_database_backup": False,  # 구성 전에는 백업을 가정하지 않는다
                        "backs_up_database": False}  # DB가 없는 스택으로 표시한다
            active = runner.applied_configuration()  # applied_configuration 호출 결과를 활성 값으로 사용한다
            variable_editing_enabled = runner.target.variable_editing_enabled and (  # variable_editing_enabled 값을 결정할 조건을 비교한다
                active is None or active.configuration_id == DEFAULT  # Terraform 실행 요청 값과 기대값을 비교한다
            )  # execution_status의 인수 구성을 마친다
            pending_work = runner.has_pending_work(store)  # has_pending_work 호출 결과를 pending_work 값으로 사용한다
            if not runner.target.terraform_only:  # runner.target.terraform_only 조건이 성립하지 않는 경우를 처리한다
                backs_up_database = patroni_state(json.loads((runner.root / "terraform.tfstate").read_bytes()))  # JSON을 해석해 backs_up_database를 얻는다
            with runner.reserve():  # Terraform 실행 요청 처리 후 자원을 정리할 수 있게 범위를 정한다
                if pending_work:  # pending_work 조건에 따라 Terraform 실행 요청 처리를 나눈다
                    runner.reconcile(store)  # Terraform 실행 요청에서 reconcile를 호출한다
                try:  # Terraform 실행 요청 작업 중 발생할 예외를 이 범위에서 처리한다
                    guard_terraform(runner, destroy=True)  # Terraform 실행 요청에서 guard_terraform을 호출한다
                except ExecutionError as exc:  # Terraform 실행 요청에서 ExecutionError을 받아 처리한다
                    if exc.code != "connected_vpc_destroy_protected":  # exc.code 값이 비교 기준과 일치하는지 확인한다
                        raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
                    destroy_code = exc.code  # Terraform 실행 요청의 destroy_code를 정한다
        except ExecutionError as exc:  # Terraform 실행 요청에서 ExecutionError을 받아 처리한다
            raise error(exc.code) from None  # Terraform 실행 요청의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
        except (OSError, ValueError, TypeError):  # Terraform 실행 요청에서 OSError, ValueError, TypeError을 받아 처리한다
            raise error("runner_error") from None  # Terraform 실행 요청 처리를 중단하고 runner_error 오류를 알린다
    except HTTPException as exc:  # Terraform 실행 요청에서 HTTPException을 받아 처리한다
        if exc.status_code == 404:  # exc.status_code 값이 비교 기준과 일치하는지 확인한다
            raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
        code = exc.detail["code"]  # 지정한 위치에서 코드를 읽는다
        busy = code in {"state_busy", "service_busy", "failover_demo_busy"}  # 작업 진행 여부 값을 결정할 조건을 비교한다
        return {"stack_id": stack_id, "enabled": busy, "busy": busy, "destroy_allowed": False,  # Terraform 실행 요청 처리 결과를 호출부에 반환한다
                "variable_editing_enabled": variable_editing_enabled, "code": code, "message": exc.detail["message"]}  # variable_editing_enabled 항목에 대응하는 값을 지정한다
    return {"stack_id": stack_id, "enabled": True, "busy": False,  # Terraform 실행 요청 처리 결과를 호출부에 반환한다
            "variable_editing_enabled": variable_editing_enabled,  # variable_editing_enabled 항목에 대응하는 값을 지정한다
            "destroy_allowed": destroy_code is None, "destroy_code": destroy_code,  # destroy_allowed 항목에 대응하는 값을 지정한다
            "destroy_message": ERROR_MESSAGES[destroy_code] if destroy_code else None,  # destroy_message 항목에 대응하는 값을 지정한다
            "preserves_database_backup": not runner.target.terraform_only, "backs_up_database": backs_up_database}  # preserves_database_backup 항목에 대응하는 값을 지정한다


@router.post("/apply", status_code=202, response_model=TerraformRunDetail,  # Terraform 실행 요청의 POST 요청을 아래 함수에 연결한다
             dependencies=[Depends(same_origin), Depends(no_cache)])  # Terraform 실행 요청의 의존 대상을 정한다
def apply(stack_id: str, body: ApplyRequest, background: BackgroundTasks):  # 스택 ID, 본문을 받아 Terraform 실행 요청의 apply 작업을 처리한다
    runner, store = runner_and_store(stack_id)  # 실행기, 저장소를 결과에서 나누어 받는다
    active = runner.applied_configuration()  # applied_configuration 호출 결과를 활성 값으로 사용한다
    if (runner.target.terraform_only or runner.target.variable_editing_enabled  # runner.target.terraform_only 조건에 따라 Terraform 실행 요청 처리를 나눈다
            or (active and active.configuration_id != DEFAULT) or catalog_source()):  # 앞 조건이 거짓이면 이 조건도 검사한다
        raise error("plan_approval_required")  # Terraform 실행 요청 처리를 중단하고 plan_approval_required 오류를 알린다
    return schedule_run(runner, store, body.request_id, "apply", background)  # schedule_run 호출 결과를 반환한다


@router.get("/variables", response_model=EditableVariables, dependencies=[Depends(no_cache)])  # Terraform 실행 요청의 GET 요청을 아래 함수에 연결한다
def terraform_variables(stack_id: str):  # Terraform 실행 요청에서 variables 경로의 GET 요청을 처리한다
    runner, _ = runner_and_store(stack_id)  # 실행기, _를 결과에서 나누어 받는다
    try:  # Terraform 실행 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        return runner.editable_variables()  # editable_variables 호출 결과를 반환한다
    except ExecutionError as exc:  # Terraform 실행 요청에서 ExecutionError을 받아 처리한다
        raise error(exc.code) from None  # Terraform 실행 요청의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    except (OSError, ValueError, TypeError):  # Terraform 실행 요청에서 OSError, ValueError, TypeError을 받아 처리한다
        raise error("runner_error") from None  # Terraform 실행 요청 처리를 중단하고 runner_error 오류를 알린다


@router.post("/plans", status_code=202, response_model=VariablePlanPreview,  # Terraform 실행 요청의 POST 요청을 아래 함수에 연결한다
             dependencies=[Depends(same_origin), Depends(no_cache)])  # Terraform 실행 요청의 의존 대상을 정한다
def prepare_variable_plan(stack_id: str, body: VariablePlanRequest, background: BackgroundTasks):  # Terraform 실행 요청에서 변수 계획을 준비한다
    runner, store = runner_and_store(stack_id)  # 실행기, 저장소를 결과에서 나누어 받는다
    if not runner.target.variable_editing_enabled:  # runner.target.variable_editing_enabled 조건이 성립하지 않는 경우를 처리한다
        raise error("variable_editing_disabled")  # Terraform 실행 요청 처리를 중단하고 variable_editing_disabled 오류를 알린다
    lock = reserve(runner, store)  # reserve 호출 결과를 잠금 값으로 사용한다
    try:  # Terraform 실행 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        guard_terraform(runner)  # Terraform 실행 요청에서 guard_terraform을 호출한다
        stored = runner.open_variable_draft(body, uuid4())  # open_variable_draft 호출 결과를 저장된 값으로 사용한다
        previous = runner.stored_variable_plan()  # stored_variable_plan 호출 결과를 이전 값으로 사용한다
        if previous and previous.draft == body:  # 이전 값이 비교 기준과 일치하는지 확인한다
            try:  # Terraform 실행 요청 작업 중 발생할 예외를 이 범위에서 처리한다
                ready = runner.verify_variable_plan(previous.preview.plan_id, stored.state)  # verify_variable_plan 호출 결과를 준비 여부 값으로 사용한다
            except ExecutionError:  # Terraform 실행 요청에서 ExecutionError을 받아 처리한다
                pass  # 이 분기에서는 추가 처리 없이 진행한다
            else:  # Terraform 실행 요청에서 앞 조건에 해당하지 않는 경우를 처리한다
                lock.close()  # 잠금을 닫는다
                return ready.preview  # ready.preview를 호출부에 반환한다
        runner.invalidate_variable_plan()  # Terraform 실행 요청에서 invalidate_variable_plan을 호출한다
        runner.write_variable_plan(stored)  # Terraform 실행 요청에서 write_variable_plan을 호출한다
        background.add_task(runner.prepare_variable_plan, lock, stored)  # Terraform 실행 요청에서 add_task을 호출한다
        return stored.preview  # stored.preview를 호출부에 반환한다
    except ExecutionError as exc:  # Terraform 실행 요청에서 ExecutionError을 받아 처리한다
        lock.close()  # 잠금을 닫는다
        raise error(exc.code) from None  # Terraform 실행 요청의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    except (OSError, ValueError, TypeError):  # Terraform 실행 요청에서 OSError, ValueError, TypeError을 받아 처리한다
        lock.close()  # 잠금을 닫는다
        raise error("runner_error") from None  # Terraform 실행 요청 처리를 중단하고 runner_error 오류를 알린다
    except BaseException:  # Terraform 실행 요청에서 BaseException을 받아 처리한다
        lock.close()  # 잠금을 닫는다
        raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다


@router.get("/plans/{plan_id}", response_model=VariablePlanPreview, dependencies=[Depends(no_cache)])  # Terraform 실행 요청의 GET 요청을 아래 함수에 연결한다
def variable_plan(stack_id: str, plan_id: UUID):  # Terraform 실행 요청에서 plan_id 경로의 GET 요청을 처리한다
    runner, store = runner_and_store(stack_id)  # 실행기, 저장소를 결과에서 나누어 받는다
    try:  # Terraform 실행 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        stored = runner.read_variable_plan(plan_id)  # read_variable_plan 호출 결과를 저장된 값으로 사용한다
        if stored.preview.status == "planning":  # stored.preview.status 값이 비교 기준과 일치하는지 확인한다
            with reserve(runner, store):  # Terraform 실행 요청 처리 후 자원을 정리할 수 있게 범위를 정한다
                stored = runner.read_variable_plan(plan_id)  # read_variable_plan 호출 결과를 저장된 값으로 사용한다
        return stored.preview  # stored.preview를 호출부에 반환한다
    except HTTPException as exc:  # Terraform 실행 요청에서 HTTPException을 받아 처리한다
        if exc.status_code != 409:  # exc.status_code 값이 비교 기준과 일치하는지 확인한다
            raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
        return stored.preview  # stored.preview를 호출부에 반환한다
    except ExecutionError as exc:  # Terraform 실행 요청에서 ExecutionError을 받아 처리한다
        raise error(exc.code) from None  # Terraform 실행 요청의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    except (OSError, ValueError, TypeError):  # Terraform 실행 요청에서 OSError, ValueError, TypeError을 받아 처리한다
        raise error("runner_error") from None  # Terraform 실행 요청 처리를 중단하고 runner_error 오류를 알린다


@router.post("/plans/{plan_id}/confirm", status_code=202, response_model=TerraformRunDetail,  # Terraform 실행 요청의 POST 요청을 아래 함수에 연결한다
             dependencies=[Depends(same_origin), Depends(no_cache)])  # Terraform 실행 요청의 의존 대상을 정한다
def confirm_variable_plan(stack_id: str, plan_id: UUID, _body: EmptyRequest, background: BackgroundTasks):  # Terraform 실행 요청에서 변수 계획을 확인한다
    runner, store = runner_and_store(stack_id)  # 실행기, 저장소를 결과에서 나누어 받는다
    if not runner.target.variable_editing_enabled:  # runner.target.variable_editing_enabled 조건이 성립하지 않는 경우를 처리한다
        raise error("variable_editing_disabled")  # Terraform 실행 요청 처리를 중단하고 variable_editing_disabled 오류를 알린다
    return schedule_run(runner, store, plan_id, "apply", background, approval=APPROVED_PLAN_EVIDENCE)  # schedule_run 호출 결과를 반환한다


@router.get("/configurations", dependencies=[Depends(no_cache)])  # Terraform 실행 요청의 GET 요청을 아래 함수에 연결한다
def terraform_configurations(stack_id: str):  # Terraform 실행 요청에서 configurations 경로의 GET 요청을 처리한다
    runner, _ = runner_and_store(stack_id, allow_pending=True)  # 실행기, _를 결과에서 나누어 받는다
    try:  # Terraform 실행 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        return runner.configurations()  # configurations 호출 결과를 반환한다
    except (OSError, ValueError, TypeError):  # Terraform 실행 요청에서 OSError, ValueError, TypeError을 받아 처리한다
        raise error("configuration_unavailable") from None  # Terraform 실행 요청 처리를 중단하고 configuration_unavailable 오류를 알린다


@router.post("/configuration-plans", status_code=202, response_model=ConfigurationPlan,  # Terraform 실행 요청의 POST 요청을 아래 함수에 연결한다
             dependencies=[Depends(same_origin), Depends(no_cache)])  # Terraform 실행 요청의 의존 대상을 정한다
def prepare_configuration_plan(stack_id: str, body: ConfigurationPlanRequest, background: BackgroundTasks):  # Terraform 실행 요청에서 구성 계획을 준비한다
    runner, store = runner_and_store(stack_id, allow_pending=True)  # 실행기, 저장소를 결과에서 나누어 받는다
    lock = reserve(runner, store)  # reserve 호출 결과를 잠금 값으로 사용한다
    try:  # Terraform 실행 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        first_plan = runner.target.pending  # 첫 계획을 만들 때만 두 종류의 폴더를 모두 선택할 수 있다
        if first_plan:  # 선택한 폴더에 맞는 실행기를 임시로 만든다
            runner = runner.for_first_folder(body.configuration_id)  # 취소하거나 실패해도 스택 등록부는 변하지 않는다
        guard_terraform(runner)  # 선택한 구성 유형의 실행 제한을 유지한다
        stored = runner.open_configuration_draft(body.configuration_id, uuid4())  # 계획에 스택별 state 지문을 보존한다
        if first_plan:  # 최초 승인 시 같은 유형인지 다시 대조한다
            stored.initial_mode = "terraform" if runner.target.terraform_only else "new"  # 실행기에서 확인한 유형만 저장한다
        runner.invalidate_configuration_plan()  # Terraform 실행 요청에서 invalidate_configuration_plan을 호출한다
        runner.write_configuration_plan(stored)  # Terraform 실행 요청에서 write_configuration_plan을 호출한다
        background.add_task(runner.prepare_configuration_plan, lock, stored, store)  # Terraform 실행 요청에서 add_task을 호출한다
        return stored.preview  # stored.preview를 호출부에 반환한다
    except ExecutionError as exc:  # Terraform 실행 요청에서 ExecutionError을 받아 처리한다
        lock.close()  # 잠금을 닫는다
        raise error(exc.code) from None  # Terraform 실행 요청의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    except (OSError, ValueError, TypeError):  # Terraform 실행 요청에서 OSError, ValueError, TypeError을 받아 처리한다
        lock.close()  # 잠금을 닫는다
        raise error("configuration_unavailable") from None  # Terraform 실행 요청 처리를 중단하고 configuration_unavailable 오류를 알린다
    except BaseException:  # Terraform 실행 요청에서 BaseException을 받아 처리한다
        lock.close()  # 잠금을 닫는다
        raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다


@router.get("/configuration-plans/{plan_id}", response_model=ConfigurationPlan, dependencies=[Depends(no_cache)])  # Terraform 실행 요청의 GET 요청을 아래 함수에 연결한다
def configuration_plan(stack_id: str, plan_id: UUID):  # Terraform 실행 요청에서 plan_id 경로의 GET 요청을 처리한다
    runner, store = runner_and_store(stack_id, allow_pending=True)  # 실행기, 저장소를 결과에서 나누어 받는다
    try:  # Terraform 실행 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        stored = runner.read_configuration_plan(plan_id)  # read_configuration_plan 호출 결과를 저장된 값으로 사용한다
        if stored.preview.status == "planning":  # stored.preview.status 값이 비교 기준과 일치하는지 확인한다
            try:  # Terraform 실행 요청 작업 중 발생할 예외를 이 범위에서 처리한다
                with reserve(runner, store):  # Terraform 실행 요청 처리 후 자원을 정리할 수 있게 범위를 정한다
                    stored = runner.read_configuration_plan(plan_id)  # read_configuration_plan 호출 결과를 저장된 값으로 사용한다
            except HTTPException as exc:  # Terraform 실행 요청에서 HTTPException을 받아 처리한다
                if exc.status_code != 409:  # exc.status_code 값이 비교 기준과 일치하는지 확인한다
                    raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
        return stored.preview  # stored.preview를 호출부에 반환한다
    except ExecutionError as exc:  # Terraform 실행 요청에서 ExecutionError을 받아 처리한다
        raise error(exc.code) from None  # Terraform 실행 요청의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    except (OSError, ValueError, TypeError):  # Terraform 실행 요청에서 OSError, ValueError, TypeError을 받아 처리한다
        raise error("runner_error") from None  # Terraform 실행 요청 처리를 중단하고 runner_error 오류를 알린다


@router.post("/configuration-plans/{plan_id}/confirm", status_code=202, response_model=TerraformRunDetail,  # Terraform 실행 요청의 POST 요청을 아래 함수에 연결한다
             dependencies=[Depends(same_origin), Depends(no_cache)])  # Terraform 실행 요청의 의존 대상을 정한다
def confirm_configuration_plan(stack_id: str, plan_id: UUID, _body: EmptyRequest, background: BackgroundTasks):  # Terraform 실행 요청에서 구성 계획을 확인한다
    runner, store = runner_and_store(stack_id, allow_pending=True)  # 실행기, 저장소를 결과에서 나누어 받는다
    return schedule_run(runner, store, plan_id, "apply", background, approval=CONFIGURATION_APPROVAL)  # schedule_run 호출 결과를 반환한다


@router.post("/destroy", status_code=202, response_model=TerraformRunDetail,  # Terraform 실행 요청의 POST 요청을 아래 함수에 연결한다
             dependencies=[Depends(same_origin), Depends(no_cache)])  # Terraform 실행 요청의 의존 대상을 정한다
def destroy(stack_id: str, background: BackgroundTasks, body: DestroyRequest | None = None):  # 스택 ID, background를 받아 Terraform 실행 요청의 destroy 작업을 처리한다
    runner, store = runner_and_store(stack_id)  # 실행기, 저장소를 결과에서 나누어 받는다
    skip = body.skip_backup if body else None  # 조건에 맞춰 skip을 선택한다
    if skip and runner.target.terraform_only:  # skip 조건에 따라 Terraform 실행 요청 처리를 나눈다
        raise error("backup_skip_unavailable")  # Terraform 실행 요청 처리를 중단하고 backup_skip_unavailable 오류를 알린다
    if skip and skip.stack_name != selected_stack(stack_id).display_name:  # Terraform 실행 요청의 스택 식별자 조건을 검사한다
        raise error("backup_skip_name_mismatch")  # Terraform 실행 요청 처리를 중단하고 backup_skip_name_mismatch 오류를 알린다
    return schedule_run(runner, store, uuid4(), "destroy", background,  # schedule_run 호출 결과를 반환한다
                        failed_backup_run=skip.failed_run_id if skip else None)  # 조건에 맞춰 실패 백업 실행을 선택한다
