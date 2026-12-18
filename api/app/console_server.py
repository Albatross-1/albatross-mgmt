"""관리 API와 개인 VM의 로컬 비밀번호 초기화를 한 프로세스에서 처리한다."""

import os
import sys
from pathlib import Path

import uvicorn
from uvicorn.importer import import_from_string

from .auth_recovery import recovery_app, recovery_socket
from .core.origin import browser_origin


RECOVERY_SOCKET = Path("/run/albatross-recovery/password.sock")


def with_local_recovery(api, path: Path):
    """요청 헤더나 URL이 아닌 커널의 수신 소켓으로 두 앱을 구분한다."""
    recovery = recovery_app(path, browser_origin())

    async def dispatch(scope, receive, send):
        if scope["type"] == "http" and scope.get("server") == (str(path), None):
            await recovery(scope, receive, send)
        else:
            # 관리 API만 lifespan을 실행한다. TCP 요청에 복구 라우터를 붙이지 않는다.
            await api(scope, receive, send)

    return dispatch


def serve(application: str, *, path: Path = RECOVERY_SOCKET, port: int = 8001):
    profiles = os.environ.get("ALBATROSS_CONSOLE_PROFILES", "").split(",")
    if "personal-recovery" not in (profile.strip() for profile in profiles):
        uvicorn.run(application, host="0.0.0.0", port=port)
        return

    app = with_local_recovery(import_from_string(application), path)
    config = uvicorn.Config(app, http="h11", loop="asyncio", proxy_headers=False, host="0.0.0.0", port=port)
    # Uvicorn이 두 소켓을 함께 열고 같은 종료 신호로 정리한다.
    with config.bind_socket() as tcp, recovery_socket(path) as private:
        uvicorn.Server(config).run(sockets=[tcp, private])


if __name__ == "__main__":
    serve(sys.argv[1])
