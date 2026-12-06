import os
import sqlite3
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict

from .ansible_workflow import REVISION, WorkflowError, checkout_source, digest
from .service_lifecycle import READY, current_observation, service_store, terraform_state
from .stack_state import deployment_binding
from .stacks import selected_stack
from .terraform_api import no_cache
from .terraform_execution import ExecutionError, configured_origin, load_runner

ERRORS = {
    "workflow_disabled": (503, "이 스택의 Ansible 배포 버전 또는 실행기가 설정되지 않았습니다."),
    "deployment_busy": (409, "이 스택의 서비스 배포가 진행 중입니다."),
    "deployment_not_found": (404, "이 스택에서 실행 기록을 찾을 수 없습니다."),
    "idempotency_conflict": (409, "같은 배포 요청 ID에 다른 실행 정보가 이미 기록돼 있습니다."),
    "invalid_retry": (409, "이 스택에서 실패한 같은 작업만 재시도할 수 있습니다."),
    "state_busy": (409, "이 스택의 Terraform 또는 서비스 작업이 진행 중입니다."),
    "service_not_ready": (409, "Terraform 구성과 등록된 배포 대상의 준비 상태를 확인한 뒤 시도하세요."),
    "credentials_missing": (409, "이 VPC를 가동하는 데 필요한 VM의 SSH 키와 애플리케이션 Vault를 확인하세요."),
    "origin_denied": (403, "등록된 관리 화면에서 요청하세요."),
    "invalid_request": (422, "Ansible 요청의 형식을 확인하세요."),
    "source_unavailable": (503, "VM의 Ansible 작업 트리 또는 deploy.yml을 읽을 수 없습니다."),
}


def failure(code):
    status, message = ERRORS[code]
    return HTTPException(status, detail={"code": code, "message": message}, headers={"Cache-Control": "no-store"})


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
        origin = configured_origin()
    except (ExecutionError, ValueError):
        raise failure("workflow_disabled") from None
    if (
        request.headers.getlist("origin") != [origin]
        or request.headers.getlist("host") != [urlsplit(origin).netloc]
        or request.headers.getlist("x-albatross-ansible") != ["1"]
        or request.headers.get("sec-fetch-site") not in (None, "same-origin")
        or request.headers.get("content-type", "").split(";")[0].strip() != "application/json"
    ):
        raise failure("origin_denied")


def workflow(stack_id: str):
    stack = selected_stack(stack_id)
    revision = os.getenv("MGMT_ANSIBLE_DEPLOY_REVISION", "")
    directory = os.getenv("MGMT_ANSIBLE_WORKTREE_DIR")
    binding = active_binding(stack)
    if binding:
        if binding.get("worktree"):
            directory = directory or "/opt/albatross/team-ansible-source"
        else:
            directory, revision = None, binding.get("revision", "")
    if (not directory and not REVISION.fullmatch(revision)) or not stack or stack.legacy or os.getenv("MGMT_ENV") != "prod":
        raise failure("workflow_disabled")
    try:
        store = service_store(stack_id)
        if store:
            return store, revision, directory
    except ExecutionError:
        raise failure("workflow_disabled") from None
    raise failure("workflow_disabled")


def active_binding(stack):
    if not stack or not stack.terraform_lineage:
        return None
    entry = deployment_binding(os.getenv("MGMT_ANSIBLE_WEB_STATE_DIR"), stack.stack_id)
    if (entry and entry.get("lineage") == str(stack.terraform_lineage)
            and (not stack.vpc_id or entry.get("vpc_id") == stack.vpc_id)):
        return entry
    return None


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
    store, revision, directory = workflow(stack_id)
    request_key = str(request_id)
    retry_of = str(body.retry_of) if body.retry_of else None
    try:
        if prior := store.replay(stack_id, request_key, retry_of, body.action):
            return prior
        runner = load_runner(selected_stack(stack_id))
        with runner.reserve():
            if prior := store.replay(stack_id, request_key, retry_of, body.action):
                return prior
            if store.active(stack_id):
                raise WorkflowError("deployment_busy")
            state = terraform_state(runner)
            binding = active_binding(selected_stack(stack_id))
            if binding and body.action == "start" and not binding.get("can_start"):
                raise WorkflowError("credentials_missing")
            observation = current_observation(
                store, stack_id, state.digest, binding.get("vpc_id") if binding else runner.target.bound_vpc_id,
            )
            if not observation or observation["state"] not in READY:
                raise WorkflowError("service_not_ready")
            if directory and body.action == "stop":
                # Stopping uses the host worker's installed lifecycle playbook.
                revision, files = digest({}), {}
            else:
                revision, files = current_source(directory, revision)
            return store.submit(stack_id, request_key, revision, retry_of, body.action, state.digest, source_files=files)
    except WorkflowError as exc:
        raise failure(exc.code) from None
    except ExecutionError as exc:
        raise failure("state_busy" if exc.code == "state_busy" else "service_not_ready") from None
    except (OSError, ValueError, sqlite3.Error):
        raise failure("service_not_ready") from None


@router.get("/deployments")
def deployments(stack_id: str):
    store, revision, directory = workflow(stack_id)
    try:
        revision, _ = current_source(directory, revision)
    except HTTPException:
        # Keep the last observation and the ability to stop while a checkout is being edited.
        revision = ""
    work = store.active(stack_id)
    observation = None
    busy = False
    binding = active_binding(selected_stack(stack_id))
    try:
        runner = load_runner(selected_stack(stack_id))
        with runner.reserve():
            pass
        state = terraform_state(runner)
        observation = current_observation(
            store, stack_id, state.digest, binding.get("vpc_id") if binding else runner.target.bound_vpc_id,
        )
    except ExecutionError as exc:
        busy = exc.code == "state_busy"
    except (OSError, ValueError, sqlite3.Error):
        pass
    state = observation["state"] if observation else "unknown"
    code = observation["code"] if observation else "awaiting_observation"
    if busy and not work:
        code = "state_busy"
    elif not revision:
        code = "source_unavailable"
    elif binding and state in READY and not binding.get("can_start"):
        code = "credentials_missing"
    runs = store.deployments(stack_id)
    return {
        "stack_id": stack_id, "source_revision": revision, "runs": runs,
        "lifecycle": {
            "state": ("starting" if work["action"] == "start" else "stopping") if work else state,
            "code": code,
            "observed_at": observation["observed_at"] if observation else None,
            "vpc_id": observation["vpc"] if observation else None,
            "can_start": bool(revision) and not (busy or work) and state in READY and (
                binding is None or binding.get("can_start") is True
            ),
            "can_stop": not (busy or work) and state in READY,
        },
    }


@router.get("/deployments/{run_id}")
def deployment(stack_id: str, run_id: UUID):
    store, _, _ = workflow(stack_id)
    try:
        return store.deployments(stack_id, str(run_id))
    except WorkflowError as exc:
        raise failure(exc.code) from None
