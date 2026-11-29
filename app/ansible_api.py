import os
import sqlite3
from typing import Annotated
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict

from .ansible_workflow import REVISION, DeploymentStore, WorkflowError
from .stacks import selected_stack
from .terraform_api import no_cache
from .terraform_execution import ExecutionError, configured_origin

ERRORS = {
    "workflow_disabled": (503, "이 스택의 Ansible 배포 버전 또는 실행기가 설정되지 않았습니다."),
    "deployment_busy": (409, "이 스택의 서비스 배포가 진행 중입니다."),
    "deployment_not_found": (404, "이 스택에서 실행 기록을 찾을 수 없습니다."),
    "idempotency_conflict": (409, "같은 배포 요청 ID에 다른 실행 정보가 이미 기록돼 있습니다."),
    "invalid_retry": (409, "이 스택에서 실패한 배포만 재시도할 수 있습니다."),
    "origin_denied": (403, "등록된 관리 화면에서 요청하세요."),
    "invalid_request": (422, "Ansible 요청의 형식을 확인하세요."),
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
    state = os.getenv("MGMT_ANSIBLE_WEB_STATE_DIR")
    enabled = os.getenv("MGMT_ANSIBLE_WEB_STACKS", "").split(",")
    if not state or not REVISION.fullmatch(revision) or not stack or stack.legacy or stack_id not in enabled or os.getenv("MGMT_ENV") != "prod":
        raise failure("workflow_disabled")
    try:
        return DeploymentStore(state), revision
    except (OSError, sqlite3.Error):
        raise failure("workflow_disabled") from None


class Deployment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    retry_of: UUID | None = None


@router.post("/deployments", status_code=202, dependencies=[Depends(same_origin)])
def deploy(stack_id: str, body: Deployment, request_id: Annotated[UUID, Header(alias="Idempotency-Key")]):
    store, revision = workflow(stack_id)
    try:
        return store.submit(stack_id, str(request_id), revision, str(body.retry_of) if body.retry_of else None)
    except WorkflowError as exc:
        raise failure(exc.code) from None


@router.get("/deployments")
def deployments(stack_id: str):
    store, revision = workflow(stack_id)
    return {"stack_id": stack_id, "source_revision": revision, "runs": store.deployments(stack_id)}


@router.get("/deployments/{run_id}")
def deployment(stack_id: str, run_id: UUID):
    store, _ = workflow(stack_id)
    try:
        return store.deployments(stack_id, str(run_id))
    except WorkflowError as exc:
        raise failure(exc.code) from None
