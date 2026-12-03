import asyncio
import json
import os
import shutil
import sys
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

from fastapi import BackgroundTasks, HTTPException

from app import terraform_api as api
from app.terraform_configurations import ConfigurationPlanRequest, catalogue, source_digest
from app.terraform_execution import TerraformExecutor, TerraformTarget, configuration_digest


class ConfigurationFilesTests(TestCase):
    def test_destroy_digest_ignores_only_prior_http_response_date(self):
        module = {"resources": [
            {"mode": "data", "type": "http", "values": {
                "response_headers": {"Date": "first", "Content-Type": "text/plain"},
                "response_body": "192.0.2.1",
            }},
            {"mode": "managed", "type": "example", "values": {"date": "retained"}},
        ]}
        plan = {"prior_state": {"values": {"root_module": {"child_modules": [module]}}}}
        refreshed = deepcopy(plan)
        resources = refreshed["prior_state"]["values"]["root_module"]["child_modules"][0]["resources"]
        headers = resources[0]["values"]["response_headers"]
        del headers["Date"]
        headers["date"] = "second"
        original = TerraformExecutor.destroy_digest(plan)
        self.assertEqual(TerraformExecutor.destroy_digest(refreshed), original)
        self.assertIn("date", headers)

        for values, name, replacement in (
            (headers, "Content-Type", "application/json"),
            (resources[0]["values"], "response_body", "192.0.2.2"),
            (resources[1]["values"], "date", "changed"),
        ):
            old = values[name]
            values[name] = replacement
            self.assertNotEqual(TerraformExecutor.destroy_digest(refreshed), original)
            values[name] = old

    def test_discovery_and_checkout_keep_only_source_inside_the_named_root(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            example = root / "my-root"
            example.mkdir()
            (example / "main.tf").write_text('resource "terraform_data" "example" {}')
            (example / "terraform.tfstate").write_text("must not copy state")
            (example / ".terraform").mkdir()
            (example / ".terraform" / "provider").write_text("must not copy provider cache")
            (root / "empty").mkdir()
            (root / "loose.tf").write_text("")
            with patch.dict(os.environ, MGMT_TERRAFORM_CONFIGURATIONS_DIR=str(root)):
                self.assertEqual(list(catalogue()), ["my-root"])
            destination = root / "checkout"
            self.assertEqual(source_digest(example, destination), source_digest(example))
            self.assertEqual(list(destination.iterdir()), [destination / "main.tf"])

    def test_explicit_cloud_or_backend_cannot_replace_the_registered_state(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            for config in ({"backend": {"local": {"path": "elsewhere"}}}, {"cloud": {"organization": "fixture"}}):
                (root / "main.tf.json").write_text(json.dumps({"terraform": config}))
                with self.assertRaisesRegex(ValueError, "registered local state"):
                    source_digest(root, root / "checkout")

    def test_windows_checkout_line_endings_are_validated_without_rewriting_source(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            source = root / "source"
            source.mkdir()
            original = b'locals {\r\n  workspace_test = true\r\n}\r\n'
            (source / "main.tf").write_bytes(original)
            source_digest(source, root / "plan", worktree=True)
            self.assertEqual((root / "plan" / "main.tf").read_bytes(), original)


class History:
    def __init__(self):
        self.runs = {}

    def detail(self, stack_id, run_id):
        return self.runs.get((stack_id, run_id))

    def list(self, stack_id, _limit):
        return [run for (stack, _), run in self.runs.items() if stack == stack_id]

    def record(self, run):
        self.runs[(run.stack_id, run.run_id)] = run


@skipUnless(sys.platform == "linux" and shutil.which("terraform"), "Requires Linux and Terraform")
class ConfigurationRunsTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        default = root / "default"
        runtime = root / "runtime"
        catalog = root / "catalog"
        for path in (default, runtime, catalog):
            path.mkdir()
        self.source = catalog / "custom"
        self.source.mkdir()
        (default / "main.tf").write_text("# An initially empty stack\n")
        (self.source / "main.tf").write_text('resource "terraform_data" "example" { input = "sample" }\n')
        lineage = uuid4()
        self.state = default / "terraform.tfstate"
        self.state.write_text(json.dumps({"version": 4, "terraform_version": "1.17.2", "serial": 0,
                                          "lineage": str(lineage), "outputs": {}, "resources": []}))
        target = TerraformTarget(stack_id="amazon", project="fixture", region="ap-northeast-2", root=default,
                                 lineage=lineage, configuration_sha256=configuration_digest(default))
        self.runner = TerraformExecutor(target, runtime, shutil.which("terraform"))
        self.store = History()
        self.enterContext(patch.dict(os.environ, {"MGMT_TERRAFORM_CONFIGURATIONS_DIR": str(catalog),
                                                "MGMT_DEPLOY_CONSOLE_DIR": str(runtime / "console"),
                                                "MGMT_ANSIBLE_WEB_STACKS": ""}))
        self.enterContext(patch.object(api, "runner_and_store", return_value=(self.runner, self.store)))

    def prepare(self, configuration_id="custom"):
        tasks = BackgroundTasks()
        request = ConfigurationPlanRequest(configuration_id=configuration_id)
        preview = api.prepare_configuration_plan("amazon", request, tasks)
        asyncio.run(tasks())
        return api.configuration_plan("amazon", preview.plan_id)

    def confirm(self, plan_id):
        tasks = BackgroundTasks()
        result = api.confirm_configuration_plan("amazon", plan_id, api.EmptyRequest(), tasks)
        asyncio.run(tasks())
        return self.store.detail("amazon", result.run_id)

    def test_optional_ansible_workspace_does_not_block_terraform_plans(self):
        self.assertEqual(self.confirm(self.prepare().plan_id).status, "succeeded")
        with patch.dict(os.environ, MGMT_ANSIBLE_WEB_STACKS="amazon",
                        MGMT_ANSIBLE_WEB_STATE_DIR=""):
            self.assertEqual(self.prepare().status, "no_changes")
            self.assertTrue(api.execution_status("amazon")["destroy_allowed"])
            tasks = BackgroundTasks()
            preview = api.prepare_destroy("amazon", api.EmptyRequest(), tasks)
            self.assertEqual(preview.status, "planning")
            asyncio.run(tasks())
            self.assertEqual(api.destroy_plan("amazon", preview.plan_id).resources, ["terraform_data.example"])

    def test_unavailable_configured_ansible_workspace_still_blocks_terraform(self):
        missing = self.runner.root / "missing-workspace"
        with patch.dict(os.environ, MGMT_ANSIBLE_WEB_STACKS="amazon",
                        MGMT_ANSIBLE_WEB_STATE_DIR=str(missing)):
            with self.assertRaises(HTTPException) as failure:
                api.prepare_configuration_plan(
                    "amazon", ConfigurationPlanRequest(configuration_id="custom"), BackgroundTasks())
            self.assertEqual(failure.exception.detail["code"], "service_state_unavailable")
            self.assertFalse(api.execution_status("amazon")["destroy_allowed"])

    def test_confirm_destroy_accepts_matching_plan_with_a_new_http_date(self):
        created = self.confirm(self.prepare().plan_id)
        self.assertEqual(created.status, "succeeded")
        real_plan = self.runner.plan
        observed = []

        def with_http_data(*args, **kwargs):
            plan = real_plan(*args, **kwargs)
            resources = plan["prior_state"]["values"]["root_module"]["resources"]
            observed.append(len(observed))
            resources.append({"mode": "data", "type": "http", "values": {
                "response_headers": {"Date": str(observed[-1])},
                "response_body": "192.0.2.1",
            }})
            return plan

        with patch.object(self.runner, "plan", side_effect=with_http_data):
            tasks = BackgroundTasks()
            preview = api.prepare_destroy("amazon", api.EmptyRequest(), tasks)
            asyncio.run(tasks())
            self.assertEqual(api.destroy_plan("amazon", preview.plan_id).resources, ["terraform_data.example"])
            tasks = BackgroundTasks()
            queued = api.confirm_destroy("amazon", preview.plan_id, api.EmptyRequest(), tasks)
            asyncio.run(tasks())

        run = self.store.detail("amazon", queued.run_id)
        self.assertEqual(run.status, "succeeded", run.events[-1].evidence)
        self.assertEqual(observed, [0, 1])
        self.assertEqual(json.loads(self.state.read_text())["resources"], [])

    def test_real_apply_and_destroy_share_state_and_repeat_as_no_ops(self):
        plan = self.prepare()
        self.assertEqual(plan.status, "ready", plan.error)
        self.assertEqual([item.actions for item in plan.changes], [["create"]])
        outcome = self.confirm(plan.plan_id)
        self.assertEqual(outcome.status, "succeeded", outcome.events[-1].evidence)
        saved = self.state.read_bytes()
        self.assertEqual(self.confirm(plan.plan_id).run_id, outcome.run_id)
        self.assertEqual(self.state.read_bytes(), saved)
        self.assertEqual(self.runner.configurations()["active_configuration_id"], "custom")
        self.assertFalse((self.runner.active_configuration_root() / "terraform.tfstate").exists())
        self.assertEqual(self.prepare().status, "no_changes")
        self.assertEqual(self.state.read_bytes(), saved)
        shutil.rmtree(self.source)
        for expected in (["terraform_data.example"], []):
            tasks = BackgroundTasks()
            preview = api.prepare_destroy("amazon", api.EmptyRequest(), tasks)
            asyncio.run(tasks())
            preview = api.destroy_plan("amazon", preview.plan_id)
            self.assertEqual(preview.resources, expected, preview.error)
            if expected:
                tasks = BackgroundTasks()
                queued = api.confirm_destroy("amazon", preview.plan_id, api.EmptyRequest(), tasks)
                asyncio.run(tasks())
                run = self.store.detail("amazon", queued.run_id)
                self.assertEqual(run.status, "succeeded", run.events[-1].evidence)
        self.assertEqual(json.loads(self.state.read_text())["resources"], [])

    def test_folder_edit_rejects_saved_plan_without_applying(self):
        plan = self.prepare()
        self.assertEqual(plan.status, "ready", plan.error)
        (self.source / "main.tf").write_text('resource "terraform_data" "changed" {}\n')
        with self.assertRaises(HTTPException) as failure:
            self.confirm(plan.plan_id)
        self.assertEqual(failure.exception.detail["code"], "stale_plan")
        self.assertEqual(json.loads(self.state.read_text())["resources"], [])

    def test_registered_state_and_inputs_are_used_with_uncommitted_checkout(self):
        registered = self.runner.root / "terraform.tfvars.json"
        registered.write_text('{"payload": "registered"}')
        self.runner.target = self.runner.target.model_copy(
            update={"configuration_sha256": configuration_digest(self.runner.root)})
        checkout = self.source.parent.parent / "checkout"
        worktree = checkout / "amazon"
        worktree.mkdir(parents=True)
        (worktree / "main.tf").write_text('variable "payload" { type = string }\n')
        (worktree / "added.tf").write_text('resource "terraform_data" "new" { input = var.payload }\n')
        (worktree / "terraform.tfvars.json").write_text('{"payload": "checkout"}')
        original = self.state.read_bytes()
        with patch.dict(os.environ, MGMT_TERRAFORM_CONFIGURATIONS_DIR=str(checkout)):
            self.assertEqual(self.runner.configurations()["active_configuration_id"], "worktree")
            invalidated = self.prepare("worktree")
            self.assertEqual(invalidated.status, "ready", invalidated.error)
            (worktree / "added.tf").write_text('resource "terraform_data" "added" { input = var.payload }\n')
            with self.assertRaises(HTTPException) as failure:
                self.confirm(invalidated.plan_id)
            self.assertEqual(failure.exception.detail["code"], "stale_plan")
            plan = self.prepare("worktree")
            self.assertEqual(plan.status, "ready", plan.error)
            self.assertEqual([item.address for item in plan.changes], ["terraform_data.added"])
            self.assertEqual(self.state.read_bytes(), original)
            outcome = self.confirm(plan.plan_id)
            self.assertEqual(outcome.status, "succeeded", outcome.events[-1].evidence)
        state = json.loads(self.state.read_bytes())
        self.assertEqual(state["lineage"], str(self.runner.target.lineage))
        self.assertEqual(state["resources"][0]["instances"][0]["attributes"]["input"]["value"], "registered")
        self.assertFalse((worktree / "terraform.tfstate").exists())

    def test_only_plans_using_the_legacy_archive_require_the_generated_zip(self):
        self.assertEqual(self.runner.approval_artifacts({"variables": {"enable_az_priority": {"value": True}}}), {})
        generated = self.runner.root / ".terraform" / "az-priority.zip"
        generated.parent.mkdir()
        generated.write_bytes(b"fixture archive")
        plan = {"planned_values": {"root_module": {"resources": [{"type": "archive_file", "name": "az_priority"}]}}}
        self.assertIn(".terraform/az-priority.zip", self.runner.approval_artifacts(plan))
