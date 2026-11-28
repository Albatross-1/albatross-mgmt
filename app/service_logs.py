import os
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import AwareDatetime, BaseModel, Field

from .stacks import StackId, selected_stack


Service = Literal["web", "api", "db", "proxy"]
MAX_SNAPSHOT_BYTES = 1024 * 1024
router = APIRouter(prefix="/api/stacks")


class LogLine(BaseModel):
    timestamp: str | None = Field(max_length=128)
    message: str = Field(max_length=16384)


class LogSource(BaseModel):
    node: str = Field(min_length=1, max_length=256)
    stream: str = Field(min_length=1, max_length=128)
    status: Literal["ok", "unavailable"]
    lines: list[LogLine] = Field(max_length=500)


class ServiceLogs(BaseModel):
    stack_id: StackId
    service: Service
    collected_at: AwareDatetime
    sources: list[LogSource] = Field(max_length=64)


def read_service_logs(root: Path, stack_id: StackId, service: Service) -> ServiceLogs:
    directory = root.resolve(strict=True)
    path = directory / stack_id / f"{service}.json"
    if not path.is_file() or path.resolve(strict=True) != path:
        raise ValueError("Invalid service log snapshot path")
    with path.open("rb") as snapshot:
        payload = snapshot.read(MAX_SNAPSHOT_BYTES + 1)
    if len(payload) > MAX_SNAPSHOT_BYTES:
        raise ValueError("Service log snapshot exceeds its size limit")
    logs = ServiceLogs.model_validate_json(payload)
    if logs.stack_id != stack_id or logs.service != service:
        raise ValueError("Service log snapshot scope does not match the request")
    return logs


@router.get("/{stack_id}/service-logs", response_model=ServiceLogs)
def service_logs(stack_id: StackId, service: Service, response: Response):
    if os.getenv("MGMT_ENV") != "prod":
        raise HTTPException(404, detail={"code": "SERVICE_LOGS_DISABLED", "message": "운영 로그는 운영 환경에서 제공됩니다."})
    stack = selected_stack(stack_id)
    if stack is None or stack.legacy:
        raise HTTPException(404, detail={"code": "STACK_NOT_FOUND", "message": "등록된 스택을 찾을 수 없습니다."})
    root = Path(os.getenv("MGMT_SERVICE_LOGS_DIR", "/etc/albatross/service-logs"))
    response.headers["Cache-Control"] = "no-store"
    try:
        return read_service_logs(root, stack.stack_id, service)
    except (OSError, ValueError, RuntimeError):
        raise HTTPException(503, detail={
            "code": "SERVICE_LOGS_UNAVAILABLE", "message": "이 서비스의 운영 로그를 아직 읽을 수 없습니다.",
        }, headers={"Cache-Control": "no-store"}) from None
