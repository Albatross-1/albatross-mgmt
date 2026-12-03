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

from app.ansible_workflow import DeploymentStore
from app.main import app
from tests import isolate_management_endpoint
from app.stacks import selected_stack
from app.terraform_execution import TerraformExecutor, load_runner
from app.terraform_runs import TerraformRunStore
from app.terraform_variables import VariablePlanRequest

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
            self.targets.append(dict(**scope, root=str(work), lineage=lineage))
            scopes.append(dict(**scope, display_name=stack))
        (self.root / "stacks.json").write_text(json.dumps({"default_stack_id": self.stacks[0], "stacks": scopes}))
        self.write_targets()
        env = patch.dict(os.environ, {
            "MGMT_ENV": "prod", "MGMT_DB_DSN": TEST_DSN,
            "MGMT_STACKS_FILE": str(self.root / "stacks.json"), "MGMT_TERRAFORM_ORIGIN": ORIGIN,
            "MGMT_TERRAFORM_TARGETS_FILE": str(self.root / "targets.json"),
            "MGMT_TERRAFORM_RUN_DIR": str(self.root / "runtime"),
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

    def destroy(self):
        response = self.client.post(self.route("destroy"), headers={**HEADERS, "Content-Type": "application/json"})
        self.assertEqual(response.status_code, 202, response.text)
        return self.client.get(self.route("runs/" + response.json()["run_id"])).json()

    def state(self, index=0):
        return json.loads((self.root / self.stacks[index] / "terraform.tfstate").read_bytes())

    def test_workload_observation_and_service_queue_gate_the_registered_operations(self):
        self.apply()
        workspace = self.root / "workspace"
        workspace.mkdir()
        settings = {
            "MGMT_ANSIBLE_WEB_STATE_DIR": str(workspace),
            "MGMT_ANSIBLE_DEPLOY_REVISION": "a" * 64,
            "MGMT_ANSIBLE_WEB_STACKS": ",".join(self.stacks),
        }
        with patch.dict(os.environ, settings):
            stack = self.stacks[0]
            store = DeploymentStore(workspace)
            runner = load_runner(selected_stack(stack))
            digest = runner.verified_state().digest
            url = f"/api/stacks/{stack}/ansible/deployments"
            request = {**HEADERS, "X-Albatross-Ansible": "1", "Idempotency-Key": str(uuid4())}
            self.assertEqual(self.client.post(url, json={}, headers=request).json()["detail"]["code"], "service_not_ready")
            self.assertEqual(self.post("destroy").json()["detail"]["code"], "service_state_unavailable")
            store.observe(stack, digest, "vpc-test", "stopped", "services_observed")
            store.observe(stack, digest, "vpc-test", "running", "services_observed")
            self.assertEqual(self.post("destroy").json()["detail"]["code"], "service_stop_required")
            with runner.reserve():
                self.assertEqual(self.client.post(url, json={"action": "stop"}, headers=request)
                                 .json()["detail"]["code"], "state_busy")
            stop = self.client.post(url, json={"action": "stop"}, headers=request)
            self.assertEqual(stop.status_code, 202, stop.text)
            self.assertEqual(self.client.post(url, json={"action": "stop"}, headers=request).json()["run_id"],
                             stop.json()["run_id"])
            self.assertEqual(self.client.post(url, json={"action": "start"}, headers=request)
                             .json()["detail"]["code"], "idempotency_conflict")
            self.assertEqual(self.post("apply", {"request_id": str(uuid4())}).json()["detail"]["code"], "service_busy")
            self.assertTrue(self.client.get(self.route("execution")).json()["busy"])
            self.assertEqual(self.apply(index=1)["status"], "succeeded")
            claimed = store.claim_deployment(stack)
            store.observe(stack, digest, "vpc-test", "stopped", "services_observed")
            store.record(claimed["run_id"], "deployment", "succeeded", "deployment_succeeded", finished="succeeded")
            self.assertEqual(self.destroy()["status"], "succeeded")
            self.assertTrue(self.client.get(self.route("execution")).json()["destroy_allowed"])
            self.assertEqual(self.destroy()["status"], "succeeded")

    def enable_variables(self):
        for target in self.targets:
            work = Path(target["root"])
            (work / "main.tf").write_text(
                'variable "ingress_desired_count" {\n  type = number\n  default = 2\n}\n'
                'resource "terraform_data" "fixture" {\n  input = var.ingress_desired_count\n}\n'
            )
            target["variable_editing_enabled"] = True
        self.write_targets()

    def variables(self, index=0):
        response = self.client.get(self.route("variables", index))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def plan(self, value=3, index=0):
        response = self.post("plans", {
            "revision": self.variables(index)["revision"], "values": {"ingress_desired_count": value},
        }, index)
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()["plan_id"]

    def get_plan(self, plan_id, index=0):
        return self.client.get(self.route(f"plans/{plan_id}", index))

    def approve_plan(self, plan_id, index=0):
        return self.post(f"plans/{plan_id}/confirm", index=index)

    def test_variable_plan_applies_saved_bytes_once_and_persists_per_stack(self):
        self.assertEqual(self.client.get(self.route("variables")).status_code, 404)
        self.enable_variables()
        self.assertTrue(self.client.get(self.route("execution")).json()["variable_editing_enabled"])
        variables = self.variables()
        self.assertEqual(variables["variables"][0]["value"], 2)
        self.assertEqual(self.post("apply", {"request_id": str(uuid4())}).json()["detail"]["code"],
                         "plan_approval_required")
        for value in (True, "3", 2.5, 5):
            response = self.post("plans", {"revision": variables["revision"], "values": {"ingress_desired_count": value}})
            self.assertEqual(response.status_code, 422)
        extra = self.post("plans", {"revision": variables["revision"], "values": {"ingress_desired_count": 3, "other": 1}})
        self.assertEqual(extra.status_code, 422)
        wrong_revision = self.post("plans", {"revision": self.variables(1)["revision"],
                                             "values": {"ingress_desired_count": 3}})
        self.assertEqual((wrong_revision.status_code, wrong_revision.json()["detail"]["code"]),
                         (409, "revision_conflict"))

        plan_id = self.plan()
        self.assertEqual(self.plan(), plan_id)
        preview = self.get_plan(plan_id).json()
        self.assertEqual(preview["status"], "ready")
        self.assertIsNotNone(preview["expires_at"])
        self.assertEqual(preview["changes"], [{"address": "terraform_data.fixture", "actions": ["create"]}])
        self.assertEqual(set(preview), {"plan_id", "status", "changes", "expires_at", "error"})
        self.assertEqual(self.state()["resources"], [])
        self.assertEqual(self.approve_plan(plan_id, 1).status_code, 404)
        with patch.object(TerraformExecutor, "plan", side_effect=AssertionError("confirmed runs must never plan again")):
            approved = self.approve_plan(plan_id)
            self.assertEqual(approved.status_code, 202, approved.text)
            self.assertEqual(approved.json()["run_id"], plan_id)
            first = self.state()
            replay = self.approve_plan(plan_id)
            self.assertEqual(replay.json()["status"], "succeeded")
            self.assertEqual(self.state(), first)
        self.assertEqual(self.get_plan(plan_id).status_code, 404)
        self.assertEqual(self.variables()["variables"][0]["value"], 3)
        self.assertNotEqual(self.variables()["revision"], variables["revision"])
        self.assertEqual(self.variables(1)["variables"][0]["value"], 2)
        self.assertEqual(self.state(1)["resources"], [])
        self.assertEqual(first["resources"][0]["instances"][0]["attributes"]["input"]["value"], 3)
        no_change = self.plan()
        self.assertEqual(self.get_plan(no_change).json()["changes"], [])
        self.assertEqual(self.approve_plan(no_change).status_code, 202)
        self.assertEqual(self.client.get(self.route(f"runs/{no_change}")).json()["status"], "succeeded")

    def test_variable_plan_rejects_expired_superseded_and_changed_state(self):
        self.enable_variables()
        with patch("app.terraform_execution.PLAN_TTL", timedelta(seconds=-1)):
            expired = self.plan()
        self.assertEqual(self.get_plan(expired).status_code, 410)
        self.assertEqual(self.approve_plan(expired).status_code, 410)
        first = self.plan(3)
        replacement = self.plan(4)
        self.assertEqual(self.approve_plan(first).status_code, 404)
        runner = load_runner(selected_stack(self.stacks[0]))
        self.assertEqual(self.get_plan(replacement).json()["status"], "ready")
        serial = self.plan()
        state = self.state()
        state["serial"] += 1
        (runner.root / "terraform.tfstate").write_text(json.dumps(state))
        self.assertEqual(self.approve_plan(serial).json()["detail"]["code"], "stale_plan")
        self.assertEqual(self.state()["resources"], [])
        self.assertEqual(self.variables()["variables"][0]["value"], 2)

    def test_variable_plan_shares_lineage_lock_and_recovers_interrupted_planning(self):
        self.enable_variables()
        runner = load_runner(selected_stack(self.stacks[0]))
        draft = VariablePlanRequest(revision=self.variables()["revision"], values={"ingress_desired_count": 3})
        with runner.reserve():
            self.assertEqual(self.post("plans", draft.model_dump(mode="json")).status_code, 409)
            other = self.plan(index=1)
            self.assertEqual(self.approve_plan(other, 1).status_code, 202)
            self.assertEqual(self.variables(1)["variables"][0]["value"], 3)
        plan_id = uuid4()
        runner.write_variable_plan(runner.open_variable_draft(draft, plan_id))
        runner.variable_plan_path.write_bytes(b"unfinished")
        interrupted = self.get_plan(str(plan_id)).json()
        self.assertEqual((interrupted["status"], interrupted["error"]), ("failed", "execution_interrupted"))
        self.assertFalse(runner.variable_plan_path.exists())
        self.assertEqual(self.approve_plan(str(plan_id)).status_code, 409)
        self.assertEqual(self.state()["resources"], [])

    def test_editor_preserves_destroy_flow_and_rejects_a_destructive_apply_plan(self):
        self.enable_variables()
        create = self.plan()
        self.assertEqual(self.approve_plan(create).status_code, 202)
        work = Path(self.targets[0]["root"])
        source = work / "main.tf"
        original = source.read_text()
        source.write_text(original.split('resource "terraform_data"', 1)[0])
        self.write_targets()
        destructive = self.plan(4)
        status = self.get_plan(destructive).json()
        self.assertEqual((status["status"], status["error"]), ("failed", "apply_destructive"))
        self.assertEqual(self.approve_plan(destructive).status_code, 409)
        self.assertEqual(self.variables()["variables"][0]["value"], 3)

        source.write_text(original)
        self.write_targets()
        self.assertEqual(self.destroy()["status"], "succeeded")
        self.assertEqual(self.state()["resources"], [])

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

    def test_direct_destroy_respects_the_stack_lock_and_records_every_run(self):
        applied = self.apply()
        self.assertEqual(applied["status"], "succeeded")
        runner = load_runner(selected_stack(self.stacks[0]))
        with runner.reserve():
            response = self.post("destroy")
            self.assertEqual(response.status_code, 409, response.text)
            self.assertEqual(response.json()["detail"]["code"], "state_busy")
            self.assertEqual(self.apply(index=1)["status"], "succeeded")
        self.assertEqual(self.post("destroy-plans").status_code, 404)
        self.assertEqual(self.destroy()["status"], "succeeded")
        self.assertEqual(self.destroy()["status"], "succeeded")
        self.assertEqual(self.state()["resources"], [])
        self.assertEqual(len(self.state(1)["resources"]), 1)
        self.assertEqual(self.client.get(self.route("runs/" + applied["run_id"])).json()["status"], "succeeded")

    def test_apply_rejects_deletion_and_replacement(self):
        self.assertEqual(self.apply()["status"], "succeeded")
        before = self.state()
        work = self.root / self.stacks[0]
        source = work / "main.tf"
        original = source.read_text()
        for revision in (original.replace('"old"', '"replacement"'), "# Resource removed\n"):
            source.write_text(revision)
            self.write_targets()
            failed = self.apply()
            self.assertEqual((failed["status"], failed["events"][-1]["evidence"]), ("failed", "apply_destructive"))
            self.assertEqual(self.state(), before)
        source.write_text(original)
        self.write_targets()
        self.assertEqual(self.apply()["status"], "succeeded")

    def test_web_save_plan_apply_and_direct_destroy(self):
        catalog = self.root / "terraform"
        folder = catalog / self.stacks[0]
        folder.mkdir(parents=True)
        (folder / "main.tf").write_text('locals { original = true }\n')
        (folder / "modules").mkdir()
        state_file = self.root / self.stacks[0] / "terraform.tfstate"
        secret = folder / "local.auto.tfvars.json"
        secret.write_text("{}")
        (folder / "linked.tf").symlink_to(state_file)
        (folder / "hard.tf").hardlink_to(secret)
        route = self.route("source")

        def save(path, content="", *, create=True, headers=HEADERS):
            return self.client.put(route, headers=headers, json={
                "configuration_id": "worktree", "path": path, "content": content, "create": create,
            })

        with patch.dict(os.environ, MGMT_TERRAFORM_CONFIGURATIONS_DIR=str(catalog)):
            listed = self.client.get(self.route("configurations")).json()
            self.assertEqual(listed["active_configuration_id"], "worktree")
            initial = state_file.read_bytes()
            self.assertEqual([f["path"] for f in self.client.get(route).json()["files"]], ["main.tf"])
            for path in ("../leave.tf", "/leave.tf", ".terraform/leave.tf", "terraform.tfstate",
                         "local.auto.tfvars.json", "linked.tf", "hard.tf"):
                self.assertEqual(save(path, "bad").status_code, 400, path)
            # Remove the rejected links so the Terraform snapshot can copy the fixture.
            (folder / "linked.tf").unlink()
            (folder / "hard.tf").unlink()
            self.assertEqual(save("missing/new.tf").status_code, 404)
            self.assertEqual(save("main.tf").status_code, 409)
            self.assertEqual(save("missing.tf", create=False).status_code, 404)
            self.assertEqual(save("new.tf", headers={}).status_code, 403)
            self.assertEqual(save("modules/nested.tf.json", '{"locals":{"nested":"value"}}').status_code, 200)
            source = 'resource "terraform_data" "web_saved" { input = "reviewed" }\n'
            saved = save("added.tf", source)
            self.assertEqual(saved.status_code, 200, saved.text)
            self.assertTrue(saved.json()["writable"])
            self.assertEqual(saved.json()["configuration_id"], "worktree")
            self.assertEqual((folder / "added.tf").read_text(), source)
            self.assertEqual(secret.read_text(), "{}")
            self.assertEqual(state_file.read_bytes(), initial)

            response = self.post("configuration-plans", {"configuration_id": "worktree"})
            self.assertEqual(response.status_code, 202, response.text)
            plan_id = response.json()["plan_id"]
            plan = self.client.get(self.route(f"configuration-plans/{plan_id}")).json()
            self.assertEqual(plan["status"], "ready", plan)
            self.assertEqual([item["address"] for item in plan["changes"]], ["terraform_data.web_saved"])
            self.assertEqual(save("added.tf", source.replace("reviewed", "new edit"), create=False).status_code, 200)
            response = self.post(f"configuration-plans/{plan_id}/confirm")
            self.assertEqual(response.status_code, 202, response.text)
            run = self.client.get(self.route("runs/" + plan_id)).json()
            self.assertEqual(run["status"], "succeeded", run)
            resource = self.state()["resources"][0]
            self.assertEqual(resource["instances"][0]["attributes"]["input"]["value"], "reviewed")

            runner = load_runner(selected_stack(self.stacks[0]))
            with runner.reserve():
                self.assertEqual(save("busy.tf").status_code, 409)
                self.assertEqual(self.post("destroy").status_code, 409)
            destroy = self.destroy()
            self.assertEqual(destroy["status"], "succeeded", destroy)
            self.assertEqual(json.loads(state_file.read_bytes())["resources"], [])
            self.assertEqual(self.client.get(self.route("runs/" + plan_id)).json()["status"], "succeeded")
