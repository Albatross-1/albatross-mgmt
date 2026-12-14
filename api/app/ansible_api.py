import sqlite3
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict

from .ansible_workflow import WorkflowError, checkout_source, digest
from .deployments.releases import release_view, running_state, set_policy
from .failover_demo_state import demo_active
from .service_lifecycle import READY, current_observation, terraform_state
from .deployments.context import DeploymentUnavailable, deployment_context, resolve_source
from .stacks import StackConfig, selected_stack
from .core.http import no_cache
from .core.origin import ORIGIN_MESSAGES, OriginConfigurationError, permits_operation
from .terraform_execution import ExecutionError, load_runner

ERRORS = {
    **{code: (503, message) for code, message in ORIGIN_MESSAGES.items()},
    "workflow_disabled": (503, "이 스택의 Ansible 배포 버전 또는 실행기가 설정되지 않았습니다."),
    "deployment_busy": (409, "이 스택의 서비스 배포가 진행 중입니다."),
    "deployment_not_found": (404, "이 스택에서 실행 기록을 찾을 수 없습니다."),
    "idempotency_conflict": (409, "같은 배포 요청 ID에 다른 실행 정보가 이미 기록돼 있습니다."),
    "invalid_retry": (409, "이 스택에서 실패한 같은 작업만 재시도할 수 있습니다."),
    "state_busy": (409, "이 스택의 Terraform 또는 서비스 작업이 진행 중입니다."),
    "failover_demo_busy": (409, "이 VPC의 장애 시연이 끝난 뒤 서비스를 가동하거나 중지하세요."),
    "service_not_ready": (409, "Terraform 구성과 등록된 배포 대상의 준비 상태를 확인한 뒤 시도하세요."),
    "credentials_missing": (409, "이 VPC를 가동하는 데 필요한 VM의 SSH 키와 애플리케이션 Vault를 확인하세요."),
    "origin_denied": (403, "등록된 관리 화면에서 요청하세요."),
    "release_changed": (409, "대상 VPC나 배포 설정이 바뀌었습니다. 새로고침 후 다시 확인하세요."),
    "release_waiting": (409, "이전 버전으로 복구하려면 먼저 서비스를 가동하고 응답을 확인하세요."),
    "invalid_request": (422, "Ansible 요청의 형식을 확인하세요."),
    "source_unavailable": (503, "VM의 Ansible 작업 트리 또는 deploy.yml을 읽을 수 없습니다."),
}


READINESS_MESSAGES = {
    **ORIGIN_MESSAGES,
    "worker_disabled": "관리 VM에 Ansible 작업 경로가 설정되지 않았습니다.",
    "worker_index_missing": "Ansible 워커가 아직 배포 대상 목록을 보내지 않았습니다.",
    "worker_index_invalid": "관리 VM에서 Ansible 워커의 배포 대상 목록을 읽을 수 없습니다.",
    "worker_stale": "Ansible 워커의 마지막 대상 확인 후 60초가 지났습니다.",
    "worker_unregistered": "Ansible 워커의 배포 대상 목록에 이 스택이 없습니다.",
    "worker_scope_changed": "선택한 VPC 또는 Terraform 상태와 워커의 배포 대상이 다릅니다.",
    "service_state_unavailable": "관리 VM에서 Ansible 작업 기록을 읽을 수 없습니다.",
    "source_unavailable": ERRORS["source_unavailable"][1],
    "awaiting_observation": "선택한 VPC의 배포 대상을 아직 확인하지 못했습니다. 대상 확인이 끝난 뒤 다시 시도하세요.",
    "no_workload_targets": "선택한 VPC에 등록된 서비스 EC2가 없습니다. 인프라 구성과 스택 등록을 확인하세요.",
    "ec2_stopped": "선택한 VPC에 전원이 꺼진 서비스 EC2가 있습니다. AWS에서 해당 EC2를 시작하고 실행 중으로 바뀐 뒤 다시 가동하세요.",
    "ec2_state_changing": "서비스 EC2의 시작·중지·종료가 진행 중입니다. AWS에서 각 서버의 전원 상태가 확정된 뒤 다시 시도하세요.",
    "inventory_mismatch": "Terraform의 배포 대상과 AWS 인스턴스 ID·프로젝트·역할 또는 사설 IP가 다릅니다. 선택 VPC의 Terraform 상태와 EC2를 확인하세요.",
    "inventory_configuration_invalid": "Terraform의 배포 인벤토리를 읽지 못했습니다. Web·API·DB 역할 그룹과 사설 SSH 설정을 확인하세요.",
    "aws_lookup_failed": "관리 VM에서 선택 VPC의 AWS 리소스를 조회하지 못했습니다. AWS 로그인과 EC2 조회 권한을 확인하세요.",
    "terraform_scope": "등록된 VPC와 Terraform 상태가 일치하지 않습니다. VPC 설정과 해당 작업 폴더를 확인하세요.",
    "terraform_outputs_missing": "배포에 필요한 Terraform 출력이 없습니다. 선택한 VPC의 인프라 구성을 확인하세요.",
    "state_changed": "스택의 Terraform 상태가 변경됐습니다. 운영 현황을 다시 조회하고 선택한 VPC를 확인하세요.",
    "ssm_nodes_offline": "실행 중인 EC2에 SSM으로 접속할 수 없습니다. EC2의 SSM Agent와 접속 경로를 확인하세요.",
    "ssh_or_os_unverified": "실행 중인 EC2의 SSH 접속 또는 OS를 확인하지 못했습니다. VM의 SSH 키와 EC2 환경을 확인하세요.",
    "observation_failed": "배포 대상 상태를 확인하는 중 오류가 발생했습니다. 관리 VM의 Ansible 실행기 상태를 확인하세요.",
}


def failure(code, *, reason_code=None):
    status, message = ERRORS[code]
    detail = {"code": code, "message": READINESS_MESSAGES.get(reason_code, message)}
    if reason_code:
        detail["reason_code"] = reason_code
    return HTTPException(status, detail=detail, headers={"Cache-Control": "no-store"})


def observation_block_code(observation, action):
    if not observation:
        return "awaiting_observation"
    if observation["state"] not in READY or (action == "start" and observation["code"] == "ec2_stopped"):
        return observation["code"]
    return None


class AnsibleRoute(APIRoute):
    def get_route_handler(self):
        delegate = super().get_route_handler()

        async def handle(request: Request):
            try:
                return await delegate(request)
            except RequestValidationError:
                raise failure("invalid_request") from None

        return handle


router = APIRouter(prefix="/api/stacks/{stack_id}/ansible", route_class=AnsibleRoute,
                   dependencies=[Depends(no_cache)])


def same_origin(request: Request):
    try:
        allowed = permits_operation(request, "x-albatross-ansible")
    except OriginConfigurationError as exc:
        raise failure(str(exc)) from None
    if not allowed:
        raise failure("origin_denied")


def workflow(stack: StackConfig | None):
    try:
        return deployment_context(stack)
    except DeploymentUnavailable as exc:
        raise failure("workflow_disabled", reason_code=exc.reason) from None


def current_source(directory, revision):
    if not directory:
        return revision, None
    try:
        files = checkout_source(Path(directory))
    except (OSError, ValueError):
        raise failure("source_unavailable") from None
    return digest(files), files


class Deployment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    retry_of: UUID | None = None
    action: Literal["start", "stop"] = "start"


@router.post("/deployments", status_code=202, dependencies=[Depends(same_origin)])
def deploy(stack_id: str, body: Deployment, request_id: Annotated[UUID, Header(alias="Idempotency-Key")]):
    stack = selected_stack(stack_id)
    context = workflow(stack)
    store, source = context.store, context.source
    request_key = str(request_id)
    retry_of = str(body.retry_of) if body.retry_of else None
    try:
        if prior := store.replay(stack_id, request_key, retry_of, body.action):
            return prior
        runner = load_runner(stack)
        with runner.reserve():
            if prior := store.replay(stack_id, request_key, retry_of, body.action):
                return prior
            if store.active(stack_id) or store.recovery_busy(stack_id):
                raise WorkflowError("deployment_busy")
            if demo_active(stack_id):
                raise WorkflowError("failover_demo_busy")
            state = terraform_state(runner)
            # Never switch the source, VPC or Terraform lineage after taking the lock.
            current = selected_stack(stack_id)
            if current != stack or resolve_source(current) != source:
                raise failure("service_not_ready", reason_code="state_changed")
            if body.action == "start" and not source.can_start:
                raise WorkflowError("credentials_missing")
            observation = current_observation(
                store, stack_id, state.digest, source.vpc_id or runner.target.bound_vpc_id,
            )
            if reason := observation_block_code(observation, body.action):
                raise failure("service_not_ready", reason_code=reason)
            if source.directory and body.action == "stop":
                # Stopping uses the host worker's installed lifecycle playbook.
                revision, files = digest({}), {}
            else:
                revision, files = current_source(source.directory, source.revision)
            return store.submit(stack_id, request_key, revision, retry_of, body.action, state.digest, source_files=files)
    except DeploymentUnavailable as exc:
        raise failure("workflow_disabled", reason_code=exc.reason) from None
    except WorkflowError as exc:
        raise failure(exc.code) from None
    except ExecutionError as exc:
        if exc.code == "state_busy":
            raise failure("state_busy") from None
        raise failure("service_not_ready", reason_code=exc.code) from None
    except (OSError, ValueError, sqlite3.Error, psycopg.Error):
        raise failure("service_not_ready", reason_code="observation_failed") from None


class ReleasePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    vpc_id: str
    role: Literal["web", "api"]
    operation: Literal["enable", "disable", "rollback"]
    version: int


@router.post("/releases", dependencies=[Depends(same_origin)])
def update_release(stack_id: str, body: ReleasePolicy):
    stack = selected_stack(stack_id)
    context = workflow(stack)
    if not context.source.vpc_id or context.source.vpc_id != body.vpc_id:
        raise failure("release_changed")
    try:
        runner = load_runner(stack)
        with runner.reserve():
            if selected_stack(stack_id) != stack or resolve_source(stack) != context.source:
                raise failure("release_changed")
            state = (running_state(context.store, stack, body.vpc_id, runner)
                     if body.operation == "rollback" else None)
            set_policy(context.store, stack_id, body.vpc_id, body.role, body.version, body.operation, state)
        return release_view(context.store, stack_id, body.vpc_id)
    except WorkflowError as exc:
        raise failure(exc.code) from None
    except (ExecutionError, DeploymentUnavailable, OSError, sqlite3.Error, psycopg.Error, ValueError):
        raise failure("service_not_ready") from None


@router.get("/deployments")
def deployments(stack_id: str, latest_only: bool = False):
    stack = selected_stack(stack_id)
    context = workflow(stack)
    store, source = context.store, context.source
    try:
        revision, _ = current_source(source.directory, source.revision)
    except HTTPException:
        # Keep the last observation and the ability to stop while a checkout is being edited.
        revision = ""
    work = store.active(stack_id)
    observation = None
    execution_block = None
    if not work:
        try:
            runner = load_runner(stack)
            with runner.reserve():
                if demo_active(stack_id):
                    raise ExecutionError("failover_demo_busy")
                if store.recovery_busy(stack_id):
                    raise ExecutionError("deployment_busy")
                state = terraform_state(runner)
                observation = current_observation(
                    store, stack_id, state.digest, source.vpc_id or runner.target.bound_vpc_id,
                )
        except ExecutionError as exc:
            execution_block = exc.code
        except (OSError, ValueError, sqlite3.Error, psycopg.Error):
            execution_block = "observation_failed"
    state = observation["state"] if observation else "unknown"
    delivering = work and work.get("source_kind") == "app"
    common_block = "deployment_busy" if work else execution_block
    start_block = common_block or observation_block_code(observation, "start")
    stop_block = common_block or observation_block_code(observation, "stop")
    if start_block is None:
        if not revision:
            start_block = "source_unavailable"
        elif not source.can_start:
            start_block = "credentials_missing"
    code = start_block or stop_block or observation["code"]
    if latest_only:
        runs, previous_count = store.latest_deployment(stack_id)
    else:
        runs = store.deployments(stack_id)
    return {
        "stack_id": stack_id, "source_revision": revision, "runs": runs,
        **({"previous_count": previous_count} if latest_only else {}),
        **({"delivery": release_view(store, stack_id, source.vpc_id)} if source.vpc_id else {}),
        "lifecycle": {
            "state": "updating" if delivering else (
                ("starting" if work["action"] == "start" else "stopping") if work else state),
            "code": code,
            "observed_at": observation["observed_at"] if observation else None,
            "vpc_id": observation["vpc"] if observation else None,
            "can_start": start_block is None,
            "can_stop": stop_block is None,
            "start_block_code": start_block,
            "stop_block_code": stop_block,
        },
    }


@router.get("/deployments/{run_id}")
def deployment(stack_id: str, run_id: UUID):
    store = workflow(selected_stack(stack_id)).store
    try:
        return store.deployments(stack_id, str(run_id))
    except WorkflowError as exc:
        raise failure(exc.code) from None
