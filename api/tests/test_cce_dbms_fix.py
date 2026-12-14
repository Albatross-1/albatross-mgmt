"""CCE-DBMS 조치 연결과, 그 연결이 UNIX 조치를 바꾸지 않았는지 확인한다."""

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from app.audit_models import FixDescription, FixResult
from app.audit_runner import (
    DBMS_FIX_INDEX, DBMS_FIX_PIN, FIX_HELPER, FIX_INDEX, FIX_PIN, AuditSettings, AuditUnavailable, collect_unix_fix,
    missing_baseline,
)
from app.audit_source import RepositorySelection

# 운영 이미지와 CI가 쓰는 ops 그룹의 ansible-core로만 실행한다. 호스트의 이전 버전은 결과 JSON을 다르게 변환한다.
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
AUDIT = Path(__file__).resolve().parents[2] / "ansible/audit"
sys.path.insert(0, str(AUDIT / "files"))
try:
    import cce_fix_snapshot as fix
    import kisa_controls
finally:
    sys.path.pop(0)

ACCESS, SHADOW = "--accept-access-impact", "--accept-shadow-group-impact"
BACKUP = "20261211T000000Z.aA012345"
ROOT = ["--backup-root", "/var/backups/kisa"]


def metadata(code, consent=None, inputs=()):
    command = ["sudo", f"fix/{fix.check_name(code)}-fix.sh"]
    return {
        "schema_version": 1, "contract_version": 2, "code": code, "mode": "auto",
        "title": "Test", "description": "Sample fix", "impact": "Sample impact",
        "inputs": [{"name": name, "format": kind, "description": "Value", "example": "x", "required": False}
                   for name, kind in inputs],
        "requires_consent": consent is not None, "consent_flag": consent,
        "command_template": [*command, "--apply", *([consent] if consent else [])],
        "rollback_command": [*command, "--rollback", "--backup-id", "<backup_id>"],
    }


def request(code, operation="apply", consent=None, inputs=None, **values):
    return {"metadata": values.pop("metadata", None) or metadata(code), "code": code, "operation": operation,
            "manual_confirm": False, "backup_root": "/var/backups/kisa", "backup_id": "", "policy": {},
            "inputs": inputs or {}, "consent": consent or {}, **values}


def result(code, operation="dry-run", **values):
    return {"schema_version": 1, "contract_version": 2, "code": code, "operation": operation, "outcome": "planned",
            "reason_code": "dry_run", "changed": False, "backup_id": None, "rollback": "not_requested", "plan": [],
            "message": "", "before": None, "after": None,
            **({"consent_required": False, "consent_flag": None} if code.startswith("D-") else {}), **values}


def partial(code="D-26", **values):
    return result(code, "apply", **{"outcome": "incomplete", "reason_code": "manual_action_required",
                                    "changed": True, "backup_id": BACKUP, **values})


class UnixArgumentsUnchangedTest(TestCase):
    """기대값은 CCE-DBMS를 연결하기 전 코드의 출력이다."""

    def test_arguments(self):
        both = {ACCESS: True, SHADOW: True}
        cases = [
            (request("U-16", "dry-run", both), ["--dry-run", *ROOT]),
            (request("U-16", "apply", both), ["--apply", *ROOT]),
            (request("U-01", "apply", both, metadata=metadata("U-01", ACCESS)), ["--apply", *ROOT, ACCESS]),
            (request("U-18", "apply", both, metadata=metadata("U-18", SHADOW, [("policy-json", "json")]),
                     policy={"shadow_policy": "inspect"}),
             ["--apply", *ROOT, "--policy-json", '{"shadow_policy": "inspect"}', SHADOW]),
            (request("U-38", "apply", both, {"allow-services": "chronyd,named"},
                     metadata=metadata("U-38", ACCESS, [("allow-services", "csv")])),
             ["--apply", *ROOT, ACCESS, "--allow-services", "chronyd,named"]),
            (request("U-10", "apply", None, {"account": ["alice:1101", "bob:1102"], "auto-uid": True},
                     metadata=metadata("U-10", None, [("account", "name:uid"), ("auto-uid", "flag")])),
             ["--apply", *ROOT, "--account", "alice:1101", "--account", "bob:1102", "--auto-uid"]),
            (request("linux.auditd.service", "apply", both), ["--apply", *ROOT]),
            (request("U-16", "rollback", both, backup_id=BACKUP), ["--rollback", *ROOT, "--backup-id", BACKUP]),
        ]
        for value, expected in cases:
            with self.subTest(code=value["code"], operation=value["operation"]):
                self.assertEqual(fix.arguments(value), expected)

    def test_dbms_result_rules_do_not_relax_unix(self):
        skipped = {"outcome": "no_change", "reason_code": "standby_skipped"}
        with self.assertRaises(ValueError):
            fix.validate_result(result("U-16", **skipped), "U-16", "dry-run", 0)
        base = {key: value for key, value in partial("U-16").items() if not key.startswith("consent_")}
        self.assertFalse(FixResult.model_validate(base).partial)
        self.assertFalse(FixResult.model_validate(result("U-16", **skipped)).standby_skipped)


class DbmsContractTest(TestCase):
    def test_pin_file_holds_full_sha_and_branch(self):
        sha, branch = (AUDIT / "files/cce_dbms_revision.txt").read_text().splitlines()
        self.assertRegex(sha, r"^[0-9a-f]{40}$")
        self.assertEqual(branch, "main")

    def test_conditional_consent_is_passed_only_for_d26_and_only_from_the_allowed_list(self):
        self.assertEqual(fix.arguments(request("D-26", consent={ACCESS: True, SHADOW: False})), ["--apply", *ROOT, ACCESS])
        self.assertEqual(fix.arguments(request("D-26", consent={ACCESS: False})), ["--apply", *ROOT])
        self.assertEqual(fix.arguments(request("D-26", "dry-run", {ACCESS: True})), ["--dry-run", *ROOT])
        self.assertEqual(fix.arguments(request("D-08", consent={ACCESS: True})), ["--apply", *ROOT])
        with self.assertRaisesRegex(ValueError, "허용된 동의"):
            fix.arguments(request("D-26", consent={"--role": True}))
        with self.assertRaisesRegex(ValueError, "동의가 필요"):
            fix.arguments(request("D-02", metadata=metadata("D-02", ACCESS)))

    def test_role_input_is_refused(self):
        info = metadata("D-02", ACCESS, [("role", "역할 이름(반복 가능)")])
        for operation in ("dry-run", "apply"):
            with self.subTest(operation=operation), self.assertRaisesRegex(ValueError, "--role"):
                fix.arguments(request("D-02", operation, {ACCESS: True}, {"role": "old_batch"}, metadata=info))

    def test_standby_and_partial_results_are_accepted(self):
        skipped = result("D-02", outcome="no_change", reason_code="standby_skipped", consent_required=True, consent_flag=ACCESS)
        self.assertEqual(fix.validate_result(skipped, "D-02", "dry-run", 0), skipped)
        self.assertTrue(FixResult.model_validate(skipped).standby_skipped)
        self.assertEqual(fix.validate_result(partial(), "D-26", "apply", 1), partial())
        self.assertTrue(FixResult.model_validate(partial()).partial)
        unchanged = partial(changed=False, backup_id=None)
        self.assertEqual(fix.validate_result(unchanged, "D-26", "apply", 1), unchanged)
        self.assertFalse(FixResult.model_validate(unchanged).partial)

    def test_inconsistent_results_are_refused(self):
        for value, operation, rc in [
            (result("D-02", outcome="no_change", reason_code="no_change_needed"), "dry-run", 0),
            (partial(backup_id=None), "apply", 1),
            (partial(rollback="failed"), "apply", 1),
            (partial(), "apply", 0),
            (result("D-26", consent_required=True, consent_flag="--role"), "dry-run", 0),
            (result("D-26", consent_required=True), "dry-run", 0),
            (result("D-26", consent_flag=ACCESS), "dry-run", 0),
        ]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                fix.validate_result(value, value["code"], operation, rc)


class BaselineTest(TestCase):
    baseline = {"D-02": {"allowed_roles": ["postgres"]}, "D-26": {"required_settings": {"log_statement": "ddl"}},
                "D-08": {"note": "x"}, "U-16": {"args": ["--unused"]}, "U-01": {"args": ["--unused"]}}

    def variables(self, code, operation, **options):
        info = FixDescription.model_validate(metadata(code, ACCESS if code in ("U-01", "D-02") else None))
        with patch("app.audit_runner.cce_baseline", return_value=self.baseline), \
                patch("app.audit_runner.unix_fix_description", return_value=("a" * 40, info)), \
                patch("app.audit_runner.run_playbook", return_value=json.dumps(result(code)).encode()) as play:
            settings = AuditSettings("a" * 40, Path("/repo"), {}, Path("/dev/null"), None)
            collect_unix_fix(None, None, settings, code, operation, **options)
        return play.call_args.kwargs["unix_fix"]

    def test_unix_variables_are_the_same_as_before_dbms(self):
        base = {"kisa_cce_sha": "a" * 40, "kisa_cce_repository": "/repo"}
        self.assertEqual(self.variables("U-16", "preview"), {"kisa_control": "U-16", **base})
        self.assertEqual(self.variables("U-16", "apply", consent=True, consent_flag=ACCESS),
                         {"kisa_control": "U-16", **base, "kisa_apply": True})
        self.assertEqual(self.variables("U-01", "apply", consent=True),
                         {"kisa_control": "U-01", **base, "kisa_apply": True, "kisa_accept_access_impact": True})
        self.assertEqual(self.variables("U-01", "rollback", backup_id=BACKUP),
                         {"kisa_control": "U-01", **base, "kisa_rollback": True, "kisa_backup_id": BACKUP})

    def test_dbms_gets_only_its_own_baseline_and_the_planned_consent(self):
        self.assertEqual(self.variables("D-26", "preview")["kisa_baseline"], {"D-26": self.baseline["D-26"]})
        self.assertNotIn("kisa_accept_access_impact", self.variables("D-26", "apply"))
        self.assertIs(self.variables("D-26", "apply", consent=True, consent_flag=ACCESS)["kisa_accept_access_impact"], True)
        with self.assertRaisesRegex(AuditUnavailable, "동의"):
            self.variables("D-26", "apply", consent_flag=ACCESS)
        with self.assertRaisesRegex(AuditUnavailable, "expiry_roles"):
            self.variables("D-03", "preview")
        self.assertNotIn("kisa_baseline", self.variables("D-03", "rollback", backup_id=BACKUP))

    def test_required_values(self):
        with patch("app.audit_runner.cce_baseline", return_value={
            "D-02": {"allowed_roles": []}, "D-03": {"expiry_roles": ["batch"], "max_password_days": 90}, "D-26": "bad",
        }):
            self.assertIn("allowed_roles", missing_baseline("D-02"))
            self.assertIn("required_settings", missing_baseline("D-26"))
            for code in ("D-03", "D-08", "D-14", "U-38", "linux.auditd.service"):
                self.assertIsNone(missing_baseline(code))


class RepositoryFixture(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def repository(self, name, controls, support, scripts=None):
        repo = self.root / name
        repo.mkdir()
        fix.git(repo, "init", "-q")
        for code, info in controls.items():
            file = fix.check_name(code)
            self.write(repo, f"check/{file}.sh", f"# {code} check\n")
            self.write(repo, f"fix/{file}-fix.sh",
                       "case $1 in --contract-version) echo 2; exit ;; --describe) "
                       f"printf '%s\\n' {shlex.quote(json.dumps(info))}; exit ;; esac\n" + (scripts or {}).get(code, ""))
        for path in support:
            self.write(repo, path, "# shared\n")
        return repo, self.commit(repo)

    @staticmethod
    def write(repo, path, content):
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(content, encoding="utf-8")

    @staticmethod
    def commit(repo):
        fix.git(repo, "add", ".")
        fix.git(repo, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit", "-qm", "fixture")
        return fix.git(repo, "rev-parse", "HEAD").decode().strip()


class SnapshotTest(RepositoryFixture):
    def setUp(self):
        super().setUp()
        self.unix_controls = {"U-01": metadata("U-01", ACCESS), "linux.auditd.service": metadata("linux.auditd.service")}
        self.unix, self.unix_sha = self.repository("unix", self.unix_controls, [
            "check/lib/load.sh", "fix/fix_common.sh", "fix/fix_state.py", "fix/fix_auditd_state.py"])
        guide = metadata("D-10")
        guide.update(mode="manual", guide_only=True)
        guide["rollback_command"] = ["sudo", "true"]
        self.dbms_controls = {"D-08": metadata("D-08"), "D-10": guide}
        self.dbms, self.dbms_sha = self.repository("dbms", self.dbms_controls, [
            "fix/fix_common.sh", "fix/fix_state.py", "fix/fix_pg.sh", "fix/fix_pg.py"])
        for name, sha in (("PIN", self.unix_sha), ("DBMS_PIN", self.dbms_sha)):
            pin = self.root / name
            pin.write_text(sha + "\nmain\n")
            self.enterContext(patch.object(fix, name, pin))

    def test_indexes_keep_their_own_repository(self):
        self.assertEqual(fix.index(self.unix, self.unix_sha), {
            "revision": self.unix_sha, "controls": self.unix_controls,
            "fix_files": ["fix/U-01-fix.sh", "fix/auditd-fix.sh", "fix/fix_auditd_state.py", "fix/fix_common.sh", "fix/fix_state.py"],
        })
        self.assertEqual(fix.index(self.dbms, self.dbms_sha, dbms=True), {
            "revision": self.dbms_sha, "controls": self.dbms_controls,
            "fix_files": ["fix/D-08-fix.sh", "fix/D-10-fix.sh", "fix/fix_common.sh", "fix/fix_pg.py", "fix/fix_pg.sh", "fix/fix_state.py"],
        })
        with self.assertRaisesRegex(ValueError, "CCE-DBMS"):
            fix.stage(self.unix, self.unix_sha, "D-08", self.root / "wrong")
        with self.assertRaisesRegex(ValueError, "CCE-UNIX"):
            fix.stage(self.dbms, self.dbms_sha, "U-01", self.root / "wrong")

    def test_stage_copies_the_postgresql_helpers(self):
        destination = self.root / "stage"
        fix.stage(self.dbms, self.dbms_sha, "D-08", destination)
        self.assertEqual({str(path.relative_to(destination)) for path in destination.rglob("*") if path.is_file()}, {
            "check/D-08.sh", "fix/D-08-fix.sh", "fix/fix_common.sh", "fix/fix_state.py", "fix/fix_pg.sh", "fix/fix_pg.py"})

    def test_sync_adds_a_dbms_index_without_changing_the_unix_index(self):
        base = self.root / "base"
        base.mkdir()
        fix.git(base, "init", "-q")
        self.write(base, "ansible/audit/files/kisa_controls.json", json.dumps([
            {"id": "U-01", "scope": "linux", "method": "automatic", "title": "unix"},
            {"id": "D-08", "scope": "postgresql", "method": "automatic", "title": "dbms"},
        ]))
        self.write(base, "ansible/audit/" + FIX_HELPER, (AUDIT / FIX_HELPER).read_text(encoding="utf-8"))
        self.write(base, "ansible/audit/" + FIX_PIN, self.unix_sha + "\nmain\n")
        self.write(base, "ansible/audit/" + DBMS_FIX_PIN, self.dbms_sha + "\nmain\n")
        revision = self.commit(base)
        for repo, sha in ((self.unix, self.unix_sha), (self.dbms, self.dbms_sha)):
            fix.git(base, "fetch", "-q", str(repo), sha)
        settings = AuditSettings(revision, base, {}, Path("/dev/null"), None)
        self.assertIsNone(settings.fix_approval("web"))
        unix, dbms = (RepositorySelection(branch="main", revision=sha) for sha in (self.unix_sha, self.dbms_sha))
        self.assertEqual(settings.fix_approval("dbms"), dbms)
        indexes = {}
        with patch.object(AuditSettings, "fix_index", wraps=settings.fix_index) as build:
            alone = settings.assemble_checks({"unix": unix}, fix_indexes=indexes)
            both = settings.assemble_checks({"unix": unix, "dbms": dbms}, fix_indexes=indexes)
            self.assertEqual(build.call_count, 2)
            settings.assemble_checks({"unix": unix})
            self.assertEqual(build.call_count, 3)
        unix_index = settings.git("show", f"{both}:{FIX_INDEX}")
        self.assertEqual(unix_index, settings.git("show", f"{alone}:{FIX_INDEX}"))
        self.assertEqual(json.loads(unix_index), {"revision": self.unix_sha, "controls": self.unix_controls})
        self.assertEqual(json.loads(settings.git("show", f"{both}:{DBMS_FIX_INDEX}")),
                         {"revision": self.dbms_sha, "controls": self.dbms_controls})
        self.assertIn(b"contract-version", settings.git("show", f"{both}:files/cce-dbms/fix/D-08-fix.sh"))
        self.assertIn(b"D-08 check", settings.git("show", f"{both}:files/checks/db/D-08.sh"))
        with self.assertRaises(AuditUnavailable):
            settings.git("cat-file", "-e", f"{alone}:{DBMS_FIX_INDEX}")

        with patch.object(kisa_controls, "FIX_INDEX", {"revision": self.unix_sha, "controls": {}}), \
                patch.object(kisa_controls, "DBMS_FIX_INDEX", {"revision": self.dbms_sha, "controls": self.dbms_controls}):
            self.assertEqual(kisa_controls.guide_for("D-08")["fix_revision"], self.dbms_sha)
            self.assertFalse(kisa_controls.guide_for("D-02")["remediable"])


CAPTURE = """
python3 - "$CAPTURE_FILE" "$@" <<'PY'
import json, os, sys
json.dump({"args": sys.argv[2:], "baseline": os.environ.get("ALBATROSS_CCE_BASELINE")}, open(sys.argv[1], "w"))
PY
printf '%s' "$RESULT_JSON"
exit "$RESULT_RC"
"""


@skipUnless(PLAYBOOK.is_file(), "Requires the ops dependency group (ansible-core 2.19)")
class PlaybookTest(RepositoryFixture):
    """remediate-kisa.yml을 로컬에서 실행해 조치 스크립트가 받은 인자와 환경 변수를 확인한다."""

    def setUp(self):
        super().setUp()
        self.controls = {"U-01": metadata("U-01", ACCESS), "U-16": metadata("U-16"), "D-26": metadata("D-26"),
                         "D-02": metadata("D-02", ACCESS, [("role", "역할 이름(반복 가능)")])}
        self.repositories = {}
        self.audit = self.root / "audit"
        shutil.copytree(AUDIT, self.audit, ignore=shutil.ignore_patterns("__pycache__"))
        for prefix, name, pin, support in (
            ("U", "unix", "cce_unix_revision.txt", ["fix/fix_metadata.sh"]),
            ("D", "dbms", "cce_dbms_revision.txt", ["fix/fix_pg.sh", "fix/fix_pg.py"]),
        ):
            controls = {code: info for code, info in self.controls.items() if code.startswith(prefix)}
            self.repositories[prefix] = self.repository(
                name, controls, ["fix/fix_common.sh", "fix/fix_state.py", *support], dict.fromkeys(controls, CAPTURE))
            (self.audit / "files" / pin).write_text(self.repositories[prefix][1] + "\nmain\n")

    def play(self, code, output, rc=0, **variables):
        repo, sha = self.repositories[code[0]]
        capture, saved = self.root / "capture.json", self.root / "saved.json"
        for path in (capture, saved):
            path.unlink(missing_ok=True)
        inventory = self.root / "inventory.json"
        inventory.write_text(json.dumps({"all": {"hosts": {"target": {
            "ansible_connection": "local", "ansible_become": False, "ansible_python_interpreter": sys.executable,
            "kisa_control": code, "kisa_cce_sha": sha, "kisa_cce_repository": str(repo),
            "albatross_change_path": str(saved), **variables,
        }}}}))
        env = {key: value for key, value in os.environ.items() if not key.startswith("ANSIBLE_")}
        env.update(CAPTURE_FILE=str(capture), RESULT_JSON=json.dumps(output), RESULT_RC=str(rc),
                   ANSIBLE_LOCALHOST_WARNING="0", LC_ALL="C.UTF-8")
        done = subprocess.run([str(PLAYBOOK), "-i", str(inventory), str(self.audit / "remediate-kisa.yml")],
                              cwd=self.root, env=env, capture_output=True, text=True, timeout=120)
        received = json.loads(capture.read_text()) if capture.is_file() else None
        return done, received, json.loads(saved.read_text()) if saved.is_file() else None

    def test_unix_execution_arguments_and_environment_are_unchanged(self):
        applied = {"outcome": "applied", "reason_code": "fix_applied", "changed": True, "backup_id": BACKUP}
        for code, output, variables, expected in (
            ("U-16", result("U-16"), {}, ["--dry-run", *ROOT]),
            ("U-16", result("U-16", "apply", **applied), {"kisa_apply": True}, ["--apply", *ROOT]),
            ("U-01", result("U-01", "apply", **applied), {"kisa_apply": True, "kisa_accept_access_impact": True},
             ["--apply", *ROOT, ACCESS]),
            ("U-01", result("U-01", "rollback", outcome="rolled_back", changed=True, backup_id=BACKUP),
             {"kisa_rollback": True, "kisa_backup_id": BACKUP}, ["--rollback", *ROOT, "--backup-id", BACKUP]),
        ):
            with self.subTest(code=code, expected=expected):
                done, received, saved = self.play(code, output, kisa_baseline={code: {"args": ["--unused"]}}, **variables)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertEqual(received, {"args": expected, "baseline": None})
                self.assertEqual(saved, output)

    def test_unix_incomplete_still_fails(self):
        output = {key: value for key, value in partial("U-16").items() if not key.startswith("consent_")}
        done, _, saved = self.play("U-16", output, 1, kisa_apply=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(saved, output)

    def test_dbms_receives_its_baseline_and_partial_is_not_a_failure(self):
        own = {"required_settings": {"log_line_prefix": "%m [%p] ", "log_statement": "ddl"}}
        output = partial(consent_required=True, consent_flag=ACCESS)
        done, received, saved = self.play("D-26", output, 1, kisa_apply=True, kisa_accept_access_impact=True,
                                          kisa_baseline={"D-26": own, "D-02": {"allowed_roles": ["postgres"]}})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(received["args"], ["--apply", *ROOT, ACCESS])
        self.assertEqual(json.loads(received["baseline"]), {"D-26": own})
        self.assertEqual(saved, output)

    def test_dbms_failures_and_role_input(self):
        rolled_back = result("D-26", "apply", outcome="rolled_back", reason_code="apply_not_verified", rollback="restored",
                             backup_id=BACKUP)
        unchanged = partial(changed=False, backup_id=None)
        for output, rc in ((rolled_back, 3), (unchanged, 1)):
            with self.subTest(outcome=output["outcome"]):
                done, received, saved = self.play("D-26", output, rc, kisa_apply=True)
                self.assertNotEqual(done.returncode, 0)
                self.assertEqual(json.loads(received["baseline"]), {})
                self.assertEqual(saved, output)
        done, received, _ = self.play("D-02", result("D-02"), kisa_inputs={"role": "old_batch"})
        self.assertNotEqual(done.returncode, 0)
        self.assertIsNone(received)
