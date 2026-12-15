"""CCE-DBMS 결과의 fix_snippet 전달과 비밀값 확인을 검사한다 (DB 접속 없음).

노드(ansible/audit/files/cce_checks.py)가 먼저 확인하고, API 모델(Finding)이 저장·조회할 때 한 번 더 확인한다.
형식이 틀리거나 비밀값이 보이면 조각 전체를 null로 두고 점검 결과는 그대로 둔다.
"""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4

from app.audit_models import SNIPPET_SECRET_PATTERNS, AuditDetail, CurrentObservation, Finding, Observation

AUDIT = Path(__file__).resolve().parents[2] / "ansible" / "audit"
sys.path.insert(0, str(AUDIT / "files"))
try:
    import cce_checks
finally:
    sys.path.pop(0)

PLATFORM = {"id": "ubuntu", "version": "24.04", "label": "Ubuntu 24.04"}
# CCE-DBMS 1be5968 check/D-26.sh가 log_connections·log_statement 위반에서 내는 조각.
D26 = {
    "language": "sql", "title": "감사 기록 설정 적용",
    "lines": [
        "-- 실행: 모든 노드에서 각각(ALTER SYSTEM은 복제되지 않음) | 재시작: 불필요(reload)",
        "ALTER SYSTEM SET log_connections = 'on';   -- 현재: off",
        "ALTER SYSTEM SET log_statement = 'ddl';   -- 현재: none | 주의! ALTER ROLE ... PASSWORD 같은 문장이 로그와 Loki에 남을 수 있습니다",
        "SELECT pg_reload_conf();   -- 현재: 위 설정 적용 전",
    ],
}
# CCE-DBMS 1be5968 check/D-25.sh가 기준값이 없을 때 내는 조각.
D25 = {
    "language": "json", "title": "D-25 기준값 추가 — 자리표시자를 최신 보안 패치 server_version_num 숫자로 바꾸세요",
    "lines": [
        "// cce-baseline.json 최상위 객체에 추가(앞 항목 뒤 쉼표 필요, // 주석은 지우고 넣기) | 재시작: 불필요",
        '"D-25": {"minimum_version_num": {"16": "<postgresql.org/support/security 기준 최신 마이너 번호(숫자)>"}}'
        "   // 현재: 기준값 미지정, server_version_num 160004 (16.4)",
    ],
}
SCRAM = "SCRAM-SHA-256$4096:c2FsdA==$c3RvcmVk:c2VydmVy"
LEAKS = (
    "ALTER ROLE app PASSWORD 'hunter2SECRET';",
    "ALTER ROLE app PASSWORD E'hunter2SECRET';",
    "primary_conninfo = 'host=db password=hunter2SECRET'",
    f"-- 현재: {SCRAM}",
    "-- 현재: md5" + "0123456789abcdef" * 2,
    "# postgresql://app:pw@db:5432/app",
    "-----BEGIN PRIVATE KEY-----",
    "export PGPASSWORD=s3cretPG",
    "sslkey=/etc/ssl/private/client.key",
)
INVALID = (
    None, "SELECT 1;", ["SELECT 1;"],
    {**D26, "language": "yaml"}, {**D26, "language": None},
    {**D26, "title": ""}, {**D26, "title": "   "}, {**D26, "title": 3}, {**D26, "title": "t" * 201},
    {**D26, "lines": []}, {**D26, "lines": "SELECT 1;"}, {**D26, "lines": ["x"] * 21}, {**D26, "lines": ["x" * 201]},
    {**D26, "lines": ["SELECT 1;", 2]}, {**D26, "lines": ["SELECT 1;\nSELECT 2;"]}, {"language": "sql", "title": "t"},
)


def finding(**extra):
    return {"code": "D-26", "scope": "PostgreSQL", "title": "감사 기록", "status": "fail", "evidence": "none", **extra}


class NodeSnippetTests(TestCase):
    def test_well_formed_snippet_is_forwarded_as_is(self):
        for snippet in (D26, D25, {**D26, "lines": ["x" * 200] * 20, "title": "t" * 200}):
            self.assertEqual(cce_checks.check_fix_snippet({"fix_snippet": snippet}), snippet)
        # 계약 밖의 키는 넘기지 않는다.
        self.assertEqual(cce_checks.check_fix_snippet({"fix_snippet": {**D26, "extra": "x"}}), D26)

    def test_invalid_snippet_becomes_null(self):
        self.assertIsNone(cce_checks.check_fix_snippet({}))
        for snippet in INVALID:
            with self.subTest(snippet=snippet):
                self.assertIsNone(cce_checks.check_fix_snippet({"fix_snippet": snippet}))

    def test_secret_drops_the_whole_snippet(self):
        for leak in LEAKS:
            with self.subTest(leak=leak):
                self.assertIsNone(cce_checks.check_fix_snippet({"fix_snippet": {**D26, "lines": [*D26["lines"], leak]}}))
                self.assertIsNone(cce_checks.check_fix_snippet({"fix_snippet": {**D26, "title": leak}}))
        # 이미 가린 값과 평범한 설정 이름은 비밀값으로 보지 않는다.
        for line in ("-- 현재: password=(값 숨김)", "ALTER SYSTEM SET password_encryption = 'scram-sha-256';"):
            self.assertIsNotNone(cce_checks.check_fix_snippet({"fix_snippet": {**D26, "lines": [line]}}))

    def run_script(self, payload, returncode=1):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            (directory / "D-26.sh").write_text(f"cat <<'JSON'\n{json.dumps(payload, ensure_ascii=False)}\nJSON\n"
                                               f"exit {returncode}\n", encoding="utf-8")
            return cce_checks.script_finding("D-26", "PostgreSQL", directory, PLATFORM, float("inf"))

    def test_script_result_carries_the_snippet_next_to_reason_and_rows(self):
        result = self.run_script({"schema_version": 1, "code": "D-26", "status": "fail", "evidence": "log_statement none",
                                  "verdict_reason": "log_statement가 달라 취약입니다.",
                                  "observations": [{"target": "log_statement", "current": "none", "ok": False}],
                                  "fix_snippet": D26})
        self.assertEqual((result["status"], result["evidence"]), ("fail", "log_statement none"))
        self.assertEqual(result["verdict_reason"], "log_statement가 달라 취약입니다.")
        self.assertEqual(result["fix_snippet"], D26)
        self.assertEqual(Finding.model_validate(result).fix_snippet.model_dump(), D26)

    def test_bad_or_leaking_snippet_never_fails_the_check(self):
        for snippet in (*INVALID[:6], {**D26, "lines": [LEAKS[0]]}):
            with self.subTest(snippet=snippet):
                result = self.run_script({"schema_version": 1, "code": "D-26", "status": "fail", "evidence": "none",
                                          "verdict_reason": "이유", "fix_snippet": snippet})
                self.assertEqual((result["status"], result["verdict_reason"]), ("fail", "이유"))
                self.assertNotIn("fix_snippet", result)
                self.assertNotIn("hunter2SECRET", json.dumps(result, ensure_ascii=False))

    def test_pass_and_collection_failure_have_no_snippet(self):
        passed = self.run_script({"schema_version": 1, "code": "D-26", "status": "pass", "evidence": "ddl",
                                  "fix_snippet": None}, 0)
        self.assertEqual(passed["status"], "pass")
        self.assertNotIn("fix_snippet", passed)
        failed = self.run_script({"schema_version": 1, "code": "D-26", "status": "unknown", "evidence": "조회 실패",
                                  "fix_snippet": None}, 2)
        self.assertEqual(failed["assessment"], "manual")
        self.assertNotIn("fix_snippet", failed)


class ApiSnippetTests(TestCase):
    def test_node_and_api_use_the_same_rules(self):
        self.assertEqual([(pattern.pattern, pattern.flags) for pattern in SNIPPET_SECRET_PATTERNS],
                         [(pattern.pattern, pattern.flags) for pattern in cce_checks.SNIPPET_SECRET_PATTERNS])

    def test_valid_snippet_round_trips(self):
        for snippet in (D26, D25):
            model = Finding.model_validate(finding(fix_snippet=snippet))
            self.assertEqual(json.loads(model.model_dump_json())["fix_snippet"], snippet)

    def test_invalid_or_leaking_snippet_is_null_without_rejecting_the_report(self):
        for snippet in (*INVALID, *({**D26, "lines": [leak]} for leak in LEAKS)):
            with self.subTest(snippet=snippet):
                report = Observation.model_validate({"audit_scope": "postgresql", "platform": PLATFORM, "services": [],
                                                     "findings": [finding(verdict_reason="이유", fix_snippet=snippet)]})
                self.assertIsNone(report.findings[0].fix_snippet)
                self.assertEqual(report.findings[0].verdict_reason, "이유")
                body = report.model_dump_json()
                for secret in ("hunter2SECRET", "c2FsdA==", "0123456789abcdef", "app:pw@db", "s3cretPG", "client.key"):
                    self.assertNotIn(secret, body)

    def test_stored_report_is_checked_again_when_read(self):
        # 노드를 거치지 않고 저장된 보고서라도 읽을 때 비밀값이 든 조각은 null이 된다.
        detail = AuditDetail.model_validate({
            "id": uuid4(), "node_id": "i-00000000000000001", "node_name": "db-1", "revision": "a" * 40,
            "kind": "scan", "state": "succeeded", "requested_at": datetime.now(UTC), "started_at": None,
            "finished_at": None, "error": None,
            "report": {"audit_scope": "postgresql", "platform": PLATFORM, "services": [],
                       "findings": [finding(fix_snippet={**D26, "lines": [LEAKS[0]]}), finding(code="D-25", fix_snippet=D25)]},
        })
        body = json.loads(detail.model_dump_json())
        self.assertIsNone(body["report"]["findings"][0]["fix_snippet"])
        self.assertEqual(body["report"]["findings"][1]["fix_snippet"], D25)

    def test_old_reports_read_as_null(self):
        old = CurrentObservation.model_validate({"audit_scope": "auto", "platform": PLATFORM, "services": [],
                                                 "findings": [finding()]})
        self.assertIsNone(old.findings[0].fix_snippet)
        self.assertIn('"fix_snippet":null', old.model_dump_json())
