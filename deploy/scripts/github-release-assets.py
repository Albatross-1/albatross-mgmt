"""Resolve the verified private release selected for a management deployment."""

from base64 import urlsafe_b64decode
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler
import json
import os
import re
from socketserver import UnixStreamServer
import subprocess
from threading import Thread
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4


REPOSITORIES = {"web": "Albatross-1/example-fe", "api": "Albatross-1/example-be"}
REVISION = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"sha256:([0-9a-f]{64})")
DOWNLOAD_HOSTS = {"release-assets.githubusercontent.com", "objects.githubusercontent.com"}
DOWNLOAD_WINDOW = 30 * 60


class ReleaseError(RuntimeError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class PrivateReleaseAssets:
    def __init__(self, configuration):
        self.revisions = configuration.get("revisions", {})
        self.opener = build_opener(NoRedirect())
        self.token = None
        if configuration.get("public") is True:
            return
        token_path = configuration.get("token_file")
        try:
            if token_path:
                token_file = Path(token_path)
                if token_file.stat().st_mode & 0o077:
                    raise ReleaseError("github_release_credentials")
                self.token = token_file.read_text(encoding="utf-8").strip()
            else:
                self.token = subprocess.check_output(
                    ["gh", "auth", "token", "--hostname", "github.com"],
                    text=True, timeout=8, stderr=subprocess.DEVNULL,
                ).strip()
        except (OSError, subprocess.SubprocessError):
            raise ReleaseError("github_release_credentials") from None
        if not re.fullmatch(r"[A-Za-z0-9_]+", self.token):
            raise ReleaseError("github_release_credentials")

    def request(self, endpoint, *, redirect=False):
        headers = {
            "Accept": "application/octet-stream" if redirect else "application/vnd.github+json",
            "User-Agent": "Albatross-management",
            "X-GitHub-Api-Version": "2022-11-28",
            "Cache-Control": "no-cache",
        }
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        request = Request("https://api.github.com/" + endpoint, headers=headers)
        try:
            with self.opener.open(request, timeout=12) as answer:
                if redirect:
                    raise ReleaseError("github_release_redirect_unavailable")
                return json.load(answer)
        except HTTPError as error:
            if redirect and error.code == 302:
                return error.headers.get("Location", "")
            raise ReleaseError("github_release_unavailable") from None
        except (URLError, TimeoutError, ValueError):
            raise ReleaseError("github_release_unavailable") from None

    def resolve(self, role, revision=None):
        repository = "repos/" + REPOSITORIES[role]
        revision = revision or self.revisions.get(role)
        if revision is None:
            revision = self.request(repository + "/git/ref/heads/main")["object"]["sha"]
        if not REVISION.fullmatch(revision):
            raise ReleaseError("github_release_revision")
        tag = "albatross-build-" + revision
        ref = self.request(f"{repository}/git/ref/tags/{tag}")["object"]
        release = self.request(f"{repository}/releases/tags/{tag}")
        if ref.get("type") != "commit" or ref.get("sha") != revision or release.get("draft"):
            raise ReleaseError("github_release_revision")
        assets = [asset for asset in release["assets"]
                  if asset.get("name") == f"example-{role}.tar.gz" and asset.get("state") == "uploaded"]
        if len(assets) != 1 or not isinstance(assets[0].get("id"), int):
            raise ReleaseError("github_release_manifest")
        asset = assets[0]
        digest = DIGEST.fullmatch(asset.get("digest") or "")
        if not digest:
            raise ReleaseError("github_release_manifest")
        return repository, asset["id"], digest[1]

    def download(self, selected):
        repository, asset, digest = selected
        url = self.request(f"{repository}/releases/assets/{asset}?albatross_nonce={uuid4().hex}", redirect=True)
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname not in DOWNLOAD_HOSTS or parsed.username:
            raise ReleaseError("github_release_host")
        try:
            parameters = parse_qs(parsed.query)
            deadlines = []
            if expiry := parameters.get("se"):
                deadlines.append(datetime.fromisoformat(expiry[0].replace("Z", "+00:00")).timestamp())
            if jwt := parameters.get("jwt"):
                segment = jwt[0].split(".")[1]
                claims = json.loads(urlsafe_b64decode(segment + "=" * (-len(segment) % 4)))
                deadlines.append(float(claims["exp"]))
        except (IndexError, KeyError, TypeError, ValueError):
            raise ReleaseError("github_release_url_expiry") from None
        if not deadlines or min(deadlines) - time.time() < 120:
            raise ReleaseError("github_release_url_expiry")
        return {"url": url, "sha256": digest}

    def for_role(self, role, revision=None):
        return self.download(self.resolve(role, revision))


@contextmanager
def release_socket(path, assets, uid, gid):
    selected = {role: assets.resolve(role) for role in REPOSITORIES}
    until = time.monotonic() + DOWNLOAD_WINDOW

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            role = self.path.lstrip("/")
            if role not in selected or time.monotonic() >= until:
                self.send_error(404)
                return
            try:
                data = json.dumps(assets.download(selected[role])).encode()
            except ReleaseError as exc:
                self.send_error(502, str(exc))
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            try:
                self.wfile.write(data)
            except BrokenPipeError:
                pass

        def log_message(self, *_):
            pass

    with UnixStreamServer(str(path), Handler) as server:
        os.chown(path, uid, gid)
        path.chmod(0o600)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield
        finally:
            server.shutdown()
            thread.join()
            path.unlink(missing_ok=True)
