"""Keep Telegram credentials on the API side of the Terraform sandbox boundary."""

import re
import stat
from pathlib import Path
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError
from pydantic import BaseModel, ConfigDict, SecretStr

SECRET_FILE = Path("/run/secrets/console-auth/telegram.json")
DEFAULT_PREFIX = "/albatross-amazon/telegram"
CONFIGURATIONS = {"target-v2-amazon", "target-v2-ubuntu"}
MESSAGES = {
    "telegram_invalid": "관리 VM의 deploy/.env에 Telegram 봇 토큰과 숫자 채팅 ID를 함께 입력하거나 두 값을 모두 비운 뒤 update를 실행하세요.",
    "telegram_prefix_mismatch": "Telegram SSM 경로가 다릅니다. deploy/.env의 TELEGRAM_SSM_PREFIX와 Terraform의 telegram_ssm_prefix를 맞춰 주세요.",
    "telegram_changed": "계획 확인 후 Telegram 설정이 바뀌었습니다. 계획을 다시 확인하세요.",
    "telegram_sync_failed": "Telegram 설정을 저장하지 못해 인프라 적용을 시작하지 않았습니다. SSM 읽기·쓰기 권한과 SecureString 형식을 확인하고 다시 시도하세요.",
}


class TelegramError(Exception):
    """Only a fixed code, never a provider response or validation input."""


class TelegramSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, frozen=True)
    generation: UUID
    token: SecretStr
    chat: SecretStr
    prefix: str


def settings() -> TelegramSettings | None:
    try:
        info = SECRET_FILE.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
            raise TelegramError("telegram_invalid")
        data = TelegramSettings.model_validate_json(SECRET_FILE.read_bytes())
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise TelegramError("telegram_invalid") from None
    token = data.token.get_secret_value()
    chat = data.chat.get_secret_value().replace(" ", "")
    if (not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token)
            or not re.fullmatch(r"-?[0-9]{5,20}(,-?[0-9]{5,20})*", chat)
            or max(len(token), len(chat)) > 4096):
        raise TelegramError("telegram_invalid")
    return data


def planned_generation(configuration_id: str, plan: dict) -> UUID | None:
    # No calls to AWS while reviewing a plan. Only new monitoring nodes run cloud-init.
    if configuration_id not in CONFIGURATIONS or not any(
        item.get("mode") == "managed" and item.get("type") == "aws_instance"
        and item.get("name") == "monitoring" and not item.get("module_address")
        and item["change"]["actions"] == ["create"] for item in plan.get("resource_changes", ())
    ):
        return None
    data = settings()
    if data is None:
        return None
    # The editable Terraform directory cannot select where the operator's secret is sent.
    prefix = data.prefix or DEFAULT_PREFIX
    planned = plan.get("variables", {}).get("telegram_ssm_prefix", {}).get("value")
    if (planned != prefix or not re.fullmatch(r"/[A-Za-z0-9_./-]{2,100}", prefix)
            or any(part in ("", ".", "..") for part in prefix[1:].split("/"))):
        raise TelegramError("telegram_prefix_mismatch")
    return data.generation


def sync_parameters(session, region: str, generation: UUID) -> bool:
    data = settings()
    if data is None or generation != data.generation:
        raise TelegramError("telegram_changed")
    prefix = data.prefix or DEFAULT_PREFIX
    desired = {
        f"{prefix}/bot-token": data.token.get_secret_value(),
        f"{prefix}/chat-id": data.chat.get_secret_value().replace(" ", ""),
    }
    try:
        ssm = session.client("ssm", region_name=region)
        response = ssm.get_parameters(Names=list(desired), WithDecryption=True)
        current = {parameter["Name"]: parameter for parameter in response["Parameters"]}
        # Never implicitly convert a plaintext parameter or overwrite an unreadable one.
        if (set(response.get("InvalidParameters", [])) != desired.keys() - current.keys()
                or any(parameter["Type"] != "SecureString" for parameter in current.values())):
            raise TelegramError("telegram_sync_failed")
        changed = False
        for name, value in desired.items():
            if name in current and current[name]["Value"] == value:
                continue
            ssm.put_parameter(Name=name, Type="SecureString", Value=value, Overwrite=name in current)
            changed = True
        return changed
    except (BotoCoreError, ClientError, KeyError, TypeError, ValueError):
        raise TelegramError("telegram_sync_failed") from None
