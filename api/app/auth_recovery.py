"""Serve personal VM password recovery on a private Unix socket."""  # 계정 복구의 용도와 사용 조건을 설명한다

import argparse  # 계정 복구에 필요한 argparse 모듈을 불러온다
import errno  # 계정 복구에 필요한 errno 모듈을 불러온다
import os  # 계정 복구에 필요한 os 모듈을 불러온다
import socket  # 계정 복구에 필요한 socket 모듈을 불러온다
import stat  # 계정 복구에 필요한 stat 모듈을 불러온다
from collections import deque  # collections에서 deque를 가져온다
from contextlib import contextmanager  # contextlib에서 contextmanager을 가져온다
from math import ceil  # math에서 ceil을 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from threading import Lock  # threading에서 Lock을 가져온다
from time import monotonic  # time에서 monotonic를 가져온다
from urllib.parse import urlsplit  # urllib.parse에서 urlsplit을 가져온다

import uvicorn  # 계정 복구에 필요한 uvicorn 모듈을 불러온다
from fastapi import APIRouter, Depends, FastAPI, Request, Response  # fastapi에서 APIRouter 등 5개 이름을 가져온다
from pydantic import BaseModel, ConfigDict  # pydantic에서 BaseModel, ConfigDict을 가져온다

from .core.origin import browser_origin  # core.origin에서 browser_origin을 가져온다
from .auth import (  # auth 모듈에서 계정 복구에 필요한 이름을 가져온다
    MAX_ATTEMPTS, NO_STORE, RETRY_WINDOW, USERNAME, AuthRoute, NewPassword, auth_connection,  # MAX_ATTEMPTS을 관련 항목에 포함한다
    auth_error, auth_unavailable, lock_account, replace_password, require_same_origin, secure_cookie, update_cookie,  # 인증 오류를 관련 항목에 포함한다
)  # 계정 복구의 인수 구성을 마친다


class PasswordReset(BaseModel):  # 계정 복구 요청이나 응답에서 PasswordReset을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    new_password: NewPassword  # 신규 비밀번호 필드의 자료형을 지정한다


def recovery_host(origin: str) -> str:  # 계정 복구의 recovery_host 결과를 str 형식으로 반환한다
    value = urlsplit(origin)  # urlsplit 호출 결과를 값 값으로 사용한다
    if value.scheme not in {"http", "https"} or value.hostname not in {"127.0.0.1", "localhost", "::1"}:  # value.scheme 조건이 성립하지 않는 경우를 처리한다
        raise ValueError("The recovery origin must be loopback")  # 계정 복구에서 ValueError을 호출부에 전달한다
    host = "[::1]" if value.hostname == "::1" else value.hostname  # 호스트 값을 결정할 조건을 비교한다
    if value.port is not None:  # value.port 값이 있는지 확인한다
        host = f"{host}:{value.port}"  # 호스트를 현재 값에 맞춰 구성한다
    if origin != f"{value.scheme}://{host}":  # 출처 값이 비교 기준과 일치하는지 확인한다
        raise ValueError("The recovery origin must be a canonical HTTP origin")  # 계정 복구에서 ValueError을 호출부에 전달한다
    return host  # 호스트를 호출부에 반환한다


def recovery_app(path: Path, origin: str) -> FastAPI:  # 계정 복구의 recovery_app 결과를 FastAPI 형식으로 반환한다
    host = recovery_host(origin)  # recovery_host 호출 결과를 호스트 값으로 사용한다
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False)  # FastAPI 호출 결과를 애플리케이션 값으로 사용한다
    recent_resets = deque(maxlen=MAX_ATTEMPTS)  # deque 호출 결과를 recent_resets 값으로 사용한다
    rate_lock = Lock()  # Lock 호출 결과를 rate_lock 값으로 사용한다

    @app.middleware("http")  # 계정 복구에 app.middleware 데코레이터를 적용한다
    async def require_private_socket(request: Request, call_next):  # 요청, call_next을 받아 계정 복구의 require_private_socket 작업을 처리한다
        # Uvicorn reports the genuine Unix listener as (path, None) with no TCP peer.
        if request.scope.get("server") != (os.fspath(path), None) or request.scope.get("client") is not None:  # 서버 값이 있는지 확인한다
            return Response(status_code=404, headers=NO_STORE)  # Response 호출 결과를 반환한다
        return await call_next(request)  # 계정 복구 처리 결과를 호출부에 반환한다

    def require_console_host(request: Request):  # 요청을 받아 계정 복구의 require_console_host 작업을 처리한다
        if request.headers.getlist("host") != [host]:  # 호스트 값이 비교 기준과 일치하는지 확인한다
            raise auth_error(403, "AUTH_ORIGIN_DENIED", "관리 콘솔과 같은 주소에서 요청하세요.")  # 계정 복구 처리를 중단하고 AUTH_ORIGIN_DENIED 오류를 알린다

    router = APIRouter(prefix="/api/auth/password", route_class=AuthRoute,  # 계정 복구 요청을 묶을 라우터를 만든다
                       dependencies=[Depends(require_console_host)])  # 계정 복구의 의존 대상을 정한다

    @router.get("/recovery")  # 계정 복구의 GET 요청을 아래 함수에 연결한다
    def recovery_available(request: Request, response: Response):  # 계정 복구에서 recovery 경로의 GET 요청을 처리한다
        secure_cookie(request)  # 계정 복구에서 secure_cookie를 호출한다
        with auth_connection() as conn:  # 계정 복구 처리 후 자원을 정리할 수 있게 범위를 정한다
            account = conn.execute("SELECT 1 FROM albatross_auth_account WHERE username = %s", (USERNAME,)).fetchone()  # 계정 복구 조회 결과에 포함할 열을 선택한다
            if account is None:  # 계정 값이 있는지 확인한다
                raise auth_unavailable()  # 계정 복구에서 auth_unavailable를 호출부에 전달한다
        response.headers.update(NO_STORE)  # response.headers을 갱신한다
        return {"enabled": True}  # 계정 복구 처리 결과를 호출부에 반환한다

    @router.post("/reset", status_code=204, dependencies=[Depends(require_same_origin)])  # 계정 복구의 POST 요청을 아래 함수에 연결한다
    def reset_password(body: PasswordReset, request: Request):  # 계정 복구에서 reset 경로의 POST 요청을 처리한다
        secure_cookie(request)  # 계정 복구에서 secure_cookie를 호출한다
        with rate_lock:  # 같은 계정 복구 작업이 겹치지 않도록 잠금을 유지한다
            now = monotonic()  # 현재 시점을 now 값으로 기록한다
            if len(recent_resets) == MAX_ATTEMPTS:  # 계정 복구에서 항목 수가 허용 범위에 있는지 확인한다
                retry_after = ceil(recent_resets[0] + RETRY_WINDOW.total_seconds() - now)  # ceil 호출 결과를 retry_after 값으로 사용한다
                if retry_after > 0:  # retry_after 조건에 따라 계정 복구 처리를 나눈다
                    raise auth_error(429, "AUTH_RATE_LIMITED", "잠시 후 다시 시도하세요.",  # 계정 복구 처리를 중단하고 AUTH_RATE_LIMITED 오류를 알린다
                                     **{"Retry-After": str(retry_after)})  # Retry를 reset_password 처리에 사용한다
            recent_resets.append(now)  # recent_resets에 항목을 추가한다
        with auth_connection() as conn:  # 계정 복구 처리 후 자원을 정리할 수 있게 범위를 정한다
            lock_account(conn)  # 계정 복구에서 lock_account을 호출한다
            replace_password(conn, body.new_password)  # 계정 복구에서 replace_password를 호출한다
        response = Response(status_code=204)  # Response 호출 결과를 응답 값으로 사용한다
        update_cookie(request, response)  # 계정 복구에서 update_cookie를 호출한다
        return response  # 응답을 호출부에 반환한다

    app.include_router(router)  # 계정 복구에서 include_router을 호출한다
    return app  # 애플리케이션을 호출부에 반환한다


@contextmanager  # 작업 전후의 자원 관리를 한 곳에서 처리한다
def recovery_socket(path: Path):  # 경로를 받아 계정 복구의 recovery_socket 작업을 처리한다
    import fcntl  # 계정 복구에 필요한 fcntl 모듈을 불러온다

    if not path.is_absolute() or path.parent.resolve(strict=True) != path.parent or not path.name:  # path.is_absolute 값이 비교 기준과 일치하는지 확인한다
        raise ValueError("The socket must be in an existing private runtime directory")  # 계정 복구에서 ValueError을 호출부에 전달한다
    fd = os.open(path.with_name(path.name + ".lock"), os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)  # open 호출 결과를 fd 값으로 사용한다
    with os.fdopen(fd, "wb") as lock:  # 같은 계정 복구 작업이 겹치지 않도록 잠금을 유지한다
        if not stat.S_ISREG(os.fstat(lock.fileno()).st_mode):  # stat.S_ISREG 조건이 성립하지 않는 경우를 처리한다
            raise ValueError("Invalid recovery lock file")  # 계정 복구에서 ValueError을 호출부에 전달한다
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # 계정 복구에서 flock을 호출한다
        try:  # 계정 복구 작업 중 발생할 예외를 이 범위에서 처리한다
            previous = path.lstat()  # lstat 호출 결과를 이전 값으로 사용한다
        except FileNotFoundError:  # 계정 복구에서 FileNotFoundError을 받아 처리한다
            pass  # 이 분기에서는 추가 처리 없이 진행한다
        else:  # 계정 복구에서 앞 조건에 해당하지 않는 경우를 처리한다
            if not stat.S_ISSOCK(previous.st_mode) or previous.st_uid != os.geteuid():  # stat.S_ISSOCK 값이 비교 기준과 일치하는지 확인한다
                raise ValueError("Refusing to replace a different file at the recovery socket path")  # 계정 복구에서 ValueError을 호출부에 전달한다
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:  # 계정 복구 처리 후 자원을 정리할 수 있게 범위를 정한다
                probe.settimeout(0.2)  # 계정 복구에서 settimeout을 호출한다
                if probe.connect_ex(os.fspath(path)) != errno.ECONNREFUSED:  # probe.connect_ex 값이 비교 기준과 일치하는지 확인한다
                    raise ValueError("The recovery socket is already in use")  # 계정 복구에서 ValueError을 호출부에 전달한다
            path.unlink()  # 처리에 사용한 경로 파일을 삭제한다

        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:  # 계정 복구 처리 후 자원을 정리할 수 있게 범위를 정한다
            old_umask = os.umask(0o177)  # umask 호출 결과를 old_umask 값으로 사용한다
            try:  # 계정 복구 작업 중 발생할 예외를 이 범위에서 처리한다
                listener.bind(os.fspath(path))  # 계정 복구에서 bind를 호출한다
            finally:  # 계정 복구 성공 여부와 관계없이 마무리한다
                os.umask(old_umask)  # 계정 복구에서 umask을 호출한다
            identity = path.lstat()  # lstat 호출 결과를 식별 정보 값으로 사용한다
            try:  # 계정 복구 작업 중 발생할 예외를 이 범위에서 처리한다
                path.chmod(0o660)  # 계정 복구에서 chmod를 호출한다
                yield listener  # 계정 복구 결과를 하나씩 넘기고 다음 호출을 기다린다
            finally:  # 계정 복구 성공 여부와 관계없이 마무리한다
                try:  # 계정 복구 작업 중 발생할 예외를 이 범위에서 처리한다
                    if os.path.samestat(identity, path.lstat()):  # os.path.samestat 조건에 따라 계정 복구 처리를 나눈다
                        path.unlink()  # 처리에 사용한 경로 파일을 삭제한다
                except FileNotFoundError:  # 계정 복구에서 FileNotFoundError을 받아 처리한다
                    pass  # 이 분기에서는 추가 처리 없이 진행한다


def main():  # 계정 복구에서 명령행 인수를 받아 요청한 작업을 실행한다
    parser = argparse.ArgumentParser(description=__doc__)  # ArgumentParser 호출 결과를 parser 값으로 사용한다
    parser.add_argument("--socket", type=Path, required=True)  # 계정 복구에서 add_argument을 호출한다
    path = parser.parse_args().socket  # parse_args 호출 결과를 경로 값으로 사용한다
    if os.name != "posix" or not hasattr(socket, "AF_UNIX"):  # os.name 값이 비교 기준과 일치하는지 확인한다
        parser.error("Personal VM recovery requires a Unix socket")  # 계정 복구에서 error을 호출한다
    try:  # 계정 복구 작업 중 발생할 예외를 이 범위에서 처리한다
        app = recovery_app(path, browser_origin())  # recovery_app 호출 결과를 애플리케이션 값으로 사용한다
        with recovery_socket(path) as listener:  # 계정 복구 처리 후 자원을 정리할 수 있게 범위를 정한다
            config = uvicorn.Config(app, http="h11", loop="asyncio", proxy_headers=False, access_log=False)  # Config 호출 결과를 설정 값으로 사용한다
            uvicorn.Server(config).run(sockets=[listener])  # 계정 복구에서 Server을 호출한다
    except (OSError, ValueError):  # 계정 복구에서 OSError, ValueError을 받아 처리한다
        parser.exit(1, "Could not serve password recovery. Check the private socket directory and loopback origin.\n")  # 계정 복구에서 exit을 호출한다


if __name__ == "__main__":  # 이름 값이 비교 기준과 일치하는지 확인한다
    main()  # 계정 복구에서 main을 호출한다
