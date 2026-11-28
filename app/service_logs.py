import os
import socket
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import AwareDatetime, BaseModel, Field

from .auth import require_same_origin
from .stacks import StackId, selected_stack


Service = Literal["web", "api", "db", "proxy"]
MAX_SNAPSHOT_BYTES = 4 * 1024 * 1024
router = APIRouter(prefix="/api/stacks")


class LogLine(BaseModel):
    id: str | None = Field(default=None, max_length=128)
    timestamp: str | None = Field(max_length=128)
    message: str = Field(max_length=16384)


class LogSource(BaseModel):
    node: str = Field(min_length=1, max_length=256)
    node_id: str | None = Field(default=None, max_length=256)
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


def refresh_snapshot(root: Path, stack_id: StackId, service: Service):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(16)
        connection.connect(str(root / "refresh.sock"))
        connection.sendall(f"{stack_id} {service}\n".encode("ascii"))
        with connection.makefile("rb") as response:
            if response.readline(16) != b"ok\n":
                raise OSError("Log collector did not publish a snapshot")


def get_snapshot(stack_id: StackId, service: Service, response: Response, *, refresh: bool):
    if os.getenv("MGMT_ENV") != "prod":
        raise HTTPException(404, detail={"code": "SERVICE_LOGS_DISABLED", "message": "운영 로그는 운영 환경에서 제공됩니다."})
    stack = selected_stack(stack_id)
    if stack is None or stack.legacy:
        raise HTTPException(404, detail={"code": "STACK_NOT_FOUND", "message": "등록된 스택을 찾을 수 없습니다."})
    root = Path(os.getenv("MGMT_SERVICE_LOGS_DIR", "/etc/albatross/service-logs"))
    response.headers["Cache-Control"] = "no-store"
    try:
        if refresh:
            refresh_snapshot(root, stack.stack_id, service)
        return read_service_logs(root, stack.stack_id, service)
    except (OSError, ValueError, RuntimeError):
        raise HTTPException(503, detail={
            "code": "SERVICE_LOGS_UNAVAILABLE", "message": "이 서비스의 운영 로그를 아직 읽을 수 없습니다.",
        }, headers={"Cache-Control": "no-store"}) from None


@router.get("/{stack_id}/service-logs", response_model=ServiceLogs, response_model_exclude_unset=True)
def service_logs(stack_id: StackId, service: Service, response: Response):
    return get_snapshot(stack_id, service, response, refresh=False)


@router.post("/{stack_id}/service-logs/refresh", response_model=ServiceLogs, response_model_exclude_unset=True,
             dependencies=[Depends(require_same_origin)])
def refresh_service_logs(stack_id: StackId, service: Service, response: Response):
    return get_snapshot(stack_id, service, response, refresh=True)
