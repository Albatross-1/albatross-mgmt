import argparse  # 무료 한도에 필요한 argparse 모듈을 불러온다
import configparser  # 무료 한도에 필요한 configparser 모듈을 불러온다
import json  # 무료 한도에 필요한 json 모듈을 불러온다
import logging  # 무료 한도에 필요한 logging 모듈을 불러온다
import os  # 무료 한도에 필요한 os 모듈을 불러온다
import re  # 무료 한도에 필요한 re 모듈을 불러온다
from contextlib import closing  # contextlib에서 closing을 가져온다
from datetime import UTC, date, datetime  # datetime에서 UTC 등 3개 이름을 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from typing import Literal  # typing에서 Literal을 가져온다

import boto3  # 무료 한도에 필요한 boto3 모듈을 불러온다
import psycopg  # 무료 한도에 필요한 psycopg 모듈을 불러온다
from botocore.config import Config  # botocore.config에서 Config을 가져온다
from botocore.exceptions import BotoCoreError, ClientError  # botocore.exceptions에서 BotoCoreError, ClientError을 가져온다
from fastapi import APIRouter, Depends, HTTPException, Response  # fastapi에서 APIRouter 등 4개 이름을 가져온다
from psycopg.types.json import Jsonb  # psycopg.types.json에서 Jsonb를 가져온다
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field  # pydantic에서 AwareDatetime 등 4개 이름을 가져온다

from .auth import require_same_origin  # auth에서 require_same_origin을 가져온다
from .database_settings import database_dsn  # database_settings에서 database_dsn을 가져온다


router = APIRouter(prefix="/api/aws/free-tier-usage")  # 무료 한도 요청을 묶을 라우터를 만든다
logger = logging.getLogger(__name__)  # 모듈 이름으로 무료 한도 로그를 구분한다
BILLING_REGION = "us-east-1"  # 무료 한도의 BILLING_REGION을 정한다
AWS_CONFIG = Config(connect_timeout=3, read_timeout=8, retries={"mode": "standard", "total_max_attempts": 2})  # Config 호출 결과를 AWS 설정 값으로 사용한다
ACCOUNT_ID = re.compile(r"[0-9]{12}")  # 계정 ID 검사에 쓸 정규식을 미리 컴파일한다
NO_STORE = {"Cache-Control": "no-store"}  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다


class FreeTierUsage(BaseModel):  # 무료 한도 요청이나 응답에서 FreeTierUsage를 검증할 기준을 정한다
    model_config = ConfigDict(strict=True, allow_inf_nan=False, validate_by_name=True)  # 무료 한도 모델의 입력 처리 방식을 정한다

    service: str | None = None  # 서비스 값이 아직 없음을 나타낸다
    usage_type: str | None = Field(default=None, validation_alias="usageType")  # 사용량 자료형 필드의 허용값과 기본 동작을 지정한다
    operation: str | None = None  # operation 값이 아직 없음을 나타낸다
    region: str | None = None  # 리전 값이 아직 없음을 나타낸다
    unit: str | None = None  # unit 값이 아직 없음을 나타낸다
    free_tier_type: str | None = Field(default=None, validation_alias="freeTierType")  # free_tier_type 필드의 허용값과 기본 동작을 지정한다
    actual_usage: float | None = Field(default=None, validation_alias="actualUsageAmount")  # 실제 사용량 필드의 허용값과 기본 동작을 지정한다
    forecast_usage: float | None = Field(default=None, validation_alias="forecastedUsageAmount")  # forecast_usage 필드의 허용값과 기본 동작을 지정한다
    limit: float | None = None  # 한도 값이 아직 없음을 나타낸다


class FreeTierCredit(BaseModel):  # 무료 한도 요청이나 응답에서 FreeTierCredit을 검증할 기준을 정한다
    status: Literal["ready", "unavailable"]
    # 예전 스냅샷에는 사유가 없다. 원본 AWS 오류나 계정 정보는 응답에 넣지 않는다.
    reason: Literal["plan_not_found", "access_denied", "no_balance", "retry_later"] | None = Field(
        default=None, exclude_if=lambda reason: reason is None
    )
    remaining_amount: float | None = Field(default=None, strict=True, ge=0, allow_inf_nan=False)  # remaining_amount 필드의 허용값과 기본 동작을 지정한다
    currency: str | None = Field(default=None, strict=True, pattern=r"^[A-Z]{3}$")  # 무료 한도에서 허용하는 입력 형식을 정규식으로 제한한다
    collected_at: AwareDatetime | None = None  # 수집 시각 값이 아직 없음을 나타낸다


class FreeTierSnapshot(BaseModel):  # 무료 한도 요청이나 응답에서 FreeTierSnapshot을 검증할 기준을 정한다
    billing_month: str  # billing_month 필드의 자료형을 지정한다
    collected_at: AwareDatetime | None = None  # 수집 시각 값이 아직 없음을 나타낸다
    usages: list[FreeTierUsage] = Field(default_factory=list)  # usages 필드의 허용값과 기본 동작을 지정한다
    status: Literal["ready", "not_collected"] = "not_collected"  # 무료 한도의 상태를 정한다
    credit: FreeTierCredit | None = Field(default=None, exclude_if=lambda credit: credit is None)  # credit 필드의 허용값과 기본 동작을 지정한다


def failure(status: int, code: str, message: str) -> HTTPException:  # 무료 한도의 failure 결과를 HTTPException 형식으로 반환한다
    return HTTPException(status, detail={"code": code, "message": message}, headers=NO_STORE)  # HTTPException 호출 결과를 반환한다


def require_prod():  # 무료 한도에서 require_prod 작업을 처리한다
    if os.getenv("MGMT_ENV") != "prod":  # os.getenv 값이 비교 기준과 일치하는지 확인한다
        raise failure(404, "FREE_TIER_DISABLED", "운영 환경에서 AWS 무료 한도 사용량을 조회할 수 있습니다.")  # 무료 한도 처리를 중단하고 FREE_TIER_DISABLED 오류를 알린다


def utc_now() -> datetime:  # 무료 한도의 utc_now 결과를 datetime 형식으로 반환한다
    return datetime.now(UTC)  # now 호출 결과를 반환한다


def billing_month(instant: datetime) -> date:  # 무료 한도의 billing_month 결과를 date 형식으로 반환한다
    return instant.astimezone(UTC).date().replace(day=1)  # astimezone 호출 결과를 반환한다


def team_login_account() -> str:  # 무료 한도의 team_login_account 결과를 str 형식으로 반환한다
    # team_setup switches login-home atomically after verifying the AWS account.
    # Read only the active CLI profile. Never run credential_process on a cache GET.
    profile = configparser.RawConfigParser()  # RawConfigParser 호출 결과를 프로필 값으로 사용한다
    try:  # 무료 한도 작업 중 발생할 예외를 이 범위에서 처리한다
        config = Path(os.environ["AWS_CONFIG_FILE"]).parent / "login-home" / "config"  # 설정을 AWS_CONFIG_FILE에서 읽는다
        profile.read_string(config.read_text(encoding="utf-8"))  # 무료 한도에서 read_string을 호출한다
        session = profile.get("profile albatross", "login_session", fallback="")  # login_session 항목을 읽어 세션 값으로 사용한다
        match = re.fullmatch(r"arn:aws(?:-[a-z0-9-]+)?:(?:iam|sts)::([0-9]{12}):\S+", session)  # fullmatch 호출 결과를 일치 결과 값으로 사용한다
        if match:  # 일치 결과 조건에 따라 무료 한도 처리를 나눈다
            return match[1]  # 무료 한도 처리 결과를 호출부에 반환한다
    except (KeyError, OSError, ValueError, configparser.Error):  # 무료 한도에서 KeyError, OSError, ValueError을 받아 처리한다
        pass  # 이 분기에서는 추가 처리 없이 진행한다
    raise failure(503, "FREE_TIER_ACCOUNT_UNCONFIGURED", "관리 콘솔에서 AWS 연결을 확인하세요.")  # 무료 한도 처리를 중단하고 FREE_TIER_ACCOUNT_UNCONFIGURED 오류를 알린다


def account_scope() -> str:  # 무료 한도의 account_scope 결과를 str 형식으로 반환한다
    configured = os.getenv("MGMT_AWS_ACCOUNT_ID", "").strip()  # 설정 여부를 MGMT_AWS_ACCOUNT_ID에서 읽는다
    if os.getenv("AWS_PROFILE") == "albatross-team":  # os.getenv 값이 비교 기준과 일치하는지 확인한다
        account = team_login_account()  # team_login_account 호출 결과를 계정 값으로 사용한다
        if configured and configured != account:  # 설정 여부 값이 비교 기준과 일치하는지 확인한다
            raise failure(503, "FREE_TIER_ACCOUNT_UNCONFIGURED", "AWS 로그인 계정과 관리 계정이 다릅니다.")  # 무료 한도 처리를 중단하고 FREE_TIER_ACCOUNT_UNCONFIGURED 오류를 알린다
        return account  # 계정을 호출부에 반환한다
    if configured and ACCOUNT_ID.fullmatch(configured):  # 설정 여부 조건에 따라 무료 한도 처리를 나눈다
        return configured  # 설정 여부를 호출부에 반환한다
    if not configured and (registry := os.getenv("MGMT_TERRAFORM_TARGETS_FILE")):  # 설정 여부 조건이 성립하지 않는 경우를 처리한다
        try:  # 무료 한도 작업 중 발생할 예외를 이 범위에서 처리한다
            rows = json.loads(Path(registry).read_bytes())  # JSON을 해석해 조회한 행을 얻는다
            accounts = {row.get("workload_aws_account_id", row.get("aws_account_id")) for row in rows}  # 워크로드 AWS 계정 ID 항목을 읽어 accounts 값으로 사용한다
            if len(accounts) == 1:  # 무료 한도에서 항목 수가 허용 범위에 있는지 확인한다
                account = next(iter(accounts))  # next 호출 결과를 계정 값으로 사용한다
                if isinstance(account, str) and ACCOUNT_ID.fullmatch(account):  # 무료 한도 값의 자료형을 검사한다
                    return account  # 계정을 호출부에 반환한다
        except (OSError, ValueError, TypeError, AttributeError):  # 무료 한도에서 OSError, ValueError, TypeError을 받아 처리한다
            pass  # 이 분기에서는 추가 처리 없이 진행한다
    raise failure(503, "FREE_TIER_ACCOUNT_UNCONFIGURED", "관리 AWS 계정 범위를 확인하세요.")  # 무료 한도 처리를 중단하고 FREE_TIER_ACCOUNT_UNCONFIGURED 오류를 알린다


def connect():  # 무료 한도에서 저장소에 접속할 연결을 준비한다
    return psycopg.connect(database_dsn(), connect_timeout=4)  # connect 호출 결과를 반환한다


def load_snapshot(account: str, month: date) -> FreeTierSnapshot:  # 무료 한도에서 스냅샷을 불러온다
    month_key = month.isoformat()[:7]  # isoformat 호출 결과를 month_key 값으로 사용한다
    with connect() as conn:  # 무료 한도 처리 후 자원을 정리할 수 있게 범위를 정한다
        row = conn.execute(  # 무료 한도의 SQL과 인수를 DB에 전달한다
            "SELECT collected_at, usages, credit FROM albatross_aws_free_tier_snapshot "  # 무료 한도 조회 결과에 포함할 열을 선택한다
            "WHERE account_id = %s AND billing_month = %s",  # 계정 ID, billing_month 조건에 맞는 행을 가려낸다
            (account, month),  # 계정을 load_snapshot 처리에 사용한다
        ).fetchone()  # fetchone를 load_snapshot 처리에 사용한다
    if row is None:  # 행 값이 있는지 확인한다
        return FreeTierSnapshot(billing_month=month_key)  # FreeTierSnapshot 호출 결과를 반환한다
    return FreeTierSnapshot(billing_month=month_key, collected_at=row[0], usages=row[1], credit=row[2], status="ready")  # FreeTierSnapshot 호출 결과를 반환한다


def fetch_credit(freetier, account: str) -> FreeTierCredit:  # 무료 한도에서 credit을 조회한다
    try:  # 무료 한도 작업 중 발생할 예외를 이 범위에서 처리한다
        plan = freetier.get_account_plan_state()  # get_account_plan_state 호출 결과를 계획 값으로 사용한다
        balance = plan.get("accountPlanRemainingCredits")  # accountPlanRemainingCredits 항목을 읽어 balance 값으로 사용한다
        if plan.get("accountId") == account and isinstance(balance, dict):  # 무료 한도 값의 자료형을 검사한다
            amount, currency = balance.get("amount"), balance.get("unit")  # 수량, currency를 결과에서 나누어 받는다
            if amount is not None and currency is not None:  # 수량 값이 있는지 확인한다
                return FreeTierCredit(status="ready", remaining_amount=amount, currency=currency, collected_at=utc_now())  # FreeTierCredit 호출 결과를 반환한다
        if plan.get("accountId") == account and balance is None:
            return FreeTierCredit(status="unavailable", reason="no_balance")
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")
        reason = {
            "ResourceNotFoundException": "plan_not_found",
            "AccessDeniedException": "access_denied",
            "AccessDenied": "access_denied",
        }.get(code, "retry_later")
        return FreeTierCredit(status="unavailable", reason=reason)
    except (BotoCoreError, AttributeError, TypeError, ValueError) as exc:  # SDK 오류와 응답 형식 오류가 사용량까지 가리지 않게 한다
        logger.warning("Free Tier credit balance unavailable (%s)", type(exc).__name__)  # 무료 한도 처리 중 확인한 내용을 로그에 남긴다
    return FreeTierCredit(status="unavailable")  # FreeTierCredit 호출 결과를 반환한다


def fetch_usage_and_credit(account: str) -> tuple[list[FreeTierUsage], FreeTierCredit]:  # 무료 한도에서 usage_and_credit을 조회한다
    try:  # 무료 한도 작업 중 발생할 예외를 이 범위에서 처리한다
        session = boto3.Session()  # Session 호출 결과를 세션 값으로 사용한다
        with closing(session.client("sts", region_name=BILLING_REGION, config=AWS_CONFIG)) as identity:  # 무료 한도 처리 후 자원을 정리할 수 있게 범위를 정한다
            if identity.get_caller_identity()["Account"] != account:  # 계정 값이 비교 기준과 일치하는지 확인한다
                raise failure(409, "FREE_TIER_ACCOUNT_MISMATCH", "AWS 자격 증명의 계정이 등록 계정과 다릅니다.")  # 무료 한도 처리를 중단하고 FREE_TIER_ACCOUNT_MISMATCH 오류를 알린다
        with closing(session.client("freetier", region_name=BILLING_REGION, config=AWS_CONFIG)) as freetier:  # 무료 한도 처리 후 자원을 정리할 수 있게 범위를 정한다
            pages = freetier.get_paginator("get_free_tier_usage").paginate(PaginationConfig={"PageSize": 1000})  # get_paginator 호출 결과를 페이지 목록 값으로 사용한다
            usages = [FreeTierUsage.model_validate(item) for page in pages for item in page["freeTierUsages"]]  # usages 값을 결정할 조건을 비교한다
            return usages, fetch_credit(freetier, account)  # 무료 한도 처리 결과를 호출부에 반환한다
    except ClientError as exc:  # 무료 한도에서 ClientError을 받아 처리한다
        code = exc.response.get("Error", {}).get("Code")  # 오류 항목을 읽어 코드 값으로 사용한다
        if code in {"AccessDenied", "AccessDeniedException", "UnauthorizedOperation", "ForbiddenException"}:  # 코드 조건에 따라 무료 한도 처리를 나눈다
            raise failure(503, "FREE_TIER_AWS_FORBIDDEN", "관리 AWS 자격 증명의 Free Tier 조회 권한을 확인하세요.") from None  # 무료 한도 처리를 중단하고 FREE_TIER_AWS_FORBIDDEN 오류를 알린다
        logger.warning("Free Tier AWS request failed (%s)", type(exc).__name__)  # 무료 한도 처리 중 확인한 내용을 로그에 남긴다
    except (BotoCoreError, KeyError, ValueError, TypeError) as exc:  # 무료 한도에서 BotoCoreError, KeyError, ValueError을 받아 처리한다
        logger.warning("Free Tier AWS response unavailable (%s)", type(exc).__name__)  # 무료 한도 처리 중 확인한 내용을 로그에 남긴다
    raise failure(503, "FREE_TIER_AWS_UNAVAILABLE", "AWS 무료 한도 사용량을 수집하지 못했습니다.")  # 무료 한도 처리를 중단하고 FREE_TIER_AWS_UNAVAILABLE 오류를 알린다


def refresh_snapshot(account: str) -> FreeTierSnapshot:  # 무료 한도에서 스냅샷을 새로 고친다
    with connect() as conn:  # 무료 한도 처리 후 자원을 정리할 수 있게 범위를 정한다
        locked = conn.execute(  # 무료 한도의 SQL과 인수를 DB에 전달한다
            "SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 0))", (f"albatross.free_tier.{account}",),  # 무료 한도 조회 결과에 포함할 열을 선택한다
        ).fetchone()  # fetchone를 refresh_snapshot 처리에 사용한다
        if not locked[0]:  # locked 조건이 성립하지 않는 경우를 처리한다
            raise failure(409, "FREE_TIER_REFRESH_IN_PROGRESS", "같은 AWS 계정의 사용량을 새로고침하고 있습니다.")  # 무료 한도 처리를 중단하고 FREE_TIER_REFRESH_IN_PROGRESS 오류를 알린다
        # Check the migration before making AWS calls, even when the cache is empty.
        conn.execute("SELECT credit FROM albatross_aws_free_tier_snapshot LIMIT 0")  # 무료 한도 조회 결과에 포함할 열을 선택한다
        month = billing_month(utc_now())  # billing_month 호출 결과를 month 값으로 사용한다
        usages, credit = fetch_usage_and_credit(account)  # usages, credit을 결과에서 나누어 받는다
        collected_at = utc_now()  # utc_now 호출 결과를 수집 시각 값으로 사용한다
        if billing_month(collected_at) != month:  # billing_month 값이 비교 기준과 일치하는지 확인한다
            raise failure(409, "FREE_TIER_MONTH_CHANGED", "AWS 청구월이 바뀌었습니다. 다시 새로고침하세요.")  # 무료 한도 처리를 중단하고 FREE_TIER_MONTH_CHANGED 오류를 알린다
        conn.execute(  # 무료 한도의 SQL과 인수를 DB에 전달한다
            # 본문 1행 · 무료 한도 본문을 구분한다
            # 본문 2행 · albatross_aws_free_tier_snapshot 기록을 추가한다
            # 본문 3행 · 무료 한도에서 열 순서에 맞춰 저장할 값을 바인딩한다
            # 본문 4행 · 무료 한도에서 같은 키가 이미 있을 때의 처리 방법을 정한다
            # 본문 5행 · 무료 한도에서 변경할 열과 값을 지정한다
            """
            INSERT INTO albatross_aws_free_tier_snapshot (account_id, billing_month, collected_at, usages, credit)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (account_id, billing_month) DO UPDATE
            SET collected_at = EXCLUDED.collected_at, usages = EXCLUDED.usages, credit = EXCLUDED.credit
            """,  # 무료 한도 본문을 구분한다
            (account, month, collected_at, Jsonb([usage.model_dump(mode="json") for usage in usages]),  # 무료 한도의 각 항목을 조건에 맞춰 변환한다
             Jsonb(credit.model_dump(mode="json"))),  # 무료 한도에서 Jsonb를 호출한다
        )  # refresh_snapshot의 인수 구성을 마친다
    return FreeTierSnapshot(billing_month=month.isoformat()[:7], collected_at=collected_at, usages=usages,  # FreeTierSnapshot 호출 결과를 반환한다
                            credit=credit, status="ready")  # 무료 한도의 credit을 정한다


@router.get("", response_model=FreeTierSnapshot, dependencies=[Depends(require_prod)])  # 무료 한도의 GET 요청을 아래 함수에 연결한다
def cached_usage(response: Response):  # 응답을 받아 무료 한도의 cached_usage 작업을 처리한다
    account = account_scope()  # account_scope 호출 결과를 계정 값으로 사용한다
    response.headers.update(NO_STORE)  # response.headers을 갱신한다
    try:  # 무료 한도 작업 중 발생할 예외를 이 범위에서 처리한다
        return load_snapshot(account, billing_month(utc_now()))  # load_snapshot 호출 결과를 반환한다
    except (psycopg.Error, ValueError) as exc:  # 무료 한도에서 Error, ValueError을 받아 처리한다
        logger.warning("Free Tier cache read failed (%s)", type(exc).__name__)  # 무료 한도 처리 중 확인한 내용을 로그에 남긴다
        raise failure(503, "FREE_TIER_CACHE_UNAVAILABLE", "저장된 AWS 무료 한도 사용량을 읽지 못했습니다.") from None  # 무료 한도 처리를 중단하고 FREE_TIER_CACHE_UNAVAILABLE 오류를 알린다


@router.post("/refresh", response_model=FreeTierSnapshot, dependencies=[Depends(require_prod), Depends(require_same_origin)])  # 무료 한도의 POST 요청을 아래 함수에 연결한다
def refresh_usage(response: Response):  # 무료 한도에서 refresh 경로의 POST 요청을 처리한다
    account = account_scope()  # account_scope 호출 결과를 계정 값으로 사용한다
    response.headers.update(NO_STORE)  # response.headers을 갱신한다
    try:  # 무료 한도 작업 중 발생할 예외를 이 범위에서 처리한다
        return refresh_snapshot(account)  # refresh_snapshot 호출 결과를 반환한다
    except (psycopg.Error, ValueError) as exc:  # 무료 한도에서 Error, ValueError을 받아 처리한다
        logger.warning("Free Tier cache refresh failed (%s)", type(exc).__name__)  # 무료 한도 처리 중 확인한 내용을 로그에 남긴다
        raise failure(503, "FREE_TIER_CACHE_WRITE_FAILED", "AWS 무료 한도 사용량을 저장하지 못했습니다.") from None  # 무료 한도 처리를 중단하고 FREE_TIER_CACHE_WRITE_FAILED 오류를 알린다


def main():  # 무료 한도에서 명령행 인수를 받아 요청한 작업을 실행한다
    parser = argparse.ArgumentParser(description="Initialize the AWS Free Tier cache in the management database.")  # parser 값을 결정할 조건을 비교한다
    parser.add_argument("command", choices=("init",))  # 무료 한도에서 add_argument을 호출한다
    parser.parse_args()  # 무료 한도에서 parse_args을 호출한다
    try:  # 무료 한도 작업 중 발생할 예외를 이 범위에서 처리한다
        with connect() as conn:  # 무료 한도 처리 후 자원을 정리할 수 있게 범위를 정한다
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('albatross.free_tier.schema', 0))")  # 여러 프로세스의 무료 한도 초기화가 겹치지 않도록 직렬화한다
            conn.execute(Path(__file__).with_name("aws_free_tier_schema.sql").read_text(encoding="utf-8"))  # 무료 한도의 SQL과 인수를 DB에 전달한다
    except (OSError, ValueError, psycopg.Error):  # 무료 한도에서 OSError, ValueError, Error을 받아 처리한다
        parser.exit(1, "Could not initialize the AWS Free Tier cache. Check the management database settings.\n")  # 무료 한도에서 exit을 호출한다


if __name__ == "__main__":  # 이름 값이 비교 기준과 일치하는지 확인한다
    main()  # 무료 한도에서 main을 호출한다
