import http.client  # 예시 웹에 필요한 http.client 모듈을 불러온다
import re  # 예시 웹에 필요한 re 모듈을 불러온다
import ssl  # 예시 웹에 필요한 ssl 모듈을 불러온다
from contextlib import closing  # contextlib에서 closing을 가져온다
from urllib.parse import urlsplit  # urllib.parse에서 urlsplit을 가져온다

from .traffic import Edge, PROBE_TIMEOUT_SECONDS, TlsAlbConnection  # traffic에서 Edge 등 3개 이름을 가져온다

MAX_RESPONSE_BYTES = 6 * 1024 * 1024  # 예시 웹의 MAX_RESPONSE_BYTES을 정한다
PAGES = {"", "index.html", "login", "signup", "recover-password", "reset-password", "vite.svg", "favicon.ico"}  # 예시 웹의 페이지 목록을 정한다
STATIC_ASSET = re.compile(r"assets/(?:[a-zA-Z0-9_-]+/)*[a-zA-Z0-9_-][a-zA-Z0-9_.-]*\.(?:css|js|svg|png|jpe?g|gif|webp|ico|woff2?|ttf|json)")  # STATIC_ASSET 검사에 쓸 정규식을 미리 컴파일한다
MEDIA_TYPES = {  # 예시 웹의 MEDIA_TYPES을 정한다
    "text/html", "text/css", "text/javascript", "application/javascript", "application/json",  # 문자열을 예시 웹 처리에 사용한다
    "image/svg+xml", "image/png", "image/jpeg", "image/gif", "image/webp", "image/x-icon",  # 이미지를 예시 웹 처리에 사용한다
    "font/woff", "font/woff2", "font/ttf", "application/octet-stream",  # font을 예시 웹 처리에 사용한다
}  # 예시 웹의 처리 범위를 닫는다


def example_path(resource: str) -> str | None:  # 예시 웹의 example_path 결과를 str | None 형식으로 반환한다
    if resource in PAGES or (len(resource) <= 320 and STATIC_ASSET.fullmatch(resource)):  # 리소스 조건에 따라 예시 웹 처리를 나눈다
        return "/" + resource  # 예시 웹 처리 결과를 호출부에 반환한다
    return None  # 예시 웹 결과가 없음을 반환한다


def read_example_page(edge: Edge, origin: str, ca_file: str | None, path: str) -> tuple[bytes, str] | None:  # 예시 웹에서 example_page를 읽는다
    url = urlsplit(origin)  # urlsplit 호출 결과를 URL 값으로 사용한다
    if (not url.hostname or url.scheme not in {"http", "https"} or url.username is not None  # url.hostname 값이 있는지 확인한다
            or url.path not in {"", "/"} or url.query or url.fragment):  # 앞 조건이 거짓이면 이 조건도 검사한다
        raise ValueError("Invalid example origin")  # 예시 웹에서 ValueError을 호출부에 전달한다
    if not edge.dns_name or ca_file and url.scheme != "https":  # edge.dns_name 값이 비교 기준과 일치하는지 확인한다
        raise ValueError("Expected a discovered ALB and a compatible protocol")  # 예시 웹에서 ValueError을 호출부에 전달한다
    if url.scheme == "https":  # url.scheme 값이 비교 기준과 일치하는지 확인한다
        connection = TlsAlbConnection(edge.dns_name, url.hostname, url.port, ssl.create_default_context(cafile=ca_file))  # TlsAlbConnection 호출 결과를 연결 값으로 사용한다
    else:  # 예시 웹에서 앞 조건에 해당하지 않는 경우를 처리한다
        connection = http.client.HTTPConnection(edge.dns_name, url.port, timeout=PROBE_TIMEOUT_SECONDS)  # HTTPConnection 호출 결과를 연결 값으로 사용한다

    with closing(connection):  # 예시 웹 처리 후 자원을 정리할 수 있게 범위를 정한다
        connection.request("GET", path, headers={"Host": url.netloc, "Accept-Encoding": "identity"})  # 예시 웹에서 request을 호출한다
        upstream = connection.getresponse()  # getresponse 호출 결과를 upstream 값으로 사용한다
        if upstream.status == 404:  # upstream.status 값이 비교 기준과 일치하는지 확인한다
            return None  # 예시 웹 결과가 없음을 반환한다
        content_type = upstream.getheader("Content-Type", "").split(";", 1)[0].strip().lower()  # getheader 호출 결과를 내용 자료형 값으로 사용한다
        if path.startswith("/assets/") and content_type == "text/html":  # path.startswith 값이 비교 기준과 일치하는지 확인한다
            return None  # 예시 웹 결과가 없음을 반환한다
        if upstream.status != 200 or content_type not in MEDIA_TYPES:  # upstream.status 값이 비교 기준과 일치하는지 확인한다
            raise ValueError("Invalid example response")  # 예시 웹에서 ValueError을 호출부에 전달한다
        content = upstream.read(MAX_RESPONSE_BYTES + 1)  # read 호출 결과를 내용 값으로 사용한다
        if len(content) > MAX_RESPONSE_BYTES:  # 예시 웹에서 항목 수가 허용 범위에 있는지 확인한다
            raise ValueError("Example response is too large")  # 예시 웹에서 ValueError을 호출부에 전달한다
        return content, content_type  # 예시 웹 처리 결과를 호출부에 반환한다
