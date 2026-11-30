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
from pathlib import Path
from urllib.parse import urlsplit

import boto3
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, SecretStr

from .auth import AuthRoute
from .main import app, ec2_client, elb_client

ROOT = Path("/run/aws")
ACTIVE_HOME = ROOT / "login-home"
AWS_CLI = "/opt/albatross/aws-cli/aws"
PROFILE = "albatross"
REGION = os.environ.get("AWS_REGION") or "ap-northeast-2"
ATTEMPT_TIMEOUT = 300
router = APIRouter(prefix="/api/team-setup/aws", route_class=AuthRoute)
operation_lock = asyncio.Lock()
logger = logging.getLogger(__name__)


@dataclass
class LoginAttempt:
    handle: str
    owner: bytes
    home: Path
    process: asyncio.subprocess.Process


attempt: LoginAttempt | None = None


class LoginCode(BaseModel):
    attempt: str
    code: SecretStr


def aws_env(home: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("AWS_", "BOTO_"))}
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


async def spawn_aws(home: Path, *args: str) -> asyncio.subprocess.Process:
    return await asyncio.create_subprocess_exec(
        AWS_CLI, *args, "--profile", PROFILE, "--region", REGION, "--no-cli-pager",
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


async def account_id(home: Path) -> str | None:
    process = await spawn_aws(home, "sts", "get-caller-identity", "--output", "json")
    try:
        output, _ = await asyncio.wait_for(process.communicate(), timeout=12)
        if process.returncode != 0:
            return None
        account = json.loads(output)["Account"]
        return account if re.fullmatch(r"\d{12}", account) else None
    except (TimeoutError, ValueError, KeyError, TypeError):
        return None
    finally:
        await stop(process)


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
    account = await account_id(ACTIVE_HOME) if ACTIVE_HOME.is_symlink() else None
    return {"connected": account is not None, "account": account, "region": REGION}


@router.post("/start")
async def start_aws_login(request: Request):
    global attempt
    owner = session_owner(request)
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
            setup = await spawn_aws(home, "configure", "set", "region", REGION)
            try:
                await asyncio.wait_for(setup.communicate(), timeout=10)
                if setup.returncode != 0:
                    raise RuntimeError("AWS CLI could not configure its region")
            finally:
                await stop(setup)
            stage = "sign-in"
            process = await spawn_aws(home, "login", "--remote")
            url = await asyncio.wait_for(read_signin_url(process), timeout=15)
            ready = True
        except (OSError, RuntimeError, TimeoutError, ValueError) as exc:
            logger.warning("AWS CLI %s failed (%s)", stage, type(exc).__name__)
            raise HTTPException(502, "AWS 로그인 주소를 열지 못했습니다. 다시 시도하세요.") from None
        finally:
            if not ready:
                if process is not None:
                    await stop(process)
                shutil.rmtree(home, ignore_errors=True)

        attempt = LoginAttempt(secrets.token_urlsafe(24), owner, home, process)
        asyncio.create_task(expire(attempt))
        return {"attempt": attempt.handle, "url": url}


@router.post("/finish")
async def finish_aws_login(body: LoginCode, request: Request):
    global attempt
    owner = session_owner(request)
    value = body.code.get_secret_value().strip()
    if not re.fullmatch(r"[!-~]{1,2048}", value):
        raise HTTPException(422, "AWS 화면에 나온 인증 코드를 입력하세요.")
    async with operation_lock:
        current = attempt
        if current is None or current.handle != body.attempt or current.owner != owner:
            raise HTTPException(409, "AWS 로그인 요청이 만료됐습니다. 처음부터 다시 시작하세요.")
        attempt = None
        try:
            await asyncio.wait_for(current.process.communicate((value + "\n").encode()), timeout=20)
            account = await account_id(current.home) if current.process.returncode == 0 else None
            if account is None:
                raise HTTPException(400, "AWS 인증 코드가 만료됐거나 연결을 완료하지 못했습니다.")
            activate(current.home, account)
        except TimeoutError:
            raise HTTPException(504, "AWS 응답이 늦어졌습니다. 다시 시도하세요.") from None
        finally:
            await stop(current.process)
            if ACTIVE_HOME.resolve() != current.home:
                shutil.rmtree(current.home, ignore_errors=True)
    return {"connected": True, "account": account, "region": REGION}


app.include_router(router)
