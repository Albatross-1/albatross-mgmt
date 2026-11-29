import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from app.ansible_workflow import (
    PLAYBOOKS, ROLE_NAMES, SUPPORT_FILES, DeploymentStore, WorkflowError, deployment_source, digest, pinned_source,
)


class DeploymentStoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)

    def test_same_key_is_claimed_once_and_replays_across_source_versions(self):
        store = DeploymentStore(self.path)
        key = str(uuid4())
        with ThreadPoolExecutor(max_workers=4) as pool:
            runs = list(pool.map(lambda _: store.submit("amazon", key, "a" * 64, None), range(8)))
        run_id = runs[0]["run_id"]
        self.assertEqual({run["run_id"] for run in runs}, {run_id})
        replay = store.submit("amazon", key, "b" * 64, None)
        self.assertEqual((replay["run_id"], replay["source_revision"]), (run_id, "a" * 64))
        with self.assertRaisesRegex(WorkflowError, "idempotency_conflict"):
            store.submit("amazon", key, "b" * 64, run_id)
        with self.assertRaisesRegex(WorkflowError, "deployment_busy"):
            store.submit("amazon", str(uuid4()), "b" * 64, None)
        self.assertIsNone(store.claim_deployment("ubuntu"))
        self.assertEqual(store.claim_deployment("amazon")["run_id"], run_id)
        self.assertIsNone(store.claim_deployment("amazon"))

        store.interrupted()
        with self.assertRaisesRegex(WorkflowError, "invalid_retry"):
            store.submit("ubuntu", str(uuid4()), "b" * 64, run_id)
        retry = store.submit("amazon", str(uuid4()), "b" * 64, run_id)
        self.assertNotEqual(retry["run_id"], run_id)
        self.assertEqual((retry["retry_of"], retry["source_revision"]), (run_id, "b" * 64))

    def test_preexisting_approval_history_is_preserved(self):
        path = self.path / "workspace.sqlite3"
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.execute("""CREATE TABLE deployments (
                id TEXT PRIMARY KEY, stack TEXT NOT NULL, request TEXT NOT NULL, revision TEXT NOT NULL,
                retry_of TEXT, status TEXT NOT NULL, started TEXT NOT NULL, updated TEXT NOT NULL,
                events TEXT NOT NULL DEFAULT '[]', vpc TEXT, vpn TEXT, UNIQUE(stack, request)
            )""")
            connection.execute("""INSERT INTO deployments (id, stack, request, revision, status, started, updated)
                                  VALUES ('old', 'ubuntu', 'old-request', ?, 'failed', 'start', 'end')""", ("a" * 64,))
            connection.execute("CREATE TABLE versions (old_row TEXT)")
            connection.execute("INSERT INTO versions VALUES ('preserved')")
        store = DeploymentStore(self.path)
        historical = store.deployments("ubuntu", "old")
        self.assertEqual((historical["source_revision"], historical["source_kind"]), ("a" * 64, "approved"))
        self.assertEqual(store.submit("ubuntu", str(uuid4()), "b" * 64, "old")["source_kind"], "release")
        with closing(sqlite3.connect(path)) as connection:
            self.assertEqual(connection.execute("SELECT old_row FROM versions").fetchone(), ("preserved",))

    def test_release_pin_covers_role_variables_and_trusted_probes(self):
        for name in (*PLAYBOOKS, *SUPPORT_FILES, *(f"roles/{role}/tasks/main.yml" for role in ROLE_NAMES)):
            path = self.path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# release content\n", encoding="utf-8")
        values = self.path / "roles/example_db/vars/Amazon.yml"
        values.parent.mkdir()
        values.write_text("packages: [postgresql15]\n", encoding="utf-8")
        snapshot = deployment_source(self.path)
        revision = digest(snapshot)
        self.assertEqual(pinned_source(self.path, revision), snapshot)
        self.assertIn("roles/example_db/vars/Amazon.yml", snapshot)
        values.write_text("packages: [postgresql]\n", encoding="utf-8")
        with self.assertRaisesRegex(WorkflowError, "source_changed"):
            pinned_source(self.path, revision)
