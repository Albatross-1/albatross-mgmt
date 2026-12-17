"""One browser origin per console. Mutations add a tool header and JSON checks."""  # 요청 출처의 용도와 사용 조건을 설명한다

import os  # 요청 출처에 필요한 os 모듈을 불러온다
from urllib.parse import urlsplit  # urllib.parse에서 urlsplit을 가져온다

from fastapi import Request  # fastapi에서 Request을 가져온다


ORIGIN_MESSAGES = {  # 요청 출처의 ORIGIN_MESSAGES을 정한다
    "origin_conflict": "로그인과 실행기의 관리 화면 주소가 다릅니다. 관리 VM의 브라우저 주소 설정을 확인하세요.",  # origin_conflict 값에 표시할 문구를 연결한다
    "origin_invalid": "실행기에는 포트가 포함된 로컬 관리 화면 주소가 필요합니다. SSH 포워딩 주소를 확인하세요.",  # 출처 유효하지 않은 값에 표시할 문구를 연결한다
}  # 요청 출처의 처리 범위를 닫는다


class OriginConfigurationError(ValueError):  # 요청 출처 관련 데이터와 동작을 OriginConfigurationError 클래스에 모은다
    pass  # 이 분기에서는 추가 처리 없이 진행한다


def browser_origin() -> str:  # 요청 출처의 browser_origin 결과를 str 형식으로 반환한다
    # The existing per-VM override has precedence, as in the team Compose file.
    return os.getenv("MGMT_AUTH_ORIGIN") or os.getenv("MGMT_HTTP_ORIGIN", "")  # getenv 호출 결과를 반환한다


def management_origin(request: Request) -> str:  # 요청 출처의 management_origin 결과를 str 형식으로 반환한다
    return browser_origin() or f"{request.url.scheme}://{request.url.netloc}"  # browser_origin 호출 결과를 반환한다


def operation_origin() -> str:  # 요청 출처의 operation_origin 결과를 str 형식으로 반환한다
    configured = browser_origin()  # browser_origin 호출 결과를 설정 여부 값으로 사용한다
    legacy = os.getenv("MGMT_TERRAFORM_ORIGIN")  # legacy를 MGMT_TERRAFORM_ORIGIN에서 읽는다
    if configured and legacy and configured != legacy:  # 설정 여부 값이 비교 기준과 일치하는지 확인한다
        raise OriginConfigurationError("origin_conflict")  # 요청 출처 처리를 중단하고 origin_conflict 오류를 알린다
    origin = configured or legacy or ""  # 출처 값을 결정할 조건을 비교한다
    try:  # 요청 출처 작업 중 발생할 예외를 이 범위에서 처리한다
        url = urlsplit(origin)  # urlsplit 호출 결과를 URL 값으로 사용한다
        valid = (url.scheme in ("http", "https") and origin == f"{url.scheme}://{url.netloc}"  # 유효한 값을 결정할 조건을 비교한다
                 and url.hostname in ("127.0.0.1", "localhost", "::1")  # url.hostname 조건도 함께 만족해야 한다
                 and url.username is None and url.port is not None)  # url.username 값이 있는지 확인한다
    except ValueError:  # 요청 출처에서 ValueError을 받아 처리한다
        valid = False  # 유효한을 거짓으로 설정한다
    if not valid:  # 유효한 조건이 성립하지 않는 경우를 처리한다
        raise OriginConfigurationError("origin_invalid")  # 요청 출처 처리를 중단하고 origin_invalid 오류를 알린다
    return origin  # 출처를 호출부에 반환한다


def matches_origin(request: Request, expected: str) -> bool:  # 요청 출처에서 origin 조건을 확인한다
    # Only cache within this request and for the exact origin already checked.
    if getattr(request.state, "verified_console_origin", None) == expected:  # getattr 값이 비교 기준과 일치하는지 확인한다
        return True  # 요청 출처 조건의 판정 결과를 참으로 반환한다
    if (request.headers.getlist("origin") != [expected]  # 출처 값이 비교 기준과 일치하는지 확인한다
            or request.headers.getlist("sec-fetch-site") not in ([], ["same-origin"])):  # 앞 조건이 거짓이면 이 조건도 검사한다
        return False  # 요청 출처 조건의 판정 결과를 거짓으로 반환한다
    request.state.verified_console_origin = expected  # 요청 출처의 request.state.verified_console_origin을 정한다
    return True  # 요청 출처 조건의 판정 결과를 참으로 반환한다


def permits_operation(request: Request, header: str) -> bool:  # 요청 출처에서 permits_operation 조건을 판정한다
    origin = operation_origin()  # operation_origin 호출 결과를 출처 값으로 사용한다
    content_types = request.headers.getlist("content-type")  # getlist 호출 결과를 content_types 값으로 사용한다
    return (matches_origin(request, origin)  # 요청 출처 처리 결과를 호출부에 반환한다
            and request.headers.getlist("host") == [urlsplit(origin).netloc]  # 호스트 조건도 함께 만족해야 한다
            and request.headers.getlist(header) == ["1"]  # request.headers.getlist 조건도 함께 만족해야 한다
            and len(content_types) == 1  # len 조건도 함께 만족해야 한다
            and content_types[0].split(";")[0].strip() == "application/json")  # content_types 조건도 함께 만족해야 한다
