import json
import os
import secrets
import socket
import subprocess
import sys
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo

from app.auth import BOOTSTRAP_FILE_VAR, SESSION_COOKIE, USERNAME, session_hash
from app.auth_recovery import recovery_app, recovery_socket
from app.main import app

TEST_DSN = os.getenv("ALBATROSS_AUTH_TEST_DSN")
ORIGIN = "http://127.0.0.1:8080"
AUTH_URL = "/api/auth"
RECOVERY_URL = f"{AUTH_URL}/password/recovery"
RESET_URL = f"{AUTH_URL}/password/reset"


class UnixConnection(HTTPConnection):
    def __init__(self, path):
        super().__init__("127.0.0.1:8080", timeout=3)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(os.fspath(self.path))


def private_request(path, method, route, body=None, origin=ORIGIN):
    conn = UnixConnection(path)
    headers = {"Origin": origin} if origin else {}
    if body is not None:
        headers["Content-Type"] = "application/json"
    try:
        conn.request(method, route, json.dumps(body) if body is not None else None, headers)
        result = conn.getresponse()
        return result.status, result.headers, result.read()
    finally:
        conn.close()


@skipUnless(os.name == "posix", "Requires a Unix domain socket")
class RecoverySocketTests(TestCase):
    def test_restart_reclaims_only_its_stale_socket(self):
        with TemporaryDirectory() as directory:
            path = Path(directory).resolve() / "password.sock"
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stale:
                stale.bind(os.fspath(path))
            with recovery_socket(path):
                self.assertEqual(path.stat().st_mode & 0o777, 0o660)
                with self.assertRaises(BlockingIOError), recovery_socket(path):
                    self.fail("Opened a second listener for the same private socket")
            self.assertFalse(path.exists())
            path.write_text("fixture", encoding="utf-8")
            with self.assertRaises(ValueError), recovery_socket(path):
                self.fail("Replaced a non-socket file")
            self.assertEqual(path.read_text(encoding="utf-8"), "fixture")


class AuthenticationBoundaryTests(TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"MGMT_ENV": "dev", "MGMT_AUTH_ORIGIN": ORIGIN}))
        self.client = TestClient(app, base_url=ORIGIN)

    def test_management_api_and_console_require_cookie(self):
        self.assertEqual(self.client.get("/api/health").status_code, 200)
        for path in ("/api/stacks", "/api/stacks/amazon/console/stream",
                     "/api/incidents", "/api/metrics/vmware-targets", f"{AUTH_URL}/session"):
            with self.subTest(path=path):
                response = self.client.get(path, headers={"Authorization": "Bearer no-access"})
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.json()["detail"]["code"], "AUTH_REQUIRED")
                self.assertEqual(response.headers["cache-control"], "no-store")

    def test_auth_body_is_never_reflected_and_writes_are_same_origin(self):
        payload = {"username": USERNAME, "password": secrets.token_urlsafe(110)}
        invalid = self.client.post(f"{AUTH_URL}/login", json=payload, headers={"Origin": ORIGIN})
        self.assertEqual(invalid.status_code, 422)
        self.assertEqual(invalid.json()["detail"]["code"], "AUTH_INVALID_INPUT")
        self.assertNotIn(payload["password"], invalid.text)
        for path in ("login", "logout", "password"):
            with self.subTest(path=path):
                response = self.client.post(f"{AUTH_URL}/{path}", json={}, headers={"Origin": "https://other.invalid"})
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.json()["detail"]["code"], "AUTH_ORIGIN_DENIED")

    def test_unconfigured_dev_can_still_read_demo_routes(self):
        with patch.dict(os.environ, {"MGMT_AUTH_ORIGIN": "", BOOTSTRAP_FILE_VAR: ""}):
            self.assertEqual(self.client.get("/api/stacks").status_code, 200)
            with patch.dict(os.environ, {"MGMT_ENV": "prod"}):
                self.assertEqual(self.client.get("/api/stacks").status_code, 401)

    def test_prometheus_token_is_scoped_to_vmware_target_discovery(self):
        with TemporaryDirectory() as directory:
            secret = Path(directory) / "token"
            token = secrets.token_urlsafe(32)
            secret.write_text(token, encoding="utf-8")
            with patch.dict(os.environ, {"MGMT_AUTH_INTERNAL_TOKEN_FILE": str(secret)}):
                headers = {"Authorization": f"Bearer {token}"}
                discovery = self.client.get("/api/metrics/vmware-targets", headers=headers)
                self.assertEqual((discovery.status_code, discovery.json()), (200, []))
                self.assertEqual(self.client.get("/api/stacks", headers=headers).status_code, 401)

    def test_recovery_routes_hide_on_tcp_even_with_forwarded_loopback_headers(self):
        private = TestClient(recovery_app(Path("/run/test-private/password.sock"), ORIGIN), base_url=ORIGIN)
        headers = {"Origin": ORIGIN, "X-Forwarded-For": "127.0.0.1", "X-Forwarded-Host": "127.0.0.1:8080"}
        for client in (self.client, private):
            with self.subTest(client=client):
                self.assertEqual(client.get(RECOVERY_URL, headers=headers).status_code, 404)
                self.assertEqual(client.post(RESET_URL, json={"new_password": secrets.token_urlsafe(16)},
                                             headers=headers).status_code, 404)

    def test_recovery_configuration_rejects_non_loopback_origin(self):
        for origin in ("", "https://management.example", "http://127.0.0.1@management.example", "http://127.0.0.1/"):
            with self.subTest(origin=origin), self.assertRaises(ValueError):
                recovery_app(Path("/run/test-private/password.sock"), origin)


@skipUnless(TEST_DSN, "Set ALBATROSS_AUTH_TEST_DSN to an isolated PostgreSQL database")
class AuthenticationIntegrationTests(TestCase):
    def setUp(self):
        schema_name = f"auth_test_{uuid4().hex}"
        self.schema = sql.Identifier(schema_name)
        with psycopg.connect(TEST_DSN, autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(self.schema))
        self.addCleanup(self.drop_schema)
        self.dsn = make_conninfo(TEST_DSN, options=f"-c search_path={schema_name}")
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.bootstrap = directory / "initial-password"
        self.initial = secrets.token_urlsafe(22)
        self.bootstrap.write_text(self.initial, encoding="utf-8")
        self.env = {
            "MGMT_ENV": "dev", "MGMT_DB_DSN": self.dsn, "MGMT_AUTH_ORIGIN": ORIGIN,
            "MGMT_AUTH_COOKIE_SECURE": "false", "MGMT_AUTH_BOOTSTRAP_USERNAME": USERNAME,
            BOOTSTRAP_FILE_VAR: str(self.bootstrap),
        }
        self.enterContext(patch.dict(os.environ, self.env))
        self.client = self.enterContext(TestClient(app, base_url=ORIGIN))

    def drop_schema(self):
        with psycopg.connect(TEST_DSN, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(self.schema))

    def post(self, client, path, json=None, origin=ORIGIN):
        return client.post(f"{AUTH_URL}/{path}", json=json, headers={"Origin": origin})

    def login(self, client, password, origin=ORIGIN):
        return self.post(client, "login", {"username": USERNAME, "password": password}, origin)

    def start_recovery(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "password.sock"
        # 실제 통합 진입점에 임시 TCP 포트와 테스트 전용 소켓을 연결한다.
        process = subprocess.Popen(
            [sys.executable, "-c",
             "from pathlib import Path; import sys; from app.console_server import serve; "
             "serve('app.main:app', path=Path(sys.argv[1]), port=0)", os.fspath(path)],
            env={**os.environ, BOOTSTRAP_FILE_VAR: "", "ALBATROSS_CONSOLE_PROFILES": "personal-recovery"},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )

        def stop():
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()

        self.addCleanup(stop)
        deadline = monotonic() + 12
        while monotonic() < deadline and process.poll() is None:
            try:
                private_request(path, "GET", RECOVERY_URL, origin=None)
                return path
            except OSError:
                sleep(0.05)
        self.fail(f"Console server did not start (exit={process.poll()})")

    @skipUnless(os.name == "posix", "Requires a Unix domain socket")
    def test_private_socket_reset_changes_existing_password_and_revokes_sessions_atomically(self):
        other = TestClient(app, base_url=ORIGIN)
        self.assertEqual(self.login(self.client, self.initial).status_code, 200)
        self.assertEqual(self.login(other, self.initial).status_code, 200)
        self.bootstrap.unlink()
        path = self.start_recovery()
        self.assertEqual(path.stat().st_mode & 0o777, 0o660)
        status, headers, response = private_request(path, "GET", RECOVERY_URL, origin=None)
        self.assertEqual((status, headers["Cache-Control"], json.loads(response)), (200, "no-store", {"enabled": True}))
        self.assertEqual(private_request(path, "GET", "/api/stacks", origin=None)[0], 404)

        updated = secrets.token_urlsafe(24)
        status, _, response = private_request(path, "POST", RESET_URL, {"new_password": updated}, origin="https://other.invalid")
        self.assertEqual((status, json.loads(response)["detail"]["code"]), (403, "AUTH_ORIGIN_DENIED"))
        oversized = secrets.token_urlsafe(120)
        status, _, response = private_request(path, "POST", RESET_URL, {"new_password": oversized})
        self.assertEqual((status, json.loads(response)["detail"]["code"]), (422, "AUTH_INVALID_INPUT"))
        self.assertNotIn(oversized.encode(), response)

        with psycopg.connect(self.dsn) as conn:
            conn.execute("CREATE FUNCTION test_reject_revocation() RETURNS trigger LANGUAGE plpgsql AS "
                         "$$ BEGIN RAISE EXCEPTION 'fixture'; END; $$")
            conn.execute("CREATE TRIGGER test_reject_revocation BEFORE DELETE ON albatross_auth_session "
                         "FOR EACH ROW EXECUTE FUNCTION test_reject_revocation()")
        status, _, response = private_request(path, "POST", RESET_URL, {"new_password": updated})
        self.assertEqual((status, json.loads(response)["detail"]["code"]), (503, "AUTH_UNAVAILABLE"))
        self.assertEqual(self.client.get(f"{AUTH_URL}/session").status_code, 200)
        self.assertEqual(other.get(f"{AUTH_URL}/session").status_code, 200)
        self.assertEqual(self.login(TestClient(app, base_url=ORIGIN), updated).status_code, 401)
        with psycopg.connect(self.dsn) as conn:
            conn.execute("DROP TRIGGER test_reject_revocation ON albatross_auth_session")

        status, headers, response = private_request(path, "POST", RESET_URL, {"new_password": updated})
        self.assertEqual((status, response), (204, b""))
        self.assertIn("Max-Age=0", headers["Set-Cookie"])
        self.assertEqual(self.client.get(f"{AUTH_URL}/session").status_code, 401)
        self.assertEqual(other.get(f"{AUTH_URL}/session").status_code, 401)
        self.assertEqual(self.login(self.client, self.initial).status_code, 401)
        self.assertEqual(self.login(self.client, updated).status_code, 200)

    @skipUnless(os.name == "posix", "Requires a Unix domain socket")
    def test_private_reset_rate_limit_does_not_block_normal_login(self):
        path = self.start_recovery()
        password = secrets.token_urlsafe(24)
        for _ in range(5):
            self.assertEqual(private_request(path, "POST", RESET_URL, {"new_password": password})[0], 204)
        status, headers, response = private_request(path, "POST", RESET_URL, {"new_password": password})
        self.assertEqual((status, json.loads(response)["detail"]["code"]), (429, "AUTH_RATE_LIMITED"))
        self.assertGreater(int(headers["Retry-After"]), 0)
        self.assertEqual(self.login(self.client, password).status_code, 200)

    def test_password_rotation_revokes_sessions_and_survives_restart(self):
        other = TestClient(app, base_url=ORIGIN)
        first = self.login(self.client, self.initial)
        self.assertEqual((first.status_code, first.json()), (200, {"username": USERNAME}))
        self.assertIn("HttpOnly", first.headers["set-cookie"])
        self.assertIn("SameSite=strict", first.headers["set-cookie"])
        self.assertEqual(self.login(other, self.initial).status_code, 200)
        old_cookie = self.client.cookies[SESSION_COOKIE]
        with psycopg.connect(self.dsn) as conn:
            self.assertIsNotNone(conn.execute(
                "SELECT 1 FROM albatross_auth_session WHERE token_hash = %s", (session_hash(old_cookie),),
            ).fetchone())
            self.assertNotIn(self.initial.encode("utf-8"), conn.execute(
                "SELECT password_hash FROM albatross_auth_account",
            ).fetchone()[0])
        self.assertEqual(self.client.get("/api/stacks").status_code, 200)
        updated = secrets.token_urlsafe(24)
        invalid = self.post(self.client, "password", {"current_password": self.initial, "new_password": "short"})
        self.assertEqual(invalid.status_code, 422)
        incorrect = self.post(self.client, "password", {"current_password": "incorrect", "new_password": updated})
        self.assertEqual(incorrect.status_code, 401)
        self.assertEqual(incorrect.json()["detail"]["code"], "AUTH_INVALID_CURRENT_PASSWORD")
        changed = self.post(self.client, "password", {"current_password": self.initial, "new_password": updated})
        self.assertEqual((changed.status_code, changed.content), (204, b""))
        self.assertNotEqual(self.client.cookies[SESSION_COOKIE], old_cookie)
        self.assertEqual(other.get(f"{AUTH_URL}/session").status_code, 401)
        self.assertEqual(self.client.get(f"{AUTH_URL}/session").json(), {"username": USERNAME})

        self.bootstrap.unlink()  # Initialization after restart must skip the existing account.
        with TestClient(app, base_url=ORIGIN) as restarted:
            cookie = {"Cookie": f"{SESSION_COOKIE}={self.client.cookies[SESSION_COOKIE]}"}
            self.assertEqual(restarted.get(f"{AUTH_URL}/session", headers=cookie).status_code, 200)
            self.assertEqual(self.login(restarted, self.initial).status_code, 401)
            self.assertEqual(self.login(restarted, updated).status_code, 200)
            revoked_cookie = restarted.cookies[SESSION_COOKIE]
            self.assertEqual(self.post(restarted, "logout").status_code, 204)
            self.assertNotIn(SESSION_COOKIE, restarted.cookies)
            cookie = {"Cookie": f"{SESSION_COOKIE}={revoked_cookie}"}
            self.assertEqual(restarted.get(f"{AUTH_URL}/session", headers=cookie).status_code, 401)
            self.assertEqual(self.post(restarted, "logout").status_code, 204)

    def test_tls_expiry_and_repeated_login_failures(self):
        tls_origin = "https://management.example"
        with patch.dict(os.environ, {"MGMT_AUTH_ORIGIN": tls_origin, "MGMT_AUTH_COOKIE_SECURE": "true"}):
            client = TestClient(app, base_url=tls_origin)
            login = self.login(client, self.initial, origin=tls_origin)
            self.assertIn("Secure", login.headers["set-cookie"])
            self.assertNotIn("Domain=", login.headers["set-cookie"])
            with psycopg.connect(self.dsn) as conn:
                conn.execute("UPDATE albatross_auth_session SET expires_at = now()")
            self.assertEqual(client.get(f"{AUTH_URL}/session").status_code, 401)
            for _ in range(5):
                failure = self.login(client, "incorrect", origin=tls_origin)
                self.assertEqual(failure.status_code, 401)
                self.assertEqual(failure.json()["detail"]["code"], "AUTH_INVALID_CREDENTIALS")
            limited = self.login(client, self.initial, origin=tls_origin)
            self.assertEqual(limited.status_code, 429)
            self.assertGreater(int(limited.headers["Retry-After"]), 0)
