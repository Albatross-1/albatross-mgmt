import hashlib
import hmac
import os
import re
import secrets
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from math import ceil
from pathlib import Path
from typing import Annotated

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, StringConstraints

from .database_settings import database_dsn

USERNAME = "albatross"
SESSION_COOKIE = "albatross_session"
SESSION_LIFETIME = timedelta(hours=12)
RETRY_WINDOW = timedelta(minutes=1)
MAX_ATTEMPTS = 5
NO_STORE = {"Cache-Control": "no-store"}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
PUBLIC_PATHS = {"/api/health", "/api/stacks/{stack_id}/example/nginx/{resource:path}"}
AUTH_PATHS = {"/api/auth/session", "/api/auth/login", "/api/auth/logout", "/api/auth/password"}
INTERNAL_TARGETS_PATH = "/api/metrics/vmware-targets"
BOOTSTRAP_FILE_VAR = "MGMT_AUTH_BOOTSTRAP_PASSWORD_FILE"


def auth_error(status: int, code: str, message: str, **headers: str) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message}, headers={**NO_STORE, **headers})


def auth_required() -> HTTPException:
    return auth_error(401, "AUTH_REQUIRED", "로그인이 필요합니다.")


def auth_unavailable() -> HTTPException:
    return auth_error(503, "AUTH_UNAVAILABLE", "관리 콘솔 인증 설정과 데이터베이스를 확인하세요.")


def invalid_input() -> HTTPException:
    return auth_error(422, "AUTH_INVALID_INPUT", "요청 형식을 확인하세요. 새 비밀번호는 12~128자여야 합니다.")


def session_hash(token: str | None) -> bytes | None:
    if token and re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return hashlib.sha256(token.encode("ascii")).digest()
    return None


def password_hash(password: str, salt: bytes) -> bytes:
    try:
        encoded = password.encode("utf-8")
    except UnicodeEncodeError:
        raise invalid_input() from None
    return hashlib.scrypt(encoded, salt=salt, n=2**15, r=8, p=3, maxmem=64 * 1024**2)


def bootstrap_password() -> str:
    try:
        with Path(os.environ[BOOTSTRAP_FILE_VAR]).open("rb") as secret:
            raw = secret.read(515)
        password = raw.decode("utf-8").rstrip("\r\n")
    except (KeyError, OSError, UnicodeError):
        raise auth_unavailable() from None
    if len(raw) > 514 or not 1 <= len(password) <= 128 or "\r" in password or "\n" in password:
        raise auth_unavailable()
    return password


@contextmanager
def auth_connection():
    try:
        with psycopg.connect(database_dsn(), connect_timeout=3, row_factory=dict_row) as conn:
            yield conn
    except (psycopg.Error, ValueError):
        raise auth_unavailable() from None


def initialize_console_auth():
    with auth_connection() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('albatross.management_auth', 0))")
        conn.execute(Path(__file__).with_name("auth_schema.sql").read_text(encoding="utf-8"))
        if conn.execute("SELECT 1 FROM albatross_auth_account WHERE username = %s", (USERNAME,)).fetchone():
            return
        if os.getenv("MGMT_AUTH_BOOTSTRAP_USERNAME", USERNAME) != USERNAME:
            raise auth_unavailable()
        salt = secrets.token_bytes(16)
        conn.execute(
            "INSERT INTO albatross_auth_account (username, password_salt, password_hash) VALUES (%s, %s, %s)",
            (USERNAME, salt, password_hash(bootstrap_password(), salt)),
        )


def lock_account(conn) -> dict:
    account = conn.execute(
        "SELECT password_salt, password_hash, failed_attempts, retry_after "
        "FROM albatross_auth_account WHERE username = %s FOR UPDATE",
        (USERNAME,),
    ).fetchone()
    if account is None:
        raise auth_unavailable()
    return account


def replace_password(conn, password: str):
    salt = secrets.token_bytes(16)
    conn.execute(
        "UPDATE albatross_auth_account SET password_salt = %s, password_hash = %s, "
        "failed_attempts = 0, retry_after = NULL WHERE username = %s",
        (salt, password_hash(password, salt), USERNAME),
    )
    conn.execute("DELETE FROM albatross_auth_session WHERE username = %s", (USERNAME,))


def check_password(conn, account: dict, password: str, code: str, message: str):
    now = datetime.now(UTC)
    retry_after = account["retry_after"]
    attempts = account["failed_attempts"] if retry_after and retry_after > now else 0
    if attempts >= MAX_ATTEMPTS:
        seconds = str(ceil((retry_after - now).total_seconds()))
        raise auth_error(429, "AUTH_RATE_LIMITED", "잠시 후 다시 시도하세요.", **{"Retry-After": seconds})
    if hmac.compare_digest(password_hash(password, account["password_salt"]), account["password_hash"]):
        conn.execute(
            "UPDATE albatross_auth_account SET failed_attempts = 0, retry_after = NULL WHERE username = %s",
            (USERNAME,),
        )
        return
    conn.execute(
        "UPDATE albatross_auth_account SET failed_attempts = %s, retry_after = %s WHERE username = %s",
        (attempts + 1, now + RETRY_WINDOW, USERNAME),
    )
    conn.commit()  # Keep the failed attempt when the response raises an HTTP error.
    raise auth_error(401, code, message)


def new_session(conn) -> str:
    token = secrets.token_urlsafe(32)
    conn.execute("DELETE FROM albatross_auth_session WHERE expires_at <= now()")
    conn.execute(
        "INSERT INTO albatross_auth_session (token_hash, username, expires_at) VALUES (%s, %s, %s)",
        (session_hash(token), USERNAME, datetime.now(UTC) + SESSION_LIFETIME),
    )
    return token


def active_session(conn, digest: bytes) -> bool:
    return conn.execute(
        "SELECT 1 FROM albatross_auth_session WHERE token_hash = %s AND expires_at > now()",
        (digest,),
    ).fetchone() is not None


def session_is_active(digest: bytes) -> bool:
    with auth_connection() as conn:
        return active_session(conn, digest)


def require_session(request: Request) -> bytes:
    digest = session_hash(request.cookies.get(SESSION_COOKIE))
    if digest is None or not session_is_active(digest):
        raise auth_required()
    return digest


def management_origin(request: Request) -> str:
    configured = os.getenv("MGMT_AUTH_ORIGIN")
    return configured or f"{request.url.scheme}://{request.url.netloc}"


def require_same_origin(request: Request):
    if (request.headers.getlist("origin") != [management_origin(request)]
            or request.headers.get("sec-fetch-site") not in (None, "same-origin")):
        raise auth_error(403, "AUTH_ORIGIN_DENIED", "관리 콘솔과 같은 주소에서 요청하세요.")


def secure_cookie(request: Request) -> bool:
    setting = os.getenv("MGMT_AUTH_COOKIE_SECURE", "").lower()
    if setting not in {"", "true", "false", "1", "0"}:
        raise auth_unavailable()
    return setting in {"true", "1"} or management_origin(request).startswith("https://")


def update_cookie(request: Request, response: Response, token: str = ""):
    response.headers.update(NO_STORE)
    response.set_cookie(
        SESSION_COOKIE, token, max_age=int(SESSION_LIFETIME.total_seconds()) if token else 0,
        path="/", httponly=True, secure=secure_cookie(request), samesite="strict",
    )


def internal_target_access(request: Request) -> bool:
    path = os.getenv("MGMT_AUTH_INTERNAL_TOKEN_FILE")
    auth = request.headers.getlist("authorization")
    if not path or len(auth) != 1 or not auth[0].startswith("Bearer "):
        return False
    try:
        with Path(path).open("rb") as secret:
            raw = secret.read(259)
        supplied = auth[0][len("Bearer "):].encode("ascii")
    except (OSError, UnicodeError):
        return False
    token = raw.rstrip(b"\r\n")
    return len(raw) <= 258 and re.fullmatch(rb"[!-~]{32,256}", token) is not None and hmac.compare_digest(supplied, token)


def require_management_access(request: Request, response: Response):
    route_path = request.scope["route"].path
    if request.method in SAFE_METHODS and route_path in PUBLIC_PATHS:
        return
    if route_path in AUTH_PATHS:
        return
    if route_path == INTERNAL_TARGETS_PATH and request.method == "GET" and internal_target_access(request):
        return
    if os.getenv("MGMT_ENV") == "dev" and not (os.getenv("MGMT_AUTH_ORIGIN") or os.getenv(BOOTSTRAP_FILE_VAR)):
        return
    request.state.console_session_digest = require_session(request)
    response.headers.update(NO_STORE)
    if request.method not in SAFE_METHODS:
        require_same_origin(request)


class AuthRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            try:
                return await handler(request)
            except RequestValidationError:
                # Do not echo credential input in validation errors.
                raise invalid_input() from None

        return handle


Password = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=128)]
NewPassword = Annotated[str, StringConstraints(strict=True, min_length=12, max_length=128)]


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=64)]
    password: Password


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: Password
    new_password: NewPassword


class Session(BaseModel):
    username: str


router = APIRouter(prefix="/api/auth", route_class=AuthRoute)


@router.get("/session", response_model=Session)
def session(request: Request, response: Response):
    require_session(request)
    response.headers.update(NO_STORE)
    return Session(username=USERNAME)


@router.post("/login", response_model=Session, dependencies=[Depends(require_same_origin)])
def login(body: Login, request: Request, response: Response):
    secure_cookie(request)  # Validate cookie configuration before changing any session.
    invalid = ("AUTH_INVALID_CREDENTIALS", "사용자 이름 또는 비밀번호가 올바르지 않습니다.")
    if body.username != USERNAME:
        raise auth_error(401, *invalid)
    with auth_connection() as conn:
        account = lock_account(conn)
        check_password(conn, account, body.password, *invalid)
        if digest := session_hash(request.cookies.get(SESSION_COOKIE)):
            conn.execute("DELETE FROM albatross_auth_session WHERE token_hash = %s", (digest,))
        token = new_session(conn)
    update_cookie(request, response, token)
    return Session(username=USERNAME)


@router.post("/logout", status_code=204, dependencies=[Depends(require_same_origin)])
def logout(request: Request):
    response = Response(status_code=204)
    update_cookie(request, response)
    if digest := session_hash(request.cookies.get(SESSION_COOKIE)):
        with auth_connection() as conn:
            lock_account(conn)
            conn.execute("DELETE FROM albatross_auth_session WHERE token_hash = %s", (digest,))
    return response


@router.post("/password", status_code=204, dependencies=[Depends(require_same_origin)])
def change_password(body: PasswordChange, request: Request):
    secure_cookie(request)
    digest = session_hash(request.cookies.get(SESSION_COOKIE))
    if digest is None:
        raise auth_required()
    with auth_connection() as conn:
        account = lock_account(conn)
        if not active_session(conn, digest):
            raise auth_required()
        check_password(conn, account, body.current_password, "AUTH_INVALID_CURRENT_PASSWORD",
                       "현재 비밀번호가 올바르지 않습니다.")
        replace_password(conn, body.new_password)
        token = new_session(conn)
    response = Response(status_code=204)
    update_cookie(request, response, token)
    return response
