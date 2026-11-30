"""Authenticated browser handoff for the AWS CLI on a team VM."""

import asyncio
import json
import logging
import os
import re
import secrets
import shutil
import tempfile
from contextlib import suppress
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException as HTTPClientError
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, SecretStr

from .auth import AuthRoute, management_origin
from .main import app, ec2_client, elb_client
from . import team_terraform

ROOT = Path("/run/aws")
ACTIVE_HOME = ROOT / "login-home"
AWS_CLI = "/opt/albatross/aws-cli/aws"
PROFILE = "albatross"
REGION = os.environ.get("AWS_REGION") or "ap-northeast-2"
SIGNIN_REGION = os.environ.get("MGMT_TEAM_AWS_SIGNIN_REGION") or REGION
EXPECTED_ACCOUNT = os.environ.get("MGMT_TEAM_AWS_ACCOUNT_ID")
ATTEMPT_TIMEOUT = 300
CALLBACK_PATH = "/oauth/callback"
router = APIRouter(prefix="/api/team-setup/aws", route_class=AuthRoute)
operation_lock = asyncio.Lock()
logger = logging.getLogger(__name__)


@dataclass
class LoginAttempt:
    state: str
    port: int
    owner: bytes
    home: Path
    process: asyncio.subprocess.Process


attempt: LoginAttempt | None = None
terraform_preparation: asyncio.Task | None = None
terraform_results: dict[str, str] = {}


class LoginCallback(BaseModel):
    state: SecretStr
    code: SecretStr | None = None
    error: SecretStr | None = None


def aws_env(home: Path) -> dict[str, str]:
    browser_env = {"BROWSER", "DISPLAY", "WAYLAND_DISPLAY", "TERM"}
    env = {k: v for k, v in os.environ.items()
           if k not in browser_env and not k.startswith(("AWS_", "BOTO_"))}
    return {
        **env,
        "HOME": str(home),
        "AWS_CONFIG_FILE": str(home / "config"),
        "AWS_SHARED_CREDENTIALS_FILE": str(home / "credentials"),
        "AWS_EC2_METADATA_DISABLED": "true",
        "AWS_CLI_AUTO_PROMPT": "off",
        "AWS_PAGER": "",
        "LC_ALL": "C.UTF-8",
    }


async def spawn_aws(home: Path, *args: str, region: str = REGION) -> asyncio.subprocess.Process:
    return await asyncio.create_subprocess_exec(
        AWS_CLI, *args, "--profile", PROFILE, "--region", region, "--no-cli-pager",
        env=aws_env(home),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )


async def stop(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        with suppress(ProcessLookupError):
            process.kill()
        await process.wait()


async def verify_account(home: Path) -> tuple[str | None, bool]:
    process = await spawn_aws(home, "sts", "get-caller-identity", "--output", "json")
    try:
        output, _ = await asyncio.wait_for(process.communicate(), timeout=12)
        if process.returncode != 0:
            detail = output.lower()
            expired = any(message in detail for message in (
                b"expiredtoken", b"invalidclienttokenid", b"session has expired", b"token has expired",
                b"invalid_grant", b"unable to locate credentials",
            ))
            return None, expired
        account = json.loads(output)["Account"]
        return (account if re.fullmatch(r"\d{12}", account) else None), False
    except (TimeoutError, ValueError, KeyError, TypeError):
        return None, False
    finally:
        await stop(process)


async def account_id(home: Path) -> str | None:
    account, _ = await verify_account(home)
    return account


def session_owner(request: Request) -> bytes:
    owner = getattr(request.state, "console_session_digest", None)
    if owner is None:
        raise HTTPException(401, "관리 화면에 로그인한 뒤 AWS를 연결하세요.")
    return owner


def signin_url(candidate: str) -> bool:
    url = urlsplit(candidate)
    host = url.hostname or ""
    return (
        url.scheme == "https" and url.port in (None, 443) and not url.username and not url.password
        and (host == "signin.aws.amazon.com" or host.endswith(".signin.amazonaws.com")
             or host == "signin.amazonaws.com" or host.endswith(".signin.aws.amazon.com"))
        and url.path in {"/authorize", "/v1/authorize"}
    )


def callback_port(request: Request) -> int:
    origin = urlsplit(management_origin(request))
    if origin.scheme != "http" or origin.hostname != "127.0.0.1":
        raise HTTPException(409, "브라우저에서 http://127.0.0.1 관리 주소를 열어 AWS에 연결하세요.")
    return origin.port or 80


def forward_callback(port: int, parameters: dict[str, str]) -> int:
    connection = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("GET", CALLBACK_PATH + "?" + urlencode(parameters))
        with connection.getresponse() as response:
            response.read()
            return response.status
    finally:
        connection.close()


async def read_signin_url(process: asyncio.subprocess.Process) -> str:
    while line := await process.stdout.readline():
        for url in re.findall(r"https://[^\s<>\"']+", line.decode(errors="replace")):
            if signin_url(url):
                return url
    raise RuntimeError("AWS CLI did not present a valid sign-in URL")


async def expire(current: LoginAttempt) -> None:
    global attempt
    await asyncio.sleep(ATTEMPT_TIMEOUT)
    async with operation_lock:
        if attempt is current:
            attempt = None
            await stop(current.process)
            shutil.rmtree(current.home, ignore_errors=True)


def activate(home: Path, account: str) -> None:
    if EXPECTED_ACCOUNT and account != EXPECTED_ACCOUNT:
        raise HTTPException(409, "이 설치에 지정된 AWS 계정으로 다시 로그인하세요.")
    previous = ACTIVE_HOME.resolve() if ACTIVE_HOME.is_symlink() else None
    if previous and (previous / ".account").read_text().strip() != account:
        raise HTTPException(409, "처음 연결한 AWS 계정으로 다시 로그인하세요.")
    (home / ".account").write_text(account + "\n")
    pending = ROOT / (".active-" + secrets.token_hex(8))
    try:
        pending.symlink_to(home.name, target_is_directory=True)
        pending.replace(ACTIVE_HOME)
    finally:
        pending.unlink(missing_ok=True)
    # Requests already refreshing credentials may still be reading the previous home.
    if previous and previous.parent == ROOT and previous.name.startswith(".aws-login-"):
        asyncio.get_running_loop().call_later(60, shutil.rmtree, previous, True)

    boto3.DEFAULT_SESSION = None
    ec2_client.cache_clear()
    elb_client.cache_clear()


@router.get("")
async def aws_status(request: Request):
    session_owner(request)
    has_login = ACTIVE_HOME.is_symlink()
    try:
        account, expired = await verify_account(ACTIVE_HOME) if has_login else (None, False)
    except OSError:
        account, expired = None, False
    if has_login and not (account or expired):
        raise HTTPException(503, "AWS 연결을 확인하지 못했습니다. 다시 확인하세요.")
    return {"connected": account is not None, "account": account, "region": REGION,
            "session_expired": expired}


async def prepare_terraform(account: str) -> None:
    global terraform_results
    try:
        terraform_results = await asyncio.to_thread(team_terraform.prepare_targets, account)
    except (BotoCoreError, ClientError, OSError, RuntimeError, ValueError, KeyError) as exc:
        logger.warning("Team Terraform setup failed (%s)", type(exc).__name__)
        terraform_results = {"setup": "setup_failed"}


@router.post("/start")
async def start_aws_login(request: Request):
    global attempt
    owner = session_owner(request)
    port = callback_port(request)
    async with operation_lock:
        if attempt is not None and attempt.owner != owner:
            raise HTTPException(409, "다른 AWS 로그인 요청이 진행 중입니다. 잠시 뒤 다시 시도하세요.")
        if attempt is not None:
            await stop(attempt.process)
            shutil.rmtree(attempt.home, ignore_errors=True)
            attempt = None
        home = Path(tempfile.mkdtemp(prefix=".aws-login-", dir=ROOT))
        process = None
        ready = False
        stage = "configure"
        try:
            # The isolated profile only needs its default resource region before sign-in.
            if not re.fullmatch(r"[a-z][a-z0-9-]+", REGION):
                raise ValueError("Invalid AWS resource region")
            (home / "config").write_text(f"[profile {PROFILE}]\nregion = {REGION}\n")
            stage = "sign-in"
            process = await spawn_aws(home, "login", "--redirect-port", str(port), region=SIGNIN_REGION)
            url = await asyncio.wait_for(read_signin_url(process), timeout=35)
            query = parse_qs(urlsplit(url).query)
            state = query.get("state", [""])[0]
            redirect = f"http://127.0.0.1:{port}{CALLBACK_PATH}"
            if not state or query.get("redirect_uri") != [redirect]:
                raise RuntimeError("AWS CLI did not use the expected browser callback")
            ready = True
        except (OSError, RuntimeError, TimeoutError, ValueError) as exc:
            logger.warning("AWS CLI %s failed (%s)", stage, type(exc).__name__)
            raise HTTPException(502, "AWS 로그인 주소를 열지 못했습니다. 다시 시도하세요.") from None
        finally:
            if not ready:
                if process is not None:
                    await stop(process)
                shutil.rmtree(home, ignore_errors=True)

        attempt = LoginAttempt(state, port, owner, home, process)
        asyncio.create_task(expire(attempt))
        return {"url": url}


@router.post("/finish")
async def finish_aws_login(body: LoginCallback, request: Request):
    global attempt
    owner = session_owner(request)
    state = body.state.get_secret_value()
    value = body.code if body.code is not None else body.error
    if (not re.fullmatch(r"[!-~]{1,128}", state)
            or (body.code is None) == (body.error is None)
            or value is None
            or not re.fullmatch(r"[!-~]{1,4096}", value.get_secret_value())):
        raise HTTPException(422, "AWS 로그인 응답이 올바르지 않습니다. 다시 시작하세요.")
    async with operation_lock:
        current = attempt
        if current is None or current.owner != owner or not secrets.compare_digest(current.state, state):
            raise HTTPException(409, "AWS 로그인 요청이 만료됐습니다. 처음부터 다시 시작하세요.")
        attempt = None
        try:
            parameters = {"state": state, "code" if body.code is not None else "error": value.get_secret_value()}
            if await asyncio.to_thread(forward_callback, current.port, parameters) != 200:
                raise HTTPException(400, "AWS 로그인 응답을 처리하지 못했습니다. 다시 시작하세요.")
            if body.error is not None:
                raise HTTPException(400, "AWS에서 로그인이 완료되지 않았습니다. 다시 시작하세요.")
            await asyncio.wait_for(current.process.communicate(), timeout=20)
            account = await account_id(current.home) if current.process.returncode == 0 else None
            if account is None:
                raise HTTPException(400, "AWS 연결을 완료하지 못했습니다. 다시 로그인하세요.")
            activate(current.home, account)
        except TimeoutError:
            raise HTTPException(504, "AWS 응답이 늦어졌습니다. 다시 시도하세요.") from None
        except (OSError, HTTPClientError):
            raise HTTPException(502, "AWS 로그인 응답을 전달하지 못했습니다. 다시 시도하세요.") from None
        finally:
            await stop(current.process)
            if ACTIVE_HOME.resolve() != current.home:
                shutil.rmtree(current.home, ignore_errors=True)
    return {"connected": True, "account": account, "region": REGION}


@router.get("/prepare")
async def terraform_preparation_status(request: Request):
    session_owner(request)
    return {
        "enabled": team_terraform.enabled(),
        "running": terraform_preparation is not None and not terraform_preparation.done(),
        "stacks": terraform_results,
    }


@router.post("/prepare")
async def start_terraform_preparation(request: Request):
    global terraform_preparation, terraform_results
    session_owner(request)
    if not team_terraform.enabled():
        return {"enabled": False, "running": False, "stacks": {}}
    async with operation_lock:
        if terraform_preparation is None or terraform_preparation.done():
            account = await account_id(ACTIVE_HOME) if ACTIVE_HOME.is_symlink() else None
            if account is None:
                raise HTTPException(409, "AWS에 먼저 로그인하세요.")
            terraform_results = {}
            terraform_preparation = asyncio.create_task(prepare_terraform(account))
    return {"enabled": True, "running": True, "stacks": {}}


app.include_router(router)
