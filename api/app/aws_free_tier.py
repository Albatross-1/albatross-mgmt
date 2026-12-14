import argparse
import configparser
import json
import logging
import os
import re
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal

import boto3
import psycopg
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, HTTPException, Response
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from .auth import require_same_origin
from .database_settings import database_dsn


router = APIRouter(prefix="/api/aws/free-tier-usage")
logger = logging.getLogger(__name__)
BILLING_REGION = "us-east-1"
AWS_CONFIG = Config(connect_timeout=3, read_timeout=8, retries={"mode": "standard", "total_max_attempts": 2})
ACCOUNT_ID = re.compile(r"[0-9]{12}")
NO_STORE = {"Cache-Control": "no-store"}


class FreeTierUsage(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False, validate_by_name=True)

    service: str | None = None
    usage_type: str | None = Field(default=None, validation_alias="usageType")
    operation: str | None = None
    region: str | None = None
    unit: str | None = None
    free_tier_type: str | None = Field(default=None, validation_alias="freeTierType")
    actual_usage: float | None = Field(default=None, validation_alias="actualUsageAmount")
    forecast_usage: float | None = Field(default=None, validation_alias="forecastedUsageAmount")
    limit: float | None = None


class FreeTierCredit(BaseModel):
    status: Literal["ready", "unavailable"]
    remaining_amount: float | None = Field(default=None, strict=True, ge=0, allow_inf_nan=False)
    currency: str | None = Field(default=None, strict=True, pattern=r"^[A-Z]{3}$")
    collected_at: AwareDatetime | None = None


class FreeTierSnapshot(BaseModel):
    billing_month: str
    collected_at: AwareDatetime | None = None
    usages: list[FreeTierUsage] = Field(default_factory=list)
    status: Literal["ready", "not_collected"] = "not_collected"
    credit: FreeTierCredit | None = Field(default=None, exclude_if=lambda credit: credit is None)


def failure(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message}, headers=NO_STORE)


def require_prod():
    if os.getenv("MGMT_ENV") != "prod":
        raise failure(404, "FREE_TIER_DISABLED", "운영 환경에서 AWS 무료 한도 사용량을 조회할 수 있습니다.")


def utc_now() -> datetime:
    return datetime.now(UTC)


def billing_month(instant: datetime) -> date:
    return instant.astimezone(UTC).date().replace(day=1)


def team_login_account() -> str:
    # team_setup switches login-home atomically after verifying the AWS account.
    # Read only the active CLI profile. Never run credential_process on a cache GET.
    profile = configparser.RawConfigParser()
    try:
        config = Path(os.environ["AWS_CONFIG_FILE"]).parent / "login-home" / "config"
        profile.read_string(config.read_text(encoding="utf-8"))
        session = profile.get("profile albatross", "login_session", fallback="")
        match = re.fullmatch(r"arn:aws(?:-[a-z0-9-]+)?:(?:iam|sts)::([0-9]{12}):\S+", session)
        if match:
            return match[1]
    except (KeyError, OSError, ValueError, configparser.Error):
        pass
    raise failure(503, "FREE_TIER_ACCOUNT_UNCONFIGURED", "관리 콘솔에서 AWS 연결을 확인하세요.")


def account_scope() -> str:
    configured = os.getenv("MGMT_AWS_ACCOUNT_ID", "").strip()
    if os.getenv("AWS_PROFILE") == "albatross-team":
        account = team_login_account()
        if configured and configured != account:
            raise failure(503, "FREE_TIER_ACCOUNT_UNCONFIGURED", "AWS 로그인 계정과 관리 계정이 다릅니다.")
        return account
    if configured and ACCOUNT_ID.fullmatch(configured):
        return configured
    if not configured and (registry := os.getenv("MGMT_TERRAFORM_TARGETS_FILE")):
        try:
            rows = json.loads(Path(registry).read_bytes())
            accounts = {row.get("workload_aws_account_id", row.get("aws_account_id")) for row in rows}
            if len(accounts) == 1:
                account = next(iter(accounts))
                if isinstance(account, str) and ACCOUNT_ID.fullmatch(account):
                    return account
        except (OSError, ValueError, TypeError, AttributeError):
            pass
    raise failure(503, "FREE_TIER_ACCOUNT_UNCONFIGURED", "관리 AWS 계정 범위를 확인하세요.")


def connect():
    return psycopg.connect(database_dsn(), connect_timeout=4)


def load_snapshot(account: str, month: date) -> FreeTierSnapshot:
    month_key = month.isoformat()[:7]
    with connect() as conn:
        row = conn.execute(
            "SELECT collected_at, usages, credit FROM albatross_aws_free_tier_snapshot "
            "WHERE account_id = %s AND billing_month = %s",
            (account, month),
        ).fetchone()
    if row is None:
        return FreeTierSnapshot(billing_month=month_key)
    return FreeTierSnapshot(billing_month=month_key, collected_at=row[0], usages=row[1], credit=row[2], status="ready")


def fetch_credit(freetier, account: str) -> FreeTierCredit:
    try:
        plan = freetier.get_account_plan_state()
        balance = plan.get("accountPlanRemainingCredits")
        if plan.get("accountId") == account and isinstance(balance, dict):
            amount, currency = balance.get("amount"), balance.get("unit")
            if amount is not None and currency is not None:
                return FreeTierCredit(status="ready", remaining_amount=amount, currency=currency, collected_at=utc_now())
    except (BotoCoreError, ClientError, AttributeError, TypeError, ValueError) as exc:
        logger.warning("Free Tier credit balance unavailable (%s)", type(exc).__name__)
    return FreeTierCredit(status="unavailable")


def fetch_usage_and_credit(account: str) -> tuple[list[FreeTierUsage], FreeTierCredit]:
    try:
        session = boto3.Session()
        with closing(session.client("sts", region_name=BILLING_REGION, config=AWS_CONFIG)) as identity:
            if identity.get_caller_identity()["Account"] != account:
                raise failure(409, "FREE_TIER_ACCOUNT_MISMATCH", "AWS 자격 증명의 계정이 등록 계정과 다릅니다.")
        with closing(session.client("freetier", region_name=BILLING_REGION, config=AWS_CONFIG)) as freetier:
            pages = freetier.get_paginator("get_free_tier_usage").paginate(PaginationConfig={"PageSize": 1000})
            usages = [FreeTierUsage.model_validate(item) for page in pages for item in page["freeTierUsages"]]
            return usages, fetch_credit(freetier, account)
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")
        if code in {"AccessDenied", "AccessDeniedException", "UnauthorizedOperation", "ForbiddenException"}:
            raise failure(503, "FREE_TIER_AWS_FORBIDDEN", "관리 AWS 자격 증명의 Free Tier 조회 권한을 확인하세요.") from None
        logger.warning("Free Tier AWS request failed (%s)", type(exc).__name__)
    except (BotoCoreError, KeyError, ValueError, TypeError) as exc:
        logger.warning("Free Tier AWS response unavailable (%s)", type(exc).__name__)
    raise failure(503, "FREE_TIER_AWS_UNAVAILABLE", "AWS 무료 한도 사용량을 수집하지 못했습니다.")


def refresh_snapshot(account: str) -> FreeTierSnapshot:
    with connect() as conn:
        locked = conn.execute(
            "SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 0))", (f"albatross.free_tier.{account}",),
        ).fetchone()
        if not locked[0]:
            raise failure(409, "FREE_TIER_REFRESH_IN_PROGRESS", "같은 AWS 계정의 사용량을 새로고침하고 있습니다.")
        # Check the migration before making AWS calls, even when the cache is empty.
        conn.execute("SELECT credit FROM albatross_aws_free_tier_snapshot LIMIT 0")
        month = billing_month(utc_now())
        usages, credit = fetch_usage_and_credit(account)
        collected_at = utc_now()
        if billing_month(collected_at) != month:
            raise failure(409, "FREE_TIER_MONTH_CHANGED", "AWS 청구월이 바뀌었습니다. 다시 새로고침하세요.")
        conn.execute(
            """
            INSERT INTO albatross_aws_free_tier_snapshot (account_id, billing_month, collected_at, usages, credit)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (account_id, billing_month) DO UPDATE
            SET collected_at = EXCLUDED.collected_at, usages = EXCLUDED.usages, credit = EXCLUDED.credit
            """,
            (account, month, collected_at, Jsonb([usage.model_dump(mode="json") for usage in usages]),
             Jsonb(credit.model_dump(mode="json"))),
        )
    return FreeTierSnapshot(billing_month=month.isoformat()[:7], collected_at=collected_at, usages=usages,
                            credit=credit, status="ready")


@router.get("", response_model=FreeTierSnapshot, dependencies=[Depends(require_prod)])
def cached_usage(response: Response):
    account = account_scope()
    response.headers.update(NO_STORE)
    try:
        return load_snapshot(account, billing_month(utc_now()))
    except (psycopg.Error, ValueError) as exc:
        logger.warning("Free Tier cache read failed (%s)", type(exc).__name__)
        raise failure(503, "FREE_TIER_CACHE_UNAVAILABLE", "저장된 AWS 무료 한도 사용량을 읽지 못했습니다.") from None


@router.post("/refresh", response_model=FreeTierSnapshot, dependencies=[Depends(require_prod), Depends(require_same_origin)])
def refresh_usage(response: Response):
    account = account_scope()
    response.headers.update(NO_STORE)
    try:
        return refresh_snapshot(account)
    except (psycopg.Error, ValueError) as exc:
        logger.warning("Free Tier cache refresh failed (%s)", type(exc).__name__)
        raise failure(503, "FREE_TIER_CACHE_WRITE_FAILED", "AWS 무료 한도 사용량을 저장하지 못했습니다.") from None


def main():
    parser = argparse.ArgumentParser(description="Initialize the AWS Free Tier cache in the management database.")
    parser.add_argument("command", choices=("init",))
    parser.parse_args()
    try:
        with connect() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('albatross.free_tier.schema', 0))")
            conn.execute(Path(__file__).with_name("aws_free_tier_schema.sql").read_text(encoding="utf-8"))
    except (OSError, ValueError, psycopg.Error):
        parser.exit(1, "Could not initialize the AWS Free Tier cache. Check the management database settings.\n")


if __name__ == "__main__":
    main()
