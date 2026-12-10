import json
import os
import stat
import subprocess
import sys
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch


AUDIT_FILES = Path(__file__).resolve().parents[2] / "ansible" / "audit" / "files"
sys.path.insert(0, str(AUDIT_FILES))
try:
    import kisa_controls
    import remediate_unix
finally:
    sys.path.pop(0)

BACKUP_CHECK = remediate_unix._private_backup_directory


class UnixRemediationTests(TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory(prefix="kisa-remediation-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.backups = self.root / "backups"

        def fixture_lstat(path):
            info = original_lstat(path)
            if path == self.backups or self.backups in path.parents:
                fields = list(info)
                fields[4] = 0
                return os.stat_result(fields)
            return info

        original_lstat = Path.lstat
        self.enterContext(patch.object(Path, "lstat", fixture_lstat))
        self.enterContext(patch.object(remediate_unix, "BACKUP_ROOT", self.backups))
        self.enterContext(patch.object(remediate_unix, "_platform", return_value={"id": "ubuntu", "version": "24.04"}))

    def test_all_expected_unix_controls_have_one_shell_entrypoint(self):
        expected = {"U-04", "U-05", "U-10", "U-16", "U-18", "U-19", "U-20", "U-21", "U-22", "U-29"}
        self.assertSetEqual(set(remediate_unix.ACCOUNT_CODES + remediate_unix.FILE_CODES), expected)
        for code in expected:
            script = AUDIT_FILES / f"{code}.sh"
            self.assertTrue(script.is_file(), code)
            result = subprocess.run(["sh", "-n", str(script)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((AUDIT_FILES / "auditd.sh").is_file())

    def test_code_criteria_match_builtin_file_and_account_observations(self):
        self.assertEqual(kisa_controls.FILE_CONTROLS, {
            "U-16": (("/etc/passwd",), 0o644, {"root"}, False),
            "U-18": (("/etc/shadow",), 0o400, {"root"}, False),
            "U-19": (("/etc/hosts",), 0o644, {"root"}, False),
            "U-20": (("/etc/inetd.conf", "/etc/xinetd.conf"), 0o600, {"root"}, True),
            "U-21": (("/etc/syslog.conf", "/etc/rsyslog.conf"), 0o640, {"root", "bin", "sys"}, True),
            "U-22": (("/etc/services",), 0o644, {"root", "bin", "sys"}, False),
            "U-29": (("/etc/hosts.lpd",), 0o600, {"root"}, True),
        })
        passwd = self.root / "passwd"
        shadow = self.root / "shadow"
        passwd.write_text("root:x:0:0:root:/root:/bin/sh\nlocked:!!:1000:1000::/home/locked:/bin/sh\n", encoding="utf-8")
        shadow.write_text("root:$6$hash:1::::::\n", encoding="utf-8")
        observations = kisa_controls.account_observations(passwd, shadow)
        self.assertEqual(observations["U-04"][0], "pass")
        self.assertEqual(observations["U-05"][0], "pass")
        self.assertEqual(observations["U-10"][0], "pass")
        passwd.write_text("root:x:0:0:root:/root:/bin/sh\nextra:x:0:1000::/home/extra:/bin/sh\n", encoding="utf-8")
        observations = kisa_controls.account_observations(passwd, shadow)
        self.assertEqual(observations["U-05"][0], "fail")
        self.assertEqual(observations["U-10"][0], "fail")

    def test_file_preview_does_not_change_or_create_backup_and_apply_can_rollback(self):
        path = self.root / "passwd"
        path.write_text("passwd fixture\n", encoding="utf-8")
        path.chmod(0o666)
        controls = dict(kisa_controls.FILE_CONTROLS)
        controls["U-16"] = ((str(path),), 0o644, {"root"}, False)
        with patch.dict(kisa_controls.FILE_CONTROLS, controls), patch.object(kisa_controls, "uid_allowed", return_value=True):
            preview = remediate_unix.execute("U-16")
            self.assertEqual(preview["status"], "fail")
            self.assertFalse(preview["changed"])
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o666)
            self.assertFalse(self.backups.exists())

            with patch.object(remediate_unix.os, "geteuid", return_value=0):
                applied = remediate_unix.execute("U-16", "apply")
                self.assertEqual(applied["status"], "pass")
                self.assertTrue(applied["changed"])
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o644)
                rolled_back = remediate_unix.execute("U-16", "rollback")
            self.assertEqual(rolled_back["status"], "fail")
            self.assertEqual(path.read_text(encoding="utf-8"), "passwd fixture\n")
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o666)

    def test_file_backups_store_metadata_only_and_restore_in_place(self):
        path = self.root / "hosts"
        path.write_text("bind-mounted fixture\n", encoding="utf-8")
        path.chmod(0o666)
        controls = dict(kisa_controls.FILE_CONTROLS)
        controls["U-19"] = ((str(path),), 0o644, {"root"}, False)
        with patch.dict(kisa_controls.FILE_CONTROLS, controls), \
                patch.object(kisa_controls, "uid_allowed", return_value=True), \
                patch.object(remediate_unix.os, "geteuid", return_value=0):
            remediate_unix.execute("U-19", "apply")
            manifest = json.loads(next((self.backups / "U-19").glob("*/manifest.json")).read_text())
            self.assertTrue(manifest["metadata_only"])
            self.assertFalse((manifest["files"][0].get("backup")))
            inode = path.stat().st_ino
            rolled_back = remediate_unix.execute("U-19", "rollback")
        self.assertEqual(rolled_back["status"], "fail")
        self.assertEqual(path.stat().st_ino, inode)
        self.assertEqual(path.read_text(encoding="utf-8"), "bind-mounted fixture\n")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o666)

    def test_all_file_control_backups_are_metadata_only(self):
        for code in remediate_unix.FILE_CODES:
            with self.subTest(code=code):
                path = self.root / code
                path.write_text("fixture", encoding="utf-8")
                with patch.object(remediate_unix, "_root_required"), \
                        patch.object(remediate_unix, "BACKUP_ROOT", self.backups / code):
                    backup = remediate_unix._backup(code, (str(path),), metadata_only=True)
                manifest = json.loads((backup / "manifest.json").read_text())
                self.assertTrue(manifest["metadata_only"])
                self.assertNotIn("backup", manifest["files"][0])

    def test_preview_emits_one_line_check_compatible_json(self):
        with patch.object(remediate_unix, "execute", return_value={
            "schema_version": 1, "code": "U-16", "scope": "Linux", "title": "title",
            "status": "pass", "reason_code": "remediation_result", "evidence": "OK",
            "evidence_items": [], "changed": False, "message": "dry-run",
        }):
            output = StringIO()
            with patch("sys.stdout", output):
                self.assertEqual(remediate_unix.main(["U-16"]), 0)
        lines = output.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        result = json.loads(lines[0])
        self.assertEqual(result["code"], "U-16")
        self.assertEqual(result["status"], "pass")
        self.assertIn("evidence_items", result)

    def test_every_automatic_unix_action_defaults_to_no_change(self):
        codes = (*remediate_unix.ACCOUNT_CODES, *remediate_unix.FILE_CODES, remediate_unix.AUDITD_CODE)
        for code in codes:
            with self.subTest(code=code), \
                    patch.object(remediate_unix, "_assessment", return_value=("fail", "preview fixture")), \
                    patch.object(remediate_unix, "_auditd_state", return_value={"ActiveState": "inactive"}), \
                    patch.object(remediate_unix, "_backup") as backup, \
                    patch.object(remediate_unix, "_run") as command, \
                    patch.object(remediate_unix.os, "chmod") as chmod, \
                    patch.object(remediate_unix.os, "chown") as chown:
                result = remediate_unix.execute(code)
            self.assertEqual(result["code"], code)
            self.assertEqual(result["status"], "fail")
            self.assertFalse(result["changed"])
            backup.assert_not_called()
            command.assert_not_called()
            chmod.assert_not_called()
            chown.assert_not_called()

    def test_account_apply_requires_explicit_account_mapping(self):
        with patch.object(remediate_unix, "_assessment", return_value=("fail", "duplicate UID")):
            with self.assertRaisesRegex(ValueError, "대상 계정"):
                remediate_unix._account_apply("U-10", [])

    def test_auditd_packaging_uses_os_release_family(self):
        self.assertEqual(remediate_unix._auditd_packaging({"id": "unknown", "like": ["debian"]}),
                         ("apt-get", "auditd"))
        with patch.object(remediate_unix.shutil, "which", side_effect=lambda name: name if name == "yum" else None):
            self.assertEqual(remediate_unix._auditd_packaging({"id": "unknown", "like": ["fedora", "rhel"]}),
                             ("yum", "audit"))
        self.assertIsNone(remediate_unix._auditd_packaging({"id": "unknown", "like": []}))

    def test_custom_backup_directories_require_root_and_private_permissions(self):
        directory = self.root / "untrusted"
        directory.mkdir(mode=0o755)
        with self.assertRaisesRegex(ValueError, "root만"):
            BACKUP_CHECK(directory)
        directory.chmod(0o700)
        from types import SimpleNamespace
        with patch.object(Path, "lstat", return_value=SimpleNamespace(st_uid=1001, st_mode=0o40700)):
            with self.assertRaisesRegex(ValueError, "root만"):
                BACKUP_CHECK(directory)

    def test_u05_rejects_system_and_shared_homes(self):
        for path in ("/", "/root", "/usr", "/etc", "/home"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                remediate_unix._exclusive_home("test", path, {})
        with self.assertRaisesRegex(ValueError, "공유 홈"):
            remediate_unix._exclusive_home("test", "/home/test", {
                "other": ("other", "x", "1001", "1001", "", "/home/test", "/bin/sh"),
            })

    def test_u05_home_changes_are_opt_in(self):
        records = [["root", "x", "0", "0", "", "/root", "/bin/sh"],
                   ["test", "x", "0", "0", "", "/", "/bin/sh"]]
        with patch.object(kisa_controls, "local_accounts", return_value=records), \
                patch.object(remediate_unix, "_assessment", side_effect=[("fail", "duplicate"), ("pass", "fixed")]), \
                patch.object(remediate_unix, "_replace_passwd_uids") as replace_uid, \
                patch.object(remediate_unix.os, "chown") as chown:
            self.assertTrue(remediate_unix.execute("U-05", "apply", ["test:1001"])["changed"])
        replace_uid.assert_called_once_with([("test", 1001)], [])
        chown.assert_not_called()

    def test_u05_replaces_passwd_once_and_preserves_metadata(self):
        passwd = self.root / "passwd"
        root_entry = "root:x:0:0:root:/root:/bin/sh\n"
        account = "test:x:0:7::/home/test:/bin/false\n"
        passwd.write_text(root_entry + account)
        passwd.chmod(0o640)
        before = passwd.stat()
        with patch.object(remediate_unix, "ACCOUNT_FILES", (str(passwd),)), \
                patch.object(remediate_unix.ctypes, "CDLL") as libc, \
                patch.object(remediate_unix, "_backup") as backup, \
                patch.object(remediate_unix.os, "replace", wraps=os.replace) as replace:
            libc.return_value.lckpwdf.return_value = 0
            remediate_unix._replace_passwd_uids([("test", 1001)], [])
            libc.return_value.ulckpwdf.assert_called_once()
        backup.assert_called_once()
        replace.assert_called_once()
        self.assertNotEqual(passwd.stat().st_ino, before.st_ino)
        self.assertEqual(passwd.stat().st_mode, before.st_mode)
        self.assertEqual(passwd.read_text(), root_entry + account.replace(":0:7:", ":1001:7:"))

    def test_u04_accepts_shadow_lock_markers_and_rejects_cleartext(self):
        passwd = self.root / "passwd"
        passwd.write_text("root:x:0:0:root:/root:/bin/sh\n")
        shadow = self.root / "shadow"
        for marker in ("!", "!!", "*", "!$6$fixture$hash", "*LK*", "*LK*placeholder", "$y$fixture$hash", "cleartext"):
            with self.subTest(marker=marker):
                shadow.write_text(f"root:{marker}:1::::::\n")
                self.assertEqual(kisa_controls.account_observations(passwd, shadow)["U-04"][0],
                                 "fail" if marker == "cleartext" else "pass")

    def test_u18_default_apply_returns_the_verdict_without_changing_shadow(self):
        with patch.object(remediate_unix, "_assessment", return_value=("fail", "0640")), \
                patch.object(remediate_unix, "_shadow_detail", return_value="root:shadow 0640"), \
                patch.object(remediate_unix, "_backup") as backup:
            result = remediate_unix.execute("U-18", "apply")
        self.assertEqual(result["status"], "fail")
        self.assertFalse(result["changed"])
        self.assertIn("root:shadow 0640", result["detail"])
        backup.assert_not_called()

    def test_duplicate_uid_apply_requires_complete_mapping_and_backups_owned_home_files(self):
        home = self.root / "home" / "service"
        home.mkdir(parents=True)
        owned = home / "data"
        owned.write_text("fixture", encoding="utf-8")
        owner = owned.stat().st_uid
        occupied_uid = 1001 if owner != 1001 else 1002
        records = [
            ["alice", "x", str(owner), str(owner), "", str(self.root / "home" / "alice"), "/bin/sh"],
            ["service", "x", str(owner), str(owner), "", str(home), "/usr/sbin/nologin"],
            ["runner", "x", str(occupied_uid), str(occupied_uid), "", str(self.root / "home" / "runner"), "/bin/sh"],
        ]
        new_uid = max(int(row[2]) for row in records) + 1
        with patch.object(remediate_unix.kisa_controls, "local_accounts", return_value=records), \
                patch.object(remediate_unix, "_assessment", side_effect=[("fail", "duplicate UID"), ("pass", "no duplicate UID")]), \
                patch.object(remediate_unix, "_backup") as backup, \
                patch.object(remediate_unix, "_run") as command:
            outcome = remediate_unix._account_apply("U-10", [f"service:{new_uid}"])
        self.assertEqual(outcome["status"], "pass")
        self.assertEqual(command.call_args.args, ("usermod", "--uid", str(new_uid), "service"))
        ownership = backup.call_args.kwargs["extra"]["ownership"]
        self.assertIn(str(owned), [item["path"] for item in ownership])

    def test_password_file_conversion_is_backed_up_and_rechecked(self):
        with patch.object(remediate_unix, "_assessment", side_effect=[("fail", "passwd field needs shadow"),
                                                                        ("pass", "shadow reference verified")]), \
                patch.object(remediate_unix, "_backup") as backup, \
                patch.object(remediate_unix, "_run") as command:
            result = remediate_unix._account_apply("U-04", [])
        self.assertEqual(result["status"], "pass")
        self.assertEqual(backup.call_args.args, ("U-04", ("/etc/passwd", "/etc/shadow")))
        command.assert_called_once_with("pwconv")

    def test_optional_file_absence_matches_the_check_verdict(self):
        inetd = self.root / "inetd.conf"
        xinetd = self.root / "xinetd.conf"
        hosts_lpd = self.root / "hosts.lpd"
        controls = dict(kisa_controls.FILE_CONTROLS)
        controls["U-20"] = ((str(inetd), str(xinetd)), 0o600, {"root"}, True)
        controls["U-29"] = ((str(hosts_lpd),), 0o600, {"root"}, True)
        with patch.dict(kisa_controls.FILE_CONTROLS, controls), patch.dict(kisa_controls.DROP_IN_DIRECTORIES, {"U-20": ()}):
            self.assertEqual(kisa_controls.file_metadata("U-20")[0], "not_applicable")
            self.assertEqual(kisa_controls.file_metadata("U-29")[0], "pass")

    def test_auditd_preview_never_runs_package_or_service_commands(self):
        with patch.object(remediate_unix, "_assessment", return_value=("fail", "auditd inactive")), \
                patch.object(remediate_unix, "_auditd_state", return_value={"ActiveState": "inactive"}), \
                patch.object(remediate_unix, "_run") as command:
            result = remediate_unix._auditd_change(False)
        self.assertEqual(result["status"], "fail")
        self.assertFalse(result["changed"])
        command.assert_not_called()

    def test_auditd_unknown_systemd_state_refuses_remediation(self):
        with patch.object(remediate_unix, "_assessment", return_value=("unknown", "systemd unavailable")), \
                patch.object(remediate_unix, "_run") as command:
            with self.assertRaisesRegex(ValueError, "systemd"):
                remediate_unix._auditd_change(True)
        command.assert_not_called()

    def test_auditd_apply_installs_missing_package_even_with_stale_unit_state(self):
        commands = []

        def run(*args, check=True):
            commands.append(args)
            return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

        with patch.object(remediate_unix, "_assessment", side_effect=[("fail", "missing"), ("pass", "active")]), \
                patch.object(remediate_unix, "_auditd_state", return_value={"LoadState": "loaded", "ActiveState": "failed", "UnitFileState": "bad"}), \
                patch.object(remediate_unix, "_auditd_package_installed", return_value=False), \
                patch.object(remediate_unix, "_root_required"), \
                patch.object(remediate_unix, "_backup") as backup, \
                patch.object(remediate_unix, "_run", side_effect=run), \
                patch.object(remediate_unix, "_auditd_transition") as transition, \
                patch.object(remediate_unix, "_auditd_observation", return_value={
                    "unit": {"LoadState": "loaded", "UnitFileState": "enabled", "ActiveState": "active"},
                    "active": True, "auditctl": {"enabled": 1, "pid": 200},
                }):
            result = remediate_unix._auditd_change(True)
        self.assertEqual(result["status"], "pass")
        self.assertIn(("apt-get", "install", "-y", "auditd"), commands)
        self.assertIn(("systemctl", "daemon-reload"), commands)
        self.assertFalse(backup.call_args.kwargs["extra"]["package_installed"])
        transition.assert_called_once_with(True, {"id": "ubuntu", "version": "24.04"})

    def test_amazon_linux_2023_auditd_apply_uses_dnf_and_systemd(self):
        commands = []

        def run(*args, check=True):
            commands.append(args)
            return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

        platform = {"id": "amzn", "version": "2023", "label": "Amazon Linux 2023"}
        with patch.object(remediate_unix, "_platform", return_value=platform), \
                patch.object(remediate_unix.shutil, "which", side_effect={"dnf": "/usr/bin/dnf"}.get), \
                patch.object(remediate_unix, "_assessment", side_effect=[("fail", "auditd absent"), ("pass", "active")]), \
                patch.object(remediate_unix, "_auditd_state", return_value={"LoadState": "not-found", "ActiveState": "inactive", "UnitFileState": ""}), \
                patch.object(remediate_unix, "_auditd_package_installed", return_value=False), \
                patch.object(remediate_unix, "_root_required"), \
                patch.object(remediate_unix, "_backup"), \
                patch.object(remediate_unix, "_run", side_effect=run), \
                patch.object(remediate_unix, "_auditd_transition") as transition, \
                patch.object(remediate_unix, "_auditd_observation", return_value={
                    "unit": {"LoadState": "loaded", "UnitFileState": "enabled", "ActiveState": "active"},
                    "active": True, "auditctl": {"enabled": 1, "pid": 200},
                }):
            result = remediate_unix._auditd_change(True)
        self.assertEqual(result["status"], "pass")
        self.assertIn(("dnf", "install", "-y", "audit"), commands)
        self.assertIn(("systemctl", "enable", "auditd.service"), commands)
        transition.assert_called_once_with(True, platform)

    def test_rhel_auditd_stop_uses_auditctl_after_refuse_manual_stop(self):
        commands = []
        states = iter((
            {"ActiveState": "active"},
            {"ActiveState": "active"},
            {"ActiveState": "deactivating"},
            {"ActiveState": "inactive"},
        ))

        def run(*args, check=True):
            commands.append(args)
            rc = 1 if args == ("service", "auditd", "stop") else 0
            return subprocess.CompletedProcess(args, rc, stdout="", stderr="refused" if rc else "")

        with patch.object(remediate_unix, "_auditd_state", side_effect=lambda: next(states)), \
                patch.object(remediate_unix.time, "sleep") as sleep, \
                patch.object(remediate_unix, "_run", side_effect=run):
            remediate_unix._auditd_transition(False, {"id": "amzn"})

        self.assertEqual(commands, [
            ("service", "auditd", "stop"),
            ("auditctl", "--signal", "stop"),
        ])
        sleep.assert_called_once_with(0.25)

    def test_amazon_linux_auditd_rollback_when_service_wrapper_is_missing(self):
        unit = {"LoadState": "loaded", "UnitFileState": "enabled", "ActiveState": "inactive"}
        extra = {"unit": unit, "platform": "amzn", "package_installed": True,
                 "auditctl": {"enabled": 1, "pid": 0}}
        active = True

        def state():
            return {**unit, "ActiveState": "active" if active else "inactive"}

        def run(*args, check=True):
            nonlocal active
            if args == ("service", "auditd", "stop"):
                raise FileNotFoundError("service")
            if args == ("auditctl", "--signal", "stop"):
                active = False
            stdout = {
                ("systemctl", "is-active", "auditd.service"): "inactive",
                ("auditctl", "-s"): "enabled 1\npid 0\n",
            }.get(args, "")
            return subprocess.CompletedProcess(args, 3 if stdout == "inactive" else 0, stdout, "")

        with patch.object(remediate_unix, "_platform", return_value={"id": "amzn"}), \
                patch.object(remediate_unix, "_restore", return_value=extra), \
                patch.object(remediate_unix, "_auditd_state", side_effect=state), \
                patch.object(remediate_unix, "_run", side_effect=run) as command:
            self.assertEqual(remediate_unix._auditd_rollback(), unit)
        command.assert_any_call("auditctl", "--signal", "stop", check=False)

    def test_auditd_rollback_checks_unit_and_kernel_status_against_backup(self):
        backup = {
            "unit": {"LoadState": "loaded", "UnitFileState": "enabled", "ActiveState": "inactive"},
            "auditctl": {"enabled": 1, "pid": 0},
        }
        restored = {
            "unit": dict(backup["unit"]), "active": False,
            "auditctl": {"enabled": 1, "pid": 0},
        }
        mismatches = remediate_unix._auditd_state_mismatches(backup, restored, package_installed=True)
        self.assertEqual(mismatches, [])

        restored["active"] = True
        restored["unit"]["ActiveState"] = "active"
        restored["auditctl"] = {"enabled": 1, "pid": 4242}
        mismatches = remediate_unix._auditd_state_mismatches(backup, restored, package_installed=True)
        self.assertTrue(any("ActiveState" in item for item in mismatches))
        self.assertTrue(any("is-active" in item for item in mismatches))
        self.assertTrue(any("auditctl -s pid" in item for item in mismatches))

    def test_auditd_rollback_returns_failure_when_refused_stop_leaves_service_active(self):
        extra = {
            "unit": {"LoadState": "loaded", "UnitFileState": "enabled", "ActiveState": "inactive"},
            "auditctl": {"enabled": 1, "pid": 0},
            "platform": "amzn", "package_installed": True,
        }
        observed = {
            "unit": {"LoadState": "loaded", "UnitFileState": "enabled", "ActiveState": "active"},
            "active": True, "auditctl": {"enabled": 1, "pid": 4242},
        }
        with patch.object(remediate_unix, "_platform", return_value={"id": "amzn"}), \
                patch.object(remediate_unix, "_restore", return_value=extra), \
                patch.object(remediate_unix, "_auditd_transition") as transition, \
                patch.object(remediate_unix, "_run", return_value=subprocess.CompletedProcess(
                    ["systemctl"], 0, stdout="", stderr="")), \
                patch.object(remediate_unix, "_auditd_observation", return_value=observed):
            with self.assertRaisesRegex(ValueError, "백업 상태와 다릅니다"):
                remediate_unix._auditd_rollback()
        transition.assert_called_once_with(False, {"id": "amzn"})

    def test_auditd_rollback_mismatch_is_a_json_failure_with_reason_in_detail(self):
        extra = {
            "unit": {"LoadState": "loaded", "UnitFileState": "enabled", "ActiveState": "inactive"},
            "auditctl": {"enabled": 1, "pid": 0},
            "platform": "amzn", "package_installed": True,
        }
        observed = {
            "unit": {"LoadState": "loaded", "UnitFileState": "enabled", "ActiveState": "active"},
            "active": True, "auditctl": {"enabled": 1, "pid": 4242},
        }
        output = StringIO()
        with patch.object(remediate_unix.sys, "argv", ["auditd.sh", remediate_unix.AUDITD_CODE, "--rollback"]), \
                patch.object(remediate_unix, "_platform", return_value={"id": "amzn", "version": "2023"}), \
                patch.object(remediate_unix, "_root_required"), \
                patch.object(remediate_unix, "LOCK_PATH", self.root / "remediation.lock"), \
                patch.object(remediate_unix, "_restore", return_value=extra), \
                patch.object(remediate_unix, "_auditd_state", return_value=observed["unit"]), \
                patch.object(remediate_unix.time, "sleep"), \
                patch.object(remediate_unix, "_run", return_value=subprocess.CompletedProcess(
                    ["systemctl"], 0, stdout="", stderr="")), \
                patch.object(remediate_unix, "_auditd_observation", return_value=observed), \
                redirect_stdout(output):
            result_code = remediate_unix.main()
        result = json.loads(output.getvalue())
        self.assertEqual(result_code, 2)
        self.assertEqual(result["status"], "fail")
        self.assertIn("백업 상태와 다릅니다", result["detail"])

    def test_failed_subcommand_stderr_is_returned_in_json_detail(self):
        with patch.object(remediate_unix.subprocess, "run", return_value=subprocess.CompletedProcess(
                ["usermod"], 7, stdout="", stderr="usermod: currently used by process 123\n")):
            with self.assertRaisesRegex(ValueError, "exit 7"):
                remediate_unix._run("usermod", "--uid", "1001", "service")
        self.assertIn("currently used by process 123", remediate_unix._emit("U-05", "fail", "fixture")["detail"])
