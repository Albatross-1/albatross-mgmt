import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from app.ansible_workflow import Workspace, WorkflowError


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.workspace = Workspace(temporary.name)
        self.base = lambda: {"deploy.yml": "# registered\n", "roles/example_db/tasks/main.yml": "---\n"}
        self.revision = self.workspace.source("amazon", self.base)[0]

    def draft(self, content):
        return self.workspace.validate("amazon", self.revision, [("deploy.yml", content)], self.base)["validation_id"]

    def test_approval_replay_does_not_move_head_and_other_draft_conflicts(self):
        a, b = self.draft("# first\n"), self.draft("# second\n")
        for ident in (a, b):
            self.assertEqual(self.workspace.claim_validation()["id"], ident)
            self.workspace.finish_validation(ident, [])
        first = self.workspace.approve("amazon", a, self.base)
        with self.assertRaisesRegex(WorkflowError, "revision_conflict"):
            self.workspace.approve("amazon", b, self.base)
        self.revision = first
        c = self.draft("# third\n")
        self.workspace.claim_validation()
        self.workspace.finish_validation(c, [])
        third = self.workspace.approve("amazon", c, self.base)
        self.assertEqual(self.workspace.approve("amazon", a, self.base), first)
        self.assertEqual(self.workspace.source("amazon", self.base), (third, third, {
            **self.base(), "deploy.yml": "# third\n",
        }))
        self.assertIsNone(self.workspace.source("ubuntu", self.base)[1])

    def test_failed_validation_and_sensitive_paths_cannot_create_revision(self):
        failed = self.draft("broken")
        self.workspace.claim_validation()
        self.workspace.finish_validation(failed, [{"path": "deploy.yml", "line": 1}])
        with self.assertRaisesRegex(WorkflowError, "validation_required"):
            self.workspace.approve("amazon", failed, self.base)
        with self.assertRaisesRegex(WorkflowError, "file_not_editable"):
            self.workspace.validate("amazon", self.revision, [("../vault", "text")], self.base)
        with self.assertRaisesRegex(WorkflowError, "secret_not_allowed"):
            self.draft("$ANSIBLE_VAULT;1.1;AES256\n")
        with self.assertRaisesRegex(WorkflowError, "validation_not_found"):
            self.workspace.validation("ubuntu", failed)

    def test_same_deployment_is_claimed_once_and_retries_require_a_new_key(self):
        ident = self.draft("# approved\n")
        self.workspace.claim_validation()
        self.workspace.finish_validation(ident, [])
        version = self.workspace.approve("amazon", ident, self.base)
        request = str(uuid4())
        with ThreadPoolExecutor(max_workers=4) as workers:
            runs = list(workers.map(lambda _: self.workspace.submit("amazon", request, version, None), range(8)))
        run_id = runs[0]["run_id"]
        self.assertEqual({run["run_id"] for run in runs}, {run_id})
        self.assertIsNone(self.workspace.claim_deployment("ubuntu"))
        self.assertEqual(self.workspace.claim_deployment("amazon")[0]["run_id"], run_id)
        self.assertIsNone(self.workspace.claim_deployment("amazon"))
        with self.assertRaisesRegex(WorkflowError, "idempotency_conflict"):
            self.workspace.submit("amazon", request, version, run_id)
        with self.assertRaisesRegex(WorkflowError, "approval_required"):
            self.workspace.submit("ubuntu", request, version, None)
        self.workspace.interrupted()
        self.assertEqual(self.workspace.submit("amazon", request, version, None)["status"], "failed")
        retry = self.workspace.submit("amazon", str(uuid4()), version, run_id)
        self.assertNotEqual(retry["run_id"], run_id)
        self.assertEqual(retry["retry_of"], run_id)
