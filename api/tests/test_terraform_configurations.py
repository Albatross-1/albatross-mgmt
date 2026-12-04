import asyncio
import json
import os
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

from fastapi import BackgroundTasks, HTTPException

from app import terraform_api as api
from app.terraform_configurations import ConfigurationPlanRequest, catalogue, snapshot_source, validate_sandbox_root
from app.terraform_execution import TerraformExecutor, TerraformTarget
from tests import start_terraform_sandbox


class ConfigurationFilesTests(TestCase):
    def test_existing_applied_ip_lookup_remains_compatible_without_provider_account_guard(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            previous = root / "variables.tf"
            previous.write_text('provider "aws" {\n'
                                '  allowed_account_ids = var.aws_account_id == null ? null : [var.aws_account_id]\n'
                                '  region = "ap-northeast-2"\n'
                                '}\n')
            file = root / "auto-defaults.tf"
            source = ('data "http" "my_ip" {\n'
                      '  url = "https://checkip.amazonaws.com"\n'
                      '  count = 1\n'
                      '  lifecycle {\n'
                      '    postcondition {\n'
                      '      condition = true\n'
                      '      error_message = "Lookup failed."\n'
                      '    }\n'
                      '  }\n'
                      '}\n')
            file.write_text(source)
            validate_sandbox_root(root)
            self.assertIn("allowed_account_ids", previous.read_text())
            file.write_text(source.replace("checkip.amazonaws.com", "example.invalid"))
            with self.assertRaises(ValueError):
                validate_sandbox_root(root)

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
            snapshot_source(example, destination)
            self.assertEqual(list(destination.iterdir()), [destination / "main.tf"])

    def test_worktree_copies_team_defaults_and_leaves_personal_inputs_out(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            source = root / "source"
            (source / "module").mkdir(parents=True)
            (source / "main.tf").write_text('resource "terraform_data" "example" {}')
            (source / "team.auto.tfvars").write_text('team_defaults = {}\n')
            (source / "terraform.tfvars").write_text('payload = "local"\n')
            (source / "personal.auto.tfvars.json").write_text('{"payload": "local"}')
            (source / "module" / "team.auto.tfvars").write_text('payload = "nested"\n')
            destination = root / "checkout"
            snapshot_source(source, destination, worktree=True)
            self.assertEqual(sorted(path.name for path in destination.iterdir()), ["main.tf", "team.auto.tfvars"])

    def test_explicit_cloud_or_backend_cannot_replace_the_registered_state(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            for config in ({"backend": {"local": {"path": "elsewhere"}}}, {"cloud": {"organization": "fixture"}}):
                (root / "main.tf.json").write_text(json.dumps({"terraform": config}))
                with self.assertRaisesRegex(ValueError, "registered local state"):
                    snapshot_source(root, root / "checkout")

    def test_windows_checkout_line_endings_are_validated_without_rewriting_source(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            source = root / "source"
            source.mkdir()
            original = b'locals {\r\n  workspace_test = true\r\n}\r\n'
            (source / "main.tf").write_bytes(original)
            snapshot_source(source, root / "plan", worktree=True)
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
                                 lineage=lineage)
        self.runner = TerraformExecutor(target, runtime, shutil.which("terraform"))
        self.store = History()
        self.enterContext(patch.dict(os.environ, {"MGMT_TERRAFORM_CONFIGURATIONS_DIR": str(catalog),
                                                "MGMT_DEPLOY_CONSOLE_DIR": str(runtime / "console"),
                                                "MGMT_ANSIBLE_WEB_STACKS": ""}))
        self.enterContext(patch.object(api, "runner_and_store", return_value=(self.runner, self.store)))
        start_terraform_sandbox(self, root)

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

    def destroy(self):
        tasks = BackgroundTasks()
        queued = api.destroy("amazon", tasks)
        asyncio.run(tasks())
        return self.store.detail("amazon", queued.run_id)

    def test_optional_ansible_workspace_does_not_block_terraform(self):
        self.assertEqual(self.confirm(self.prepare().plan_id).status, "succeeded")
        with patch.dict(os.environ, MGMT_ANSIBLE_WEB_STACKS="amazon", MGMT_ANSIBLE_WEB_STATE_DIR=""):
            self.assertEqual(self.prepare().status, "no_changes")
            self.assertTrue(api.execution_status("amazon")["destroy_allowed"])
            self.assertEqual(self.destroy().status, "succeeded")

    def test_unavailable_configured_ansible_workspace_still_blocks_terraform(self):
        missing = self.runner.root / "missing-workspace"
        with patch.dict(os.environ, MGMT_ANSIBLE_WEB_STACKS="amazon",
                        MGMT_ANSIBLE_WEB_STATE_DIR=str(missing)):
            with self.assertRaises(HTTPException) as failure:
                api.prepare_configuration_plan(
                    "amazon", ConfigurationPlanRequest(configuration_id="custom"), BackgroundTasks())
            self.assertEqual(failure.exception.detail["code"], "service_state_unavailable")
            self.assertFalse(api.execution_status("amazon")["destroy_allowed"])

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
        with patch.object(self.runner, "plan", side_effect=AssertionError("destroy needs no web Plan")):
            destroyed = self.destroy()
            self.assertEqual(destroyed.status, "succeeded", destroyed.events[-1].evidence)
            empty = self.destroy()
            self.assertEqual(empty.status, "succeeded", empty.events[-1].evidence)
        self.assertEqual(self.store.detail("amazon", outcome.run_id).status, "succeeded")
        self.assertEqual(json.loads(self.state.read_text())["resources"], [])

    def test_folder_edit_after_plan_preserves_the_reviewed_snapshot(self):
        plan = self.prepare()
        self.assertEqual(plan.status, "ready", plan.error)
        (self.source / "main.tf").write_text('resource "terraform_data" "changed" {}\n')
        with patch.object(self.runner, "plan", side_effect=AssertionError("approval must use the saved Plan")):
            result = self.confirm(plan.plan_id)
        self.assertEqual(result.status, "succeeded", result.events[-1].evidence)
        self.assertEqual(json.loads(self.state.read_text())["resources"][0]["name"], "example")

    def test_registered_state_and_inputs_are_used_with_uncommitted_checkout(self):
        registered = self.runner.root / "terraform.tfvars.json"
        registered.write_text('{"payload": "registered"}')
        (self.runner.root / "team.auto.tfvars").write_text('team_value = "old"\n')
        checkout = self.source.parent.parent / "checkout"
        worktree = checkout / "amazon"
        worktree.mkdir(parents=True)
        (worktree / "main.tf").write_text(
            'variable "payload" { type = string }\nvariable "team_value" { type = string }\n'
        )
        (worktree / "added.tf").write_text('resource "terraform_data" "new" { input = var.payload }\n')
        (worktree / "terraform.tfvars.json").write_text('{"payload": "checkout"}')
        (worktree / "team.auto.tfvars").write_text('team_value = "current"\n')
        original = self.state.read_bytes()
        with patch.dict(os.environ, MGMT_TERRAFORM_CONFIGURATIONS_DIR=str(checkout)):
            self.assertEqual(self.runner.configurations()["active_configuration_id"], "worktree")
            (worktree / "added.tf").write_text(
                'resource "terraform_data" "added" { input = "${var.payload}/${var.team_value}" }\n'
            )
            plan = self.prepare("worktree")
            self.assertEqual(plan.status, "ready", plan.error)
            self.assertEqual([item.address for item in plan.changes], ["terraform_data.added"])
            self.assertEqual(self.state.read_bytes(), original)
            outcome = self.confirm(plan.plan_id)
            self.assertEqual(outcome.status, "succeeded", outcome.events[-1].evidence)
        state = json.loads(self.state.read_bytes())
        self.assertEqual(state["lineage"], str(self.runner.target.lineage))
        self.assertEqual(state["resources"][0]["instances"][0]["attributes"]["input"]["value"], "registered/current")
        self.assertFalse((worktree / "terraform.tfstate").exists())
