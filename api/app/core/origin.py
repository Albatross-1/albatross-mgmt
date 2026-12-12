"""One browser origin per console. Mutations add a tool header and JSON checks."""

import os
from urllib.parse import urlsplit

from fastapi import Request


ORIGIN_MESSAGES = {
    "origin_conflict": "로그인과 실행기의 관리 화면 주소가 다릅니다. 관리 VM의 브라우저 주소 설정을 확인하세요.",
    "origin_invalid": "실행기에는 포트가 포함된 로컬 관리 화면 주소가 필요합니다. SSH 포워딩 주소를 확인하세요.",
}


class OriginConfigurationError(ValueError):
    pass


def browser_origin() -> str:
    # The existing per-VM override has precedence, as in the team Compose file.
    return os.getenv("MGMT_AUTH_ORIGIN") or os.getenv("MGMT_HTTP_ORIGIN", "")


def management_origin(request: Request) -> str:
    return browser_origin() or f"{request.url.scheme}://{request.url.netloc}"


def operation_origin() -> str:
    configured = browser_origin()
    legacy = os.getenv("MGMT_TERRAFORM_ORIGIN")
    if configured and legacy and configured != legacy:
        raise OriginConfigurationError("origin_conflict")
    origin = configured or legacy or ""
    try:
        url = urlsplit(origin)
        valid = (url.scheme in ("http", "https") and origin == f"{url.scheme}://{url.netloc}"
                 and url.hostname in ("127.0.0.1", "localhost", "::1")
                 and url.username is None and url.port is not None)
    except ValueError:
        valid = False
    if not valid:
        raise OriginConfigurationError("origin_invalid")
    return origin


def matches_origin(request: Request, expected: str) -> bool:
    # Only cache within this request and for the exact origin already checked.
    if getattr(request.state, "verified_console_origin", None) == expected:
        return True
    if (request.headers.getlist("origin") != [expected]
            or request.headers.getlist("sec-fetch-site") not in ([], ["same-origin"])):
        return False
    request.state.verified_console_origin = expected
    return True


def permits_operation(request: Request, header: str) -> bool:
    origin = operation_origin()
    content_types = request.headers.getlist("content-type")
    return (matches_origin(request, origin)
            and request.headers.getlist("host") == [urlsplit(origin).netloc]
            and request.headers.getlist(header) == ["1"]
            and len(content_types) == 1
            and content_types[0].split(";")[0].strip() == "application/json")
