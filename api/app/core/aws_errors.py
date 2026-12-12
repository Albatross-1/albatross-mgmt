"""Map AWS read failures to the same public error in every management view."""

import logging
from contextlib import contextmanager

from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    CredentialRetrievalError,
    NoCredentialsError,
    PartialCredentialsError,
    ProfileNotFound,
    SSOTokenLoadError,
    UnauthorizedSSOTokenError,
)

from ..inventory import MultipleProjectVpcs
from .http import error

logger = logging.getLogger(__name__)


@contextmanager
def aws_read_errors(describe_access: str, operation: str):
    auth_message = "관리 백엔드의 AWS 프로필 또는 IAM 역할 인증을 확인하세요."
    try:
        yield
    except MultipleProjectVpcs:
        raise error(409, "AWS_VPC_AMBIGUOUS", "같은 Project 태그를 가진 VPC가 둘 이상 있어 대상을 선택할 수 없습니다.") from None
    except ProfileNotFound:
        raise error(503, "AWS_CREDENTIALS", "관리 VM에 설정된 AWS 프로필을 찾을 수 없습니다. VM의 AWS_PROFILE과 AWS 설정을 확인하세요.") from None
    except (CredentialRetrievalError, SSOTokenLoadError, UnauthorizedSSOTokenError):
        raise error(503, "AWS_CREDENTIALS", "AWS 자격 증명을 불러오지 못했습니다. 팀 웹 로그인을 다시 하거나 VM의 AWS 프로필을 확인하세요.") from None
    except (NoCredentialsError, PartialCredentialsError):
        raise error(503, "AWS_CREDENTIALS", auth_message) from None
    except ClientError as exc:
        code = exc.response["Error"]["Code"]
        logger.warning("AWS %s call failed with %s", operation, code)
        if code in {"ExpiredToken", "ExpiredTokenException", "AuthFailure", "InvalidClientTokenId", "UnrecognizedClientException", "RequestExpired"}:
            raise error(503, "AWS_CREDENTIALS", auth_message) from None
        if code in {"UnauthorizedOperation", "AccessDenied", "AccessDeniedException"}:
            raise error(503, "AWS_DESCRIBE_FORBIDDEN", describe_access) from None
        raise error(502, "AWS_QUERY_FAILED", "AWS " + operation + " 조회에 실패했습니다. 잠시 후 다시 조회하세요.") from None
    except BotoCoreError as exc:
        logger.warning("AWS %s connection failed with %s", operation, type(exc).__name__)
        raise error(502, "AWS_CONNECTION_FAILED", "관리 백엔드의 AWS API 연결과 리전 설정을 확인하세요.") from None
