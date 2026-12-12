"""Serve personal VM password recovery on a private Unix socket."""

import argparse
import errno
import os
import socket
import stat
from collections import deque
from contextlib import contextmanager
from math import ceil
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

import uvicorn
from fastapi import APIRouter, Depends, FastAPI, Request, Response
from pydantic import BaseModel, ConfigDict

from .core.origin import browser_origin
from .auth import (
    MAX_ATTEMPTS, NO_STORE, RETRY_WINDOW, USERNAME, AuthRoute, NewPassword, auth_connection,
    auth_error, auth_unavailable, lock_account, replace_password, require_same_origin, secure_cookie, update_cookie,
)


class PasswordReset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    new_password: NewPassword


def recovery_host(origin: str) -> str:
    value = urlsplit(origin)
    if value.scheme not in {"http", "https"} or value.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("The recovery origin must be loopback")
    host = "[::1]" if value.hostname == "::1" else value.hostname
    if value.port is not None:
        host = f"{host}:{value.port}"
    if origin != f"{value.scheme}://{host}":
        raise ValueError("The recovery origin must be a canonical HTTP origin")
    return host


def recovery_app(path: Path, origin: str) -> FastAPI:
    host = recovery_host(origin)
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False)
    recent_resets = deque(maxlen=MAX_ATTEMPTS)
    rate_lock = Lock()

    @app.middleware("http")
    async def require_private_socket(request: Request, call_next):
        # Uvicorn reports the genuine Unix listener as (path, None) with no TCP peer.
        if request.scope.get("server") != (os.fspath(path), None) or request.scope.get("client") is not None:
            return Response(status_code=404, headers=NO_STORE)
        return await call_next(request)

    def require_console_host(request: Request):
        if request.headers.getlist("host") != [host]:
            raise auth_error(403, "AUTH_ORIGIN_DENIED", "관리 콘솔과 같은 주소에서 요청하세요.")

    router = APIRouter(prefix="/api/auth/password", route_class=AuthRoute,
                       dependencies=[Depends(require_console_host)])

    @router.get("/recovery")
    def recovery_available(request: Request, response: Response):
        secure_cookie(request)
        with auth_connection() as conn:
            account = conn.execute("SELECT 1 FROM albatross_auth_account WHERE username = %s", (USERNAME,)).fetchone()
            if account is None:
                raise auth_unavailable()
        response.headers.update(NO_STORE)
        return {"enabled": True}

    @router.post("/reset", status_code=204, dependencies=[Depends(require_same_origin)])
    def reset_password(body: PasswordReset, request: Request):
        secure_cookie(request)
        with rate_lock:
            now = monotonic()
            if len(recent_resets) == MAX_ATTEMPTS:
                retry_after = ceil(recent_resets[0] + RETRY_WINDOW.total_seconds() - now)
                if retry_after > 0:
                    raise auth_error(429, "AUTH_RATE_LIMITED", "잠시 후 다시 시도하세요.",
                                     **{"Retry-After": str(retry_after)})
            recent_resets.append(now)
        with auth_connection() as conn:
            lock_account(conn)
            replace_password(conn, body.new_password)
        response = Response(status_code=204)
        update_cookie(request, response)
        return response

    app.include_router(router)
    return app


@contextmanager
def recovery_socket(path: Path):
    import fcntl

    if not path.is_absolute() or path.parent.resolve(strict=True) != path.parent or not path.name:
        raise ValueError("The socket must be in an existing private runtime directory")
    fd = os.open(path.with_name(path.name + ".lock"), os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, "wb") as lock:
        if not stat.S_ISREG(os.fstat(lock.fileno()).st_mode):
            raise ValueError("Invalid recovery lock file")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            previous = path.lstat()
        except FileNotFoundError:
            pass
        else:
            if not stat.S_ISSOCK(previous.st_mode) or previous.st_uid != os.geteuid():
                raise ValueError("Refusing to replace a different file at the recovery socket path")
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
                probe.settimeout(0.2)
                if probe.connect_ex(os.fspath(path)) != errno.ECONNREFUSED:
                    raise ValueError("The recovery socket is already in use")
            path.unlink()

        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            old_umask = os.umask(0o177)
            try:
                listener.bind(os.fspath(path))
            finally:
                os.umask(old_umask)
            identity = path.lstat()
            try:
                path.chmod(0o660)
                yield listener
            finally:
                try:
                    if os.path.samestat(identity, path.lstat()):
                        path.unlink()
                except FileNotFoundError:
                    pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, required=True)
    path = parser.parse_args().socket
    if os.name != "posix" or not hasattr(socket, "AF_UNIX"):
        parser.error("Personal VM recovery requires a Unix socket")
    try:
        app = recovery_app(path, browser_origin())
        with recovery_socket(path) as listener:
            config = uvicorn.Config(app, http="h11", loop="asyncio", proxy_headers=False, access_log=False)
            uvicorn.Server(config).run(sockets=[listener])
    except (OSError, ValueError):
        parser.exit(1, "Could not serve password recovery. Check the private socket directory and loopback origin.\n")


if __name__ == "__main__":
    main()
