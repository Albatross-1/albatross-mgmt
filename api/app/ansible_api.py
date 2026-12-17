from datetime import UTC, datetime, timedelta
import sqlite3  # 서비스 배포 요청에 필요한 sqlite3 모듈을 불러온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from typing import Annotated, Literal  # typing에서 Annotated, Literal을 가져온다
from uuid import UUID  # uuid에서 UUID를 가져온다

import psycopg  # 서비스 배포 요청에 필요한 psycopg 모듈을 불러온다
from fastapi import APIRouter, Depends, Header, HTTPException, Request  # fastapi에서 APIRouter 등 5개 이름을 가져온다
from fastapi.exceptions import RequestValidationError  # fastapi.exceptions에서 RequestValidationError을 가져온다
from fastapi.routing import APIRoute  # fastapi.routing에서 APIRoute를 가져온다
from pydantic import BaseModel, ConfigDict  # pydantic에서 BaseModel, ConfigDict을 가져온다

from .database_settings import database_dsn
from .terraform.repository import TerraformRunStore
from .ansible_workflow import WorkflowError, checkout_source, digest  # ansible_workflow에서 WorkflowError 등 3개 이름을 가져온다
from .deployments.releases import release_view, running_state, set_policy  # deployments.releases에서 release_view 등 3개 이름을 가져온다
from .failover_demo_state import demo_active  # failover_demo_state에서 demo_active를 가져온다
from .service_lifecycle import READY, current_observation, terraform_state  # service_lifecycle에서 READY 등 3개 이름을 가져온다
from .deployments.context import DeploymentUnavailable, deployment_context, resolve_source  # deployments.context에서 DeploymentUnavailable 등 3개 이름을 가져온다
from .stacks import StackConfig, selected_stack  # stacks에서 StackConfig, selected_stack을 가져온다
from .core.http import no_cache  # core.http에서 no_cache를 가져온다
from .core.origin import ORIGIN_MESSAGES, OriginConfigurationError, permits_operation  # core.origin에서 ORIGIN_MESSAGES 등 3개 이름을 가져온다
from .terraform_execution import ExecutionError, load_runner  # terraform_execution에서 ExecutionError, load_runner을 가져온다

ERRORS = {  # 서비스 배포 요청의 오류 목록을 정한다
    **{code: (503, message) for code, message in ORIGIN_MESSAGES.items()},  # 서비스 배포 요청의 각 항목을 조건에 맞춰 변환한다
    "workflow_disabled": (503, "이 스택의 Ansible 배포 버전 또는 실행기가 설정되지 않았습니다."),  # 작업 절차 비활성 상태 값에 표시할 문구를 연결한다
    "deployment_busy": (409, "이 스택의 서비스 배포가 진행 중입니다."),  # 배포 작업 진행 여부 값에 표시할 문구를 연결한다
    "deployment_not_found": (404, "이 스택에서 실행 기록을 찾을 수 없습니다."),  # deployment_not_found 값에 표시할 문구를 연결한다
    "idempotency_conflict": (409, "같은 배포 요청 ID에 다른 실행 정보가 이미 기록돼 있습니다."),  # idempotency_conflict 값에 표시할 문구를 연결한다
    "invalid_retry": (409, "이 스택에서 실패한 같은 작업만 재시도할 수 있습니다."),  # invalid_retry 값에 표시할 문구를 연결한다
    "state_busy": (409, "이 스택의 Terraform 또는 서비스 작업이 진행 중입니다."),  # 상태 작업 진행 여부 값에 표시할 문구를 연결한다
    "failover_demo_busy": (409, "이 VPC의 장애 시연이 끝난 뒤 서비스를 가동하거나 중지하세요."),  # 장애 전환 모의 장애 작업 진행 여부 값에 표시할 문구를 연결한다
    "service_not_ready": (409, "Terraform 구성과 등록된 배포 대상의 준비 상태를 확인한 뒤 시도하세요."),  # 서비스 미확인 준비 여부 항목에 대응하는 값을 지정한다
    "credentials_missing": (409, "이 VPC를 가동하는 데 필요한 VM의 SSH 키와 애플리케이션 Vault를 확인하세요."),  # 자격 증명 누락된 값에 표시할 문구를 연결한다
    "origin_denied": (403, "등록된 관리 화면에서 요청하세요."),  # origin_denied 값에 표시할 문구를 연결한다
    "release_changed": (409, "대상 VPC나 배포 설정이 바뀌었습니다. 새로고침 후 다시 확인하세요."),  # 릴리스 변경된 값에 표시할 문구를 연결한다
    "release_waiting": (409, "이전 버전으로 복구하려면 먼저 서비스를 가동하고 응답을 확인하세요."),  # release_waiting 값에 표시할 문구를 연결한다
    "invalid_request": (422, "Ansible 요청의 형식을 확인하세요."),  # 유효하지 않은 요청 항목에 대응하는 값을 지정한다
    "source_unavailable": (503, "VM의 Ansible 작업 트리 또는 deploy.yml을 읽을 수 없습니다."),  # source_unavailable 항목에 대응하는 값을 지정한다
}  # 서비스 배포 요청의 처리 범위를 닫는다


READINESS_MESSAGES = {  # 서비스 배포 요청의 READINESS_MESSAGES을 정한다
    **ORIGIN_MESSAGES,  # ORIGIN_MESSAGES을 서비스 배포 요청 처리에 사용한다
    "worker_disabled": "관리 VM에 Ansible 작업 경로가 설정되지 않았습니다.",  # 워커 비활성 상태 값에 표시할 문구를 연결한다
    "worker_index_missing": "Ansible 워커가 아직 배포 대상 목록을 보내지 않았습니다.",  # 워커 순번 누락된 항목에 대응하는 값을 지정한다
    "worker_index_invalid": "관리 VM에서 Ansible 워커의 배포 대상 목록을 읽을 수 없습니다.",  # 워커 순번 유효하지 않은 값에 표시할 문구를 연결한다
    "worker_stale": "Ansible 워커의 마지막 대상 확인 후 60초가 지났습니다.",  # 워커 오래된 항목에 대응하는 값을 지정한다
    "worker_registering": "인프라 구성 후 Ansible이 배포 대상을 확인하고 있습니다. 잠시 후 자동으로 갱신됩니다.",
    "worker_unregistered": "Ansible 워커의 배포 대상 목록에 이 스택이 없습니다.",  # worker_unregistered 항목에 대응하는 값을 지정한다
    "worker_scope_changed": "선택한 VPC 또는 Terraform 상태와 워커의 배포 대상이 다릅니다.",  # 워커 범위 변경된 값에 표시할 문구를 연결한다
    "service_state_unavailable": "관리 VM에서 Ansible 작업 기록을 읽을 수 없습니다.",  # service_state_unavailable 값에 표시할 문구를 연결한다
    "source_unavailable": ERRORS["source_unavailable"][1],  # source_unavailable 항목에 대응하는 값을 지정한다
    "awaiting_observation": "선택한 VPC의 배포 대상을 아직 확인하지 못했습니다. 대상 확인이 끝난 뒤 다시 시도하세요.",  # awaiting_observation 값에 표시할 문구를 연결한다
    "no_workload_targets": "선택한 VPC에 등록된 서비스 EC2가 없습니다. 인프라 구성과 스택 등록을 확인하세요.",  # no_workload_targets 값에 표시할 문구를 연결한다
    "ec2_stopped": "선택한 VPC에 전원이 꺼진 서비스 EC2가 있습니다. AWS에서 해당 EC2를 시작하고 실행 중으로 바뀐 뒤 다시 가동하세요.",  # ec2_stopped 값에 표시할 문구를 연결한다
    "ec2_state_changing": "서비스 EC2의 시작·중지·종료가 진행 중입니다. AWS에서 각 서버의 전원 상태가 확정된 뒤 다시 시도하세요.",  # ec2_state_changing 값에 표시할 문구를 연결한다
    "inventory_mismatch": "Terraform의 배포 대상과 AWS 인스턴스 ID·프로젝트·역할 또는 사설 IP가 다릅니다. 선택 VPC의 Terraform 상태와 EC2를 확인하세요.",  # inventory_mismatch 항목에 대응하는 값을 지정한다
    "inventory_configuration_invalid": "Terraform의 배포 인벤토리를 읽지 못했습니다. Web·API·DB 역할 그룹과 사설 SSH 설정을 확인하세요.",  # 인벤토리 구성 유효하지 않은 항목에 대응하는 값을 지정한다
    "aws_lookup_failed": "관리 VM에서 선택 VPC의 AWS 리소스를 조회하지 못했습니다. AWS 로그인과 EC2 조회 권한을 확인하세요.",  # aws_lookup_failed 값에 표시할 문구를 연결한다
    "terraform_scope": "등록된 VPC와 Terraform 상태가 일치하지 않습니다. VPC 설정과 해당 작업 폴더를 확인하세요.",  # Terraform 범위 값에 표시할 문구를 연결한다
    "terraform_outputs_missing": "배포에 필요한 Terraform 출력이 없습니다. 선택한 VPC의 인프라 구성을 확인하세요.",  # Terraform 출력값 누락된 값에 표시할 문구를 연결한다
    "state_changed": "스택의 Terraform 상태가 변경됐습니다. 운영 현황을 다시 조회하고 선택한 VPC를 확인하세요.",  # 상태 변경된 값에 표시할 문구를 연결한다
    "ssm_nodes_offline": "실행 중인 EC2에 SSM으로 접속할 수 없습니다. EC2의 SSM Agent와 접속 경로를 확인하세요.",  # ssm_nodes_offline 값에 표시할 문구를 연결한다
    "ssh_or_os_unverified": "실행 중인 EC2의 SSH 접속 또는 OS를 확인하지 못했습니다. VM의 SSH 키와 EC2 환경을 확인하세요.",  # ssh_or_os_unverified 값에 표시할 문구를 연결한다
    "observation_failed": "배포 대상 상태를 확인하는 중 오류가 발생했습니다. 관리 VM의 Ansible 실행기 상태를 확인하세요.",  # 관측 실패 값에 표시할 문구를 연결한다
}  # 서비스 배포 요청의 처리 범위를 닫는다


def failure(code, *, reason_code=None):  # 코드, 사유 코드를 받아 서비스 배포 요청의 failure 작업을 처리한다
    status, message = ERRORS[code]  # 상태, 메시지를 결과에서 나누어 받는다
    detail = {"code": code, "message": READINESS_MESSAGES.get(reason_code, message)}  # 코드 항목을 읽어 상세 정보 값으로 사용한다
    if reason_code:  # 사유 코드 조건에 따라 서비스 배포 요청 처리를 나눈다
        detail["reason_code"] = reason_code  # 상세 정보에 키별 값을 기록한다
    return HTTPException(status, detail=detail, headers={"Cache-Control": "no-store"})  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다


def observation_block_code(observation, action):  # 관측, 작업을 받아 서비스 배포 요청의 observation_block_code 작업을 처리한다
    if not observation:  # 관측 조건이 성립하지 않는 경우를 처리한다
        return "awaiting_observation"  # 서비스 배포 요청 처리 결과를 호출부에 반환한다
    if observation["state"] not in READY or (action == "start" and observation["code"] == "ec2_stopped"):  # 상태 값이 비교 기준과 일치하는지 확인한다
        return observation["code"]  # 서비스 배포 요청 처리 결과를 호출부에 반환한다
    return None  # 서비스 배포 요청 결과가 없음을 반환한다


class AnsibleRoute(APIRoute):  # 서비스 배포 요청 관련 데이터와 동작을 AnsibleRoute 클래스에 모은다
    def get_route_handler(self):  # 서비스 배포 요청에서 route_handler을 가져온다
        delegate = super().get_route_handler()  # super 호출 결과를 delegate 값으로 사용한다

        async def handle(request: Request):  # 요청을 받아 서비스 배포 요청의 handle 작업을 처리한다
            try:  # 서비스 배포 요청 작업 중 발생할 예외를 이 범위에서 처리한다
                return await delegate(request)  # 서비스 배포 요청 처리 결과를 호출부에 반환한다
            except RequestValidationError:  # 서비스 배포 요청에서 RequestValidationError을 받아 처리한다
                raise failure("invalid_request") from None  # 서비스 배포 요청 처리를 중단하고 invalid_request 오류를 알린다

        return handle  # handle를 호출부에 반환한다


router = APIRouter(prefix="/api/stacks/{stack_id}/ansible", route_class=AnsibleRoute,  # 서비스 배포 요청 요청을 묶을 라우터를 만든다
                   dependencies=[Depends(no_cache)])  # 서비스 배포 요청의 의존 대상을 정한다


def same_origin(request: Request):  # 요청을 받아 서비스 배포 요청의 same_origin 작업을 처리한다
    try:  # 서비스 배포 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        allowed = permits_operation(request, "x-albatross-ansible")  # permits_operation 호출 결과를 허용된 값으로 사용한다
    except OriginConfigurationError as exc:  # 서비스 배포 요청에서 OriginConfigurationError을 받아 처리한다
        raise failure(str(exc)) from None  # 서비스 배포 요청의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    if not allowed:  # 허용된 조건이 성립하지 않는 경우를 처리한다
        raise failure("origin_denied")  # 서비스 배포 요청 처리를 중단하고 origin_denied 오류를 알린다


def registration_pending(stack: StackConfig | None, reason: str) -> bool:
    """최근 웹 Apply에만 워커의 등록 주기를 허용한다. 오래된 워커 오류는 그대로 표시한다."""
    if (not stack or stack.vpc_mode != "new" or not stack.terraform_lineage
            or reason not in {"worker_unregistered", "worker_index_missing"}):
        return False
    try:
        store = TerraformRunStore(database_dsn())
        recent = store.list(stack.stack_id, 1)
        if not recent or recent[0].source != "dashboard":
            return False
        run = store.detail(stack.stack_id, recent[0].run_id)
        if not run or not run.events or run.events[0].step != "apply":
            return False
        if run.status in {"queued", "running"}:
            return True
        return bool(run.status == "succeeded" and run.finished_at
                    and timedelta() <= datetime.now(UTC) - run.finished_at < timedelta(minutes=2))
    except (OSError, ValueError, psycopg.Error, RuntimeError):
        return False


def workflow(stack: StackConfig | None):  # 스택을 받아 서비스 배포 요청의 workflow 작업을 처리한다
    try:  # 서비스 배포 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        return deployment_context(stack)  # deployment_context 호출 결과를 반환한다
    except DeploymentUnavailable as exc:  # 서비스 배포 요청에서 DeploymentUnavailable를 받아 처리한다
        if registration_pending(stack, exc.reason):
            raise failure("workflow_disabled", reason_code="worker_registering") from None
        raise failure("workflow_disabled", reason_code=exc.reason) from None  # 서비스 배포 요청 처리를 중단하고 workflow_disabled 오류를 알린다


def current_source(directory, revision):  # 디렉터리, 리비전을 받아 서비스 배포 요청의 current_source 작업을 처리한다
    if not directory:  # 디렉터리 조건이 성립하지 않는 경우를 처리한다
        return revision, None  # 서비스 배포 요청 처리 결과를 호출부에 반환한다
    try:  # 서비스 배포 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        files = checkout_source(Path(directory))  # checkout_source 호출 결과를 파일 목록 값으로 사용한다
    except (OSError, ValueError):  # 서비스 배포 요청에서 OSError, ValueError을 받아 처리한다
        raise failure("source_unavailable") from None  # 서비스 배포 요청 처리를 중단하고 source_unavailable 오류를 알린다
    return digest(files), files  # digest 호출 결과를 반환한다


class Deployment(BaseModel):  # 서비스 배포 요청 요청이나 응답에서 Deployment을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    retry_of: UUID | None = None  # retry_of 값이 아직 없음을 나타낸다
    action: Literal["start", "stop"] = "start"  # 서비스 배포 요청의 작업을 정한다


@router.post("/deployments", status_code=202, dependencies=[Depends(same_origin)])  # 서비스 배포 요청의 POST 요청을 아래 함수에 연결한다
def deploy(stack_id: str, body: Deployment, request_id: Annotated[UUID, Header(alias="Idempotency-Key")]):  # 서비스 배포 요청에서 deployments 경로의 POST 요청을 처리한다
    stack = selected_stack(stack_id)  # selected_stack 호출 결과를 스택 값으로 사용한다
    context = workflow(stack)  # workflow 호출 결과를 문맥 값으로 사용한다
    store, source = context.store, context.source  # 저장소, 원본을 결과에서 나누어 받는다
    request_key = str(request_id)  # 서비스 배포 요청의 요청 키를 정한다
    retry_of = str(body.retry_of) if body.retry_of else None  # 조건에 맞춰 retry_of을 선택한다
    try:  # 서비스 배포 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        if prior := store.replay(stack_id, request_key, retry_of, body.action):  # 서비스 배포 요청의 스택 식별자 조건을 검사한다
            return prior  # prior을 호출부에 반환한다
        runner = load_runner(stack)  # load_runner 호출 결과를 실행기 값으로 사용한다
        with runner.reserve():  # 서비스 배포 요청 처리 후 자원을 정리할 수 있게 범위를 정한다
            if prior := store.replay(stack_id, request_key, retry_of, body.action):  # 서비스 배포 요청의 스택 식별자 조건을 검사한다
                return prior  # prior을 호출부에 반환한다
            if store.active(stack_id) or store.recovery_busy(stack_id):  # 서비스 배포 요청의 스택 식별자 조건을 검사한다
                raise WorkflowError("deployment_busy")  # 서비스 배포 요청 처리를 중단하고 deployment_busy 오류를 알린다
            if demo_active(stack_id):  # 서비스 배포 요청의 스택 식별자 조건을 검사한다
                raise WorkflowError("failover_demo_busy")  # 서비스 배포 요청 처리를 중단하고 failover_demo_busy 오류를 알린다
            state = terraform_state(runner)  # terraform_state 호출 결과를 상태 값으로 사용한다
            # Never switch the source, VPC or Terraform lineage after taking the lock.
            current = selected_stack(stack_id)  # selected_stack 호출 결과를 현재 값으로 사용한다
            if current != stack or resolve_source(current) != source:  # 현재 값이 비교 기준과 일치하는지 확인한다
                raise failure("service_not_ready", reason_code="state_changed")  # 서비스 배포 요청 처리를 중단하고 service_not_ready 오류를 알린다
            if body.action == "start" and not source.can_start:  # body.action 값이 비교 기준과 일치하는지 확인한다
                raise WorkflowError("credentials_missing")  # 서비스 배포 요청 처리를 중단하고 credentials_missing 오류를 알린다
            observation = current_observation(  # current_observation 호출 결과를 관측 값으로 사용한다
                store, stack_id, state.digest, source.vpc_id or runner.target.bound_vpc_id,  # 저장소를 관련 항목에 포함한다
            )  # deploy의 인수 구성을 마친다
            if reason := observation_block_code(observation, body.action):  # 사유 조건에 따라 서비스 배포 요청 처리를 나눈다
                raise failure("service_not_ready", reason_code=reason)  # 서비스 배포 요청 처리를 중단하고 service_not_ready 오류를 알린다
            if source.directory and body.action == "stop":  # source.directory 값이 비교 기준과 일치하는지 확인한다
                # Stopping uses the host worker's installed lifecycle playbook.
                revision, files = digest({}), {}  # 리비전, 파일 목록을 결과에서 나누어 받는다
            else:  # 서비스 배포 요청에서 앞 조건에 해당하지 않는 경우를 처리한다
                revision, files = current_source(source.directory, source.revision)  # 리비전, 파일 목록을 결과에서 나누어 받는다
            return store.submit(stack_id, request_key, revision, retry_of, body.action, state.digest, source_files=files)  # submit 호출 결과를 반환한다
    except DeploymentUnavailable as exc:  # 서비스 배포 요청에서 DeploymentUnavailable를 받아 처리한다
        raise failure("workflow_disabled", reason_code=exc.reason) from None  # 서비스 배포 요청 처리를 중단하고 workflow_disabled 오류를 알린다
    except WorkflowError as exc:  # 서비스 배포 요청에서 WorkflowError을 받아 처리한다
        raise failure(exc.code) from None  # 서비스 배포 요청의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    except ExecutionError as exc:  # 서비스 배포 요청에서 ExecutionError을 받아 처리한다
        if exc.code == "state_busy":  # exc.code 값이 비교 기준과 일치하는지 확인한다
            raise failure("state_busy") from None  # 서비스 배포 요청 처리를 중단하고 state_busy 오류를 알린다
        raise failure("service_not_ready", reason_code=exc.code) from None  # 서비스 배포 요청 처리를 중단하고 service_not_ready 오류를 알린다
    except (OSError, ValueError, sqlite3.Error, psycopg.Error):  # 서비스 배포 요청에서 OSError, ValueError, Error을 받아 처리한다
        raise failure("service_not_ready", reason_code="observation_failed") from None  # 서비스 배포 요청 처리를 중단하고 service_not_ready 오류를 알린다


class ReleasePolicy(BaseModel):  # 서비스 배포 요청 요청이나 응답에서 ReleasePolicy를 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid", strict=True)  # 모델에 정의하지 않은 필드를 거부한다
    vpc_id: str  # VPC ID 필드의 자료형을 지정한다
    role: Literal["web", "api"]  # 역할 필드의 자료형을 지정한다
    operation: Literal["enable", "disable", "rollback"]  # operation 필드의 자료형을 지정한다
    version: int  # 버전 필드의 자료형을 지정한다


@router.post("/releases", dependencies=[Depends(same_origin)])  # 서비스 배포 요청의 POST 요청을 아래 함수에 연결한다
def update_release(stack_id: str, body: ReleasePolicy):  # 서비스 배포 요청에서 releases 경로의 POST 요청을 처리한다
    stack = selected_stack(stack_id)  # selected_stack 호출 결과를 스택 값으로 사용한다
    context = workflow(stack)  # workflow 호출 결과를 문맥 값으로 사용한다
    if not context.source.vpc_id or context.source.vpc_id != body.vpc_id:  # 서비스 배포 요청의 VPC 식별자 조건을 검사한다
        raise failure("release_changed")  # 서비스 배포 요청 처리를 중단하고 release_changed 오류를 알린다
    try:  # 서비스 배포 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        runner = load_runner(stack)  # load_runner 호출 결과를 실행기 값으로 사용한다
        with runner.reserve():  # 서비스 배포 요청 처리 후 자원을 정리할 수 있게 범위를 정한다
            if selected_stack(stack_id) != stack or resolve_source(stack) != context.source:  # 서비스 배포 요청의 스택 식별자 조건을 검사한다
                raise failure("release_changed")  # 서비스 배포 요청 처리를 중단하고 release_changed 오류를 알린다
            state = (running_state(context.store, stack, body.vpc_id, runner)  # 서비스 배포 요청의 상태를 정한다
                     if body.operation == "rollback" else None)  # body.operation 값이 비교 기준과 일치하는지 확인한다
            set_policy(context.store, stack_id, body.vpc_id, body.role, body.version, body.operation, state)  # 서비스 배포 요청에서 set_policy를 호출한다
        return release_view(context.store, stack_id, body.vpc_id)  # release_view 호출 결과를 반환한다
    except WorkflowError as exc:  # 서비스 배포 요청에서 WorkflowError을 받아 처리한다
        raise failure(exc.code) from None  # 서비스 배포 요청의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    except (ExecutionError, DeploymentUnavailable, OSError, sqlite3.Error, psycopg.Error, ValueError):  # 서비스 배포 요청에서 ExecutionError, DeploymentUnavailable, OSError을 받아 처리한다
        raise failure("service_not_ready") from None  # 서비스 배포 요청 처리를 중단하고 service_not_ready 오류를 알린다


@router.get("/deployments")  # 서비스 배포 요청의 GET 요청을 아래 함수에 연결한다
def deployments(stack_id: str, latest_only: bool = False):  # 서비스 배포 요청에서 deployments 경로의 GET 요청을 처리한다
    stack = selected_stack(stack_id)  # selected_stack 호출 결과를 스택 값으로 사용한다
    try:
        context = workflow(stack)
    except HTTPException as exc:
        if not isinstance(exc.detail, dict) or exc.detail.get("reason_code") != "worker_registering":
            raise
        return {
            "stack_id": stack_id, "source_revision": "", "runs": [],
            **({"previous_count": 0} if latest_only else {}),
            "lifecycle": {
                "state": "unknown", "code": "worker_registering", "observed_at": None, "vpc_id": None,
                "can_start": False, "can_stop": False,
                "start_block_code": "worker_registering", "stop_block_code": "worker_registering",
            },
        }
    store, source = context.store, context.source  # 저장소, 원본을 결과에서 나누어 받는다
    try:  # 서비스 배포 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        revision, _ = current_source(source.directory, source.revision)  # 리비전, _를 결과에서 나누어 받는다
    except HTTPException:  # 서비스 배포 요청에서 HTTPException을 받아 처리한다
        # Keep the last observation and the ability to stop while a checkout is being edited.
        revision = ""  # 서비스 배포 요청의 리비전을 정한다
    work = store.active(stack_id)  # active 호출 결과를 work 값으로 사용한다
    observation = None  # 관측 값이 아직 없음을 나타낸다
    execution_block = None  # execution_block 값이 아직 없음을 나타낸다
    if not work:  # work 조건이 성립하지 않는 경우를 처리한다
        try:  # 서비스 배포 요청 작업 중 발생할 예외를 이 범위에서 처리한다
            runner = load_runner(stack)  # load_runner 호출 결과를 실행기 값으로 사용한다
            with runner.reserve():  # 서비스 배포 요청 처리 후 자원을 정리할 수 있게 범위를 정한다
                if demo_active(stack_id):  # 서비스 배포 요청의 스택 식별자 조건을 검사한다
                    raise ExecutionError("failover_demo_busy")  # 서비스 배포 요청 처리를 중단하고 failover_demo_busy 오류를 알린다
                if store.recovery_busy(stack_id):  # 서비스 배포 요청의 스택 식별자 조건을 검사한다
                    raise ExecutionError("deployment_busy")  # 서비스 배포 요청 처리를 중단하고 deployment_busy 오류를 알린다
                state = terraform_state(runner)  # terraform_state 호출 결과를 상태 값으로 사용한다
                observation = current_observation(  # current_observation 호출 결과를 관측 값으로 사용한다
                    store, stack_id, state.digest, source.vpc_id or runner.target.bound_vpc_id,  # 저장소를 관련 항목에 포함한다
                )  # deployments의 인수 구성을 마친다
        except ExecutionError as exc:  # 서비스 배포 요청에서 ExecutionError을 받아 처리한다
            execution_block = exc.code  # 서비스 배포 요청의 execution_block을 정한다
        except (OSError, ValueError, sqlite3.Error, psycopg.Error):  # 서비스 배포 요청에서 OSError, ValueError, Error을 받아 처리한다
            execution_block = "observation_failed"  # 서비스 배포 요청의 execution_block을 정한다
    state = observation["state"] if observation else "unknown"  # 조건에 맞춰 상태를 선택한다
    delivering = work and work.get("source_kind") == "app"  # 원본 유형 항목을 읽어 delivering 값으로 사용한다
    common_block = "deployment_busy" if work else execution_block  # 조건에 맞춰 common_block을 선택한다
    start_block = common_block or observation_block_code(observation, "start")  # start_block 값을 결정할 조건을 비교한다
    stop_block = common_block or observation_block_code(observation, "stop")  # stop_block 값을 결정할 조건을 비교한다
    if start_block is None:  # start_block 값이 있는지 확인한다
        if not revision:  # 리비전 조건이 성립하지 않는 경우를 처리한다
            start_block = "source_unavailable"  # 서비스 배포 요청의 start_block을 정한다
        elif not source.can_start:  # source.can_start 조건이 성립하지 않는 경우를 처리한다
            start_block = "credentials_missing"  # 서비스 배포 요청의 start_block을 정한다
    code = start_block or stop_block or observation["code"]  # 코드 값을 결정할 조건을 비교한다
    if latest_only:  # latest_only 조건에 따라 서비스 배포 요청 처리를 나눈다
        runs, previous_count = store.latest_deployment(stack_id)  # 실행 목록, 이전 개수를 결과에서 나누어 받는다
    else:  # 서비스 배포 요청에서 앞 조건에 해당하지 않는 경우를 처리한다
        runs = store.deployments(stack_id)  # deployments 호출 결과를 실행 목록 값으로 사용한다
    return {  # 서비스 배포 요청 처리 결과를 호출부에 반환한다
        "stack_id": stack_id, "source_revision": revision, "runs": runs,  # 스택 ID 항목에 대응하는 값을 지정한다
        **({"previous_count": previous_count} if latest_only else {}),  # 이전 개수를 deployments 처리에 사용한다
        **({"delivery": release_view(store, stack_id, source.vpc_id)} if source.vpc_id else {}),  # delivery를 deployments 처리에 사용한다
        "lifecycle": {  # lifecycle 항목에 대응하는 값을 지정한다
            "state": "updating" if delivering else (  # 상태 항목에 대응하는 값을 지정한다
                ("starting" if work["action"] == "start" else "stopping") if work else state),  # 서비스 배포 요청 값과 기대값을 비교한다
            "code": code,  # 코드 항목에 대응하는 값을 지정한다
            "observed_at": observation["observed_at"] if observation else None,  # 관측 시각 항목에 대응하는 값을 지정한다
            "vpc_id": observation["vpc"] if observation else None,  # VPC ID 항목에 대응하는 값을 지정한다
            "can_start": start_block is None,  # can_start 항목에 대응하는 값을 지정한다
            "can_stop": stop_block is None,  # can_stop 항목에 대응하는 값을 지정한다
            "start_block_code": start_block,  # start_block_code 항목에 대응하는 값을 지정한다
            "stop_block_code": stop_block,  # stop_block_code 항목에 대응하는 값을 지정한다
        },  # deployments의 처리 범위를 닫는다
    }  # deployments의 처리 범위를 닫는다


@router.get("/deployments/{run_id}")  # 서비스 배포 요청의 GET 요청을 아래 함수에 연결한다
def deployment(stack_id: str, run_id: UUID):  # 서비스 배포 요청에서 run_id 경로의 GET 요청을 처리한다
    store = workflow(selected_stack(stack_id)).store  # workflow 호출 결과를 저장소 값으로 사용한다
    try:  # 서비스 배포 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        return store.deployments(stack_id, str(run_id))  # deployments 호출 결과를 반환한다
    except WorkflowError as exc:  # 서비스 배포 요청에서 WorkflowError을 받아 처리한다
        raise failure(exc.code) from None  # 서비스 배포 요청의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
