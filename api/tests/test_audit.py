import json
import os
import subprocess
from datetime import UTC, datetime, timedelta
from hashlib import sha256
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

from app.audit_models import AuditProgress, FindingGuide, FixDescription, FixResult, NodeSettings, Observation
from app.audit_runner import CCE_FILES, KISA_FILES, AuditUnavailable
from app.audit_source import REPOSITORIES
from app.audit_store import AuditStore, PendingRun
from app.audit_fixes import StaleFix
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


class AuditCompatibilityTests(TestCase):
    def test_old_inventory_keeps_the_enrollment_key_without_publishing_retired_settings(self):
        policy = {"datastream": "/usr/share/xml/scap/ssg/content/ssg-ubuntu2404-ds.xml", "profile": "test"}
        route = {"region": "ap-northeast-2", "vpc_id": "vpc-12345678", "node_id": NODE,
                 "host_key": "ssh-ed25519 " + "a" * 64}
        for previous in (None, policy):
            for via_ssm in (False, True):
                old = dict(NODE_SETTINGS, scap=previous)
                if via_ssm:
                    old["ssm"] = route
                expected = sha256(json.dumps(old, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
                node = NodeSettings.model_validate(old)
                self.assertEqual(node.fingerprint(), expected)
                self.assertNotIn("scap", node.model_dump())
                if previous is None:
                    old.pop("scap")
                    self.assertEqual(NodeSettings.model_validate(old).fingerprint(), expected)
                old["address"] = "192.0.2.13"
                self.assertNotEqual(NodeSettings.model_validate(old).fingerprint(), expected)
        with self.assertRaises(ValueError):
            NodeSettings.model_validate(dict(NODE_SETTINGS, unexpected=True))

    def test_historical_rows_drop_retired_controls_but_keep_auditd_after_partial_recheck(self):
        from app.audit_models import CurrentObservation
        from app.audit_store import snapshot

        raw = observation().model_dump()
        raw["findings"].extend(dict(raw["findings"][0], code=code, cce="CCE-12345-6")
                               for code in ("linux.scap", "xccdf_org.ssgproject.content_rule_service_auditd_enabled"))
        current = CurrentObservation.model_validate(raw)
        self.assertEqual([row.code for row in current.findings], ["linux.auditd.service", "WEB-16", "WEB-04"])
        self.assertNotIn("cce", current.findings[0].model_dump())
        now = datetime.now(UTC)
        updated = snapshot(observation("nginx", nginx_passes=True), now, {"report": raw, "finished_at": now})
        self.assertEqual([(row.code, row.status) for row in updated.findings],
                         [("WEB-16", "pass"), ("linux.auditd.service", "fail")])

    def test_incident_counts_exclude_auditd_and_inapplicable_controls(self):
        from types import SimpleNamespace
        from fastapi import Response
        from app.observations import incidents

        target = SimpleNamespace(incident=SimpleNamespace(target_id=NODE), cce=None)
        audit = SimpleNamespace(finished_at=datetime.now(UTC), report=observation())
        audit.report.findings[-1].assessment = "not_applicable"
        with (
            patch.object(incidents, "incident_scope", return_value=("prod", "test", "test")),
            patch.object(incidents, "incident_store") as store,
            patch.object(incidents, "load_settings") as settings,
            patch.object(incidents, "AuditStore") as audits,
        ):
            store.return_value.detail.return_value = target
            settings.return_value.nodes = {NODE: NodeSettings.model_validate(NODE_SETTINGS)}
            audits.return_value.current_detail.return_value = audit
            result = incidents.incident_detail(uuid4(), Response(), None)
            self.assertEqual((result.cce.passed, result.cce.failed, result.cce.unknown), (0, 1, 0))
            audit.report = observation("linux")
            target.cce = None
            self.assertIsNone(incidents.incident_detail(uuid4(), Response(), None).cce)


class FindingGuideTests(TestCase):
    def test_web16_uses_remediation_flag_and_accepts_older_guides(self):
        report = observation().model_dump()
        guide = report["findings"][1]["guide"]
        self.assertTrue(FindingGuide.model_validate(guide).remediable)

        del guide["remediable"]
        self.assertTrue(FindingGuide.model_validate(guide).script)
        self.assertFalse(FindingGuide.model_validate(guide).remediable)

        guide.update(script=False, remediable=True)
        self.assertTrue(FindingGuide.model_validate(guide).remediable)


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
        for name in ("audit.yml", "recheck.yml", "files/audit_node.py", *KISA_FILES, *CCE_FILES):
            file = cls.source / name
            file.parent.mkdir(exist_ok=True)
            file.write_text("# immutable catalog fixture\n", encoding="utf-8")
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

    def test_dbms_reason_rows_and_role_are_stored_and_returned_without_secrets(self):
        self.ready_catalog()
        run_id = self.queue_scan(scope="postgresql")
        dbms = {"code": "D-26", "scope": "PostgreSQL", "title": "감사 기록", "status": "fail", "evidence": "log_statement none",
                "verdict_reason": "log_statement가 기준과 달라 취약입니다. password=hunter2SECRET",
                "observations": [{"target": "log_statement", "current": "none", "expected": "ddl", "ok": False,
                                  "decisive": True, "note": "postgresql://app:pw@db/app"}]}
        old = {**dbms, "code": "D-08", "verdict_reason": None, "observations": []}
        del old["verdict_reason"], old["observations"]
        self.finish_scan(Observation.model_validate({
            "audit_scope": "postgresql", "platform": {"id": "ubuntu", "version": "24.04", "label": "Ubuntu 24.04"},
            "services": [{"name": "PostgreSQL", "unit": "patroni.service"}], "findings": [dbms, old], "dbms_role": "writer",
        }))
        response = self.client.get(f"{API}/runs/{run_id}")
        self.assertNotIn("hunter2SECRET", response.text)
        self.assertNotIn("app:pw@db", response.text)
        report = response.json()["report"]
        self.assertEqual(report["dbms_role"], "writer")
        current, legacy = report["findings"]
        self.assertEqual(current["verdict_reason"], "log_statement가 기준과 달라 취약입니다. password=(값 숨김)")
        self.assertEqual(current["observations"], [{"target": "log_statement", "current": "none", "expected": "ddl",
                                                    "ok": False, "decisive": True, "note": "(값 숨김)"}])
        self.assertEqual((legacy["verdict_reason"], legacy["observations"]), (None, []))
        with psycopg.connect(self.store.dsn) as connection:
            stored = connection.execute("SELECT report::text FROM albatross_audit_run WHERE id = %s", (run_id,)).fetchone()[0]
        self.assertNotIn("hunter2SECRET", stored)
        self.assertEqual(self.client.get(f"{API}/catalog").json()["targets"][0]["instance_id"], None)

    def enable_test_repositories(self):
        # GitHub 대신 테스트 전용 Git 저장소 세 개에 실제 커밋을 만든다.
        env = {"MGMT_AUDIT_EXTERNAL_REPOSITORIES": "1", "GIT_CONFIG_COUNT": str(len(REPOSITORIES))}
        for i, repo in enumerate(REPOSITORIES.values()):
            path = self.nodes_path.parent / repo.name
            path.mkdir()
            self.git(path, "init", "-q", "-b", "main")
            env[f"GIT_CONFIG_KEY_{i}"] = f"url.{path.as_uri()}.insteadOf"
            env[f"GIT_CONFIG_VALUE_{i}"] = repo.remote
        self.enterContext(patch.dict(os.environ, env))

    def publish_test_main(self, version):
        tips = {}
        for key, code in (("unix", "U-16"), ("web", "WEB-16"), ("dbms", "D-08")):
            path = self.nodes_path.parent / REPOSITORIES[key].name
            (path / "check").mkdir(exist_ok=True)
            (path / "check" / f"{code}.sh").write_text(f"# main {version} {code}\\n")
            self.git(path, "add", ".")
            self.git(path, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", version)
            tips[key] = self.git(path, "rev-parse", "HEAD")
        self.ready_catalog()
        return self.client.get(f"{API}/catalog").json()["revision"], tips

    def test_queued_scan_and_report_recheck_keep_their_three_commits(self):
        self.enable_test_repositories()
        before, tips = self.publish_test_main("A")
        response = self.client.post(f"{API}/runs", json={"node_ids": [NODE], "revision": before})
        self.assertEqual(response.status_code, 202, response.text)
        run_id = response.json()[0]["id"]
        after, updated = self.publish_test_main("B")
        self.assertNotEqual(before, after)
        self.assertEqual(self.client.post(f"{API}/runs", json={"node_ids": [REPLACEMENT], "revision": before}).status_code, 409)

        with patch("app.audit_runner.run_playbook", return_value=observation().model_dump_json()) as play:
            self.assertTrue(process_one(self.store))
            self.assertEqual(play.call_args.args[2].revision, before)
            detail = self.report(run_id)
            self.assertTrue(detail["snapshot_available"])
            self.assertEqual(detail["report"]["source_revisions"], tips)
            repeat = self.client.post(f"{API}/runs/{run_id}/recheck", json={})
            self.assertEqual(repeat.status_code, 202, repeat.text)
            self.assertEqual(repeat.json()["revision"], before)
            self.assertTrue(process_one(self.store))
            self.assertEqual(play.call_args.args[2].revision, before)
            self.assertEqual(self.report(repeat.json()["id"])["report"]["source_revisions"], tips)
            fresh = self.queue_scan()
            self.assertTrue(process_one(self.store))
            self.assertEqual(self.report(fresh)["report"]["source_revisions"], updated)
            self.assertEqual(play.call_args.args[2].revision, after)

    def test_lost_snapshot_does_not_use_new_main_for_previous_report(self):
        self.enable_test_repositories()
        before, _ = self.publish_test_main("A")
        run_id = self.queue_scan()
        self.finish_scan(observation())
        self.publish_test_main("B")
        self.git(Path(os.environ["MGMT_AUDIT_REPO"]), "update-ref", "-d", f"refs/albatross/audit-revisions/{before}")
        self.assertFalse(self.report(run_id)["snapshot_available"])
        for action in ("repair", "recheck"):
            self.assertEqual(self.client.post(f"{API}/runs/{run_id}/{action}", json={}).status_code, 409)
        self.assertEqual(self.client.post(f"{API}/fixes/{NODE}/WEB-16/preview", json={"source_id": run_id}).status_code, 409)
        self.assertFalse(process_one(self.store))

    def test_unix_fix_consent_recheck_and_backup_survive_report_replacement(self):
        self.enable_test_repositories()
        before, _ = self.publish_test_main("A")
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
            self.publish_test_main("B")
            self.assertTrue(process_one(self.store))
            job = self.client.get(path).json()
            self.assertEqual(job["state"], "ready")
            self.assertEqual(job["revision"], before)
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
            self.assertEqual(self.finish_scan(report).revision, before)
            self.assertEqual(self.client.get(f"{API}/runs/{run_id}").status_code, 404)
            request = self.client.post(path + "/rollback", json={"job_id": job["id"]})
            self.assertEqual(request.status_code, 202, request.text)
            self.assertTrue(process_one(self.store))
            self.assertEqual(self.client.get(path).json()["result"]["rollback"], "restored")
            self.assertIsNone(self.client.get(path).json()["backup_id"])
            self.assertEqual(execute.call_args.kwargs["backup_id"], backup)
            self.assertTrue(all(call.args[0].revision == before for call in lookup.call_args_list))
            self.assertTrue(all(call.args[2].revision == before for call in execute.call_args_list))
            self.assertEqual(self.finish_scan(report).revision, before)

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
    def fix_description(code):
        return FixDescription(
            mode="auto", description="항목 조치", impact="영향", requires_consent=False, consent_flag=None, inputs=[],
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
        with patch("app.audit_api.unix_fix_description", return_value=(self.revision, self.fix_description("D-26"))), \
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
        with patch("app.audit_api.unix_fix_description", return_value=(self.revision, self.fix_description("D-02"))), \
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

    def test_web16_uses_shared_fix_queue_on_nginx_host(self):
        self.ready_catalog()
        source = self.queue_scan()
        self.finish_scan(observation())
        path = f"{API}/fixes/{NODE}/WEB-16"
        preview = FixResult(code="WEB-16", contract_version=2, operation="dry-run", outcome="planned",
                            changed=False, backup_id=None, rollback="not_requested", plan=["server_tokens off"],
                            message="", before={"status": "fail", "evidence": "server_tokens on"}, after=None)
        description = self.fix_description("WEB-16")
        with patch("app.audit_api.unix_fix_description", return_value=(self.revision, description)), \
                patch("app.audit_worker.collect_unix_fix", return_value=preview) as execute:
            request = self.client.post(path + "/preview", json={"source_id": source})
            self.assertEqual(request.status_code, 202, request.text)
            self.assertTrue(process_one(self.store))
            run = execute.call_args.args[0]
            self.assertEqual((run.node_id, run.audit_scope), (NODE, "nginx"))
            self.assertEqual(self.client.get(path).json()["preview"]["code"], "WEB-16")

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


    def test_recheck_keeps_other_findings_and_locks_the_node(self):
        self.ready_catalog()
        self.queue_scan()
        self.finish_scan(observation())
        node = NodeSettings.model_validate(NODE_SETTINGS)
        prior = self.store.current_detail(NODE, node)
        fix = self.store.fixes
        code = "WEB-16"
        first = fix.queue(NODE, node, prior.revision, code, "preview", source_id=prior.id)
        self.assertEqual(first.queue_position, 1)
        preview = FixResult(code=code, contract_version=2, operation="dry-run", outcome="planned",
                            changed=False, backup_id=None, rollback="not_requested", plan=["hide version"],
                            message="", before={"status": "fail", "evidence": "version"}, after=None)
        fix.finish(fix.claim(), preview)
        job = fix.queue(NODE, node, prior.revision, code, "apply", source_id=prior.id, job_id=first.id)
        self.assertEqual(job.queue_position, 1)
        other = node.model_copy(update={"name": "다른 서버"})
        second = self.store.enqueue({REPLACEMENT: other}, prior.revision)[0]
        self.assertEqual(second.queue_position, 2)

        def apply(*args, on_confirm, **kwargs):
            self.assertEqual(fix.get(NODE, node.fingerprint(), code).stage, "verifying")
            on_confirm(preview)
            self.assertEqual(fix.get(NODE, node.fingerprint(), code).stage, "applying")
            return preview.model_copy(update={"operation": "apply", "outcome": "applied", "changed": True,
                                              "backup_id": "20261211T000000Z.aA012345"})

        with patch("app.audit_worker.supports_guard", return_value=True), \
                patch("app.audit_worker.collect_unix_fix", side_effect=apply) as execute:
            self.assertTrue(process_one(self.store))
            self.assertEqual(execute.call_count, 1)
        queued = fix.get(NODE, node.fingerprint(), code)
        self.assertEqual((queued.recheck_state, queued.queue_position), ("queued", 1))
        with self.assertRaises(PendingRun):
            self.store.enqueue({NODE: node}, prior.revision)
        with self.assertRaises(StaleFix):
            fix.queue(NODE, node, prior.revision, code, "rollback", job_id=first.id)
        run = self.finish_scan(observation("nginx", nginx_passes=True))
        self.assertEqual((run.recheck_code, run.id), (code, queued.recheck_id))
        self.assertEqual(fix.get(NODE, node.fingerprint(), code).recheck_state, "succeeded")
        report = self.store.current_detail(NODE, node)
        rows = {item.code: item for item in report.report.findings}
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[code].status, "pass")
        self.assertEqual(rows["WEB-04"].checked_at, prior.finished_at)
        self.assertEqual(rows["linux.auditd.service"].checked_at, prior.finished_at)

        # 후속 보고서에서 대상 항목이 빠지면 이전 증거를 그대로 남기고 실패를 알린다.
        fix.queue(NODE, node, prior.revision, code, "rollback", job_id=first.id)
        fix.finish(fix.claim(), preview.model_copy(update={"operation": "rollback", "rollback": "restored"}))
        self.finish_scan(observation("linux"))
        self.assertEqual(fix.get(NODE, node.fingerprint(), code).recheck_state, "failed")
        self.assertEqual(self.store.current_detail(NODE, node).id, report.id)

    def test_changed_plan_never_reaches_apply(self):
        self.ready_catalog()
        self.queue_scan()
        self.finish_scan(observation())
        node = NodeSettings.model_validate(NODE_SETTINGS)
        prior = self.store.current_detail(NODE, node)
        fix = self.store.fixes
        code = "WEB-16"
        approved = FixResult(code=code, contract_version=2, operation="dry-run", outcome="planned",
                             changed=False, backup_id=None, rollback="not_requested", plan=["hide version"],
                             message="", before={"status": "fail", "evidence": "version"}, after=None)
        for difference in ({"plan": ["other"]}, {"consent_required": True}, {"code": "WEB-04"}):
            first = fix.queue(NODE, node, prior.revision, code, "preview", source_id=prior.id)
            fix.finish(fix.claim(), approved)
            fix.queue(NODE, node, prior.revision, code, "apply", source_id=prior.id, job_id=first.id)

            def simulate(*args, on_confirm, **kwargs):
                on_confirm(approved.model_copy(update=difference))
                self.fail("승인이 바뀌었는데도 적용했습니다.")

            with patch("app.audit_worker.supports_guard", return_value=True), \
                    patch("app.audit_worker.collect_unix_fix", side_effect=simulate):
                self.assertTrue(process_one(self.store))
            failed = fix.get(NODE, node.fingerprint(), code)
            self.assertEqual(failed.state, "failed")
            self.assertIn("미리보기", failed.error)
            self.assertIsNone(failed.recheck_id)

    def test_parallel_claims_are_unique(self):
        from concurrent.futures import ThreadPoolExecutor

        targets = {f"i-{index:017d}": NodeSettings.model_validate(NODE_SETTINGS)
                   for index in range(1, 4)}
        queued = self.store.enqueue(targets, self.revision)
        with ThreadPoolExecutor(max_workers=6) as workers:
            results = list(workers.map(lambda _: self.store.claim(), range(6)))
        ids = [row[0].id for row in results if row]
        self.assertCountEqual(ids, [job.id for job in queued])
        with self.assertRaises(PendingRun):
            self.store.enqueue(targets, self.revision)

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
