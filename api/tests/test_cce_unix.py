import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from app.audit_runner import AuditSettings, build_cce_archive

AUDIT = Path(__file__).resolve().parents[2] / "ansible" / "audit"
sys.path.insert(0, str(AUDIT / "files"))
try:
    import audit_node
    import cce_checks
    import kisa_controls
finally:
    sys.path.pop(0)


class UnixScriptTests(TestCase):
    platform = {"id": "amzn", "version": "2023", "label": "Amazon Linux 2023"}

    def test_patroni_enables_the_database_check_with_local_sql_evidence(self):
        for unit, active in (("patroni.service", True), ("patroni@cluster.service", False),
                             ("postgresql@16-main.service", True)):
            with self.subTest(unit=unit, active=active):
                def systemd(*args, **kwargs):
                    if args[1] == "list-unit-files":
                        return CompletedProcess(args, 0, f"{unit} enabled\n")
                    if args[1] == "list-units":
                        return CompletedProcess(args, 0, f"{unit} loaded active running\n" if active else "")
                    return CompletedProcess(args, 0, "scram-sha-256\n0\n")

                with patch.object(audit_node, "read_command", side_effect=systemd), \
                        patch.object(audit_node, "os_release", return_value=self.platform):
                    report = cce_checks.discover("auto", ["D-08"])
                    self.assertEqual(report["codes"], ["D-08"])
                    self.assertEqual(report["services"], [{"name": "PostgreSQL", "unit": unit}] if active else [])
                    verdict, evidence = kisa_controls.postgres_observations(audit_node.read_command)["D-08"]
                    self.assertEqual(verdict, "pass")
                    self.assertIn("로컬 소켓", evidence)

    def test_patroni_unit_alone_does_not_pass_a_database_check(self):
        with patch.object(audit_node, "read_command", side_effect=[
            CompletedProcess([], 0, "patroni.service loaded active running\n"),
            CompletedProcess([], 1, ""),
        ]):
            self.assertEqual(kisa_controls.postgres_observations(audit_node.read_command)["D-08"][0], "unknown")

    def run_script(self, result, exit_code=0, *, command=None, budget=5):
        if command is None:
            output = shlex.quote(result if isinstance(result, str) else json.dumps(result))
            command = f"printf '%s' {output}\nexit {exit_code}\n"
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            (directory / "U-01.sh").write_text(command, encoding="utf-8")
            return cce_checks.script_finding("U-01", self.platform["label"], directory,
                                             self.platform, time.monotonic() + budget)

    def test_not_applicable_exit_two(self):
        result = {"schema_version": 1, "code": "U-21", "status": "fail",
                  "reason_code": "not_applicable", "evidence": "journald only"}
        self.assertEqual(cce_checks.script_result(result, "U-21", 2), ("unknown", "journald only", "not_applicable"))

    def test_schema_unknown_requires_exit_two(self):
        for code, reason, assessment in (("D-02", "review_required", "manual"),
                                         ("WEB-04", "not_applicable", "not_applicable")):
            with self.subTest(code=code):
                result = {"schema_version": 1, "code": code, "status": "unknown",
                          "reason_code": reason, "evidence": "original evidence"}
                self.assertEqual(cce_checks.script_result(result, code, 2),
                                 ("unknown", "original evidence", assessment))
                for rc in (0, 1):
                    with self.assertRaises(ValueError):
                        cce_checks.script_result(result, code, rc)

    def test_team_exit_codes(self):
        for exit_code, status, verdict, assessment in (
            (0, "pass", "pass", "automatic"),
            (1, "fail", "fail", "automatic"),
            (2, "fail", "unknown", "manual"),
        ):
            with self.subTest(exit_code=exit_code):
                finding = self.run_script({"schema_version": 1, "code": "U-01", "status": status,
                                           "evidence": "Summary", "evidence_items": [
                                               {"source": "Settings", "observed": "Detail", "result": status},
                                           ]}, exit_code)
                self.assertEqual((finding["status"], finding["assessment"]), (verdict, assessment))
                self.assertEqual(finding["evidence"], "Summary | Settings: Detail")

    def test_fix_candidates_come_from_failed_account_evidence(self):
        root_uid = {"evidence_items": [
            {"key": "passwd.extra_uid_zero", "observed": "root 외 UID 0 계정: review,root", "result": "fail"},
            {"key": "nss.extra_uid_zero", "observed": "passwd 파일 외 UID 0 계정: review, directory", "result": "fail"},
            {"key": "passwd.invalid_uid", "observed": "UID 형식 오류 계정: ignore", "result": "fail"},
        ]}
        duplicate = {"evidence_items": [
            {"key": "passwd.duplicate_uid", "observed": "UID 1001: service_a,service_b / UID 42: daemon_a,daemon_b", "result": "fail"},
        ]}
        self.assertEqual(cce_checks.fix_candidates("U-05", root_uid), ["review · UID 0", "directory · UID 0"])
        self.assertEqual(cce_checks.fix_candidates("U-10", duplicate),
                         ["service_a · UID 1001", "service_b · UID 1001", "daemon_a · UID 42", "daemon_b · UID 42"])
        self.assertEqual(cce_checks.fix_candidates("U-16", duplicate), [])

    def test_script_errors(self):
        for result, exit_code in (
            ("not JSON", 0),
            ({"schema_version": 1, "code": "U-02", "status": "pass", "evidence": "Summary"}, 0),
            ({"status": "pass", "evidence": "Summary"}, 3),
            ({"status": "fail", "evidence": "Summary"}, 1),
        ):
            with self.subTest(result=result, exit_code=exit_code):
                self.assertEqual(self.run_script(result, exit_code)["assessment"], "error")

    def test_baseline_arguments_and_files(self):
        command = ('policy=$(cat "$2")\n'
                   'printf \'{"schema_version":1,"code":"U-01","status":"pass","evidence":"%s %s %s"}\' '
                   '"$1" "$policy" "${#ALBATROSS_CCE_BASELINE}"\n')
        baseline = {"U-01": {"args": ["--policy", "@policy"], "files": {"policy": "journal persistent"}}}
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            (directory / "U-01.sh").write_text(command, encoding="utf-8")
            finding = cce_checks.script_finding("U-01", self.platform["label"], directory,
                                                self.platform, time.monotonic() + 5, baseline)
            invalid = cce_checks.script_finding("U-01", self.platform["label"], directory,
                                                self.platform, time.monotonic() + 5,
                                                {"U-01": {"args": ["@missing"]}})
        self.assertEqual(finding["status"], "pass")
        self.assertTrue(finding["evidence"].startswith("--policy journal persistent "))
        self.assertEqual(invalid["assessment"], "error")

    def test_script_timeout(self):
        finding = self.run_script({}, command="sleep 10\n", budget=0.15)
        self.assertEqual(finding["assessment"], "error")
        self.assertIn("시간", finding["evidence"])

    def test_team_evidence_is_truncated(self):
        finding = self.run_script({"schema_version": 1, "code": "U-01", "status": "pass",
                                   "evidence": "근" * 1100})
        self.assertEqual(finding["status"], "pass")
        self.assertEqual(finding["evidence"], "근" * 1024)

    def test_legacy_script_contract(self):
        for status, verdict, assessment in (
            ("pass", "pass", "automatic"),
            ("fail", "fail", "automatic"),
            ("not_applicable", "unknown", "not_applicable"),
        ):
            with self.subTest(status=status):
                finding = self.run_script({"status": status, "evidence": "Legacy"})
                self.assertEqual((finding["status"], finding["assessment"]), (verdict, assessment))

    def test_supported_platforms(self):
        for distro, version, supported in (
            ("amzn", "2023", True), ("amzn", "2", False), ("rocky", "9.7", True),
            ("ubuntu", "24.04", True), ("rocky", "8", False), ("ubuntu", "22.04", False),
        ):
            with self.subTest(distro=distro, version=version):
                self.assertEqual(kisa_controls.supported_linux({"id": distro, "version": version}), supported)

    def test_linux_auditd_stays_repairable_without_optional_scanners(self):
        disabled = {"LoadState": "loaded", "UnitFileState": "disabled", "ActiveState": "inactive"}
        for distro, version in (("amzn", "2023"), ("ubuntu", "24.04")):
            platform = {"id": distro, "version": version, "label": f"{distro} {version}"}
            plan = {"platform": platform, "services": [], "issues": [], "scopes": ["linux"],
                    "codes": ["linux.auditd.service"], "audit_scope": "linux"}
            with (
                self.subTest(distro=distro),
                TemporaryDirectory() as directory,
                patch.object(audit_node, "os_release", return_value=platform),
                patch.object(audit_node, "running_services", return_value=[]),
                patch.object(audit_node, "properties", return_value=disabled),
                patch.object(audit_node, "controls_for", return_value=[]),
                patch.object(audit_node, "read_command") as command,
            ):
                for report in (audit_node.collect("linux"), cce_checks.scan(plan, Path(directory))):
                    finding, = report["findings"]
                    self.assertEqual((finding["code"], finding["status"], finding["remedy"]),
                                     ("linux.auditd.service", "fail", "enable_auditd"))
                command.assert_not_called()

    def test_shared_unix_verdicts_override_bundled_legacy_scripts(self):
        from app.audit_models import Finding

        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            passwd = directory / "passwd"
            shadow = directory / "shadow"
            passwd.write_text("root:x:0:0:root:/root:/bin/sh\n")
            shadow.write_text("root:*LK*distribution-placeholder:1::::::\n")
            samples = {code: ((str(directory / code),), limit, owners, True)
                       for code, (_, limit, owners, _) in kisa_controls.FILE_CONTROLS.items()}
            for code, (paths, _, _, _) in samples.items():
                if code != "U-21":
                    Path(paths[0]).touch(mode=0o400)
                (directory / f"{code}.sh").write_text("exit 1\n")
            (directory / "U-04.sh").write_text("exit 1\n")
            actual_accounts = kisa_controls.account_observations
            with patch.dict(kisa_controls.FILE_CONTROLS, samples), \
                    patch.dict(kisa_controls.DROP_IN_DIRECTORIES, {"U-20": (), "U-21": ()}), \
                    patch.object(kisa_controls, "account_observations", side_effect=lambda: actual_accounts(passwd, shadow)), \
                    patch.object(kisa_controls, "journald_only", return_value=True), \
                    patch.object(kisa_controls, "uid_allowed", return_value=True), \
                    patch.object(audit_node, "auditd_finding", return_value={
                        "code": "linux.auditd.service", "title": "auditd", "scope": "Linux",
                        "status": "pass", "assessment": "automatic", "evidence": "enabled and active",
                    }), \
                    patch.object(cce_checks, "script_finding") as script:
                codes = [*sorted(kisa_controls.UNIX_CONTROLS), "linux.auditd.service"]
                plan = {"platform": {"id": "debian", "version": "12", "label": "Linux"},
                        "services": [], "issues": [], "scopes": ["linux"], "codes": codes, "audit_scope": "linux"}
                findings = {item["code"]: Finding.model_validate(item)
                            for item in cce_checks.scan(plan, directory)["findings"]}
                script.assert_not_called()
                self.assertEqual(findings["U-04"].status, "pass")
                self.assertEqual(findings["U-21"].assessment, "not_applicable")

    def test_unix_support_file_selection(self):
        settings = AuditSettings("0" * 40, AUDIT, {}, Path("/dev/null"), None)
        listing = (b"100644 blob aa\tfiles/checks/unix/lib/load.sh\0"
                   b"100644 blob bb\tfiles/checks/unix/cce_result.sh\0"
                   b"120000 blob cc\tfiles/checks/unix/lib/link.sh\0")
        with patch.object(AuditSettings, "audit_tree", settings.revision), \
                patch.object(AuditSettings, "git", return_value=listing):
            self.assertEqual(settings.unix_support_files(), (
                "files/checks/unix/lib/load.sh", "files/checks/unix/cce_result.sh",
            ))


    def test_pinned_monorepo_tree_contains_all_unix_scripts(self):
        with TemporaryDirectory() as temporary:
            repo = Path(temporary)
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            audit = repo / "ansible/audit"
            shutil.copytree(AUDIT / "files", audit / "files")
            shutil.copytree(AUDIT / "tasks", audit / "tasks")
            for name in ("audit.yml", "recheck.yml"):
                shutil.copyfile(AUDIT / name, audit / name)
            git = ["git", "-C", str(repo)]
            subprocess.run([*git, "add", "ansible/audit"], check=True)
            # A tree object provides the snapshot without creating a test commit.
            tree = subprocess.check_output([*git, "write-tree"], text=True).strip()
            settings = AuditSettings(tree, repo, {}, Path("/dev/null"), None)
            checks = settings.scan_checks()
            scripts = {check.code: check.script for check in checks if check.scope == "linux" and check.script}
            self.assertEqual(set(scripts), {f"U-{number:02d}" for number in range(1, 68)})
            support = settings.unix_support_files()
            archive = settings.git("archive", "--format=tar", settings.audit_tree, *support, *scripts.values())
            with tarfile.open(fileobj=io.BytesIO(archive)) as files:
                names = set(files.getnames())
            self.assertTrue({"files/checks/unix/lib/load.sh", "files/checks/unix/cce_result.sh",
                             *scripts.values()} <= names)

    @skipUnless(shutil.which("ansible-playbook"), "Ansible Core is required for the staging test")
    def test_playbook_transfers_one_archive_and_removes_staged_files(self):
        support = ["files/checks/unix/cce_result.sh", "files/checks/unix/lib/load.sh"]
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            for relative in (
                "audit.yml", "tasks/cce-progress.yml", "tasks/kisa-stage.yml",
                "files/audit_node.py", "files/cce_checks.py", "files/kisa_controls.py",
                "files/kisa_controls.json", *support,
            ):
                path = root / relative
                path.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(AUDIT / relative, path)
            playbook = root / "audit.yml"
            playbook.write_text(playbook.read_text().replace("/usr/bin/python3", sys.executable))
            with (root / "files/audit_node.py").open("a", encoding="utf-8") as node:
                node.write(f"\ndef os_release():\n    return {self.platform!r}\n")
            (root / "files/checks/unix/U-01.sh").write_text(
                'set -eu\n'
                'source "$(dirname "$0")/lib/load.sh" result\n'
                'test "$(stat -c %a lib/load.sh)" = 600\n'
                'test "$(stat -c %a cce_result.sh)" = 600\n'
                'cce_finish pass staged "$0"\n',
                encoding="utf-8",
            )
            archive = build_cce_archive(
                root, [{"code": "U-01", "script": "files/checks/unix/U-01.sh"}], tuple(support)
            )
            with tarfile.open(archive) as bundle:
                members = {item.name: item.mode for item in bundle.getmembers()}
            self.assertEqual(members, {
                "lib": 0o700, "lib/load.sh": 0o600, "cce_result.sh": 0o600, "U-01.sh": 0o600,
                "audit_node.py": 0o600, "cce_checks.py": 0o600,
                "kisa_controls.py": 0o600, "kisa_controls.json": 0o600,
            })
            report = root / "report.json"
            inventory = root / "inventory.json"
            inventory.write_text(json.dumps({"all": {"hosts": {"target": {
                "ansible_connection": "local", "ansible_become": False,
                "ansible_python_interpreter": sys.executable,
                "albatross_audit_scope": "linux", "albatross_cce_codes": ["U-01"],
                "albatross_cce_archive": str(archive), "albatross_report_path": str(report),
            }}}}))
            environment = {
                **os.environ,
                "ANSIBLE_LOCAL_TEMP": str(root / "ansible-tmp"),
                "ANSIBLE_REMOTE_TEMP": str(root / "remote-tmp"),
            }
            result = subprocess.run(["ansible-playbook", "-i", str(inventory), str(playbook)],
                                    capture_output=True, text=True, timeout=45, env=environment)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(result.stdout.count("TASK [Transfer and extract the audit archive]"), 1)
            findings = {item["code"]: item for item in json.loads(report.read_text())["findings"]}
            self.assertEqual(findings["U-01"]["status"], "pass")
            self.assertFalse(Path(findings["U-01"]["evidence"]).parent.exists())

    @skipUnless(shutil.which("ansible-playbook"), "Ansible Core is required for the standalone guard test")
    def test_recheck_without_worker_archive_fails_with_actionable_message(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            shutil.copyfile(AUDIT / "recheck.yml", root / "recheck.yml")
            shutil.copyfile(AUDIT / "audit.yml", root / "audit.yml")
            inventory = root / "inventory.json"
            inventory.write_text(json.dumps({"all": {"children": {"target": {"hosts": {
                "unreachable": {"ansible_connection": "ssh", "ansible_host": "127.0.0.1",
                                "ansible_ssh_common_args": "-o ProxyCommand=false"},
            }}}}}))
            result = subprocess.run(
                ["ansible-playbook", "-i", str(inventory), str(root / "recheck.yml")],
                capture_output=True, text=True, timeout=45,
                env={
                    **os.environ,
                    "ANSIBLE_LOCAL_TEMP": str(root / "ansible-tmp"),
                    "ANSIBLE_REMOTE_TEMP": str(root / "remote-tmp"),
                },
            )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("audit.yml needs albatross_cce_archive and albatross_report_path",
                      result.stdout + result.stderr)
        self.assertNotIn("Gather facts after validating the controller inputs", result.stdout)
