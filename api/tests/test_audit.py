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

from app.audit_models import AuditProgress, FindingGuide, FixDescription, FixResult, NodeSettings, Observation, Web16Change
from app.audit_runner import CCE_FILES, KISA_FILES, WEB16_PLAYBOOK, WEB16_SCRIPT, AuditUnavailable
from app.audit_store import AuditStore, web16_fails
from app.audit_worker import process_one
from app.main import app
from tests import isolate_management_endpoint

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
        "guide": {"category": "서비스 관리", "check": "응답 헤더 확인", "remediation": "server_tokens off",
                  "method": "automatic", "script": True, "remediable": True},
    }
    directory_listing = {**nginx, "code": "WEB-04", "title": "디렉터리 리스팅 제한"}
    return Observation.model_validate({
        "audit_scope": scope,
        "platform": {"id": "ubuntu", "version": "24.04", "label": "Ubuntu 24.04"},
        "services": [{"name": "Nginx", "unit": "nginx.service"}],
        "findings": {"auto": [linux, nginx, directory_listing], "linux": [linux], "nginx": [nginx]}[scope],
    })


class FindingGuideTests(TestCase):
    def test_web16_uses_remediation_flag_and_accepts_older_guides(self):
        report = observation().model_dump()
        guide = report["findings"][1]["guide"]
        self.assertTrue(web16_fails(report))

        del guide["remediable"]
        self.assertTrue(FindingGuide.model_validate(guide).script)
        self.assertFalse(FindingGuide.model_validate(guide).remediable)
        self.assertFalse(web16_fails(report))

        guide.update(script=False, remediable=True)
        self.assertTrue(web16_fails(report))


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
        for name in ("audit.yml", "recheck.yml", "files/audit_node.py", *KISA_FILES, *CCE_FILES, WEB16_PLAYBOOK, WEB16_SCRIPT):
            file = cls.source / name
            file.parent.mkdir(exist_ok=True)
            marker = {WEB16_PLAYBOOK: "albatross_change_path", WEB16_SCRIPT: "--expected-plan"}.get(name, "catalog")
            file.write_text(f"# immutable {marker} fixture\n", encoding="utf-8")
        controls = [
            {"id": "U-16", "scope": "linux", "title": "Unix 설정", "method": "automatic", "built_in": True},
            {"id": "WEB-16", "scope": "nginx", "title": "Web 설정", "method": "automatic"},
            {"id": "WEB-20", "scope": "nginx", "title": "정책 검토", "method": "manual"},
            {"id": "D-08", "scope": "postgresql", "title": "DB 설정", "method": "automatic", "built_in": True},
        ]
        (cls.source / "files/kisa_controls.json").write_text(json.dumps(controls), encoding="utf-8")
        for code in ("WEB-16", "WEB-20"):
            script = cls.source / "files/checks/web" / f"{code}.sh"
            script.parent.mkdir(parents=True, exist_ok=True)
            script.write_text("# Catalog fixture\n", encoding="utf-8")
        cls.git(cls.source, "add", ".")
        cls.git(cls.source, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "Audit controls")
        cls.revision = cls.git(cls.source, "rev-parse", "HEAD")

    def setUp(self):
        isolate_management_endpoint(self)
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

    def test_catalog_and_progress_are_bound_to_automatic_scopes(self):
        self.ready_catalog()
        catalog = self.client.get(f"{API}/catalog").json()
        self.assertEqual({row["id"] for row in catalog["scopes"]}, {"auto", "linux", "nginx", "postgresql"})
        self.assertEqual({row["code"]: row["script"] for row in catalog["checks"]}, {
            "U-16": None, "WEB-16": "files/checks/web/WEB-16.sh", "D-08": None,
        })
        self.assertEqual(self.client.post(f"{API}/runs", json={"node_ids": [NODE], "audit_scope": "fastapi"}).status_code, 422)
        run_id = self.queue_scan(scope="nginx")

        def execute(*_, on_progress):
            progress = AuditProgress(stage="checking", platform="Ubuntu 24.04", scopes=["nginx"], codes=["WEB-16"])
            on_progress(progress)
            self.assertEqual(self.report(run_id)["state"], "running")
            self.assertEqual(self.report(run_id)["progress"], progress.model_dump())
            return observation("nginx")

        with patch("app.audit_worker.collect_report", side_effect=execute):
            self.assertTrue(process_one(self.store))
        result = self.report(run_id)
        self.assertEqual(result["state"], "succeeded")
        self.assertEqual(result["progress"]["codes"], ["WEB-16"])

    def test_unix_fix_consent_recheck_and_backup_survive_report_replacement(self):
        self.ready_catalog()
        run_id = self.queue_scan(scope="linux")
        report = observation("linux").model_copy(update={"findings": [
            observation("linux").findings[0].model_copy(update={"code": "U-01", "remedy": None})
        ]})
        self.finish_scan(report)
        description = FixDescription(
            mode="auto", description="SSH root 제한", impact="root SSH를 차단합니다.",
            requires_consent=True, consent_flag="--accept-access-impact",
            command_template=["sudo", "fix/U-01-fix.sh", "--apply", "--accept-access-impact"],
            rollback_command=["sudo", "fix/U-01-fix.sh", "--rollback", "--backup-id", "<backup_id>"], inputs=[],
        )
        failure = {"status": "fail", "evidence": "root login"}
        success = {"status": "pass", "evidence": "root restricted"}
        backup = "20261211T000000Z.aA012345"
        preview = FixResult(code="U-01", contract_version=2, operation="dry-run", outcome="planned",
                            changed=False, backup_id=None, rollback="not_requested", plan=["set no"],
                            message="", before=failure, after=None)
        applied = preview.model_copy(update={
            "operation": "apply", "outcome": "applied", "changed": True, "backup_id": backup,
            "after": preview.before.model_copy(update=success),
        })
        rolled = applied.model_copy(update={
            "operation": "rollback", "outcome": "rolled_back", "rollback": "restored", "after": preview.before,
        })
        path = f"{API}/fixes/{NODE}/U-01"
        with patch("app.audit_api.unix_fix_description", return_value=(self.revision, description)) as lookup, \
                patch("app.audit_worker.collect_unix_fix", side_effect=[preview, preview, applied, rolled]) as execute:
            request = self.client.post(path + "/preview", json={"source_id": run_id})
            self.assertEqual(request.status_code, 202, request.text)
            self.assertTrue(process_one(self.store))
            job = self.client.get(path).json()
            self.assertEqual(job["state"], "ready")
            confirm = {"job_id": job["id"], "source_id": run_id}
            self.assertEqual(self.client.post(path + "/apply", json=confirm).status_code, 422)
            self.assertEqual(execute.call_count, 1)
            lookup.return_value = (self.revision, description.model_copy(update={"mode": "manual"}))
            self.assertEqual(self.client.post(path + "/apply", json={**confirm, "consent": True}).status_code, 409)
            lookup.return_value = (self.revision, description)
            request = self.client.post(path + "/apply", json={**confirm, "consent": True})
            self.assertEqual(request.status_code, 202, request.text)
            self.assertTrue(process_one(self.store))
            self.assertEqual(self.client.get(path).json()["backup_id"], backup)
            self.finish_scan(report)
            self.assertEqual(self.client.get(f"{API}/runs/{run_id}").status_code, 404)
            request = self.client.post(path + "/rollback", json={"job_id": job["id"]})
            self.assertEqual(request.status_code, 202, request.text)
            self.assertTrue(process_one(self.store))
            self.assertEqual(self.client.get(path).json()["result"]["rollback"], "restored")
            self.assertIsNone(self.client.get(path).json()["backup_id"])
            self.assertEqual(execute.call_args.kwargs["backup_id"], backup)

    def dbms_scan(self, code):
        run_id = self.queue_scan(scope="postgresql")
        report = Observation.model_validate({
            "audit_scope": "postgresql",
            "platform": {"id": "ubuntu", "version": "24.04", "label": "Ubuntu 24.04"},
            "services": [{"name": "PostgreSQL", "unit": "patroni.service"}],
            "findings": [{"code": code, "scope": "PostgreSQL", "title": "DB 설정", "status": "fail", "evidence": "기준 미충족"}],
        })
        self.finish_scan(report)
        return run_id, report

    @staticmethod
    def dbms_description(code):
        return FixDescription(
            mode="auto", description="DB 조치", impact="영향", requires_consent=False, consent_flag=None, inputs=[],
            command_template=["sudo", f"fix/{code}-fix.sh", "--apply"],
            rollback_command=["sudo", f"fix/{code}-fix.sh", "--rollback", "--backup-id", "<backup_id>"],
        )

    def test_dbms_partial_fix_needs_baseline_and_planned_consent_and_can_roll_back(self):
        self.ready_catalog()
        run_id, report = self.dbms_scan("D-26")
        failure = {"status": "fail", "evidence": "기준 미충족"}
        backup = "20261211T000000Z.aA012345"
        flag = "--accept-access-impact"
        preview = FixResult.model_validate({
            "code": "D-26", "contract_version": 2, "operation": "dry-run", "outcome": "planned", "reason_code": "dry_run",
            "changed": False, "backup_id": None, "rollback": "not_requested", "plan": ["log_statement: none -> ddl"],
            "message": "", "before": failure, "after": None, "consent_required": True, "consent_flag": flag,
        })
        partial = preview.model_copy(update={
            "operation": "apply", "outcome": "incomplete", "reason_code": "manual_action_required", "changed": True,
            "backup_id": backup, "after": preview.before,
        })
        rolled = partial.model_copy(update={"operation": "rollback", "outcome": "rolled_back", "rollback": "restored"})
        path = f"{API}/fixes/{NODE}/D-26"
        baseline = {"D-26": {"required_settings": {"log_statement": "ddl"}}}
        with patch("app.audit_api.unix_fix_description", return_value=(self.revision, self.dbms_description("D-26"))), \
                patch("app.audit_runner.cce_baseline", return_value={}) as values, \
                patch("app.audit_worker.collect_unix_fix", side_effect=[preview, preview, partial, rolled]) as execute:
            missing = self.client.post(path + "/preview", json={"source_id": run_id})
            self.assertEqual(missing.status_code, 422, missing.text)
            self.assertIn("required_settings", missing.text)
            values.return_value = baseline
            self.assertEqual(self.client.post(path + "/preview", json={"source_id": run_id}).status_code, 202)
            self.assertTrue(process_one(self.store))
            job = self.client.get(path).json()
            self.assertEqual((job["state"], job["preview"]["consent_required"]), ("ready", True))

            confirm = {"job_id": job["id"], "source_id": run_id}
            refused = self.client.post(path + "/apply", json=confirm)
            self.assertEqual(refused.status_code, 422, refused.text)
            self.assertIn("동의", refused.text)
            self.assertEqual(self.client.post(path + "/apply", json={**confirm, "consent": True}).status_code, 202)
            self.assertTrue(process_one(self.store))
            self.assertEqual(execute.call_args.kwargs, {"consent": True, "backup_id": None, "consent_flag": flag})
            job = self.client.get(path).json()
            self.assertEqual((job["state"], job["error"], job["backup_id"]), ("succeeded", None, backup))
            self.assertEqual(job["result"]["outcome"], "incomplete")
            self.assertEqual(self.finish_scan(report).audit_scope, "postgresql")

            values.return_value = {}
            self.assertEqual(self.client.post(path + "/rollback", json={"job_id": job["id"]}).status_code, 202)
            self.assertTrue(process_one(self.store))
            job = self.client.get(path).json()
            self.assertEqual((job["state"], job["backup_id"]), ("succeeded", None))
            self.assertNotIn("consent_flag", execute.call_args.kwargs)

    def test_dbms_standby_preview_is_skipped_without_an_applicable_plan(self):
        self.ready_catalog()
        run_id, _ = self.dbms_scan("D-02")
        skipped = FixResult.model_validate({
            "code": "D-02", "contract_version": 2, "operation": "dry-run", "outcome": "no_change",
            "reason_code": "standby_skipped", "changed": False, "backup_id": None, "rollback": "not_requested",
            "plan": [], "message": "[건너뜀]", "before": {"status": "fail", "evidence": "기준 미충족"}, "after": None,
            "consent_required": True, "consent_flag": "--accept-access-impact",
        })
        path = f"{API}/fixes/{NODE}/D-02"
        with patch("app.audit_api.unix_fix_description", return_value=(self.revision, self.dbms_description("D-02"))), \
                patch("app.audit_runner.cce_baseline", return_value={"D-02": {"allowed_roles": ["postgres"]}}), \
                patch("app.audit_worker.collect_unix_fix", return_value=skipped):
            self.assertEqual(self.client.post(path + "/preview", json={"source_id": run_id}).status_code, 202)
            self.assertTrue(process_one(self.store))
            job = self.client.get(path).json()
            self.assertEqual((job["state"], job["error"], job["preview"]["reason_code"]), ("ready", None, "standby_skipped"))
            apply = self.client.post(path + "/apply", json={"job_id": job["id"], "source_id": run_id, "consent": True})
            self.assertEqual(apply.status_code, 409, apply.text)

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

    def test_web16_change_is_single_use_and_replaces_only_current_scope(self):
        self.ready_catalog()
        self.assertTrue(self.client.get(f"{API}/catalog").json()["web16_ready"])
        source = self.queue_scan()
        self.finish_scan(observation())
        path = f"{API}/runs/{source}/web16-plan"
        self.assertIsNone(self.client.get(path).json())
        preview = Web16Change.model_validate({
            "control": "WEB-16", "file": "/etc/nginx/nginx.conf", "directive": "server_tokens off;", "edits": 1,
            "plan_hash": "a" * 64, "changed": False, "before": {"status": "fail", "evidence": "버전 표시"},
            "after": None, "message": "설정 1건 변경 예정",
        })

        def plan():
            queued = self.client.post(path, json={})
            self.assertEqual(queued.status_code, 202, queued.text)
            plan_id = queued.json()["id"]
            self.assertEqual(self.client.post(path, json={}).json()["id"], plan_id)
            apply_path = f"{path}/{plan_id}/apply"
            self.assertEqual(self.client.post(apply_path, json={}).status_code, 409)
            with patch("app.audit_worker.collect_web16_change", return_value=preview) as read:
                self.assertTrue(process_one(self.store))
                self.assertEqual(read.call_args.kwargs, {})
            self.assertEqual(self.client.get(path).json()["state"], "ready")
            return apply_path

        apply_path = plan()
        first = self.client.post(apply_path, json={})
        self.assertEqual(first.status_code, 202, first.text)
        self.assertEqual(self.client.post(apply_path, json={}).status_code, 409)
        with (
            patch("app.audit_worker.collect_web16_change", side_effect=AuditUnavailable("승인한 설정이 변경되었습니다.")) as apply,
            patch("app.audit_worker.collect_report") as scan,
        ):
            self.assertTrue(process_one(self.store))
            self.assertEqual(apply.call_args.kwargs, {"expected_plan": preview.plan_hash})
            scan.assert_not_called()
        self.assertEqual(self.report(first.json()["id"])["state"], "failed")
        original = self.report(source)["report"]["findings"]

        renewed = plan()
        self.assertNotEqual(renewed, apply_path)
        accepted = self.client.post(renewed, json={})
        self.assertEqual(accepted.status_code, 202, accepted.text)
        job = accepted.json()
        self.assertEqual(job["audit_scope"], "nginx")
        with patch("app.audit_worker.collect_web16_change", return_value=preview) as apply:
            self.finish_scan(observation("nginx", nginx_passes=True))
            self.assertEqual(apply.call_args.kwargs, {"expected_plan": preview.plan_hash})
        self.assertEqual(self.client.get(path).status_code, 404)
        latest = {item["code"]: item for item in self.report(job["id"])["report"]["findings"]}
        self.assertEqual(latest["WEB-16"]["status"], "pass")
        self.assertEqual(latest["linux.auditd.service"], original[0])
        self.assertEqual([item["id"] for item in self.client.get(f"{API}/runs").json()], [job["id"]])
        with self.store.connect() as connection:
            self.assertEqual(connection.execute("SELECT count(*) AS total FROM albatross_web16_plan").fetchone()["total"], 0)

    def test_ec2_replacement_with_same_name_and_ip_cannot_reuse_a_result(self):
        self.ready_catalog()
        old = self.queue_scan()
        self.finish_scan(observation())
        stale = self.queue_scan()

        def replacing_during_scan(*_, on_progress):
            self.enroll({REPLACEMENT: NODE_SETTINGS})
            return observation(repaired=True)

        with patch("app.audit_worker.collect_report", side_effect=replacing_during_scan):
            self.assertTrue(process_one(self.store))
        self.assertEqual(self.client.get(f"{API}/runs").json(), [])
        self.assertEqual(self.client.get(f"{API}/runs/{old}").status_code, 404)
        node = NodeSettings.model_validate(NODE_SETTINGS)
        self.assertIsNone(self.store.current_detail(REPLACEMENT, node))
        self.assertEqual(self.client.get(f"{API}/runs/{stale}").status_code, 404)
        self.assertEqual(self.client.post(f"{API}/runs/{old}/recheck", json={}).status_code, 404)
        self.assertEqual(self.client.post(f"{API}/runs/{old}/repair", json={}).status_code, 404)
        self.assertEqual(self.client.post(f"{API}/runs", json={"node_ids": [NODE]}).status_code, 422)
        new = self.queue_scan(REPLACEMENT, "nginx")
        self.finish_scan(observation("nginx", nginx_passes=True))
        active = self.report(new)
        self.assertEqual(active["node_id"], REPLACEMENT)
        self.assertEqual(str(self.store.current_detail(REPLACEMENT, node).id), new)
        self.assertEqual([item["code"] for item in active["report"]["findings"]], ["WEB-16"])

        self.enroll({REPLACEMENT: {**NODE_SETTINGS, "address": "192.0.2.12"}})
        self.assertEqual(self.client.get(f"{API}/runs").json(), [])
        self.assertEqual(self.client.get(f"{API}/runs/{new}").status_code, 404)
        self.assertIsNone(self.store.current_detail(REPLACEMENT, NodeSettings.model_validate({**NODE_SETTINGS, "address": "192.0.2.12"})))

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
