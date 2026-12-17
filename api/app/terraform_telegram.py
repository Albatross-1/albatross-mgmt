"""Keep Telegram credentials on the API side of the Terraform sandbox boundary."""  # Telegram 알림 설정의 용도와 사용 조건을 설명한다

import re  # Telegram 알림 설정에 필요한 re 모듈을 불러온다
import stat  # Telegram 알림 설정에 필요한 stat 모듈을 불러온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from uuid import UUID  # uuid에서 UUID를 가져온다

from botocore.exceptions import BotoCoreError, ClientError  # botocore.exceptions에서 BotoCoreError, ClientError을 가져온다
from pydantic import BaseModel, ConfigDict, SecretStr  # pydantic에서 BaseModel 등 3개 이름을 가져온다

SECRET_FILE = Path("/run/secrets/console-auth/telegram.json")  # Path 호출 결과를 비밀 값 파일 값으로 사용한다
DEFAULT_PREFIX = "/albatross-amazon/telegram"  # 기본 접두사를 현재 값에 맞춰 구성한다
CONFIGURATIONS = {"target-v2-amazon", "target-v2-ubuntu"}  # Telegram 알림 설정의 CONFIGURATIONS을 정한다
MESSAGES = {  # Telegram 알림 설정의 MESSAGES을 정한다
    "telegram_invalid": "관리 VM의 deploy/.env에 Telegram 봇 토큰과 숫자 채팅 ID를 함께 입력하거나 두 값을 모두 비운 뒤 update를 실행하세요.",  # telegram_invalid 값에 표시할 문구를 연결한다
    "telegram_prefix_mismatch": "Telegram SSM 경로가 다릅니다. deploy/.env의 TELEGRAM_SSM_PREFIX와 Terraform의 telegram_ssm_prefix를 맞춰 주세요.",  # telegram_prefix_mismatch 항목에 대응하는 값을 지정한다
    "telegram_changed": "계획 확인 후 Telegram 설정이 바뀌었습니다. 계획을 다시 확인하세요.",  # telegram_changed 값에 표시할 문구를 연결한다
    "telegram_sync_failed": "Telegram 설정을 저장하지 못해 인프라 적용을 시작하지 않았습니다. SSM 읽기·쓰기 권한과 SecureString 형식을 확인하고 다시 시도하세요.",  # telegram_sync_failed 항목에 대응하는 값을 지정한다
}  # Telegram 알림 설정의 처리 범위를 닫는다


class TelegramError(Exception):  # Telegram 알림 설정 관련 데이터와 동작을 TelegramError 클래스에 모은다
    """Only a fixed code, never a provider response or validation input."""  # Telegram 알림 설정의 용도와 사용 조건을 설명한다


class TelegramSettings(BaseModel):  # Telegram 알림 설정 요청이나 응답에서 TelegramSettings을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, frozen=True)  # 모델에 정의하지 않은 필드를 거부한다
    generation: UUID  # generation 필드의 자료형을 지정한다
    token: SecretStr  # 토큰 필드의 자료형을 지정한다
    chat: SecretStr  # chat 필드의 자료형을 지정한다
    prefix: str  # 접두사 필드의 자료형을 지정한다


def settings() -> TelegramSettings | None:  # Telegram 알림 설정의 settings 결과를 TelegramSettings | None 형식으로 반환한다
    try:  # Telegram 알림 설정 작업 중 발생할 예외를 이 범위에서 처리한다
        info = SECRET_FILE.lstat()  # lstat 호출 결과를 정보 값으로 사용한다
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:  # stat.S_ISREG 조건이 성립하지 않는 경우를 처리한다
            raise TelegramError("telegram_invalid")  # Telegram 알림 설정 처리를 중단하고 telegram_invalid 오류를 알린다
        data = TelegramSettings.model_validate_json(SECRET_FILE.read_bytes())  # model_validate_json 호출 결과를 데이터 값으로 사용한다
    except FileNotFoundError:  # Telegram 알림 설정에서 FileNotFoundError을 받아 처리한다
        return None  # Telegram 알림 설정 결과가 없음을 반환한다
    except (OSError, ValueError):  # Telegram 알림 설정에서 OSError, ValueError을 받아 처리한다
        raise TelegramError("telegram_invalid") from None  # Telegram 알림 설정 처리를 중단하고 telegram_invalid 오류를 알린다
    token = data.token.get_secret_value()  # get_secret_value 호출 결과를 토큰 값으로 사용한다
    chat = data.chat.get_secret_value().replace(" ", "")  # get_secret_value 호출 결과를 chat 값으로 사용한다
    if (not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token)  # re.fullmatch 조건이 성립하지 않는 경우를 처리한다
            or not re.fullmatch(r"-?[0-9]{5,20}(,-?[0-9]{5,20})*", chat)  # 앞 조건이 거짓이면 이 조건도 검사한다
            or max(len(token), len(chat)) > 4096):  # 앞 조건이 거짓이면 이 조건도 검사한다
        raise TelegramError("telegram_invalid")  # Telegram 알림 설정 처리를 중단하고 telegram_invalid 오류를 알린다
    return data  # 데이터를 호출부에 반환한다


def planned_generation(configuration_id: str, plan: dict) -> UUID | None:  # Telegram 알림 설정의 planned_generation 결과를 UUID | None 형식으로 반환한다
    # No calls to AWS while reviewing a plan. Only new monitoring nodes run cloud-init.
    if configuration_id not in CONFIGURATIONS or not any(  # 구성 ID 조건이 성립하지 않는 경우를 처리한다
        item.get("mode") == "managed" and item.get("type") == "aws_instance"  # Telegram 알림 설정에서 get을 호출한다
        and item.get("name") == "monitoring" and not item.get("module_address")  # 이름 조건도 함께 만족해야 한다
        and item["change"]["actions"] == ["create"] for item in plan.get("resource_changes", ())  # 변경 조건도 함께 만족해야 한다
    ):  # planned_generation의 인수 구성을 마친다
        return None  # Telegram 알림 설정 결과가 없음을 반환한다
    data = settings()  # settings 호출 결과를 데이터 값으로 사용한다
    if data is None:  # 데이터 값이 있는지 확인한다
        return None  # Telegram 알림 설정 결과가 없음을 반환한다
    # The editable Terraform directory cannot select where the operator's secret is sent.
    prefix = data.prefix or DEFAULT_PREFIX  # 접두사 값을 결정할 조건을 비교한다
    planned = plan.get("variables", {}).get("telegram_ssm_prefix", {}).get("value")  # 변수 목록 항목을 읽어 planned 값으로 사용한다
    if (planned != prefix or not re.fullmatch(r"/[A-Za-z0-9_./-]{2,100}", prefix)  # planned 값이 비교 기준과 일치하는지 확인한다
            or any(part in ("", ".", "..") for part in prefix[1:].split("/"))):  # 앞 조건이 거짓이면 이 조건도 검사한다
        raise TelegramError("telegram_prefix_mismatch")  # Telegram 알림 설정 처리를 중단하고 telegram_prefix_mismatch 오류를 알린다
    return data.generation  # data.generation을 호출부에 반환한다


def sync_parameters(session, region: str, generation: UUID) -> bool:  # Telegram 알림 설정에서 parameters을 동기화한다
    data = settings()  # settings 호출 결과를 데이터 값으로 사용한다
    if data is None or generation != data.generation:  # 데이터 값이 있는지 확인한다
        raise TelegramError("telegram_changed")  # Telegram 알림 설정 처리를 중단하고 telegram_changed 오류를 알린다
    prefix = data.prefix or DEFAULT_PREFIX  # 접두사 값을 결정할 조건을 비교한다
    desired = {  # Telegram 알림 설정의 desired를 정한다
        f"{prefix}/bot-token": data.token.get_secret_value(),  # 접두사를 sync_parameters 처리에 사용한다
        f"{prefix}/chat-id": data.chat.get_secret_value().replace(" ", ""),  # 접두사를 sync_parameters 처리에 사용한다
    }  # sync_parameters의 처리 범위를 닫는다
    try:  # Telegram 알림 설정 작업 중 발생할 예외를 이 범위에서 처리한다
        ssm = session.client("ssm", region_name=region)  # client 호출 결과를 SSM 값으로 사용한다
        response = ssm.get_parameters(Names=list(desired), WithDecryption=True)  # get_parameters 호출 결과를 응답 값으로 사용한다
        current = {parameter["Name"]: parameter for parameter in response["Parameters"]}  # 현재 값을 결정할 조건을 비교한다
        # Never implicitly convert a plaintext parameter or overwrite an unreadable one.
        if (set(response.get("InvalidParameters", [])) != desired.keys() - current.keys()  # InvalidParameters 값이 비교 기준과 일치하는지 확인한다
                or any(parameter["Type"] != "SecureString" for parameter in current.values())):  # 앞 조건이 거짓이면 이 조건도 검사한다
            raise TelegramError("telegram_sync_failed")  # Telegram 알림 설정 처리를 중단하고 telegram_sync_failed 오류를 알린다
        changed = False  # 변경된을 거짓으로 설정한다
        for name, value in desired.items():  # Telegram 알림 설정에서 name, value를 하나씩 처리한다
            if name in current and current[name]["Value"] == value:  # 값 값이 비교 기준과 일치하는지 확인한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            ssm.put_parameter(Name=name, Type="SecureString", Value=value, Overwrite=name in current)  # Telegram 알림 설정에서 put_parameter을 호출한다
            changed = True  # 변경된을 참으로 설정한다
        return changed  # 변경된을 호출부에 반환한다
    except (BotoCoreError, ClientError, KeyError, TypeError, ValueError):  # Telegram 알림 설정에서 BotoCoreError, ClientError, KeyError을 받아 처리한다
        raise TelegramError("telegram_sync_failed") from None  # Telegram 알림 설정 처리를 중단하고 telegram_sync_failed 오류를 알린다
