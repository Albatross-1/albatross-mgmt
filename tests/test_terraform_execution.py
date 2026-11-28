import json
import os
import shutil
import sys
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app
from tests import isolate_management_endpoint
from app.stacks import selected_stack
from app.terraform_execution import configuration_digest, load_runner
from app.terraform_runs import TerraformRunStore

TEST_DSN = os.getenv("ALBATROSS_TERRAFORM_TEST_DSN")
ORIGIN = "http://127.0.0.1:18084"
HEADERS = {"Origin": ORIGIN, "X-Albatross-Terraform": "1", "Sec-Fetch-Site": "same-origin"}


@skipUnless(TEST_DSN and sys.platform == "linux" and shutil.which("terraform"),
            "Requires Linux, Terraform and an isolated PostgreSQL test database")
class TerraformExecutionTests(TestCase):
    def setUp(self):
        isolate_management_endpoint(self)
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "runtime").mkdir(mode=0o700)
        self.stacks = ["qa-amazon-" + uuid4().hex[:8], "qa-ubuntu-" + uuid4().hex[:8]]
        self.targets = []
        scopes = []
        for stack in self.stacks:
            work = self.root / stack
            work.mkdir()
            (work / "main.tf").write_text('resource "terraform_data" "fixture" {\n  triggers_replace = ["old"]\n}\n')
            lineage = str(uuid4())
            (work / "terraform.tfstate").write_text(json.dumps({
                "version": 4, "terraform_version": "1.17.2", "serial": 0,
                "lineage": lineage, "outputs": {}, "resources": [],
            }))
            scope = {"stack_id": stack, "project": stack, "region": "ap-northeast-2"}
            self.targets.append(dict(**scope, root=str(work), lineage=lineage,
                                     configuration_sha256=configuration_digest(work)))
            scopes.append(dict(**scope, display_name=stack))
        (self.root / "stacks.json").write_text(json.dumps({"default_stack_id": self.stacks[0], "stacks": scopes}))
        self.write_targets()
        env = patch.dict(os.environ, {
            "MGMT_ENV": "prod", "MGMT_DB_DSN": TEST_DSN,
            "MGMT_STACKS_FILE": str(self.root / "stacks.json"), "MGMT_TERRAFORM_ORIGIN": ORIGIN,
            "MGMT_TERRAFORM_TARGETS_FILE": str(self.root / "targets.json"),
            "MGMT_TERRAFORM_RUN_DIR": str(self.root / "runtime"), "MGMT_TERRAFORM_ALLOW_LOCAL": "1",
        })
        env.start()
        self.addCleanup(env.stop)
        self.store = TerraformRunStore(TEST_DSN)
        self.store.initialize()
        self.addCleanup(self.delete_history)
        self.client = TestClient(app, base_url=ORIGIN)

    def delete_history(self):
        with self.store.connect() as connection:
            connection.execute("DELETE FROM albatross_terraform_run WHERE stack_id = ANY(%s)", (self.stacks,))

    def write_targets(self):
        (self.root / "targets.json").write_text(json.dumps(self.targets))

    def route(self, endpoint: str, index: int = 0):
        return f"/api/stacks/{self.stacks[index]}/terraform/{endpoint}"

    def post(self, endpoint: str, body=None, index=0, headers=None):
        return self.client.post(self.route(endpoint, index), json={} if body is None else body,
                                headers=HEADERS if headers is None else headers)

    def apply(self, index=0):
        request_id = str(uuid4())
        response = self.post("apply", {"request_id": request_id}, index)
        self.assertEqual(response.status_code, 202, response.text)
        return self.client.get(self.route("runs/" + request_id, index)).json()

    def preview(self):
        response = self.post("destroy-plans")
        self.assertEqual(response.status_code, 202, response.text)
        plan_id = response.json()["plan_id"]
        status = self.client.get(self.route("destroy-plans/" + plan_id))
        self.assertEqual(status.status_code, 200, status.text)
        self.assertEqual(status.json()["resources"], ["terraform_data.fixture"])
        return plan_id

    def confirm(self, plan_id):
        response = self.post(f"destroy-plans/{plan_id}/confirm")
        self.assertEqual(response.status_code, 202, response.text)
        return self.client.get(self.route("runs/" + plan_id)).json()

    def state(self, index=0):
        return json.loads((self.root / self.stacks[index] / "terraform.tfstate").read_bytes())

    def test_origin_and_body_and_same_state_lock(self):
        body = {"request_id": str(uuid4())}
        for headers in ({}, {**HEADERS, "Origin": "http://other.test"},
                        {**HEADERS, "Host": "other.test"},
                        {**HEADERS, "Sec-Fetch-Site": "cross-site"}):
            self.assertEqual(self.post("apply", body, headers=headers).status_code, 403)
        self.assertEqual(self.post("apply", {**body, "flags": "-destroy"}).status_code, 422)
        with load_runner(selected_stack(self.stacks[0])).reserve():
            response = self.post("apply", body)
            self.assertEqual(response.status_code, 409, response.text)
            self.assertEqual(self.apply(1)["status"], "succeeded")
        self.assertEqual(self.state()["resources"], [])
        response = self.post("apply", body)
        self.assertEqual(response.status_code, 202, response.text)
        first_state = self.state()
        self.assertEqual(len(first_state["resources"]), 1)
        replay = self.post("apply", body)
        self.assertEqual(replay.json()["status"], "succeeded")
        self.assertEqual(self.state(), first_state)
        self.assertEqual(self.post("apply", body, index=1).status_code, 409)

    def test_cross_stack_expiry_and_changed_destroy_then_retry(self):
        self.assertEqual(self.apply()["status"], "succeeded")
        with patch("app.terraform_execution.PLAN_TTL", timedelta(seconds=-1)):
            expired = self.post("destroy-plans").json()["plan_id"]
        self.assertEqual(self.post(f"destroy-plans/{expired}/confirm").status_code, 410)
        plan_id = self.preview()
        self.assertEqual(self.post(f"destroy-plans/{plan_id}/confirm", index=1).status_code, 404)
        path = self.root / self.stacks[0] / "terraform.tfstate"
        current = self.state()
        current["serial"] += 1
        path.write_text(json.dumps(current))
        stale = self.confirm(plan_id)
        self.assertEqual((stale["status"], stale["events"][-1]["evidence"]), ("failed", "stale_plan"))
        self.assertEqual(len(self.state()["resources"]), 1)
        retry = self.preview()
        self.assertEqual(self.confirm(retry)["status"], "succeeded")
        self.assertEqual(self.confirm(retry)["status"], "succeeded")
        self.assertEqual(self.state()["resources"], [])
        self.assertEqual(self.state(1)["serial"], 0)

    def test_apply_rejects_deletion_and_replacement(self):
        self.assertEqual(self.apply()["status"], "succeeded")
        before = self.state()
        work = self.root / self.stacks[0]
        source = work / "main.tf"
        original = source.read_text()
        for revision in (original.replace('"old"', '"replacement"'), "# Resource removed\n"):
            source.write_text(revision)
            self.targets[0]["configuration_sha256"] = configuration_digest(work)
            self.write_targets()
            failed = self.apply()
            self.assertEqual((failed["status"], failed["events"][-1]["evidence"]), ("failed", "apply_destructive"))
            self.assertEqual(self.state(), before)
        source.write_text(original)
        self.targets[0]["configuration_sha256"] = configuration_digest(work)
        self.write_targets()
        self.assertEqual(self.apply()["status"], "succeeded")
