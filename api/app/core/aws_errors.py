"""Map AWS read failures to the same public error in every management view."""  # AWS 오류의 용도와 사용 조건을 설명한다

import logging  # AWS 오류에 필요한 logging 모듈을 불러온다
from contextlib import contextmanager  # contextlib에서 contextmanager을 가져온다

from botocore.exceptions import (  # botocore.exceptions 모듈에서 AWS 오류에 필요한 이름을 가져온다
    BotoCoreError,  # BotoCoreError을 관련 항목에 포함한다
    ClientError,  # 클라이언트 오류를 관련 항목에 포함한다
    CredentialRetrievalError,  # CredentialRetrievalError을 관련 항목에 포함한다
    NoCredentialsError,  # NoCredentialsError을 관련 항목에 포함한다
    PartialCredentialsError,  # PartialCredentialsError을 관련 항목에 포함한다
    ProfileNotFound,  # ProfileNotFound를 관련 항목에 포함한다
    SSOTokenLoadError,  # SSOTokenLoadError을 관련 항목에 포함한다
    UnauthorizedSSOTokenError,  # UnauthorizedSSOTokenError을 관련 항목에 포함한다
)  # AWS 오류의 인수 구성을 마친다

from ..inventory import MultipleProjectVpcs  # inventory에서 MultipleProjectVpcs을 가져온다
from .http import error  # http에서 error을 가져온다

logger = logging.getLogger(__name__)  # 모듈 이름으로 AWS 오류 로그를 구분한다


@contextmanager  # 작업 전후의 자원 관리를 한 곳에서 처리한다
def aws_read_errors(describe_access: str, operation: str):  # describe_access, operation을 받아 AWS 오류의 aws_read_errors 작업을 처리한다
    auth_message = "관리 백엔드의 AWS 프로필 또는 IAM 역할 인증을 확인하세요."  # AWS 오류의 인증 메시지를 정한다
    try:  # AWS 오류 작업 중 발생할 예외를 이 범위에서 처리한다
        yield  # AWS 오류 결과를 하나씩 넘기고 다음 호출을 기다린다
    except MultipleProjectVpcs:  # AWS 오류에서 처리 중 발생한 오류를 받아 처리한다
        raise error(409, "AWS_VPC_AMBIGUOUS", "같은 Project 태그를 가진 VPC가 둘 이상 있어 대상을 선택할 수 없습니다.") from None  # AWS 오류 처리를 중단하고 AWS_VPC_AMBIGUOUS 오류를 알린다
    except ProfileNotFound:  # AWS 오류에서 처리 중 발생한 오류를 받아 처리한다
        raise error(503, "AWS_CREDENTIALS", "관리 VM에 설정된 AWS 프로필을 찾을 수 없습니다. VM의 AWS_PROFILE과 AWS 설정을 확인하세요.") from None  # AWS 오류 처리를 중단하고 AWS_CREDENTIALS 오류를 알린다
    except (CredentialRetrievalError, SSOTokenLoadError, UnauthorizedSSOTokenError):  # AWS 오류에서 CredentialRetrievalError, SSOTokenLoadError, UnauthorizedSSOTokenError을 받아 처리한다
        raise error(503, "AWS_CREDENTIALS", "AWS 자격 증명을 불러오지 못했습니다. 팀 웹 로그인을 다시 하거나 VM의 AWS 프로필을 확인하세요.") from None  # AWS 오류 처리를 중단하고 AWS_CREDENTIALS 오류를 알린다
    except (NoCredentialsError, PartialCredentialsError):  # AWS 오류에서 NoCredentialsError, PartialCredentialsError을 받아 처리한다
        raise error(503, "AWS_CREDENTIALS", auth_message) from None  # AWS 오류 처리를 중단하고 AWS_CREDENTIALS 오류를 알린다
    except ClientError as exc:  # AWS 오류에서 ClientError을 받아 처리한다
        code = exc.response["Error"]["Code"]  # AWS 오류의 코드를 정한다
        logger.warning("AWS %s call failed with %s", operation, code)  # AWS 오류 처리 중 확인한 내용을 로그에 남긴다
        if code in {"ExpiredToken", "ExpiredTokenException", "AuthFailure", "InvalidClientTokenId", "UnrecognizedClientException", "RequestExpired"}:  # 코드 조건에 따라 AWS 오류 처리를 나눈다
            raise error(503, "AWS_CREDENTIALS", auth_message) from None  # AWS 오류 처리를 중단하고 AWS_CREDENTIALS 오류를 알린다
        if code in {"UnauthorizedOperation", "AccessDenied", "AccessDeniedException"}:  # 코드 조건에 따라 AWS 오류 처리를 나눈다
            raise error(503, "AWS_DESCRIBE_FORBIDDEN", describe_access) from None  # AWS 오류 처리를 중단하고 AWS_DESCRIBE_FORBIDDEN 오류를 알린다
        raise error(502, "AWS_QUERY_FAILED", "AWS " + operation + " 조회에 실패했습니다. 잠시 후 다시 조회하세요.") from None  # AWS 오류 처리를 중단하고 AWS_QUERY_FAILED 오류를 알린다
    except BotoCoreError as exc:  # AWS 오류에서 BotoCoreError을 받아 처리한다
        logger.warning("AWS %s connection failed with %s", operation, type(exc).__name__)  # AWS 오류 처리 중 확인한 내용을 로그에 남긴다
        raise error(502, "AWS_CONNECTION_FAILED", "관리 백엔드의 AWS API 연결과 리전 설정을 확인하세요.") from None  # AWS 오류 처리를 중단하고 AWS_CONNECTION_FAILED 오류를 알린다
