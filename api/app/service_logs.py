import os  # 서비스 로그에 필요한 os 모듈을 불러온다
import socket  # 서비스 로그에 필요한 socket 모듈을 불러온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from typing import Literal  # typing에서 Literal을 가져온다

from fastapi import APIRouter, Depends, HTTPException, Response  # fastapi에서 APIRouter 등 4개 이름을 가져온다
from pydantic import AwareDatetime, BaseModel, Field  # pydantic에서 AwareDatetime 등 3개 이름을 가져온다

from .auth import require_same_origin  # auth에서 require_same_origin을 가져온다
from .stacks import StackId, selected_stack  # stacks에서 StackId, selected_stack을 가져온다


Service = Literal["web", "api", "db", "proxy"]  # 지정한 위치에서 서비스를 읽는다
MAX_SNAPSHOT_BYTES = 4 * 1024 * 1024  # 서비스 로그의 MAX_SNAPSHOT_BYTES을 정한다
router = APIRouter(prefix="/api/stacks")  # 서비스 로그 요청을 묶을 라우터를 만든다


class LogLine(BaseModel):  # 서비스 로그 요청이나 응답에서 LogLine를 검증할 기준을 정한다
    id: str | None = Field(default=None, max_length=128)  # ID 필드의 허용값과 기본 동작을 지정한다
    timestamp: str | None = Field(max_length=128)  # 기록 시각 필드의 허용값과 기본 동작을 지정한다
    message: str = Field(max_length=16384)  # 메시지 필드의 허용값과 기본 동작을 지정한다


class LogSource(BaseModel):  # 서비스 로그 요청이나 응답에서 LogSource를 검증할 기준을 정한다
    node: str = Field(min_length=1, max_length=256)  # 노드 필드의 허용값과 기본 동작을 지정한다
    node_id: str | None = Field(default=None, max_length=256)  # 노드 ID 필드의 허용값과 기본 동작을 지정한다
    stream: str = Field(min_length=1, max_length=128)  # 스트림 필드의 허용값과 기본 동작을 지정한다
    status: Literal["ok", "unavailable"]  # 상태 필드의 자료형을 지정한다
    lines: list[LogLine] = Field(max_length=500)  # 줄 목록 필드의 허용값과 기본 동작을 지정한다


class ServiceLogs(BaseModel):  # 서비스 로그 요청이나 응답에서 ServiceLogs을 검증할 기준을 정한다
    stack_id: StackId  # 스택 ID 필드의 자료형을 지정한다
    service: Service  # 서비스 필드의 자료형을 지정한다
    collected_at: AwareDatetime  # 수집 시각 필드의 자료형을 지정한다
    sources: list[LogSource] = Field(max_length=64)  # sources 필드의 허용값과 기본 동작을 지정한다


def read_service_logs(root: Path, stack_id: StackId, service: Service) -> ServiceLogs:  # 서비스 로그에서 서비스 로그를 읽는다
    directory = root.resolve(strict=True)  # resolve 호출 결과를 디렉터리 값으로 사용한다
    path = directory / stack_id / f"{service}.json"  # 서비스 로그의 경로를 정한다
    if not path.is_file() or path.resolve(strict=True) != path:  # path.is_file 값이 비교 기준과 일치하는지 확인한다
        raise ValueError("Invalid service log snapshot path")  # 서비스 로그에서 ValueError을 호출부에 전달한다
    with path.open("rb") as snapshot:  # 서비스 로그 처리 후 자원을 정리할 수 있게 범위를 정한다
        payload = snapshot.read(MAX_SNAPSHOT_BYTES + 1)  # read 호출 결과를 전송 데이터 값으로 사용한다
    if len(payload) > MAX_SNAPSHOT_BYTES:  # 서비스 로그에서 항목 수가 허용 범위에 있는지 확인한다
        raise ValueError("Service log snapshot exceeds its size limit")  # 서비스 로그에서 ValueError을 호출부에 전달한다
    logs = ServiceLogs.model_validate_json(payload)  # model_validate_json 호출 결과를 로그 값으로 사용한다
    if logs.stack_id != stack_id or logs.service != service:  # 서비스 로그의 스택 식별자 조건을 검사한다
        raise ValueError("Service log snapshot scope does not match the request")  # 서비스 로그에서 ValueError을 호출부에 전달한다
    return logs  # 로그를 호출부에 반환한다


def refresh_snapshot(root: Path, stack_id: StackId, service: Service):  # 서비스 로그에서 스냅샷을 새로 고친다
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:  # 서비스 로그 처리 후 자원을 정리할 수 있게 범위를 정한다
        connection.settimeout(16)  # 서비스 로그에서 settimeout을 호출한다
        connection.connect(str(root / "refresh.sock"))  # 서비스 로그에서 connect을 호출한다
        connection.sendall(f"{stack_id} {service}\n".encode("ascii"))  # 서비스 로그에서 sendall을 호출한다
        with connection.makefile("rb") as response:  # 서비스 로그 처리 후 자원을 정리할 수 있게 범위를 정한다
            if response.readline(16) != b"ok\n":  # response.readline 값이 비교 기준과 일치하는지 확인한다
                raise OSError("Log collector did not publish a snapshot")  # 서비스 로그에서 OSError을 호출부에 전달한다


def get_snapshot(stack_id: StackId, service: Service, response: Response, *, refresh: bool):  # 서비스 로그에서 스냅샷을 가져온다
    if os.getenv("MGMT_ENV") != "prod":  # os.getenv 값이 비교 기준과 일치하는지 확인한다
        raise HTTPException(404, detail={"code": "SERVICE_LOGS_DISABLED", "message": "운영 로그는 운영 환경에서 제공됩니다."})  # 서비스 로그 처리를 중단하고 code 오류를 알린다
    stack = selected_stack(stack_id)  # selected_stack 호출 결과를 스택 값으로 사용한다
    if stack is None or stack.legacy:  # 스택 값이 있는지 확인한다
        raise HTTPException(404, detail={"code": "STACK_NOT_FOUND", "message": "등록된 스택을 찾을 수 없습니다."})  # 서비스 로그 처리를 중단하고 code 오류를 알린다
    root = Path(os.getenv("MGMT_SERVICE_LOGS_DIR", "/etc/albatross/service-logs"))  # 루트를 MGMT_SERVICE_LOGS_DIR에서 읽는다
    response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
    try:  # 서비스 로그 작업 중 발생할 예외를 이 범위에서 처리한다
        if refresh:  # refresh 조건에 따라 서비스 로그 처리를 나눈다
            refresh_snapshot(root, stack.stack_id, service)  # 서비스 로그에서 refresh_snapshot을 호출한다
        return read_service_logs(root, stack.stack_id, service)  # read_service_logs 호출 결과를 반환한다
    except (OSError, ValueError, RuntimeError):  # 서비스 로그에서 OSError, ValueError, RuntimeError을 받아 처리한다
        raise HTTPException(503, detail={  # 서비스 로그에서 HTTPException을 호출부에 전달한다
            "code": "SERVICE_LOGS_UNAVAILABLE", "message": "이 서비스의 운영 로그를 아직 읽을 수 없습니다.",  # 코드 값에 표시할 문구를 연결한다
        }, headers={"Cache-Control": "no-store"}) from None  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다


@router.get("/{stack_id}/service-logs", response_model=ServiceLogs, response_model_exclude_unset=True)  # 서비스 로그의 GET 요청을 아래 함수에 연결한다
def service_logs(stack_id: StackId, service: Service, response: Response):  # 서비스 로그에서 service-logs 경로의 GET 요청을 처리한다
    return get_snapshot(stack_id, service, response, refresh=False)  # get_snapshot 호출 결과를 반환한다


@router.post("/{stack_id}/service-logs/refresh", response_model=ServiceLogs, response_model_exclude_unset=True,  # 서비스 로그의 POST 요청을 아래 함수에 연결한다
             dependencies=[Depends(require_same_origin)])  # 서비스 로그의 의존 대상을 정한다
def refresh_service_logs(stack_id: StackId, service: Service, response: Response):  # 서비스 로그에서 서비스 로그를 새로 고친다
    return get_snapshot(stack_id, service, response, refresh=True)  # get_snapshot 호출 결과를 반환한다
