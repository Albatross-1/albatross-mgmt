import json
import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb

from app.audit_models import NodeSettings, Observation
from app.audit_runner import AuditUnavailable
from app.audit_store import AuditStore
from app.audit_worker import process_one
from app.main import app

TEST_DSN = os.getenv("ALBATROSS_AUDIT_TEST_DSN")
NODE = "i-00000000000000001"
REPLACEMENT = "i-00000000000000002"
NODE_SETTINGS = {
    "name": "검증 서버", "address": "192.0.2.8", "ssh_user": "ubuntu",
    "ssh_port": 22, "allow_auditd_repair": True,
}
API = "/api/audit"


def observation(scope="auto", *, repaired=False, nginx_passes=False) -> Observation:
    linux = {
        "code": "linux.auditd.service", "scope": "Ubuntu 24.04", "title": "감사 서비스 활성화",
        "status": "pass" if repaired else "fail",
        "evidence": "UnitFileState=enabled" if repaired else "UnitFileState=disabled",
        "remedy": None if repaired else "enable_auditd",
    }
    nginx = {
        "code": "WEB-16", "scope": "Nginx", "title": "Nginx 응답 확인",
        "status": "pass" if nginx_passes else "fail",
        "evidence": "버전 비표시 확인" if nginx_passes else "초기 버전 표시 확인",
    }
    directory_listing = {**nginx, "code": "WEB-04", "title": "디렉터리 리스팅 제한"}
    return Observation.model_validate({
        "audit_scope": scope,
        "platform": {"id": "ubuntu", "version": "24.04", "label": "Ubuntu 24.04"},
        "services": [{"name": "Nginx", "unit": "nginx.service"}],
        "findings": {"auto": [linux, nginx, directory_listing], "linux": [linux], "nginx": [nginx]}[scope],
    })


@skipUnless(TEST_DSN, "Set ALBATROSS_AUDIT_TEST_DSN to an isolated PostgreSQL database")
class AuditIntegrationTests(TestCase):
    @staticmethod
    def git(cwd, *args):
        result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(f"Git fixture setup failed: {result.stderr.strip()}")
        return result.stdout.strip()

    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.source = Path(folder.name)
        cls.git(cls.source, "init", "-q")
        for name in ("audit.yml", "recheck.yml", "files/audit_node.py"):
            file = cls.source / name
            file.parent.mkdir(exist_ok=True)
            file.write_text("# immutable catalog fixture\n", encoding="utf-8")
        cls.git(cls.source, "add", ".")
        cls.git(cls.source, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "Audit controls")
        cls.revision = cls.git(cls.source, "rev-parse", "HEAD")

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        scratch = Path(folder.name)
        checkout = scratch / "checkout"
        checkout.mkdir()
        self.git(checkout, "init", "-q")
        self.git(checkout, "remote", "add", "origin", str(self.source))
        self.nodes_path = scratch / "nodes.json"
        self.enroll({NODE: NODE_SETTINGS})
        known_hosts = scratch / "known_hosts"
        known_hosts.touch()

        schema_name = "audit_test_" + uuid4().hex
        schema = sql.Identifier(schema_name)
        with psycopg.connect(TEST_DSN, autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        self.addCleanup(self.drop_schema, schema)
        dsn = make_conninfo(TEST_DSN, options=f"-c search_path={schema_name}")
        self.store = AuditStore(dsn)
        self.store.initialize()
        self.enterContext(patch.object(os, "environ", {
            **os.environ,
            "MGMT_ENV": "prod", "MGMT_DB_DSN": dsn, "MGMT_AUDIT_REPO": str(checkout),
            "MGMT_AUDIT_REVISION": self.revision, "MGMT_AUDIT_NODES": str(self.nodes_path),
            "MGMT_AUDIT_VMWARE_NODES": "", "MGMT_AUDIT_KNOWN_HOSTS": str(known_hosts), "MGMT_AUDIT_SSH_KEY": "",
        }))
        self.client = self.enterContext(TestClient(app))

    @staticmethod
    def drop_schema(schema):
        with psycopg.connect(TEST_DSN, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))

    def enroll(self, targets):
        self.nodes_path.write_text(json.dumps(targets), encoding="utf-8")

    def ready_catalog(self):
        response = self.client.post(f"{API}/catalog/sync", json={})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ready"])

    def queue_scan(self, node=NODE, scope="auto"):
        response = self.client.post(f"{API}/runs", json={"node_ids": [node], "audit_scope": scope})
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()[0]["id"]

    def finish_scan(self, report):
        with patch("app.audit_worker.collect_report", return_value=report) as run:
            self.assertTrue(process_one(self.store))
            return run.call_args.args[0]

    def report(self, run_id):
        result = self.client.get(f"{API}/runs/{run_id}")
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def test_rechecks_replace_the_current_result_and_keep_other_scopes(self):
        self.assertFalse(self.client.get(f"{API}/catalog").json()["ready"])
        self.assertEqual(self.client.post(f"{API}/runs", json={"node_ids": [NODE]}).status_code, 409)
        self.ready_catalog()
        self.assertEqual(self.client.post(f"{API}/runs", json={"node_ids": ["not-enrolled"]}).status_code, 422)
        self.assertEqual(self.client.post(f"{API}/runs", json={"node_ids": [NODE], "audit_scope": "custom"}).status_code, 422)
        self.assertEqual(self.client.post(f"{API}/runs", content="{}").status_code, 415)

        first = self.queue_scan()
        self.assertEqual(self.client.post(f"{API}/runs", json={"node_ids": [NODE]}).status_code, 409)
        self.assertEqual(self.client.post(f"{API}/runs/{first}/recheck", json={}).status_code, 409)
        self.finish_scan(observation())
        original = {item["code"]: item for item in self.report(first)["report"]["findings"]}
        self.assertEqual(original["WEB-16"]["status"], "fail")

        scoped = self.queue_scan(scope="nginx")
        self.assertEqual(self.finish_scan(observation("nginx", nginx_passes=True)).audit_scope, "nginx")
        self.assertEqual(self.client.get(f"{API}/runs/{first}").status_code, 404)
        updated = self.report(scoped)
        by_code = {row["code"]: row for row in updated["report"]["findings"]}
        self.assertEqual(by_code["WEB-16"]["status"], "pass")
        self.assertNotIn("WEB-04", by_code)
        self.assertEqual(by_code["linux.auditd.service"], original["linux.auditd.service"])
        self.assertNotIn("previous_findings", updated)
        self.assertNotIn("previous_id", updated)

        repeat = self.client.post(f"{API}/runs/{scoped}/recheck", json={})
        self.assertEqual(repeat.status_code, 202)
        self.assertEqual(repeat.json()["audit_scope"], "nginx")
        with patch("app.audit_worker.collect_report", side_effect=AuditUnavailable("일시적인 점검 실패")):
            self.assertTrue(process_one(self.store))
        states = [row["state"] for row in self.client.get(f"{API}/runs").json()]
        self.assertEqual(states, ["failed", "succeeded"])
        self.assertEqual(self.report(scoped)["report"]["findings"], updated["report"]["findings"])

        repair = self.client.post(f"{API}/runs/{scoped}/repair", json={})
        self.assertEqual(repair.status_code, 202)
        self.assertEqual(repair.json()["audit_scope"], "linux")
        repair_id = repair.json()["id"]
        self.assertEqual(self.finish_scan(observation("linux", repaired=True)).kind, "repair")
        self.assertEqual(self.client.get(f"{API}/runs/{scoped}").status_code, 404)
        self.assertFalse(process_one(self.store))

        with TestClient(app) as restarted:
            latest = restarted.get(f"{API}/runs/{repair_id}").json()["report"]["findings"]
        self.assertTrue(all(item["status"] == "pass" for item in latest))
        self.assertEqual({item["code"] for item in latest}, {"linux.auditd.service", "WEB-16"})
        with self.store.connect() as connection:
            rows = connection.execute("SELECT id, state FROM albatross_audit_run").fetchall()
        self.assertEqual([(str(row["id"]), row["state"]) for row in rows], [(repair_id, "succeeded")])

    def test_ec2_replacement_with_same_name_and_ip_cannot_reuse_a_result(self):
        self.ready_catalog()
        old = self.queue_scan()
        self.finish_scan(observation())
        stale = self.queue_scan()

        def replacing_during_scan(*_):
            self.enroll({REPLACEMENT: NODE_SETTINGS})
            return observation(repaired=True)

        with patch("app.audit_worker.collect_report", side_effect=replacing_during_scan):
            self.assertTrue(process_one(self.store))
        self.assertEqual(self.client.get(f"{API}/runs").json(), [])
        self.assertEqual(self.client.get(f"{API}/runs/{old}").status_code, 404)
        self.assertEqual(self.client.get(f"{API}/runs/{stale}").status_code, 404)
        self.assertEqual(self.client.post(f"{API}/runs/{old}/recheck", json={}).status_code, 404)
        self.assertEqual(self.client.post(f"{API}/runs/{old}/repair", json={}).status_code, 404)
        self.assertEqual(self.client.post(f"{API}/runs", json={"node_ids": [NODE]}).status_code, 422)
        new = self.queue_scan(REPLACEMENT, "nginx")
        self.finish_scan(observation("nginx", nginx_passes=True))
        active = self.report(new)
        self.assertEqual(active["node_id"], REPLACEMENT)
        self.assertEqual([item["code"] for item in active["report"]["findings"]], ["WEB-16"])

        self.enroll({REPLACEMENT: {**NODE_SETTINGS, "address": "192.0.2.12"}})
        self.assertEqual(self.client.get(f"{API}/runs").json(), [])
        self.assertEqual(self.client.get(f"{API}/runs/{new}").status_code, 404)

    def test_old_history_migrates_to_one_current_snapshot(self):
        first_id, second_id = uuid4(), uuid4()
        started = datetime(2026, 11, 26, tzinfo=UTC)
        fingerprint = NodeSettings.model_validate(NODE_SETTINGS).fingerprint()
        with self.store.connect() as connection:
            connection.execute("DROP INDEX albatross_audit_one_current")
            connection.execute("ALTER TABLE albatross_audit_run ADD previous_id uuid REFERENCES albatross_audit_run(id)")
            for run_id, parent, report, at in (
                (first_id, None, observation(), started),
                (second_id, first_id, observation("nginx", nginx_passes=True), started + timedelta(minutes=1)),
            ):
                connection.execute("""
                    INSERT INTO albatross_audit_run (
                        id, node_id, node_name, enrollment_hash, revision, audit_scope, kind,
                        state, previous_id, requested_at, finished_at, report
                    ) VALUES (%s, %s, %s, %s, %s, %s, 'scan', 'succeeded', %s, %s, %s, %s)
                """, (run_id, NODE, NODE_SETTINGS["name"], fingerprint, self.revision, report.audit_scope,
                      parent, at, at, Jsonb(report.model_dump(mode="json"))))

        self.store.initialize()
        self.store.initialize()
        self.assertEqual(self.client.get(f"{API}/runs/{first_id}").status_code, 404)
        report = self.report(second_id)
        by_code = {item["code"]: item for item in report["report"]["findings"]}
        self.assertEqual(by_code["WEB-16"]["status"], "pass")
        self.assertEqual(datetime.fromisoformat(by_code["linux.auditd.service"]["checked_at"]), started)
        with self.store.connect() as connection:
            self.assertEqual(connection.execute("SELECT count(*) AS total FROM albatross_audit_run").fetchone()["total"], 1)
