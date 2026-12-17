import json
import os
import shutil
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from app.ansible_workflow import DeploymentStore
from app.main import app
from tests import isolate_management_endpoint, start_terraform_sandbox
from app.stacks import selected_stack
from app.terraform_configurations import AppliedConfiguration, ConfigurationApplyAttempt
from app.terraform_execution import ExecutionError, TerraformExecutor, load_runner, write_runtime_json
from app.terraform_runs import TerraformEvent, TerraformRunDetail, TerraformRunStore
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

    def add_database_backup_state(self):
        stack = self.stacks[0]
        bucket = f"{stack}-db-fixture"
        provider = 'provider["registry.terraform.io/hashicorp/aws"]'
        state = self.state()
        for kind, attributes in (
            ("aws_s3_bucket", {
                "id": bucket, "bucket": bucket, "force_destroy": True,
                "tags_all": {"Name": f"{stack}-database-backups", "Project": stack, "ManagedBy": "Terraform"},
            }),
            ("aws_s3_bucket_versioning", {"id": bucket, "bucket": bucket}),
            ("aws_s3_bucket_public_access_block", {"id": bucket, "bucket": bucket}),
            ("aws_s3_object", {"id": "backup.dump", "bucket": bucket, "key": "backup.dump"}),
        ):
            state["resources"].append({
                "mode": "managed", "type": kind, "name": "database", "provider": provider,
                "instances": [{"index_key": 0, "schema_version": 0, "attributes": attributes}],
            })
        (self.root / stack / "terraform.tfstate").write_text(json.dumps(state))
        return bucket

    def test_destroy_retains_the_backup_and_removes_the_other_managed_resource(self):
        self.assertEqual(self.apply()["status"], "succeeded")
        bucket = self.add_database_backup_state()

        # The synthetic S3 state has no actual AWS provider dependency or credentials.
        real_command = TerraformExecutor.command

        def command(executor, lock, operation, *args, **options):
            if operation == "init":
                return b""
            return real_command(executor, lock, operation, *args, **options)

        with patch.object(TerraformExecutor, "command", autospec=True, side_effect=command):
            done = self.destroy()

        self.assertEqual(done["status"], "succeeded", done["events"])
        retained, = [event for event in done["events"] if event["step"] == "retain_backup"]
        self.assertEqual((retained["status"], retained["evidence"], retained["aws_id"]),
                         ("succeeded", "backup_bucket_retained", bucket))
        self.assertEqual(self.store.retained_backup_buckets(self.stacks[0]), [bucket])
        self.assertEqual(self.store.retained_backup_buckets(self.stacks[0], incomplete_only=True), [])
        self.assertEqual(self.state()["resources"], [])
        backup = self.client.get(f"/api/stacks/{self.stacks[0]}/database-backup").json()
        self.assertEqual(backup["status"], "not_configured")
        self.assertIsNone(backup["destination"])

    def test_registered_root_destroy_rebuilds_dependencies_without_reusing_host_links(self):
        self.assertEqual(self.apply()["status"], "succeeded")
        runner = load_runner(selected_stack(self.stacks[0]))
        host_link = runner.root / ".terraform" / "providers" / "host-only"
        host_link.parent.mkdir(parents=True, exist_ok=True)
        host_link.symlink_to(self.root / "unmounted-host-cache")
        real_run = TerraformExecutor.run_command
        operations = []

        def run(lock, operation, command, environment, directory, **options):
            operations.append((operation, environment.get("TF_DATA_DIR")))
            if operation == "destroy" and ("init", environment["TF_DATA_DIR"]) not in operations:
                raise ExecutionError("destroy_failed")
            return real_run(lock, operation, command, environment, directory, **options)

        with patch.object(TerraformExecutor, "run_command", side_effect=run):
            finished = self.destroy()

        self.assertEqual(finished["status"], "succeeded", finished["events"])
        (init, preparation), (destroy, execution) = operations
        self.assertEqual((init, destroy), ("init", "destroy"))
        self.assertEqual(execution, preparation)
        self.assertNotEqual(execution, str(host_link.parent.parent))
        self.assertFalse(Path(execution).exists())
        self.assertTrue(host_link.is_symlink())
        self.assertEqual(self.state()["resources"], [])

    def test_registered_root_provider_failure_keeps_backup_in_state(self):
        self.assertEqual(self.apply()["status"], "succeeded")
        self.add_database_backup_state()
        before = self.state()

        def unavailable(_runner, _lock, operation, *_args, **_options):
            if operation == "init":
                raise ExecutionError("configuration_init_failed")
            raise ExecutionError("destroy_failed")

        with patch.object(TerraformExecutor, "command", autospec=True, side_effect=unavailable):
            failed = self.destroy()

        self.assertEqual((failed["status"], failed["events"][-1]["evidence"]), ("failed", "configuration_init_failed"))
        self.assertFalse(any(event["step"] == "retain_backup" for event in failed["events"]))
        self.assertEqual(self.state(), before)

    def test_destroy_finishes_if_only_the_retained_backup_remains(self):
        bucket = self.add_database_backup_state()
        workspace = self.root / "backup-only-services"
        workspace.mkdir()
        with patch.dict(os.environ, MGMT_ANSIBLE_WEB_STATE_DIR=str(workspace),
                        MGMT_ANSIBLE_WEB_STACKS=self.stacks[0]):
            status = self.client.get(self.route("execution")).json()
            self.assertTrue(status["destroy_allowed"])
            self.assertTrue(status["preserves_database_backup"])
            with patch.object(TerraformExecutor, "command") as provider_command:
                first = self.destroy()
                second = self.destroy()
                provider_command.assert_not_called()
        self.assertEqual(first["status"], "succeeded")
        self.assertTrue(any(event["aws_id"] == bucket for event in first["events"]))
        self.assertEqual(second["status"], "succeeded")
        self.assertFalse(any(event["step"] == "retain_backup" for event in second["events"]))
        self.assertEqual(self.state()["resources"], [])

    def test_destroy_does_not_report_success_if_other_resources_remain(self):
        self.assertEqual(self.apply()["status"], "succeeded")
        bucket = self.add_database_backup_state()

        with patch.object(TerraformExecutor, "command", return_value=b""):
            done = self.destroy()

        self.assertEqual(done["status"], "failed")
        self.assertEqual(done["events"][-1]["evidence"], "destroy_incomplete")
        self.assertEqual(self.store.retained_backup_buckets(self.stacks[0], incomplete_only=True), [bucket])
        self.assertEqual([resource["type"] for resource in self.state()["resources"]], ["terraform_data"])

    def test_destroy_preserves_a_real_error_from_an_unrelated_bucket(self):
        kept = self.add_database_backup_state()
        state = self.state()
        unrelated = "unrelated-project-bucket"
        state["resources"][0]["instances"].append({
            "index_key": 1, "schema_version": 0, "attributes": {"id": unrelated, "bucket": unrelated},
        })
        (self.root / self.stacks[0] / "terraform.tfstate").write_text(json.dumps(state))

        def fail_destroy(_runner, _lock, operation, *_args, **_options):
            if operation == "destroy":
                raise ExecutionError("backup_bucket_not_empty", unrelated)
            return b""

        with patch.object(TerraformExecutor, "command", autospec=True, side_effect=fail_destroy):
            done = self.destroy()

        self.assertEqual(done["status"], "failed")
        self.assertTrue(any(event["aws_id"] == kept and event["evidence"] == "backup_bucket_retained"
                            for event in done["events"]))
        last = done["events"][-1]
        self.assertEqual((last["evidence"], last["aws_id"]), ("backup_bucket_not_empty", unrelated))
        remaining, = self.state()["resources"]
        instance, = remaining["instances"]
        self.assertEqual(instance["attributes"]["id"], unrelated)

    def test_apply_reports_its_result_revision_without_rewriting_the_start_revision(self):
        runner = load_runner(selected_stack(self.stacks[0]))
        before = runner.verified_state().digest

        done = self.apply()

        self.assertEqual(done["status"], "succeeded")
        self.assertEqual(done["revision"], before)
        self.assertNotEqual(done["result_revision"], before)
        self.assertEqual(done["result_revision"], runner.verified_state().digest)
        summary, = self.client.get(self.route("runs")).json()["runs"]
        self.assertEqual(summary["result_revision"], done["result_revision"])
        topology = self.client.get(f"/api/stacks/{self.stacks[0]}/expected-topology").json()
        self.assertEqual(topology["source"], "terraform-state")
        self.assertEqual(topology["revision"], done["result_revision"])

        stored = self.store.detail(self.stacks[0], UUID(summary["run_id"]))
        with self.assertRaisesRegex(ValueError, "cannot be replaced"):
            self.store.record(stored.model_copy(update={"result_revision": before}))
        self.assertIsNone(self.destroy()["result_revision"])

    def test_only_active_service_work_blocks_terraform_for_the_same_stack(self):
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
            self.assertTrue(self.client.get(self.route("execution")).json()["destroy_allowed"])
            store.observe(stack, digest, "vpc-test", "running", "services_observed")
            status = self.client.get(self.route("execution")).json()
            self.assertTrue(status["enabled"])
            self.assertTrue(status["destroy_allowed"])
            before_repeat = self.state()
            self.assertEqual(self.apply()["status"], "succeeded")
            self.assertEqual(self.state(), before_repeat)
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
            self.assertEqual(self.post("destroy").json()["detail"]["code"], "service_busy")
            execution = self.client.get(self.route("execution")).json()
            self.assertTrue(execution["busy"])
            self.assertEqual(execution["code"], "service_busy")
            self.assertEqual(self.apply(index=1)["status"], "succeeded")
            claimed = store.claim_deployment(stack)
            self.assertEqual(self.post("destroy").json()["detail"]["code"], "service_busy")
            store.record(claimed["run_id"], "deployment", "succeeded", "deployment_succeeded", finished="succeeded")
            self.assertEqual(self.destroy()["status"], "succeeded")
            self.assertTrue(self.client.get(self.route("execution")).json()["destroy_allowed"])
            self.assertEqual(self.destroy()["status"], "succeeded")

    def test_run_can_finish_when_the_vm_clock_moves_back(self):
        started = datetime.now(UTC)
        run_id = uuid4()
        run = TerraformRunDetail(
            run_id=run_id, stack_id=self.stacks[0], source="dashboard", external_run_id=str(run_id),
            revision="original-state", status="running", started_at=started, updated_at=started,
            events=[TerraformEvent(seq=1, source="dashboard", step="destroy", status="running", observed_at=started)],
        )
        self.store.record(run)
        with patch("app.terraform_execution.datetime") as clock:
            clock.now.return_value = started - timedelta(seconds=1)
            finished = TerraformExecutor.update(self.store, run, "destroy", "succeeded")

        self.assertEqual(finished.finished_at, started)
        self.assertEqual(self.store.detail(run.stack_id, run_id), finished)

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
        cli_lock = runner.root / ".terraform.tfstate.lock.info"
        cli_lock.touch()
        self.addCleanup(cli_lock.unlink, missing_ok=True)
        self.assertTrue(self.client.get(self.route("execution")).json()["busy"])
        self.assertEqual(self.post("destroy").json()["detail"]["code"], "state_busy")
        cli_lock.unlink()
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
        start_terraform_sandbox(self, self.root)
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

    def test_new_web_stack_uses_its_own_state_through_saved_plan_and_destroy(self):
        start_terraform_sandbox(self, self.root)
        catalog = self.root / "catalog"
        source = catalog / "fixture-new"
        source.mkdir(parents=True)
        (source / "albatross-stack.json").write_text('{"vpc_modes":["new"]}')
        (source / "main.tf").write_text(
            'variable "project" { type = string }\n'
            'variable "aws_region" { type = string }\n'
            'resource "terraform_data" "independent" { input = var.project }\n'
        )
        old_states = [self.state(0), self.state(1)]
        with (
            patch.dict(os.environ, MGMT_WEB_STACKS_FILE=str(self.root / "web-stacks.json"),
                       MGMT_TERRAFORM_CONFIGURATIONS_DIR=str(catalog), MGMT_AUTH_ORIGIN=ORIGIN),
            patch("app.main.vpc_regions", return_value=("ap-northeast-2",)),
        ):
            created = self.client.post("/api/stacks", headers=HEADERS, json={
                "display_name": "New fixture", "region": "ap-northeast-2", "vpc_mode": "new",
                "configuration_id": "fixture-new",
            })
            self.assertEqual(created.status_code, 201, created.text)
            self.stacks.append(created.json()["stack_id"])
            configurations = self.client.get(self.route("configurations", 2)).json()
            self.assertEqual(configurations["active_configuration_id"], "fixture-new")
            plan_id = self.post("configuration-plans", {"configuration_id": "fixture-new"}, index=2).json()["plan_id"]
            ready = self.client.get(self.route(f"configuration-plans/{plan_id}", 2)).json()
            self.assertEqual(ready["status"], "ready", ready)
            result = self.post(f"configuration-plans/{plan_id}/confirm", index=2)
            self.assertEqual(result.status_code, 202, result.text)
            run = self.client.get(self.route("runs/" + plan_id, 2)).json()
            self.assertEqual(run["status"], "succeeded", run)
            self.assertEqual(self.state(2)["resources"][0]["instances"][0]["attributes"]["input"]["value"], self.stacks[2])
            done = self.post("destroy", index=2, headers={**HEADERS, "Content-Type": "application/json"})
            self.assertEqual(done.status_code, 202, done.text)
            deletion = self.client.get(self.route("runs/" + done.json()["run_id"], 2)).json()
            self.assertEqual(deletion["status"], "succeeded", deletion)
            self.assertEqual(self.state(2)["resources"], [])
        self.assertEqual([self.state(0), self.state(1)], old_states)

    def test_failed_saved_apply_keeps_last_successful_destroy_configuration(self):
        start_terraform_sandbox(self, self.root)
        catalog = self.root / "terraform"
        for name, content in (
            ("first", 'resource "terraform_data" "working" { input = "first" }\n'),
            ("second", 'resource "terraform_data" "working" { input = "second" }\n'),
        ):
            folder = catalog / name
            folder.mkdir(parents=True)
            (folder / "main.tf").write_text(content)
        with patch.dict(os.environ, MGMT_TERRAFORM_CONFIGURATIONS_DIR=str(catalog)):
            first = self.post("configuration-plans", {"configuration_id": "first"}).json()["plan_id"]
            applied = self.post(f"configuration-plans/{first}/confirm")
            self.assertEqual(applied.status_code, 202, applied.text)
            self.assertEqual(self.client.get(self.route(f"runs/{first}")).json()["status"], "succeeded")
            runner = load_runner(selected_stack(self.stacks[0]))
            active = runner.active_configuration_root()
            state = runner.verified_state()
            second = self.post("configuration-plans", {"configuration_id": "second"}).json()["plan_id"]
            command = TerraformExecutor.command

            def fail_before_state_write(executor, lock, operation, *args, **kwargs):
                if operation == "apply":
                    raise ExecutionError("apply_failed")
                return command(executor, lock, operation, *args, **kwargs)

            with patch.object(TerraformExecutor, "command", fail_before_state_write):
                failed = self.post(f"configuration-plans/{second}/confirm")
            self.assertEqual(failed.status_code, 202, failed.text)
            self.assertEqual(self.client.get(self.route(f"runs/{second}")).json()["status"], "failed")
            self.assertEqual(runner.verified_state(), state)
            self.assertEqual(runner.active_configuration_root(), active)
            self.assertTrue(active.is_dir())
            self.assertEqual(self.destroy()["status"], "succeeded")
            self.assertEqual(self.state()["resources"], [])

    def test_interrupted_apply_reconciles_using_observed_state(self):
        runner = load_runner(selected_stack(self.stacks[0]))
        for changed in (False, True):
            active = AppliedConfiguration(plan_id=uuid4(), configuration_id="last")
            candidate = AppliedConfiguration(plan_id=uuid4(), configuration_id="next")
            for configuration in (active, candidate):
                runner.configuration_root(configuration.plan_id).mkdir()
            write_runtime_json(runner.applied_configuration_path, active.model_dump(mode="json"))
            attempt = ConfigurationApplyAttempt(configuration=candidate, before=runner.verified_state())
            write_runtime_json(runner.configuration_apply_path, attempt.model_dump(mode="json"))
            if changed:
                state_file = runner.root / "terraform.tfstate"
                state = self.state()
                state["serial"] += 1
                state_file.write_text(json.dumps(state))
            with runner.reserve():
                runner.reconcile(self.store)
            self.assertEqual(runner.applied_configuration(), candidate if changed else active)
            discarded = active if changed else candidate
            self.assertFalse(runner.configuration_root(discarded.plan_id).exists())
            self.assertFalse(runner.configuration_apply_path.exists())

    def test_blocked_configuration_plan_reports_only_resource_addresses_and_actions(self):
        runner = load_runner(selected_stack(self.stacks[0]))
        source = runner.root / "main.tf"
        original = source.read_text().replace('  triggers_replace', '  for_each = toset(["private-index"])\n  triggers_replace')
        source.write_text(original)
        self.assertEqual(self.apply()["status"], "succeeded")
        before = self.state()
        for content, action in ((original.replace('"old"', '"replacement"'), "replace"),
                                ("# Resource removed\n", "delete")):
            with self.subTest(action=action):
                source.write_text(content)
                response = self.post("configuration-plans", {"configuration_id": "default"})
                self.assertEqual(response.status_code, 202, response.text)
                plan_id = response.json()["plan_id"]
                plan = self.client.get(self.route(f"configuration-plans/{plan_id}")).json()
                self.assertEqual((plan["status"], plan["error"]), ("failed", "apply_destructive"))
                self.assertEqual(plan["blocked_changes"], [{"address": "terraform_data.fixture[*]", "action": action}])
                self.assertNotIn("private-index", json.dumps(plan))
                self.assertFalse(runner.configuration_plan.exists())
                self.assertEqual(self.post(f"configuration-plans/{plan_id}/confirm").status_code, 409)
                self.assertEqual(self.state(), before)

    def test_web_plan_rejects_executable_extensions_before_terraform_starts(self):
        catalog = self.root / "terraform"
        source = catalog / "fixture"
        source.mkdir(parents=True)
        (source / "main.tf").write_text('module "fixture" { source = "example.invalid/module" }\n')
        with (patch.dict(os.environ, MGMT_TERRAFORM_CONFIGURATIONS_DIR=str(catalog)),
              patch.object(TerraformExecutor, "command") as command):
            plan = self.post("configuration-plans", {"configuration_id": "fixture"}).json()
            result = self.client.get(self.route(f"configuration-plans/{plan['plan_id']}")).json()
        self.assertEqual((result["status"], result["error"]), ("failed", "configuration_unsafe"))
        command.assert_not_called()

    def test_sandbox_cannot_read_another_stack_or_unrelated_host_files(self):
        start_terraform_sandbox(self, self.root)
        catalog = self.root / "terraform"
        source = catalog / "fixture"
        source.mkdir(parents=True)
        other_state = self.root / self.stacks[1] / "terraform.tfstate"
        same_root = self.root / self.stacks[0] / "unrelated.txt"
        same_root.write_text("synthetic private file")
        host_file = self.root / "outside.txt"
        host_file.write_text("synthetic outside file")
        (source / "main.tf").write_text(
            'resource "terraform_data" "workspace" {\n'
            '  input = [file("visible.txt"), try(file("/state/unrelated.txt"), ""), '
            f'try(file("{host_file}"), "hidden"), try(file("{other_state}"), "hidden")]\n'
            '}\n'
        )
        (source / "visible.txt").write_text("workspace file")
        with patch.dict(os.environ, MGMT_TERRAFORM_CONFIGURATIONS_DIR=str(catalog)):
            plan = self.post("configuration-plans", {"configuration_id": "fixture"}).json()
            result = self.post(f"configuration-plans/{plan['plan_id']}/confirm")
            self.assertEqual(result.status_code, 202, result.text)
        resource = self.state()["resources"][0]
        self.assertEqual(resource["instances"][0]["attributes"]["input"]["value"],
                         ["workspace file", "", "hidden", "hidden"])
