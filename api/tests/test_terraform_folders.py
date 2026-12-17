"""HTTP registration and saved plan. Mutating commands never leave the double below."""

import json
import os
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app
from app.stack_state import web_rows
from app.stacks import selected_stack
from app.terraform_configurations import configuration_modes, validate_sandbox_root
from app.terraform_execution import ExecutionError, TerraformExecutor, load_runner
from app.terraform_source_policy import UnsupportedSource
from tests import isolate_management_endpoint, start_terraform_sandbox
from tests.test_terraform_configurations import History

ORIGIN = "http://127.0.0.1:18084"
REGION = "ap-northeast-2"
HEADERS = {"Origin": ORIGIN, "X-Albatross-Terraform": "1", "Sec-Fetch-Site": "same-origin"}


class FolderStackTests(TestCase):
    def setUp(self):
        isolate_management_endpoint(self)
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.catalog = self.root / "catalog"
        self.folder = self.catalog / "example-folder"
        self.folder.mkdir(parents=True)
        (self.folder / "main.tf").write_text(
            'variable "label" { type = string }\nresource "terraform_data" "sample" { input = var.label }\n'
        )
        (self.folder / "team.auto.tfvars").write_text('label = "from-input"\n')
        (self.folder / "terraform.tfstate").write_text("outside state")
        for name, modes in [("other", None), ("team", ["new"]), ("vpc", ["existing"])]:
            path = self.catalog / name
            path.mkdir()
            (path / "main.tf.json").write_text("{}")
            if modes:
                (path / "albatross-stack.json").write_text(json.dumps({"vpc_modes": modes}))
        self.workspace = self.root / "terraform"
        self.workspace.mkdir()
        (self.root / "runtime").mkdir()
        seed = self.root / "seed.json"
        seed.write_text('{"stacks": [], "default_stack_id": null}')
        self.enterContext(patch.dict(os.environ, {
            "PATH": os.environ["PATH"], "HOME": str(self.root), "MGMT_ENV": "prod",
            "MGMT_AUTH_ORIGIN": ORIGIN, "MGMT_TERRAFORM_ORIGIN": ORIGIN,
            "MGMT_TERRAFORM_CONFIGURATIONS_DIR": str(self.catalog),
            "MGMT_WEB_STACKS_FILE": str(self.workspace / "web-stacks.json"),
            "MGMT_STACKS_FILE": str(seed), "MGMT_TERRAFORM_RUN_DIR": str(self.root / "runtime"),
            "MGMT_DB_DSN": "test", "AWS_EC2_METADATA_DISABLED": "true",
        }, clear=True))
        self.enterContext(patch("app.main.vpc_regions", side_effect=AssertionError("no EC2 region lookup")))
        self.enterContext(patch("app.main.stack_vpc", side_effect=AssertionError("no VPC discovery")))
        self.history = History()
        self.enterContext(patch("app.terraform_api.TerraformRunStore", return_value=self.history))
        self.client = TestClient(app, base_url=ORIGIN, headers=HEADERS)
        self.fields = dict(display_name="Dynamo", region=REGION, vpc_mode="terraform",
                           configuration_id=self.folder.name)

    def register(self):
        response = self.client.post("/api/stacks", json=self.fields)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["stack_id"]

    def test_nginx_links_are_scoped_to_the_registered_state(self):
        # 웹 등록 경로는 실행기 설치 여부를 검사한다. 조회 테스트에는 별도 CLI 설치가 필요 없다.
        tools = self.root / "bin"
        tools.mkdir()
        (tools / "terraform").touch(mode=0o700)
        self.enterContext(patch.dict(os.environ, {"PATH": str(tools)}))
        command = self.enterContext(patch.object(TerraformExecutor, "command",
                                                 side_effect=AssertionError("상태 조회에서 Terraform 실행")))
        first, second = self.register(), self.register()
        state_path = self.workspace / first / "terraform.tfstate"
        state = json.loads(state_path.read_text())
        state["resources"] = [{"mode": "managed", "type": "aws_instance", "instances": [
            {"attributes": {"id": "i-11111111"}}, {"attributes": {"id": "i-22222222"}},
        ]}]
        state["outputs"] = {"nginx_https_urls": {"value": {
            "i-11111111": "https://one.example.test", "i-22222222": "https://two.example.test",
            "i-33333333": "https://removed.example.test",
        }}}
        state_path.write_text(json.dumps(state))

        def links(stack):
            response = self.client.get(f"/api/stacks/{stack}/expected-topology")
            self.assertEqual(response.status_code, 200, response.text)
            return {k: v["url"] for k, v in response.json()["nginx_access"].items()}

        self.assertEqual(links(first), {"i-11111111": "https://one.example.test",
                                        "i-22222222": "https://two.example.test"})
        self.assertEqual(links(second), {})
        state["resources"] = []
        state_path.write_text(json.dumps(state))
        self.assertEqual(links(first), {})
        command.assert_not_called()

    def test_unmarked_roots_only_and_isolated_stack_state(self):
        regions = self.client.get("/api/stacks/vpc-regions?terraform_only=true").json()
        self.assertIn(REGION, regions["regions"])
        templates = self.client.get("/api/stacks/templates").json()["configurations"]
        self.assertEqual({t["id"]: t["vpc_modes"] for t in templates}, {
            "example-folder": ["terraform"], "other": ["terraform"], "team": ["new"], "vpc": ["existing"],
        })
        for invalid in ({"vpc_id": "vpc-01234567"}, {"configuration_id": "team"},
                        {"configuration_id": "vpc"}, {"configuration_id": "../other"}, {"configuration_id": None}):
            self.assertIn(self.client.post("/api/stacks", json=self.fields | invalid).status_code, (409, 422))
        first, second = self.register(), self.register()
        self.assertNotEqual(first, second)
        self.assertNotEqual(selected_stack(first).terraform_lineage, selected_stack(second).terraform_lineage)
        for item in self.client.get("/api/stacks").json()["stacks"]:
            self.assertEqual((item["vpc_mode"], item["vpc_status"]), ("terraform", "not_checked"))
            self.assertIsNone(item["vpc_id"])
        self.assertEqual(web_rows(self.root), [])
        self.assertEqual((self.folder / "terraform.tfstate").read_text(), "outside state")
        self.assertEqual(configuration_modes(self.folder), ["terraform"])

    @skipUnless(sys.platform == "linux" and shutil.which("terraform"), "Linux and Terraform required")
    def test_unsupported_backend_and_provisioner_stop_before_init(self):
        stack = self.register()
        plans = "/api/stacks/" + stack + "/terraform/configuration-plans"
        self.enterContext(patch.object(TerraformExecutor, "command", side_effect=AssertionError))
        for content, error in (
            ('terraform { backend "s3" {} }', "external_backend_unsupported"),
            ('resource "null_resource" "x" { provisioner "local-exec" { command = "false" } }',
             "folder_source_unsupported"),
        ):
            with self.subTest(error=error):
                (self.folder / "main.tf").write_text(content)
                queued = self.client.post(plans, json={"configuration_id": self.folder.name})
                url = plans + "/" + queued.json()["plan_id"]
                result = self.client.get(url).json()
                self.assertEqual((result["status"], result["error"]), ("failed", error))
                self.assertEqual(self.client.post(url + "/confirm", json={}).status_code, 409)
        self.assertFalse(self.history.runs)

    @skipUnless(sys.platform == "linux" and shutil.which("terraform"), "Linux and Terraform required")
    def test_only_the_resolved_aws_provider_needs_credentials(self):
        runner = load_runner(selected_stack(self.register()))
        lock = self.root / ".terraform.lock.hcl"
        self.assertFalse(runner.requires_aws(self.root))
        lock.write_text('# provider "registry.terraform.io/hashicorp/aws" {}\n'
                        'provider "registry.terraform.io/hashicorp/random" {}\n')
        self.assertFalse(runner.requires_aws(self.root))
        lock.write_text('provider "registry.terraform.io/hashicorp/aws" {\n  version = "6.0.0"\n}\n')
        self.assertTrue(runner.requires_aws(self.root))

    def test_folder_providers_and_script_boundary(self):
        source = self.folder / "main.tf"
        source.write_text('resource "random_id" "suffix" { byte_length = 4 }\n'
                          'resource "local_file" "test" { filename = "${path.module}/lecture-key.pem" }\n'
                          'data "aws_vpc" "test" { default = true }')
        validate_sandbox_root(self.folder, terraform_only=True)
        with self.assertRaises(UnsupportedSource):
            validate_sandbox_root(self.folder)
        for text in ('resource "local_file" "bad" { filename = "/state/terraform.tfstate" }',
                     'resource "local_file" "bad" { filename = "../bad.txt" }',
                     'resource "null_resource" "x" { provisioner "local-exec" { command = "false" } }',
                     'module "x" { source = "../other" }', 'data "external" "cmd" {}',
                     'terraform { required_providers { aws = { source = "other/aws" } } }'):
            source.write_text(text)
            with self.subTest(text=text), self.assertRaises(UnsupportedSource):
                validate_sandbox_root(self.folder, terraform_only=True)

    @skipUnless(sys.platform == "linux" and shutil.which("terraform"), "Linux and Terraform required")
    def test_web_plan_then_mocked_confirm_and_destroy(self):
        start_terraform_sandbox(self, self.root)
        self.enterContext(patch.object(TerraformExecutor, "aws_session", side_effect=AssertionError("AWS not needed")))
        stack = self.register()
        runner = load_runner(selected_stack(stack))
        self.assertEqual(runner.scope_variables(), ())
        runner.inspect_plan({"resource_changes": [{"mode": "managed", "type": "aws_vpc",
                            "change": {"after": {}, "actions": ["create"]}}]})
        with self.assertRaisesRegex(ExecutionError, "folder_region_mismatch"):
            runner.inspect_plan({"resource_changes": [{"mode": "managed", "type": "aws_vpc",
                                "change": {"after": {"region": "us-west-2"}, "actions": ["create"]}}]})
        route = "/api/stacks/" + stack + "/terraform/"
        status = self.client.get(route + "execution").json()
        self.assertTrue(status["enabled"], status)
        self.assertFalse(status["preserves_database_backup"])
        choices = self.client.get(route + "configurations").json()["configurations"]
        self.assertEqual([item["id"] for item in choices], [self.folder.name])
        self.assertEqual(self.client.get(route + "source").json()["configuration_id"], self.folder.name)
        self.assertEqual(self.client.get(route + "source?configuration_id=other").status_code, 404)
        plans = route + "configuration-plans"
        for name in ("other", "team", "worktree", "default"):
            self.assertEqual(self.client.post(plans, json={"configuration_id": name}).status_code, 404)
        self.assertEqual(self.client.post(route + "apply", json={"request_id": str(uuid4())}).status_code, 409)
        state_path = self.workspace / stack / "terraform.tfstate"
        before = state_path.read_bytes()
        original = TerraformExecutor.command
        operations = []

        def command(executor, lock, operation, *args, **kwargs):
            operations.append(operation)
            if operation not in {"apply", "destroy"}:
                self.assertIn(operation, {"init", "plan", "show"})
                self.assertFalse(any(arg.startswith("-var=") for arg in args))
                return original(executor, lock, operation, *args, **kwargs)
            # This is the only code allowed to write the disposable state.
            self.assertFalse(any(arg.startswith("-var=") for arg in args))
            self.assertEqual((kwargs["configuration"] / "team.auto.tfvars").read_text(), 'label = "from-input"\n')
            state = json.loads(state_path.read_bytes())
            state["serial"] += 1
            state["resources"] = [] if operation == "destroy" else [
                {"mode": "managed", "type": "terraform_data", "name": "sample", "instances": [{}]},
            ]
            state_path.write_text(json.dumps(state))
            return b""

        self.enterContext(patch.object(TerraformExecutor, "command", command))
        self.enterContext(patch.object(TerraformExecutor, "find_retained_backup", side_effect=AssertionError))
        self.enterContext(patch("app.terraform_telegram.planned_generation", side_effect=AssertionError))
        self.enterContext(patch("app.terraform_destroy_backup.prepare_destroy", side_effect=AssertionError))
        self.enterContext(patch("app.service_lifecycle.service_store", side_effect=AssertionError))
        (self.folder / "outputs.tf").write_text('output "sample" {\n  value = var.label\n  sensitive = true\n}\n')
        response = self.client.post(plans, json={"configuration_id": self.folder.name})
        self.assertEqual(response.status_code, 202, response.text)
        url = plans + "/" + response.json()["plan_id"]
        preview = self.client.get(url).json()
        self.assertEqual(preview["status"], "ready", preview)
        self.assertEqual(preview["output_change_count"], 1)
        self.assertNotIn("from-input", str(preview))
        self.assertEqual(preview["changes"], [{"address": "terraform_data.sample", "actions": ["create"]}])
        self.assertEqual(operations, ["init", "plan", "show"])
        self.assertEqual(state_path.read_bytes(), before)
        self.assertFalse(self.history.runs)
        other_url = url.replace(stack, self.register())
        self.assertEqual(self.client.post(other_url + "/confirm", json={}).status_code, 404)
        self.assertFalse(self.history.runs)
        self.folder.rename(self.catalog / "moved")
        for endpoint in (url + "/confirm", url + "/confirm", route + "destroy"):
            run = self.client.post(endpoint, json={})
            self.assertEqual(run.status_code, 202, run.text)
            self.assertEqual(list(self.history.runs.values())[-1].status, "succeeded")
        self.assertEqual(operations[3:], ["apply", "destroy"])
        self.assertEqual(len(self.history.runs), 2)
        empty = self.client.post(route + "destroy", json={})
        self.assertEqual(empty.status_code, 202)
        self.assertEqual(list(self.history.runs.values())[-1].status, "succeeded")
        self.assertEqual(operations[3:], ["apply", "destroy"])
