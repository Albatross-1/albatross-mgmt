import http.client
import re
import ssl
from contextlib import closing
from urllib.parse import urlsplit

from .traffic import Edge, PROBE_TIMEOUT_SECONDS, TlsAlbConnection

MAX_RESPONSE_BYTES = 6 * 1024 * 1024
PAGES = {"", "index.html", "login", "signup", "recover-password", "reset-password", "vite.svg", "favicon.ico"}
STATIC_ASSET = re.compile(r"assets/(?:[a-zA-Z0-9_-]+/)*[a-zA-Z0-9_-][a-zA-Z0-9_.-]*\.(?:css|js|svg|png|jpe?g|gif|webp|ico|woff2?|ttf|json)")
MEDIA_TYPES = {
    "text/html", "text/css", "text/javascript", "application/javascript", "application/json",
    "image/svg+xml", "image/png", "image/jpeg", "image/gif", "image/webp", "image/x-icon",
    "font/woff", "font/woff2", "font/ttf", "application/octet-stream",
}


def example_path(resource: str) -> str | None:
    if resource in PAGES or (len(resource) <= 320 and STATIC_ASSET.fullmatch(resource)):
        return "/" + resource
    return None


def read_example_page(edge: Edge, origin: str, ca_file: str | None, path: str) -> tuple[bytes, str] | None:
    url = urlsplit(origin)
    if (not url.hostname or url.scheme not in {"http", "https"} or url.username is not None
            or url.path not in {"", "/"} or url.query or url.fragment):
        raise ValueError("Invalid example origin")
    if not edge.dns_name or ca_file and url.scheme != "https":
        raise ValueError("Expected a discovered ALB and a compatible protocol")
    if url.scheme == "https":
        connection = TlsAlbConnection(edge.dns_name, url.hostname, url.port, ssl.create_default_context(cafile=ca_file))
    else:
        connection = http.client.HTTPConnection(edge.dns_name, url.port, timeout=PROBE_TIMEOUT_SECONDS)

    with closing(connection):
        connection.request("GET", path, headers={"Host": url.netloc, "Accept-Encoding": "identity"})
        upstream = connection.getresponse()
        if upstream.status == 404:
            return None
        content_type = upstream.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
        if path.startswith("/assets/") and content_type == "text/html":
            return None
        if upstream.status != 200 or content_type not in MEDIA_TYPES:
            raise ValueError("Invalid example response")
        content = upstream.read(MAX_RESPONSE_BYTES + 1)
        if len(content) > MAX_RESPONSE_BYTES:
            raise ValueError("Example response is too large")
        return content, content_type
