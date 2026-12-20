import json
import shlex
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from app.audit_api import fetch_selection
from app.audit_models import FixDescription
from app.audit_runner import AuditSettings, collect_unix_fix, FIX_HELPER, FIX_INDEX, FIX_PIN
from app.audit_source import RepositorySelection

FILES = Path(__file__).resolve().parents[2] / "ansible/audit/files"
sys.path.insert(0, str(FILES))
try:
    import cce_fix_snapshot as fix
    import kisa_controls
finally:
    sys.path.pop(0)


def metadata(code, consent=None):
    command = ["sudo", f"fix/{code}-fix.sh"]
    return {
        "schema_version": 1, "contract_version": 2, "code": code, "mode": "auto",
        "title": "Test", "description": "Sample fix", "impact": "Sample impact", "inputs": [],
        "requires_consent": consent is not None, "consent_flag": consent,
        "command_template": [*command, "--apply", *([consent] if consent else [])],
        "rollback_command": [*command, "--rollback", "--backup-id", "<backup_id>"],
    }


class GuideMetadataTest(TestCase):
    def test_u38_passes_baseline_as_one_argument(self):
        services = "chronyd,systemd-resolved"
        flag = "--accept-access-impact"
        info = metadata("U-38", flag)
        info["inputs"] = [{"name": "allow-services", "format": "csv", "description": "Allowed services",
                           "example": services, "required": False}]
        baseline = {"U-38": {"args": ["--allow-services", services]}}
        with patch("app.audit_runner.cce_baseline", return_value=baseline), \
                patch("app.audit_runner.unix_fix_description", return_value=("a" * 40, FixDescription.model_validate(info))), \
                patch("app.audit_runner.run_playbook") as play, patch("app.audit_runner.FixResult.model_validate_json"):
            settings = AuditSettings("a" * 40, Path("/repo"), {}, Path("/dev/null"), None)
            collect_unix_fix(None, None, settings, "U-38", "apply", consent=True)
        request = {"metadata": info, "code": "U-38", "operation": "apply", "consent": {flag: True},
                   "backup_root": "/var/backups/kisa", "backup_id": "", "policy": {},
                   "inputs": play.call_args.kwargs["unix_fix"]["kisa_inputs"]}
        self.assertEqual(fix.arguments(request)[-2:], ["--allow-services", services])
        request["inputs"]["allow-services"] = "chronyd, named"
        with self.assertRaises(ValueError):
            fix.arguments(request)


    def test_validated_platform_commands_survive_api_serialization(self):
        guide = metadata("U-15")
        guide.update(mode="manual", guide_only=True, command_template=["sudoedit", "/etc/example"],
                     rollback_command=["sudo", "cp", "/root/backup", "/etc/example"],
                     platform_commands=[{
                         "platform": "Debian/Ubuntu",
                         "command_template": ["sudoedit", "/etc/debian-example"],
                         "rollback_command": ["sudo", "cp", "/root/backup", "/etc/debian-example"],
                     }])
        description = FixDescription.model_validate(fix.describe(guide, "U-15"))
        self.assertEqual(description.model_dump()["platform_commands"], guide["platform_commands"])
        with self.assertRaisesRegex(ValueError, "안내 전용"):
            fix.arguments({"metadata": guide, "code": "U-15"})
        guide["platform_commands"][0]["command_template"] = ["sudoedit", "<unknown>"]
        with self.assertRaisesRegex(ValueError, "입력값"):
            fix.describe(guide, "U-15")


class SnapshotTest(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.repo = self.root / "git"
        self.repo.mkdir()
        fix.git(self.repo, "init", "-q")
        self.write("check/U-01.sh", "echo approval-source-check\n")
        self.write("check/U-16.sh", "echo second-check\n")
        self.write("check/lib/load.sh", "# common check helper\n")
        for name in ("fix_common.sh", "fix_state.py", "fix_metadata.sh"):
            self.write("fix/" + name, "# common fix helper\n")
        script = shlex.quote(json.dumps(metadata("U-01", "--accept-access-impact")))
        self.write("fix/U-01-fix.sh", f'if [[ $1 == --contract-version ]]; then echo 2; else printf "%s\\n" {script}; fi\n')
        invalid = metadata("U-16", "--accept-access-impact")
        invalid["consent_flag"] = []
        script = shlex.quote(json.dumps(invalid))
        self.write("fix/U-16-fix.sh", f'if [[ $1 == --contract-version ]]; then echo 2; else printf "%s\\n" {script}; fi\n')
        self.sha = self.commit("CCE upstream")
        self.pin = self.root / "pin.txt"
        self.pin.write_text(self.sha)
        self.enterContext(patch.object(fix, "PIN", self.pin))

    def write(self, path, content):
        output = self.repo / path
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(content)

    def commit(self, message):
        fix.git(self.repo, "add", ".")
        fix.git(self.repo, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
                "commit", "-qm", message)
        return fix.git(self.repo, "rev-parse", "HEAD").decode().strip()

    def test_selects_only_an_approved_control_and_dependencies(self):
        destination = self.root / "stage"
        info = fix.stage(self.repo, self.sha, "U-01", destination)
        self.assertTrue(info["requires_consent"])
        self.assertEqual(
            {str(item.relative_to(destination)) for item in destination.rglob("*") if item.is_file()},
            {"check/U-01.sh", "check/lib/load.sh", "fix/U-01-fix.sh", "fix/fix_common.sh", "fix/fix_state.py"},
        )
        with self.assertRaisesRegex(ValueError, "승인"):
            fix.stage(self.repo, "0" * 40, "U-01", self.root / "wrong")

    def test_sync_pairs_validated_fixes_with_their_own_snapshot_checks(self):
        self.write("check/U-01.sh", "echo latest-main-check\n")
        main_sha = self.commit("New check and compatible fix")
        for path in ("check", "fix"):
            subprocess.run(["git", "-C", str(self.repo), "rm", "-rq", path], check=True)
        self.write("ansible/audit/files/kisa_controls.json", json.dumps([
            {"id": "U-01", "scope": "linux", "method": "automatic", "title": "first"},
            {"id": "U-16", "scope": "linux", "method": "automatic", "title": "second"},
        ]))
        self.write("ansible/audit/" + FIX_HELPER, (FILES / "cce_fix_snapshot.py").read_text())
        self.write("ansible/audit/" + FIX_PIN, self.sha + "\nmain\n")
        management = self.commit("Management base")
        settings = AuditSettings(management, self.repo, {}, Path("/dev/null"), None)
        selection = fetch_selection(settings, "unix", "main", main_sha, timeout=5)
        self.assertEqual(selection, RepositorySelection(branch="main", revision=main_sha))
        snapshot = settings.assemble_checks({"unix": selection})
        self.assertEqual(settings.git("show", f"{snapshot}:{FIX_PIN}").decode(), main_sha + "\nmain\n")
        self.assertIn(b"latest-main-check", settings.git("show", f"{snapshot}:files/checks/unix/U-01.sh"))
        self.assertIn(b"contract-version", settings.git("show", f"{snapshot}:files/cce-unix/fix/U-01-fix.sh"))
        index = json.loads(settings.git("show", f"{snapshot}:{FIX_INDEX}"))
        self.assertEqual(index["revision"], main_sha)
        self.assertEqual(set(index["controls"]), {"U-01"})
        with patch.object(kisa_controls, "FIX_INDEX", index):
            self.assertTrue(kisa_controls.guide_for("U-01")["remediable"])
            self.assertEqual(kisa_controls.guide_for("U-01")["fix_revision"], main_sha)
            self.assertFalse(kisa_controls.guide_for("U-16")["remediable"])

        # 수동 선택한 브랜치는 같은 SHA여도 main 조치 권한을 상속하지 않는다.
        with patch.object(AuditSettings, "fix_index", side_effect=AssertionError("manual branch")):
            manual = settings.assemble_checks({"unix": RepositorySelection(branch="topic", revision=main_sha)})
        self.assertFalse(settings.git("ls-tree", manual, "--", FIX_INDEX))
        self.assertNotEqual(snapshot, manual)

    def test_rejects_unconsented_apply_and_validates_rollback_id(self):
        request = {"metadata": metadata("U-01", "--accept-access-impact"), "code": "U-01",
                   "operation": "apply", "manual_confirm": False, "consent": {}, "policy": {},
                   "inputs": {}, "backup_root": "/var/backups/kisa", "backup_id": ""}
        with self.assertRaisesRegex(ValueError, "동의"):
            fix.arguments(request)
        request["consent"]["--accept-access-impact"] = True
        self.assertEqual(fix.arguments(request)[-1], "--accept-access-impact")
        request["operation"] = "rollback"
        with self.assertRaisesRegex(ValueError, "kisa_backup_id"):
            fix.arguments(request)
        request["backup_id"] = "20261211T000000Z.aA012345"
        self.assertEqual(fix.arguments(request)[-2:], ["--backup-id", request["backup_id"]])

    def test_rejects_mismatched_result_but_accepts_verified_failure(self):
        result = {"schema_version": 1, "contract_version": 2, "code": "U-01", "operation": "rollback",
                  "changed": False, "outcome": "rollback_incomplete", "reason_code": "restore_failed",
                  "rollback": "failed", "plan": [], "backup_id": "20261211T000000Z.aA012345"}
        self.assertEqual(fix.validate_result(result, "U-01", "rollback", 3), result)
        for code, mode, rc in [("U-16", "rollback", 3), ("U-01", "apply", 3), ("U-01", "rollback", 0)]:
            with self.assertRaises(ValueError):
                fix.validate_result(result, code, mode, rc)
