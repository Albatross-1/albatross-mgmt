import os
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo

from app.auth import BOOTSTRAP_FILE_VAR, SESSION_COOKIE, USERNAME, session_hash
from app.main import app

TEST_DSN = os.getenv("ALBATROSS_AUTH_TEST_DSN")
ORIGIN = "http://127.0.0.1:8080"
AUTH_URL = "/api/auth"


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
