import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.audit_runner import CCE_FILES, KISA_FILES, PLAYBOOK_FILES, load_settings
from app.audit_source import ACTIVE_SOURCE, source_lock
from app.main import app
from tests import isolate_management_endpoint


REMOTE = "https://cce.test.invalid/albatross-mgmt.git"
FEATURE = "feat/cce-unix-al2023"
SYNC = "/api/audit/catalog/sync"
CATALOG = "/api/audit/catalog"


def git(directory, *arguments):
    return subprocess.check_output(["git", "-C", str(directory), *arguments], text=True).strip()


@skipUnless(os.name == "posix", "CCE branch activation uses the Linux API's shared file lock")
class AuditSourceTests(TestCase):
    def setUp(self):
        isolate_management_endpoint(self)
        root = Path(self.enterContext(TemporaryDirectory(prefix="cce-git-")))
        self.remote = root / "remote"
        self.repo = root / "checkout"
        for directory in (self.remote, self.repo):
            directory.mkdir()
            git(directory, "init", "-q", "-b", "main")
        audit = self.remote / "ansible/audit"
        for path in (*PLAYBOOK_FILES, *KISA_FILES, *CCE_FILES):
            file = audit / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text("# fixture\n", encoding="utf-8")
        self.write_checks(audit, ["U-01"])
        self.initial = self.commit("Initial CCE list")
        git(self.remote, "checkout", "-qb", FEATURE)
        self.write_checks(audit, ["U-01", "U-02"])
        self.feature = self.commit("New CCE check")
        git(self.remote, "checkout", "-qb", "other/incomplete")
        (audit / "tasks/cce-progress.yml").unlink()
        self.commit("Incomplete CCE branch")
        git(self.repo, "fetch", "-q", str(self.remote), "main:refs/heads/pinned")
        # Run real Git discovery and fetch against a disposable local repository.
        remote_settings = {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": f"url.{self.remote.as_uri()}.insteadOf",
            "GIT_CONFIG_VALUE_0": REMOTE,
        }
        nodes, hosts = root / "nodes.json", root / "known-hosts"
        nodes.write_text("{}", encoding="utf-8")
        hosts.touch()
        self.enterContext(patch.dict(os.environ, {
            "PATH": os.environ["PATH"], "MGMT_ENV": "prod", "MGMT_AUDIT_BRANCH_REMOTE": REMOTE,
            "MGMT_AUDIT_REPO": str(self.repo), "MGMT_AUDIT_REVISION": self.initial,
            "MGMT_AUDIT_NODES": str(nodes), "MGMT_AUDIT_KNOWN_HOSTS": str(hosts), **remote_settings,
        }, clear=True))
        self.store = self.enterContext(patch("app.audit_api.store")).return_value
        self.store.has_pending_jobs.return_value = False
        self.client = self.enterContext(TestClient(app))

    def commit(self, message):
        git(self.remote, "add", "--all")
        git(self.remote, "-c", "user.name=CCE Test", "-c", "user.email=test@example.invalid", "commit", "-qm", message)
        return git(self.remote, "rev-parse", "HEAD")

    @staticmethod
    def write_checks(audit, codes):
        directory = audit / "files/checks/unix"
        directory.mkdir(parents=True, exist_ok=True)
        for code in codes:
            (directory / f"{code}.sh").write_text("# fixture\n", encoding="utf-8")
        (audit / "files/kisa_controls.json").write_text(json.dumps([
            {"id": code, "scope": "linux", "title": f"Check {code}", "method": "automatic"}
            for code in codes
        ]), encoding="utf-8")

    def test_startup_lists_all_branches_and_sync_persists_selected_commit(self):
        initial = self.client.get(CATALOG).json()
        self.assertEqual(initial["branch_status"], "ready")
        self.assertEqual(initial["branches"], [FEATURE, "main", "other/incomplete"])
        self.assertIsNone(initial["branch"])
        self.assertEqual(initial["revision"], self.initial)

        applied = self.client.post(SYNC, json={"branch": FEATURE})
        self.assertEqual(applied.status_code, 200, applied.text)
        self.assertEqual(applied.json()["branch"], FEATURE)
        self.assertEqual(applied.json()["revision"], self.feature)
        self.assertEqual([check["code"] for check in applied.json()["checks"]], ["U-01", "U-02"])
        self.assertEqual(load_settings().revision, self.feature)
        self.assertEqual(self.client.get(CATALOG).json()["branch"], FEATURE)
        self.assertEqual(self.client.post(SYNC, json={}).json()["revision"], self.feature)
        self.store.enqueue.assert_not_called()

        git(self.remote, "checkout", "-q", FEATURE)
        self.write_checks(self.remote / "ansible/audit", ["U-01", "U-02", "U-03"])
        updated_tip = self.commit("Update the same branch")
        refreshed = self.client.post(SYNC, json={"branch": FEATURE})
        self.assertEqual(refreshed.status_code, 200, refreshed.text)
        self.assertEqual(refreshed.json()["revision"], updated_tip)
        self.assertEqual(git(self.repo, "rev-parse", f"refs/albatross/audit-revisions/{self.feature}"), self.feature)

    def test_invalid_branch_and_active_jobs_preserve_the_current_revision(self):
        for branch in ("other/incomplete", "--upload-pack=bad"):
            self.assertEqual(self.client.post(SYNC, json={"branch": branch}).status_code, 422)
        self.store.has_pending_jobs.return_value = True
        self.assertEqual(self.client.post(SYNC, json={"branch": FEATURE}).status_code, 409)

        self.store.has_pending_jobs.return_value = False
        with source_lock(self.repo, exclusive=False):
            self.assertEqual(self.client.post(SYNC, json={"branch": FEATURE}).status_code, 409)
        self.assertFalse((self.repo / ACTIVE_SOURCE).exists())
        self.assertEqual(load_settings().revision, self.initial)
        self.store.enqueue.assert_not_called()
