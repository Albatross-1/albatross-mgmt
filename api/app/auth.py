import hashlib  # 콘솔 인증에 필요한 hashlib 모듈을 불러온다
import hmac  # 콘솔 인증에 필요한 hmac 모듈을 불러온다
import os  # 콘솔 인증에 필요한 os 모듈을 불러온다
import re  # 콘솔 인증에 필요한 re 모듈을 불러온다
import secrets  # 콘솔 인증에 필요한 secrets 모듈을 불러온다
from contextlib import contextmanager  # contextlib에서 contextmanager을 가져온다
from datetime import UTC, datetime, timedelta  # datetime에서 UTC 등 3개 이름을 가져온다
from math import ceil  # math에서 ceil을 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from typing import Annotated  # typing에서 Annotated를 가져온다

import psycopg  # 콘솔 인증에 필요한 psycopg 모듈을 불러온다
from fastapi import APIRouter, Depends, HTTPException, Request, Response  # fastapi에서 APIRouter 등 5개 이름을 가져온다
from fastapi.exceptions import RequestValidationError  # fastapi.exceptions에서 RequestValidationError을 가져온다
from fastapi.routing import APIRoute  # fastapi.routing에서 APIRoute를 가져온다
from psycopg.rows import dict_row  # psycopg.rows에서 dict_row를 가져온다
from pydantic import BaseModel, ConfigDict, StringConstraints  # pydantic에서 BaseModel 등 3개 이름을 가져온다

from .core.origin import browser_origin, management_origin, matches_origin  # core.origin에서 browser_origin 등 3개 이름을 가져온다
from .database_settings import database_dsn  # database_settings에서 database_dsn을 가져온다

USERNAME = "albatross"  # 콘솔 인증의 사용자 이름을 정한다
SESSION_COOKIE = "albatross_session"  # 콘솔 인증의 세션 쿠키를 정한다
SESSION_LIFETIME = timedelta(hours=12)  # timedelta 호출 결과를 SESSION_LIFETIME 값으로 사용한다
RETRY_WINDOW = timedelta(minutes=1)  # timedelta 호출 결과를 RETRY_WINDOW 값으로 사용한다
MAX_ATTEMPTS = 5  # 콘솔 인증의 MAX_ATTEMPTS을 정한다
NO_STORE = {"Cache-Control": "no-store"}  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}  # 콘솔 인증의 SAFE_METHODS을 정한다
PUBLIC_PATHS = {"/api/health", "/api/stacks/{stack_id}/example/nginx/{resource:path}"}  # 콘솔 인증의 공개 경로 목록을 정한다
AUTH_PATHS = {"/api/auth/session", "/api/auth/login", "/api/auth/logout", "/api/auth/password"}  # 콘솔 인증의 인증 경로 목록을 정한다
INTERNAL_TARGETS_PATH = "/api/metrics/vmware-targets"  # INTERNAL_TARGETS_PATH을 현재 값에 맞춰 구성한다
BOOTSTRAP_FILE_VAR = "MGMT_AUTH_BOOTSTRAP_PASSWORD_FILE"  # 콘솔 인증의 BOOTSTRAP_FILE_VAR을 정한다


def auth_error(status: int, code: str, message: str, **headers: str) -> HTTPException:  # 콘솔 인증의 auth_error 결과를 HTTPException 형식으로 반환한다
    return HTTPException(status, detail={"code": code, "message": message}, headers={**NO_STORE, **headers})  # HTTPException 호출 결과를 반환한다


def auth_required() -> HTTPException:  # 콘솔 인증의 auth_required 결과를 HTTPException 형식으로 반환한다
    return auth_error(401, "AUTH_REQUIRED", "로그인이 필요합니다.")  # auth_error 호출 결과를 반환한다


def auth_unavailable() -> HTTPException:  # 콘솔 인증의 auth_unavailable 결과를 HTTPException 형식으로 반환한다
    return auth_error(503, "AUTH_UNAVAILABLE", "관리 콘솔 인증 설정과 데이터베이스를 확인하세요.")  # auth_error 호출 결과를 반환한다


def invalid_input() -> HTTPException:  # 콘솔 인증의 invalid_input 결과를 HTTPException 형식으로 반환한다
    return auth_error(422, "AUTH_INVALID_INPUT", "요청 형식을 확인하세요. 새 비밀번호는 12~128자여야 합니다.")  # auth_error 호출 결과를 반환한다


def session_hash(token: str | None) -> bytes | None:  # 콘솔 인증의 session_hash 결과를 bytes | None 형식으로 반환한다
    if token and re.fullmatch(r"[A-Za-z0-9_-]{43}", token):  # 토큰 조건에 따라 콘솔 인증 처리를 나눈다
        return hashlib.sha256(token.encode("ascii")).digest()  # sha256 호출 결과를 반환한다
    return None  # 콘솔 인증 결과가 없음을 반환한다


def password_hash(password: str, salt: bytes) -> bytes:  # 콘솔 인증의 password_hash 결과를 bytes 형식으로 반환한다
    try:  # 콘솔 인증 작업 중 발생할 예외를 이 범위에서 처리한다
        encoded = password.encode("utf-8")  # encode 호출 결과를 encoded 값으로 사용한다
    except UnicodeEncodeError:  # 콘솔 인증에서 UnicodeEncodeError을 받아 처리한다
        raise invalid_input() from None  # 콘솔 인증의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    return hashlib.scrypt(encoded, salt=salt, n=2**15, r=8, p=3, maxmem=64 * 1024**2)  # scrypt 호출 결과를 반환한다


def bootstrap_password() -> str:  # 콘솔 인증의 bootstrap_password 결과를 str 형식으로 반환한다
    try:  # 콘솔 인증 작업 중 발생할 예외를 이 범위에서 처리한다
        with Path(os.environ[BOOTSTRAP_FILE_VAR]).open("rb") as secret:  # 콘솔 인증 처리 후 자원을 정리할 수 있게 범위를 정한다
            raw = secret.read(515)  # read 호출 결과를 원본 값 값으로 사용한다
        password = raw.decode("utf-8").rstrip("\r\n")  # decode 호출 결과를 비밀번호 값으로 사용한다
    except (KeyError, OSError, UnicodeError):  # 콘솔 인증에서 KeyError, OSError, UnicodeError을 받아 처리한다
        raise auth_unavailable() from None  # 콘솔 인증의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    if len(raw) > 514 or not 1 <= len(password) <= 128 or "\r" in password or "\n" in password:  # 콘솔 인증에서 항목 수가 허용 범위에 있는지 확인한다
        raise auth_unavailable()  # 콘솔 인증에서 auth_unavailable를 호출부에 전달한다
    return password  # 비밀번호를 호출부에 반환한다


@contextmanager  # 작업 전후의 자원 관리를 한 곳에서 처리한다
def auth_connection():  # 콘솔 인증에서 auth_connection 작업을 처리한다
    try:  # 콘솔 인증 작업 중 발생할 예외를 이 범위에서 처리한다
        with psycopg.connect(database_dsn(), connect_timeout=3, row_factory=dict_row) as conn:  # 콘솔 인증 처리 후 자원을 정리할 수 있게 범위를 정한다
            yield conn  # 콘솔 인증 결과를 하나씩 넘기고 다음 호출을 기다린다
    except (psycopg.Error, ValueError):  # 콘솔 인증에서 Error, ValueError을 받아 처리한다
        raise auth_unavailable() from None  # 콘솔 인증의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다


def initialize_console_auth():  # 콘솔 인증에서 console_auth을 초기화한다
    with auth_connection() as conn:  # 콘솔 인증 처리 후 자원을 정리할 수 있게 범위를 정한다
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('albatross.management_auth', 0))")  # 여러 프로세스의 콘솔 인증 초기화가 겹치지 않도록 직렬화한다
        conn.execute(Path(__file__).with_name("auth_schema.sql").read_text(encoding="utf-8"))  # 콘솔 인증의 SQL과 인수를 DB에 전달한다
        if conn.execute("SELECT 1 FROM albatross_auth_account WHERE username = %s", (USERNAME,)).fetchone():  # conn.execute 조건에 따라 콘솔 인증 처리를 나눈다
            return  # 콘솔 인증 처리를 여기서 끝낸다
        if os.getenv("MGMT_AUTH_BOOTSTRAP_USERNAME", USERNAME) != USERNAME:  # os.getenv 값이 비교 기준과 일치하는지 확인한다
            raise auth_unavailable()  # 콘솔 인증에서 auth_unavailable를 호출부에 전달한다
        salt = secrets.token_bytes(16)  # token_bytes 호출 결과를 솔트 값으로 사용한다
        conn.execute(  # 콘솔 인증의 SQL과 인수를 DB에 전달한다
            "INSERT INTO albatross_auth_account (username, password_salt, password_hash) VALUES (%s, %s, %s)",  # albatross_auth_account 기록을 추가한다
            (USERNAME, salt, password_hash(bootstrap_password(), salt)),  # 사용자 이름을 initialize_console_auth 처리에 사용한다
        )  # initialize_console_auth의 인수 구성을 마친다


def lock_account(conn) -> dict:  # 콘솔 인증의 lock_account 결과를 dict 형식으로 반환한다
    account = conn.execute(  # 콘솔 인증의 SQL과 인수를 DB에 전달한다
        "SELECT password_salt, password_hash, failed_attempts, retry_after "  # 콘솔 인증 조회 결과에 포함할 열을 선택한다
        "FROM albatross_auth_account WHERE username = %s FOR UPDATE",  # albatross_auth_account 테이블에서 조회한다
        (USERNAME,),  # 사용자 이름을 lock_account 처리에 사용한다
    ).fetchone()  # fetchone를 lock_account 처리에 사용한다
    if account is None:  # 계정 값이 있는지 확인한다
        raise auth_unavailable()  # 콘솔 인증에서 auth_unavailable를 호출부에 전달한다
    return account  # 계정을 호출부에 반환한다


def replace_password(conn, password: str):  # conn, 비밀번호를 받아 콘솔 인증의 replace_password 작업을 처리한다
    salt = secrets.token_bytes(16)  # token_bytes 호출 결과를 솔트 값으로 사용한다
    conn.execute(  # 콘솔 인증의 SQL과 인수를 DB에 전달한다
        "UPDATE albatross_auth_account SET password_salt = %s, password_hash = %s, "  # albatross_auth_account 갱신할 행을 지정한다
        "failed_attempts = 0, retry_after = NULL WHERE username = %s",  # failed_attempts을 replace_password 처리에 사용한다
        (salt, password_hash(password, salt), USERNAME),  # 솔트를 replace_password 처리에 사용한다
    )  # replace_password의 인수 구성을 마친다
    conn.execute("DELETE FROM albatross_auth_session WHERE username = %s", (USERNAME,))  # albatross_auth_session 삭제할 행을 지정한다


def check_password(conn, account: dict, password: str, code: str, message: str):  # 콘솔 인증에서 비밀번호를 점검한다
    now = datetime.now(UTC)  # 현재 시점을 now 값으로 기록한다
    retry_after = account["retry_after"]  # 지정한 위치에서 retry_after을 읽는다
    attempts = account["failed_attempts"] if retry_after and retry_after > now else 0  # attempts 값을 결정할 조건을 비교한다
    if attempts >= MAX_ATTEMPTS:  # attempts 조건에 따라 콘솔 인증 처리를 나눈다
        seconds = str(ceil((retry_after - now).total_seconds()))  # 콘솔 인증의 초를 정한다
        raise auth_error(429, "AUTH_RATE_LIMITED", "잠시 후 다시 시도하세요.", **{"Retry-After": seconds})  # 콘솔 인증 처리를 중단하고 AUTH_RATE_LIMITED 오류를 알린다
    if hmac.compare_digest(password_hash(password, account["password_salt"]), account["password_hash"]):  # 비밀번호 솔트 조건에 따라 콘솔 인증 처리를 나눈다
        conn.execute(  # 콘솔 인증의 SQL과 인수를 DB에 전달한다
            "UPDATE albatross_auth_account SET failed_attempts = 0, retry_after = NULL WHERE username = %s",  # albatross_auth_account 갱신할 행을 지정한다
            (USERNAME,),  # 사용자 이름을 check_password 처리에 사용한다
        )  # check_password의 인수 구성을 마친다
        return  # 콘솔 인증 처리를 여기서 끝낸다
    conn.execute(  # 콘솔 인증의 SQL과 인수를 DB에 전달한다
        "UPDATE albatross_auth_account SET failed_attempts = %s, retry_after = %s WHERE username = %s",  # albatross_auth_account 갱신할 행을 지정한다
        (attempts + 1, now + RETRY_WINDOW, USERNAME),  # attempts을 check_password 처리에 사용한다
    )  # check_password의 인수 구성을 마친다
    conn.commit()  # Keep the failed attempt when the response raises an HTTP error.  # conn을 DB에 반영한다
    raise auth_error(401, code, message)  # 콘솔 인증에서 auth_error을 호출부에 전달한다


def new_session(conn) -> str:  # 콘솔 인증의 new_session 결과를 str 형식으로 반환한다
    token = secrets.token_urlsafe(32)  # token_urlsafe 호출 결과를 토큰 값으로 사용한다
    conn.execute("DELETE FROM albatross_auth_session WHERE expires_at <= now()")  # albatross_auth_session 삭제할 행을 지정한다
    conn.execute(  # 콘솔 인증의 SQL과 인수를 DB에 전달한다
        "INSERT INTO albatross_auth_session (token_hash, username, expires_at) VALUES (%s, %s, %s)",  # albatross_auth_session 기록을 추가한다
        (session_hash(token), USERNAME, datetime.now(UTC) + SESSION_LIFETIME),  # 세션 해시를 new_session 처리에 사용한다
    )  # new_session의 인수 구성을 마친다
    return token  # 토큰을 호출부에 반환한다


def active_session(conn, digest: bytes) -> bool:  # 콘솔 인증에서 active_session 조건을 판정한다
    return conn.execute(  # execute 호출 결과를 반환한다
        "SELECT 1 FROM albatross_auth_session WHERE token_hash = %s AND expires_at > now()",  # 콘솔 인증 조회 결과에 포함할 열을 선택한다
        (digest,),  # 해시 값을 active_session 처리에 사용한다
    ).fetchone() is not None  # fetchone를 active_session 처리에 사용한다


def session_is_active(digest: bytes) -> bool:  # 콘솔 인증에서 session_is_active 조건을 판정한다
    with auth_connection() as conn:  # 콘솔 인증 처리 후 자원을 정리할 수 있게 범위를 정한다
        return active_session(conn, digest)  # active_session 호출 결과를 반환한다


def require_session(request: Request) -> bytes:  # 콘솔 인증의 require_session 결과를 bytes 형식으로 반환한다
    digest = session_hash(request.cookies.get(SESSION_COOKIE))  # session_hash 호출 결과를 해시 값 값으로 사용한다
    if digest is None or not session_is_active(digest):  # 해시 값 값이 있는지 확인한다
        raise auth_required()  # 콘솔 인증에서 auth_required를 호출부에 전달한다
    return digest  # 해시 값을 호출부에 반환한다


def require_same_origin(request: Request):  # 요청을 받아 콘솔 인증의 require_same_origin 작업을 처리한다
    if not matches_origin(request, management_origin(request)):  # matches_origin 조건이 성립하지 않는 경우를 처리한다
        raise auth_error(403, "AUTH_ORIGIN_DENIED", "관리 콘솔과 같은 주소에서 요청하세요.")  # 콘솔 인증 처리를 중단하고 AUTH_ORIGIN_DENIED 오류를 알린다


def secure_cookie(request: Request) -> bool:  # 콘솔 인증에서 secure_cookie 조건을 판정한다
    setting = os.getenv("MGMT_AUTH_COOKIE_SECURE", "").lower()  # setting을 MGMT_AUTH_COOKIE_SECURE에서 읽는다
    if setting not in {"", "true", "false", "1", "0"}:  # setting 조건이 성립하지 않는 경우를 처리한다
        raise auth_unavailable()  # 콘솔 인증에서 auth_unavailable를 호출부에 전달한다
    return setting in {"true", "1"} or management_origin(request).startswith("https://")  # 콘솔 인증 처리 결과를 호출부에 반환한다


def update_cookie(request: Request, response: Response, token: str = ""):  # 콘솔 인증에서 쿠키를 갱신한다
    response.headers.update(NO_STORE)  # response.headers을 갱신한다
    response.set_cookie(  # 콘솔 인증에서 set_cookie를 호출한다
        SESSION_COOKIE, token, max_age=int(SESSION_LIFETIME.total_seconds()) if token else 0,  # 세션 쿠키를 관련 항목에 포함한다
        path="/", httponly=True, secure=secure_cookie(request), samesite="strict",  # 경로를 현재 값에 맞춰 구성한다
    )  # update_cookie의 인수 구성을 마친다


def internal_target_access(request: Request) -> bool:  # 콘솔 인증에서 internal_target_access 조건을 판정한다
    path = os.getenv("MGMT_AUTH_INTERNAL_TOKEN_FILE")  # 경로를 MGMT_AUTH_INTERNAL_TOKEN_FILE에서 읽는다
    auth = request.headers.getlist("authorization")  # getlist 호출 결과를 인증 값으로 사용한다
    if not path or len(auth) != 1 or not auth[0].startswith("Bearer "):  # 경로 값이 비교 기준과 일치하는지 확인한다
        return False  # 콘솔 인증 조건의 판정 결과를 거짓으로 반환한다
    try:  # 콘솔 인증 작업 중 발생할 예외를 이 범위에서 처리한다
        with Path(path).open("rb") as secret:  # 콘솔 인증 처리 후 자원을 정리할 수 있게 범위를 정한다
            raw = secret.read(259)  # read 호출 결과를 원본 값 값으로 사용한다
        supplied = auth[0][len("Bearer "):].encode("ascii")  # 콘솔 인증의 supplied를 정한다
    except (OSError, UnicodeError):  # 콘솔 인증에서 OSError, UnicodeError을 받아 처리한다
        return False  # 콘솔 인증 조건의 판정 결과를 거짓으로 반환한다
    token = raw.rstrip(b"\r\n")  # rstrip 호출 결과를 토큰 값으로 사용한다
    return len(raw) <= 258 and re.fullmatch(rb"[!-~]{32,256}", token) is not None and hmac.compare_digest(supplied, token)  # len 호출 결과를 반환한다


def require_management_access(request: Request, response: Response):  # 요청, 응답을 받아 콘솔 인증의 require_management_access 작업을 처리한다
    route_path = request.scope["route"].path  # 콘솔 인증의 경로 경로를 정한다
    if request.method in SAFE_METHODS and route_path in PUBLIC_PATHS:  # request.method 조건에 따라 콘솔 인증 처리를 나눈다
        return  # 콘솔 인증 처리를 여기서 끝낸다
    if route_path in AUTH_PATHS:  # 경로 경로 조건에 따라 콘솔 인증 처리를 나눈다
        return  # 콘솔 인증 처리를 여기서 끝낸다
    if route_path == INTERNAL_TARGETS_PATH and request.method == "GET" and internal_target_access(request):  # 경로 경로 값이 비교 기준과 일치하는지 확인한다
        return  # 콘솔 인증 처리를 여기서 끝낸다
    if os.getenv("MGMT_ENV") == "dev" and not (browser_origin() or os.getenv(BOOTSTRAP_FILE_VAR)):  # os.getenv 값이 비교 기준과 일치하는지 확인한다
        return  # 콘솔 인증 처리를 여기서 끝낸다
    request.state.console_session_digest = require_session(request)  # require_session 호출 결과를 request.state.console_session_digest 값으로 사용한다
    response.headers.update(NO_STORE)  # response.headers을 갱신한다
    if request.method not in SAFE_METHODS:  # request.method 조건이 성립하지 않는 경우를 처리한다
        require_same_origin(request)  # 콘솔 인증에서 require_same_origin을 호출한다


class AuthRoute(APIRoute):  # 콘솔 인증 관련 데이터와 동작을 AuthRoute 클래스에 모은다
    def get_route_handler(self):  # 콘솔 인증에서 route_handler을 가져온다
        handler = super().get_route_handler()  # super 호출 결과를 handler 값으로 사용한다

        async def handle(request: Request):  # 요청을 받아 콘솔 인증의 handle 작업을 처리한다
            try:  # 콘솔 인증 작업 중 발생할 예외를 이 범위에서 처리한다
                return await handler(request)  # 콘솔 인증 처리 결과를 호출부에 반환한다
            except RequestValidationError:  # 콘솔 인증에서 RequestValidationError을 받아 처리한다
                # Do not echo credential input in validation errors.
                raise invalid_input() from None  # 콘솔 인증의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다

        return handle  # handle를 호출부에 반환한다


Password = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=128)]  # 지정한 위치에서 비밀번호를 읽는다
NewPassword = Annotated[str, StringConstraints(strict=True, min_length=12, max_length=128)]  # 지정한 위치에서 신규 비밀번호를 읽는다


class Login(BaseModel):  # 콘솔 인증 요청이나 응답에서 Login을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    username: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=64)]  # 콘솔 인증의 사용자 이름을 정한다
    password: Password  # 비밀번호 필드의 자료형을 지정한다


class PasswordChange(BaseModel):  # 콘솔 인증 요청이나 응답에서 PasswordChange를 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    current_password: Password  # 현재 비밀번호 필드의 자료형을 지정한다
    new_password: NewPassword  # 신규 비밀번호 필드의 자료형을 지정한다


class Session(BaseModel):  # 콘솔 인증 요청이나 응답에서 Session을 검증할 기준을 정한다
    username: str  # 사용자 이름 필드의 자료형을 지정한다


router = APIRouter(prefix="/api/auth", route_class=AuthRoute)  # 콘솔 인증 요청을 묶을 라우터를 만든다


@router.get("/session", response_model=Session)  # 콘솔 인증의 GET 요청을 아래 함수에 연결한다
def session(request: Request, response: Response):  # 콘솔 인증에서 session 경로의 GET 요청을 처리한다
    require_session(request)  # 콘솔 인증에서 require_session을 호출한다
    response.headers.update(NO_STORE)  # response.headers을 갱신한다
    return Session(username=USERNAME)  # Session 호출 결과를 반환한다


@router.post("/login", response_model=Session, dependencies=[Depends(require_same_origin)])  # 콘솔 인증의 POST 요청을 아래 함수에 연결한다
def login(body: Login, request: Request, response: Response):  # 콘솔 인증에서 login 경로의 POST 요청을 처리한다
    secure_cookie(request)  # Validate cookie configuration before changing any session.  # 콘솔 인증에서 secure_cookie를 호출한다
    invalid = ("AUTH_INVALID_CREDENTIALS", "사용자 이름 또는 비밀번호가 올바르지 않습니다.")  # 콘솔 인증의 유효하지 않은을 정한다
    if body.username != USERNAME:  # body.username 값이 비교 기준과 일치하는지 확인한다
        raise auth_error(401, *invalid)  # 콘솔 인증에서 auth_error을 호출부에 전달한다
    with auth_connection() as conn:  # 콘솔 인증 처리 후 자원을 정리할 수 있게 범위를 정한다
        account = lock_account(conn)  # lock_account 호출 결과를 계정 값으로 사용한다
        check_password(conn, account, body.password, *invalid)  # 콘솔 인증에서 check_password를 호출한다
        if digest := session_hash(request.cookies.get(SESSION_COOKIE)):  # 해시 값 조건에 따라 콘솔 인증 처리를 나눈다
            conn.execute("DELETE FROM albatross_auth_session WHERE token_hash = %s", (digest,))  # albatross_auth_session 삭제할 행을 지정한다
        token = new_session(conn)  # new_session 호출 결과를 토큰 값으로 사용한다
    update_cookie(request, response, token)  # 콘솔 인증에서 update_cookie를 호출한다
    return Session(username=USERNAME)  # Session 호출 결과를 반환한다


@router.post("/logout", status_code=204, dependencies=[Depends(require_same_origin)])  # 콘솔 인증의 POST 요청을 아래 함수에 연결한다
def logout(request: Request):  # 콘솔 인증에서 logout 경로의 POST 요청을 처리한다
    response = Response(status_code=204)  # Response 호출 결과를 응답 값으로 사용한다
    update_cookie(request, response)  # 콘솔 인증에서 update_cookie를 호출한다
    if digest := session_hash(request.cookies.get(SESSION_COOKIE)):  # 해시 값 조건에 따라 콘솔 인증 처리를 나눈다
        with auth_connection() as conn:  # 콘솔 인증 처리 후 자원을 정리할 수 있게 범위를 정한다
            lock_account(conn)  # 콘솔 인증에서 lock_account을 호출한다
            conn.execute("DELETE FROM albatross_auth_session WHERE token_hash = %s", (digest,))  # albatross_auth_session 삭제할 행을 지정한다
    return response  # 응답을 호출부에 반환한다


@router.post("/password", status_code=204, dependencies=[Depends(require_same_origin)])  # 콘솔 인증의 POST 요청을 아래 함수에 연결한다
def change_password(body: PasswordChange, request: Request):  # 콘솔 인증에서 password 경로의 POST 요청을 처리한다
    secure_cookie(request)  # 콘솔 인증에서 secure_cookie를 호출한다
    digest = session_hash(request.cookies.get(SESSION_COOKIE))  # session_hash 호출 결과를 해시 값 값으로 사용한다
    if digest is None:  # 해시 값 값이 있는지 확인한다
        raise auth_required()  # 콘솔 인증에서 auth_required를 호출부에 전달한다
    with auth_connection() as conn:  # 콘솔 인증 처리 후 자원을 정리할 수 있게 범위를 정한다
        account = lock_account(conn)  # lock_account 호출 결과를 계정 값으로 사용한다
        if not active_session(conn, digest):  # 활성 세션 조건이 성립하지 않는 경우를 처리한다
            raise auth_required()  # 콘솔 인증에서 auth_required를 호출부에 전달한다
        check_password(conn, account, body.current_password, "AUTH_INVALID_CURRENT_PASSWORD",  # 콘솔 인증에서 check_password를 호출한다
                       "현재 비밀번호가 올바르지 않습니다.")  # ‘현재 비밀번호가 올바르지 않습니다’ 문구를 콘솔 인증에 포함한다
        replace_password(conn, body.new_password)  # 콘솔 인증에서 replace_password를 호출한다
        token = new_session(conn)  # new_session 호출 결과를 토큰 값으로 사용한다
    response = Response(status_code=204)  # Response 호출 결과를 응답 값으로 사용한다
    update_cookie(request, response, token)  # 콘솔 인증에서 update_cookie를 호출한다
    return response  # 응답을 호출부에 반환한다
