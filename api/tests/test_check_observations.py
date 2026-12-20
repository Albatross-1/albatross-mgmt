"""CCE-DBMS 결과의 verdict_reason·observations·역할 전달과 비밀값 가림을 확인한다 (DB 접속 없음)."""

import json
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from app.audit_models import (AuditDetail, AuditSsmRoute, AuditTarget, CurrentObservation, Finding, NodeSettings,
                              Observation, SECRET_PATTERNS, redact)
from app.audit_store import snapshot

AUDIT = Path(__file__).resolve().parents[2] / "ansible" / "audit"
sys.path.insert(0, str(AUDIT / "files"))
try:
    import cce_checks
finally:
    sys.path.pop(0)

PLATFORM = {"id": "ubuntu", "version": "24.04", "label": "Ubuntu 24.04"}
SCRAM = "SCRAM-SHA-256$4096:c2FsdA==$c3RvcmVk:c2VydmVy"
MD5 = "md5" + "0123456789abcdef" * 2
KEY = "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC\n-----END PRIVATE KEY-----"
# 화면·API·로그 어디에도 나오면 안 되는 원문 조각.
SECRETS = ("c2FsdA==", "0123456789abcdef", "hunter2SECRET", "app:pw@db", "MIIEvQIBADANBg", "s3cretPG",
           "/etc/ssl/private/client.key", "quotedSecret", "EC PRIVATE")
LEAKY = {
    "verdict_reason": f"primary_conninfo에 password=hunter2SECRET 가 있어 취약입니다. {SCRAM}",
    "observations": [
        {"target": "app 비밀번호", "current": f"저장됨 {MD5}", "expected": "SCRAM", "ok": False, "decisive": True,
         "note": "postgresql://app:pw@db:5432/app 접속 문자열"},
        {"target": "ssl_key_file", "current": KEY, "expected": None, "ok": None, "decisive": False,
         "note": "PGPASSWORD=s3cretPG sslkey=/etc/ssl/private/client.key"},
        {"target": "sslpassword", "current": "sslpassword = 'quotedSecret value'", "expected": None, "ok": None,
         "decisive": False, "note": "-----BEGIN EC PRIVATE KEY-----\nabc"},
    ],
}


def assert_no_secret(case, text):
    for secret in SECRETS:
        case.assertNotIn(secret, text)


class RedactionTests(TestCase):
    def test_only_the_secret_value_is_hidden(self):
        self.assertEqual(redact("host=db password=hunter2SECRET user=app"), "host=db password=(값 숨김) user=app")
        self.assertEqual(redact("PGPASSWORD=s3cretPG psql"), "PGPASSWORD=(값 숨김) psql")
        self.assertEqual(redact("sslkey=/etc/ssl/private/client.key sslmode=require"),
                         "sslkey=(값 숨김) sslmode=require")
        self.assertEqual(redact(f"저장 형식 {SCRAM}, 1개"), "저장 형식 (값 숨김), 1개")
        self.assertEqual(redact(f"해시 {MD5} 사용"), "해시 (값 숨김) 사용")
        self.assertEqual(redact("주소 postgresql://app:pw@db:5432/app 사용"), "주소 (값 숨김) 사용")
        self.assertEqual(redact(f"키 {KEY} 끝"), "키 (값 숨김) 끝")
        self.assertEqual(redact("잘린 키 -----BEGIN RSA PRIVATE KEY-----\nMIIE"), "잘린 키 (값 숨김)")
        # 노드와 API가 차례로 가려도 결과가 같다.
        for text in ("password=hunter2SECRET", f"sslkey = x {SCRAM}", KEY, "PGPASSWORD='a b'"):
            self.assertEqual(redact(redact(text)), redact(text))
            self.assertEqual(redact(cce_checks.redact(text)), cce_checks.redact(text))
        # 비밀값이 아닌 평범한 설정 설명은 그대로 둔다.
        for text in ("password_encryption = scram-sha-256", "SCRAM이 아닌 비밀번호 0개", "log_statement: none → ddl"):
            self.assertEqual(redact(text), text)

    def test_node_and_api_use_the_same_rules(self):
        self.assertEqual([(pattern.pattern, pattern.flags, replacement) for pattern, replacement in SECRET_PATTERNS],
                         [(pattern.pattern, pattern.flags, replacement) for pattern, replacement in cce_checks.SECRET_PATTERNS])
        self.assertEqual(cce_checks.HIDDEN, "(값 숨김)")


class NodeNormalizationTests(TestCase):
    def test_rows_are_cleaned_without_failing_the_check(self):
        rows = [{"target": f"설정 {index}", "current": "on", "expected": "on", "ok": True, "decisive": False, "note": "x"}
                for index in range(35)]
        rows[:0] = [
            "문자열 행", {"target": "", "current": "on"}, {"target": "현재값 없음", "current": None},
            {"target": "a" * 300, "current": "b" * 300, "expected": 5, "ok": 1, "decisive": "true", "note": None},
        ]
        reason, cleaned = cce_checks.check_observations({"verdict_reason": "  이유  ", "observations": rows})
        self.assertEqual(reason, "이유")
        self.assertEqual(len(cleaned), 30)
        self.assertEqual(cleaned[0], {"target": "a" * 200, "current": "b" * 200, "expected": None, "ok": None,
                                      "decisive": False, "note": None})
        self.assertEqual(set(cleaned[1]), {"target", "current", "expected", "ok", "decisive", "note"})
        self.assertEqual(cce_checks.check_observations({"observations": "bad", "verdict_reason": 3}), (None, []))
        self.assertEqual(cce_checks.check_observations({}), (None, []))

    def test_extra_keys_in_a_row_are_not_forwarded(self):
        _, rows = cce_checks.check_observations({"observations": [
            {"target": "t", "current": "c", "ok": False, "decisive": True, "password": "hunter2SECRET"}]})
        self.assertEqual(rows, [{"target": "t", "current": "c", "expected": None, "ok": False, "decisive": True, "note": None}])

    def run_script(self, payload, returncode=1):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            (directory / "D-26.sh").write_text(f"cat <<'JSON'\n{json.dumps(payload)}\nJSON\nexit {returncode}\n",
                                               encoding="utf-8")
            return cce_checks.script_finding("D-26", "PostgreSQL", directory, PLATFORM, float("inf"))

    def test_dbms_result_keeps_reason_and_rows_with_secrets_hidden(self):
        finding = self.run_script({"schema_version": 1, "code": "D-26", "status": "fail", "evidence": "log_statement none",
                                   **LEAKY})
        self.assertEqual(finding["status"], "fail")
        self.assertEqual(finding["evidence"], "log_statement none")
        self.assertIn("password=(값 숨김)", finding["verdict_reason"])
        self.assertEqual([row["target"] for row in finding["observations"]], ["app 비밀번호", "ssl_key_file", "sslpassword"])
        self.assertTrue(finding["observations"][0]["decisive"])
        self.assertEqual(finding["observations"][1]["current"], "(값 숨김)")
        assert_no_secret(self, json.dumps(finding, ensure_ascii=False))
        # 노드가 정리한 결과는 API 모델 검증을 그대로 통과한다.
        Finding.model_validate(finding)

    def test_results_without_new_fields_stay_as_before(self):
        finding = self.run_script({"schema_version": 1, "code": "D-26", "status": "pass", "evidence": "ddl"}, 0)
        self.assertNotIn("verdict_reason", finding)
        self.assertNotIn("observations", finding)
        model = Finding.model_validate(finding)
        self.assertIsNone(model.verdict_reason)
        self.assertEqual(model.observations, [])

    def test_collection_error_keeps_the_reason_with_empty_rows(self):
        finding = self.run_script({"schema_version": 1, "code": "D-26", "status": "unknown", "evidence": "조회 실패",
                                   "verdict_reason": "설정을 읽지 못해 수동 확인이 필요합니다.", "observations": []}, 2)
        self.assertEqual((finding["status"], finding["assessment"]), ("unknown", "manual"))
        self.assertEqual(finding["verdict_reason"], "설정을 읽지 못해 수동 확인이 필요합니다.")
        self.assertNotIn("observations", finding)


class DbmsRoleTests(TestCase):
    def test_role_query_is_read_only_and_never_fails_the_scan(self):
        calls = []

        def command(stdout, returncode=0):
            def run(*args, timeout):
                calls.append(args)
                return CompletedProcess(args, returncode, stdout, "")
            return run

        self.assertEqual(cce_checks.dbms_role(command("f\n")), "writer")
        self.assertEqual(cce_checks.dbms_role(command("t\n")), "streaming")
        self.assertIsNone(cce_checks.dbms_role(command("", 2)))
        self.assertIsNone(cce_checks.dbms_role(command("maybe")))
        self.assertIsNone(cce_checks.dbms_role(lambda *args, timeout: None))

        def broken(*args, timeout):
            raise OSError("psql missing")
        self.assertIsNone(cce_checks.dbms_role(broken))
        args = calls[0]
        self.assertIn("PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=3000", args)
        self.assertEqual(args[-2:], ("-c", "SELECT pg_is_in_recovery()"))
        self.assertEqual(sum(arg == "-c" for arg in args), 1)

    def scan(self, scopes):
        plan = {"audit_scope": "auto", "platform": PLATFORM, "services": [], "scopes": scopes, "codes": [], "issues": []}
        with patch.object(cce_checks, "dbms_role", return_value="writer") as role:
            return cce_checks.scan(plan, Path("/nonexistent")), role

    def test_role_is_read_only_for_dbms_scans(self):
        report, role = self.scan(["linux"])
        self.assertNotIn("dbms_role", report)
        role.assert_not_called()
        report, role = self.scan(["linux", "postgresql"])
        self.assertEqual(report["dbms_role"], "writer")
        role.assert_called_once_with()


def finding(code="D-26", **extra):
    return {"code": code, "scope": "PostgreSQL", "title": "감사 기록", "status": "fail", "evidence": "none", **extra}


def report(scope, role, findings):
    return Observation.model_validate({"audit_scope": scope, "platform": PLATFORM, "services": [],
                                       "findings": findings, "dbms_role": role})


class ApiModelTests(TestCase):
    def test_stored_and_returned_report_hides_secrets(self):
        detail = AuditDetail.model_validate({
            "id": uuid4(), "node_id": "i-00000000000000001", "node_name": "db-1", "revision": "a" * 40,
            "kind": "scan", "state": "succeeded", "requested_at": datetime.now(UTC), "started_at": None,
            "finished_at": None, "error": None,
            "report": {"audit_scope": "postgresql", "platform": PLATFORM, "services": [], "dbms_role": "streaming",
                       "findings": [finding(**LEAKY)]},
        })
        body = detail.model_dump_json()
        assert_no_secret(self, body)
        row = json.loads(body)["report"]["findings"][0]
        self.assertEqual(json.loads(body)["report"]["dbms_role"], "streaming")
        self.assertEqual(set(row["observations"][0]), {"target", "current", "expected", "ok", "decisive", "note"})
        self.assertEqual(row["observations"][0]["current"], "저장됨 (값 숨김)")

    def test_old_reports_read_as_null_and_empty(self):
        old = CurrentObservation.model_validate({"audit_scope": "auto", "platform": PLATFORM, "services": [],
                                                 "findings": [finding()]})
        self.assertIsNone(old.dbms_role)
        self.assertIsNone(old.findings[0].verdict_reason)
        self.assertEqual(old.findings[0].observations, [])
        self.assertIn('"verdict_reason":null,"observations":[]', old.model_dump_json())

    def test_limits_reject_oversized_rows(self):
        with self.assertRaises(ValueError):
            Finding.model_validate(finding(observations=[{"target": "t", "current": "c"}] * 31))

    def test_snapshot_keeps_the_role_of_the_last_dbms_scan(self):
        at = datetime.now(UTC)
        dbms = snapshot(report("postgresql", "writer", [finding(verdict_reason="이유")]), at)
        current = {"report": dbms.model_dump(mode="json"), "finished_at": at, "requested_at": at}
        linux = snapshot(report("linux", None, [{**finding("U-01"), "scope": "Ubuntu 24.04"}]), at, current)
        self.assertEqual(linux.dbms_role, "writer")
        self.assertEqual(next(item for item in linux.findings if item.code == "D-26").verdict_reason, "이유")
        rescanned = snapshot(report("postgresql", "streaming", [finding()]), at, current)
        self.assertEqual(rescanned.dbms_role, "streaming")
        failed_role = snapshot(report("postgresql", None, [finding()]), at, current)
        self.assertIsNone(failed_role.dbms_role)

    def test_target_exposes_only_the_ec2_id(self):
        node = NodeSettings(name="db-1", address="10.0.1.5", ssh_user="ec2-user", ssh_port=22,
                            ssm=AuditSsmRoute(region="ap-northeast-2", vpc_id="vpc-0123456789abcdef0",
                                              node_id="i-0123456789abcdef0", host_key="ssh-ed25519 AAAA"))
        from app.audit_api import catalog_targets
        targets = catalog_targets({"i-0123456789abcdef0": node, "vm-1": node.model_copy(update={"ssm": None})})
        self.assertEqual([(target.id, target.instance_id) for target in targets],
                         [("i-0123456789abcdef0", "i-0123456789abcdef0"), ("vm-1", None)])
        self.assertEqual(set(AuditTarget.model_fields), {"id", "name", "allow_auditd_repair", "instance_id"})


class WorkerLogTests(TestCase):
    """점검 결과가 틀려 실패하거나 성공할 때 워커 로그·실패 메시지·저장값에 비밀값이 남지 않는다."""

    class Store:
        def __init__(self, run):
            self.run, self.finished = run, None
            self.fixes = Mock()
            self.fixes.claim.return_value = None

        def claim(self):
            return (self.run, "fingerprint")

        def record_progress(self, *_):
            pass

        def finish(self, run, report, error=None):
            self.finished = (report, error)

    def process(self, playbook_output):
        from app import audit_worker
        from app.audit_models import AuditRun
        run = AuditRun.model_validate({"id": uuid4(), "node_id": "i-00000000000000001", "node_name": "db-1",
                                       "revision": "a" * 40, "audit_scope": "postgresql", "kind": "scan",
                                       "state": "running", "requested_at": datetime.now(UTC), "started_at": None,
                                       "finished_at": None, "error": None})
        store = self.Store(run)
        with (patch.object(audit_worker, "registered_target", return_value=(Mock(repository_revisions=lambda: {"dbms": "d" * 40}), NodeSettings(
                  name="db-1", address="10.0.1.5", ssh_user="ec2-user", ssh_port=22))),
              patch("app.audit_runner.run_playbook", return_value=playbook_output),
              self.assertLogs(level=logging.DEBUG) as logs):
            logging.getLogger("app.audit_worker").debug("start")
            self.assertTrue(audit_worker.process_one(store))
        return store.finished, "\n".join(logs.output)

    def leaky_report(self, rows):
        return json.dumps({"audit_scope": "postgresql", "platform": PLATFORM, "services": [], "dbms_role": "writer",
                           "findings": [finding(verdict_reason=LEAKY["verdict_reason"], observations=rows)]})

    def test_rejected_report_does_not_leak_through_logs_or_errors(self):
        (report, error), logs = self.process(self.leaky_report(LEAKY["observations"] * 11))
        self.assertIsNone(report)
        assert_no_secret(self, f"{error}\n{logs}")

    def test_saved_report_has_secrets_hidden(self):
        (report, error), logs = self.process(self.leaky_report(LEAKY["observations"]))
        self.assertIsNone(error)
        self.assertEqual(report.source_revisions, {"dbms": "d" * 40})
        self.assertEqual(report.dbms_role, "writer")
        assert_no_secret(self, f"{report.model_dump_json()}\n{logs}")
