import os
import sqlite3
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .ansible_workflow import PLAYBOOKS, Workspace, WorkflowError, editable, public_source, source_kind
from .stacks import selected_stack
from .terraform_api import no_cache
from .terraform_execution import ExecutionError, configured_origin

Revision = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
ERRORS = {
    "source_unavailable": (503, "등록한 Ansible 원문을 읽을 수 없습니다."),
    "workflow_disabled": (503, "이 스택의 Ansible 배포 실행기가 설정되지 않았습니다."),
    "revision_conflict": (409, "다른 승인으로 원문이 변경됐습니다. 최신 원문을 읽고 초안을 다시 검증하세요."),
    "file_not_editable": (422, "선택한 파일은 편집할 수 없습니다."),
    "draft_too_large": (413, "초안이 허용된 크기를 초과했습니다."),
    "secret_not_allowed": (422, "초안에 Vault 또는 개인 키를 저장할 수 없습니다."),
    "validation_not_found": (404, "이 스택에서 검증 기록을 찾을 수 없습니다."),
    "validation_expired": (410, "검증 시간이 만료됐습니다. 초안을 다시 검증하세요."),
    "validation_required": (409, "통과한 검증 결과를 확인한 뒤 승인하세요."),
    "approval_required": (409, "이 스택의 현재 승인 저장본을 선택하세요."),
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
            if request.method == "POST":
                size = request.headers.get("content-length", "")
                if not size.isascii() or not size.isdecimal() or len(size) > 8 or int(size) > 3 * 1024 * 1024:
                    raise failure("draft_too_large")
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
    root = os.getenv("MGMT_ANSIBLE_WEB_SOURCE_DIR")
    state = os.getenv("MGMT_ANSIBLE_WEB_STATE_DIR")
    enabled = os.getenv("MGMT_ANSIBLE_WEB_STACKS", "").split(",")
    if not root or not state or not stack or stack_id not in enabled or stack.legacy or os.getenv("MGMT_ENV") != "prod":
        raise failure("workflow_disabled")
    try:
        return Workspace(state), Path(root).resolve(strict=True)
    except (OSError, sqlite3.Error):
        raise failure("workflow_disabled") from None


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=180)
    content: str = Field(max_length=262144)


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_revision: Revision
    files: list[Edit] = Field(max_length=100)


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approved: Literal[True]


class Deployment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approved_revision: Revision
    retry_of: UUID | None = None


def baseline(root):
    try:
        return public_source(root)
    except (OSError, UnicodeError, WorkflowError):
        raise failure("source_unavailable") from None


@router.get("/source")
def source(stack_id: str):
    workspace, root = workflow(stack_id)
    revision, approved, files = workspace.source(stack_id, lambda: baseline(root))
    return {
        "stack_id": stack_id, "revision": revision, "approved_revision": approved,
        "playbooks": [{"path": file, "scope": "full" if file == "deploy.yml" else "individual"} for file in PLAYBOOKS],
        "files": [
            {"path": path, "content": content, "editable": editable(path), "kind": source_kind(path),
             "role": path.split("/")[1] if source_kind(path) == "role" else None}
            for path, content in files.items()
        ],
    }


@router.post("/validations", status_code=202, dependencies=[Depends(same_origin)])
def validate(stack_id: str, body: Draft):
    workspace, root = workflow(stack_id)
    try:
        return workspace.validate(stack_id, body.base_revision, [(file.path, file.content) for file in body.files],
                                  lambda: baseline(root))
    except WorkflowError as exc:
        raise failure(exc.code) from None


@router.get("/validations/{validation_id}")
def validation(stack_id: str, validation_id: UUID):
    workspace, _ = workflow(stack_id)
    try:
        return workspace.validation(stack_id, str(validation_id))
    except WorkflowError as exc:
        raise failure(exc.code) from None


@router.post("/validations/{validation_id}/approve", dependencies=[Depends(same_origin)])
def approve(stack_id: str, validation_id: UUID, body: Approval):
    workspace, root = workflow(stack_id)
    try:
        revision = workspace.approve(stack_id, str(validation_id), lambda: baseline(root))
    except WorkflowError as exc:
        raise failure(exc.code) from None
    return {"stack_id": stack_id, "validation_id": str(validation_id), "approved_revision": revision}


@router.post("/deployments", status_code=202, dependencies=[Depends(same_origin)])
def deploy(stack_id: str, body: Deployment, request_id: Annotated[UUID, Header(alias="Idempotency-Key")]):
    workspace, _ = workflow(stack_id)
    try:
        return workspace.submit(stack_id, str(request_id), body.approved_revision,
                                str(body.retry_of) if body.retry_of else None)
    except WorkflowError as exc:
        raise failure(exc.code) from None


@router.get("/deployments")
def deployments(stack_id: str):
    workspace, _ = workflow(stack_id)
    return {"stack_id": stack_id, "runs": workspace.deployments(stack_id)}


@router.get("/deployments/{run_id}")
def deployment(stack_id: str, run_id: UUID):
    workspace, _ = workflow(stack_id)
    try:
        return workspace.deployments(stack_id, str(run_id))
    except WorkflowError as exc:
        raise failure(exc.code) from None
