import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.audit_runner import CCE_FILES, DEFAULT_AUDIT_KEY, KISA_FILES, PLAYBOOK_FILES, load_settings
from app.audit_source import ACTIVE_SOURCE, RELEASE_BUNDLE_REF, REPOSITORIES, seed_bundled_source, source_lock
from app.main import app
from tests import isolate_management_endpoint


SYNC = "/api/audit/catalog/sync"
CATALOG = "/api/audit/catalog"


def git(directory, *arguments):
    return subprocess.check_output(["git", "-C", str(directory), *arguments], text=True).strip()


def commit(directory, message):
    git(directory, "add", "--all")
    git(directory, "-c", "user.name=CCE Test", "-c", "user.email=test@example.invalid", "commit", "-qm", message)
    return git(directory, "rev-parse", "HEAD")


def write(directory, path, content):
    destination = directory / path
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")


@skipUnless(os.name == "posix", "CCE branch activation uses the Linux API's shared file lock")
class AuditSourceTests(TestCase):
    def setUp(self):
        isolate_management_endpoint(self)
        root = Path(self.enterContext(TemporaryDirectory(prefix="cce-git-")))
        management = root / "management"
        self.repo = root / "checkout"
        remotes = {repo_id: root / spec.name for repo_id, spec in REPOSITORIES.items()}
        for directory in (management, self.repo, *remotes.values()):
            directory.mkdir()
            git(directory, "init", "-q", "-b", "main")
        audit = management / "ansible/audit"
        for path in (*PLAYBOOK_FILES, *KISA_FILES, *CCE_FILES):
            write(audit, path, "# management executor\n")
        write(audit, "files/checks/unix/U-01.sh", "# bundled check\n")
        write(audit, "files/kisa_controls.json", json.dumps([
            {"id": code, "scope": scope, "title": code, "method": "automatic", "built_in": code == "WEB-16"}
            for code, scope in (("U-01", "linux"), ("U-02", "linux"), ("U-03", "linux"), ("WEB-16", "nginx"))
        ]))
        self.initial = commit(management, "Initial CCE list")
        git(self.repo, "fetch", "-q", str(management), "main:refs/heads/pinned")
        git(self.repo, "update-ref", "refs/albatross/audit-incoming", self.initial)
        write(self.repo, ".albatross-audit-source.json", json.dumps({
            "branch": "feat/old-management-branch", "revision": "b" * 40,
            "remote": "https://github.com/Albatross-1/albatross-mgmt.git", "base_revision": self.initial,
        }))

        self.unix = remotes["unix"]
        write(self.unix, "check/U-01.sh", "# separate Unix repository\n")
        write(self.unix, "check/U-02.sh", "# second Unix check\n")
        write(self.unix, "check/lib/load.sh", "# external shared helper\n")
        write(self.unix, "fix/U-03.sh", "# must never be copied\n")
        (self.unix / "check/U-03.sh").symlink_to("../fix/U-03.sh")
        write(self.unix, "audit.yml", "# must never replace the executor\n")
        self.unix_main = commit(self.unix, "External Unix checks")
        git(self.unix, "branch", "feature/unix")

        for repo_id in ("web", "dbms"):
            write(remotes[repo_id], "README.md", "# No check scripts on main\n")
            commit(remotes[repo_id], "Initialize repository")
        git(remotes["web"], "checkout", "-qb", "feature/web")
        write(remotes["web"], "check/WEB-16.sh", "# external Web check\n")
        self.web_tip = commit(remotes["web"], "Add a Web check")

        # Run real Git discovery and fetch against a disposable local repository.
        remote_settings = {"GIT_CONFIG_COUNT": str(len(remotes))}
        for number, (repo_id, spec) in enumerate(REPOSITORIES.items()):
            remote_settings[f"GIT_CONFIG_KEY_{number}"] = f"url.{remotes[repo_id].as_uri()}.insteadOf"
            remote_settings[f"GIT_CONFIG_VALUE_{number}"] = spec.remote
        nodes, hosts = root / "nodes.json", root / "known-hosts"
        nodes.write_text("{}", encoding="utf-8")
        hosts.touch()
        self.enterContext(patch.dict(os.environ, {
            "PATH": os.environ["PATH"], "MGMT_ENV": "prod", "MGMT_AUDIT_EXTERNAL_REPOSITORIES": "1",
            "MGMT_AUDIT_REPO": str(self.repo), "MGMT_AUDIT_REVISION": self.initial,
            "MGMT_AUDIT_NODES": str(nodes), "MGMT_AUDIT_KNOWN_HOSTS": str(hosts), **remote_settings,
        }, clear=True))
        self.store = self.enterContext(patch("app.audit_api.store")).return_value
        self.store.has_pending_jobs.return_value = False
        self.client = self.enterContext(TestClient(app))

    @staticmethod
    def by_repository(catalog):
        return {row["id"]: row for row in catalog["repositories"]}

    def test_release_bundle_bootstraps_the_catalog_and_preserves_explicit_pins(self):
        git(self.repo, "update-ref", RELEASE_BUNDLE_REF, self.initial)
        bundle = self.repo.parent / "cce-audit.bundle"
        git(self.repo, "bundle", "create", str(bundle), RELEASE_BUNDLE_REF)
        cold_repo = self.repo.parent / "cold-checkout"
        cold_repo.mkdir()
        team_key = self.repo.parent / "team-terraform"
        team_key.touch()
        self.enterContext(patch("app.audit_source.RELEASE_BUNDLE", bundle))
        self.enterContext(patch.dict(os.environ, {
            "MGMT_AUDIT_REPO": str(cold_repo), "MGMT_AUDIT_SSH_KEY": DEFAULT_AUDIT_KEY,
            "MGMT_AUDIT_SSM_SSH_KEY": str(team_key),
        }))
        seed_bundled_source()
        self.assertEqual(list(cold_repo.iterdir()), [])

        with patch.dict(os.environ, {"MGMT_AUDIT_REVISION": ""}), TestClient(app) as client:
            response = client.get(CATALOG)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["revision"], self.initial)
            self.assertEqual([check["code"] for check in response.json()["checks"]], ["U-01", "WEB-16"])
            seed_bundled_source()
            settings = load_settings()
            self.assertIsNone(settings.private_key)
            self.assertEqual(settings.ssm_private_key, team_key)
        self.store.enqueue.assert_not_called()

    def test_startup_lists_the_separate_repositories_and_sync_preserves_the_executor(self):
        initial = self.client.get(CATALOG).json()
        repos = self.by_repository(initial)
        self.assertEqual({key: item["branches"] for key, item in repos.items()}, {
            "unix": ["feature/unix", "main"], "web": ["feature/web", "main"], "dbms": ["main"],
        })
        self.assertTrue(all(row["branch_status"] == "ready" and row["source"] is None for row in repos.values()))
        self.assertEqual(initial["revision"], self.initial)

        applied = self.client.post(SYNC, json={"repository": "unix", "branch": "main"})
        self.assertEqual(applied.status_code, 200, applied.text)
        self.assertEqual(self.by_repository(applied.json())["unix"]["source"],
                         {"branch": "main", "revision": self.unix_main})
        self.assertEqual([check["code"] for check in applied.json()["checks"]], ["U-01", "U-02", "WEB-16"])
        settings = load_settings()
        self.assertEqual(settings.revision, applied.json()["revision"])
        self.assertEqual(git(self.repo, "show", f"{settings.audit_tree}:audit.yml"), "# management executor")
        self.assertEqual(git(self.repo, "show", f"{settings.audit_tree}:files/checks/unix/U-01.sh"),
                         "# separate Unix repository")
        self.assertEqual(settings.unix_support_files(), ("files/checks/unix/lib/load.sh",))
        self.assertNotIn("fix/", git(self.repo, "ls-tree", "-r", "--name-only", settings.audit_tree))
        self.assertEqual(self.client.post(SYNC, json={}).json()["revision"], settings.revision)
        self.store.enqueue.assert_not_called()

        again = self.client.post(SYNC, json={"repository": "unix", "branch": "main"})
        self.assertEqual(again.json()["revision"], settings.revision)
        self.assertEqual(self.client.post(SYNC, json={"repository": "web", "branch": "main"}).status_code, 422)
        web = self.client.post(SYNC, json={"repository": "web", "branch": "feature/web"})
        self.assertEqual(web.status_code, 200, web.text)
        repos = self.by_repository(web.json())
        self.assertEqual(repos["web"]["source"], {"branch": "feature/web", "revision": self.web_tip})
        self.assertEqual(repos["unix"]["source"]["revision"], self.unix_main)

        (self.unix / "check/U-01.sh").unlink()
        updated_tip = commit(self.unix, "Remove an old check")
        refreshed = self.client.post(SYNC, json={"repository": "unix", "branch": "main"})
        self.assertEqual(refreshed.status_code, 200, refreshed.text)
        self.assertEqual([check["code"] for check in refreshed.json()["checks"]], ["U-02", "WEB-16"])
        self.assertEqual(self.by_repository(refreshed.json())["unix"]["source"]["revision"], updated_tip)

    def test_invalid_branch_and_active_jobs_preserve_the_current_revision(self):
        for repository, branch in (("dbms", "main"), ("unix", "feature/web"), ("unix", "--upload-pack=bad")):
            self.assertEqual(self.client.post(SYNC, json={"repository": repository, "branch": branch}).status_code, 422)
        selection = {"repository": "unix", "branch": "main"}
        self.store.has_pending_jobs.return_value = True
        self.assertEqual(self.client.post(SYNC, json=selection).status_code, 409)

        self.store.has_pending_jobs.return_value = False
        with source_lock(self.repo, exclusive=False):
            self.assertEqual(self.client.post(SYNC, json=selection).status_code, 409)
        self.assertFalse((self.repo / ACTIVE_SOURCE).exists())
        self.assertEqual(load_settings().revision, self.initial)
        self.store.enqueue.assert_not_called()
