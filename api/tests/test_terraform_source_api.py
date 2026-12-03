import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app
from app.terraform_execution import ExecutionError, write_runtime_json
from app.terraform_source_api import SourceFile, WorkerResult, preview_lock, read_source, remote_files
from tests import isolate_management_endpoint


@skipUnless(sys.platform == "linux", "Requires Linux source files and locks")
class TerraformSourceAPITests(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.runners = {}
        for stack in ("amazon", "ubuntu"):
            root = self.directory / stack
            runtime = self.directory / "runtime" / stack
            root.mkdir()
            runtime.mkdir(parents=True)
            self.runners[stack] = SimpleNamespace(root=root, runtime=runtime, target=SimpleNamespace(
                stack_id=stack, lineage=uuid4(), source_git_ref=None,
            ))
            (root / "main.tf").write_bytes(b"# Preserve CRLF\r\n")
            (root / "variables.tf.json").write_text('{"variable": {"name": {}}}')
            for name in ("terraform.tfstate", "prod.auto.tfvars.json", "private.key", ".terraform.lock.hcl"):
                (root / name).write_text("hidden")
        self.origin = "http://127.0.0.1:8080"
        self.headers = {"Origin": self.origin, "X-Albatross-Terraform": "1"}
        self.client = TestClient(app, base_url=self.origin)
        self.enterContext(patch.dict(os.environ, {
            "MGMT_ENV": "prod", "MGMT_TERRAFORM_ORIGIN": self.origin,
            "MGMT_TERRAFORM_SOURCE_SOCKET": str(self.directory / "preview.sock"),
        }))
        self.enterContext(patch("app.terraform_source_api.source_runner", side_effect=self.runners.__getitem__))

    def source(self, stack="amazon"):
        return f"/api/stacks/{stack}/terraform/source"

    def test_requires_console_authentication(self):
        self.assertEqual(self.client.get(self.source()).status_code, 401)

    def test_source_keeps_exact_text_and_refuses_symlinks(self):
        isolate_management_endpoint(self)
        response = self.client.get(self.source())
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.json()["files"], [
            {"path": "main.tf", "content": "# Preserve CRLF\r\n", "editable": True},
            {"path": "variables.tf.json", "content": '{"variable": {"name": {}}}', "editable": True},
        ])
        self.assertNotEqual(response.json()["revision"], self.client.get(self.source("ubuntu")).json()["revision"])
        root = self.runners["amazon"].root
        (root / "unsafe.tf").symlink_to(root / "private.key")
        response = self.client.get(self.source()).json()
        self.assertEqual((response["status"], response["files"]), ("unavailable", []))

    def test_tree_reveals_nested_regular_files_and_keeps_root_revision(self):
        isolate_management_endpoint(self)
        root = self.runners["amazon"].root
        revision = self.client.get(self.source()).json()["revision"]
        (root / "modules" / "web").mkdir(parents=True)
        (root / "modules" / "web" / "main.tf.json").write_text("{}")
        (root / "modules" / "variables.tf").write_bytes(b"# module\r\n")
        (root / "modules" / "secret.auto.tfvars").write_text("hidden")
        (root / "modules" / "unsafe.tf").symlink_to(root / "private.key")
        (root / "linked").symlink_to(self.runners["ubuntu"].root, target_is_directory=True)
        (root / ".terraform").mkdir()
        (root / ".terraform" / "download.tf").write_text("hidden")
        source = self.client.get(self.source()).json()
        self.assertEqual(source["revision"], revision)
        self.assertEqual(source["files"][1:3], [
            {"path": "modules/variables.tf", "content": "# module\r\n", "editable": False},
            {"path": "modules/web/main.tf.json", "content": "{}", "editable": False},
        ])
        self.assertEqual(len(source["files"]), 4)
        (root / "main.tf").unlink()
        (root / "variables.tf.json").unlink()
        nested = self.client.get(self.source()).json()
        self.assertEqual(nested["status"], "ready")
        self.assertEqual(nested["files"], source["files"][1:3])
        self.assertIsNone(nested["revision"])
        self.assertFalse(nested["preview_enabled"])

    def test_remote_tree_reads_regular_nested_blobs_and_skips_hidden_paths(self):
        def git_response(_directory, *command):
            match command[0]:
                case "ls-remote":
                    return b"ref-hash\trefs/heads/main\n"
                case "rev-parse":
                    return b"ref-hash\n"
                case "ls-tree":
                    self.assertIn("-r", command)
                    self.assertEqual(command[-2:], ("--", "terraform/amazon/"))
                    rows = [
                        b"100644 blob root  2\tterraform/amazon/main.tf",
                        b"100644 blob module  2\tterraform/amazon/modules/db/main.tf.json",
                        b"120000 blob link  10\tterraform/amazon/modules/symlink.tf",
                        b"160000 commit submodule -\tterraform/amazon/modules/child.tf",
                        b"100644 blob secret  2\tterraform/amazon/.terraform/provider.tf",
                        b"100644 blob other  2\tterraform/ubuntu/main.tf",
                    ]
                    return b"\0".join(rows) + b"\0"
                case "cat-file":
                    self.assertIn(command[-1], ("root", "module"))
                    return b"{}"
                case _:
                    return b""

        with patch("app.terraform_source_api.git_operation", side_effect=git_response):
            files, error = remote_files("refs/heads/main", "amazon")
        self.assertIsNone(error)
        self.assertEqual([(item.path, item.editable) for item in files], [
            ("main.tf", True), ("modules/db/main.tf.json", False),
        ])

    def test_git_fallback_only_for_empty_root(self):
        runner = self.runners["amazon"]
        runner.target.source_git_ref = "refs/heads/main"
        with patch("app.terraform_source_api.remote_files", return_value=([SourceFile(path="remote.tf", content="")], None)) as remote:
            self.assertEqual(read_source(runner).files[0].path, "main.tf")
            remote.assert_not_called()
            (runner.root / "main.tf").unlink()
            (runner.root / "variables.tf.json").unlink()
            self.assertEqual(read_source(runner).files[0].path, "remote.tf")
            remote.assert_called_once_with("refs/heads/main", "amazon")

    def test_plan_hands_off_edits_and_preserves_originals_and_stack_scope(self):
        isolate_management_endpoint(self)
        route = self.source() + "/plans"
        root = self.runners["amazon"].root
        (root / "modules").mkdir()
        (root / "modules" / "main.tf").write_text("# Read-only")
        revision = self.client.get(self.source()).json()["revision"]
        edited = {"path": "main.tf", "content": "# Draft"}
        body = {"revision": revision, "files": [edited]}
        self.assertEqual(self.client.post(route, json=body).status_code, 403)
        with patch("app.terraform_source_api.preview_result", return_value=WorkerResult(status="ready", stdout="native output")) as worker:
            response = self.client.post(route, json=body, headers=self.headers)
            self.assertEqual(response.status_code, 202, response.text)
            worker.assert_called_once_with(os.environ["MGMT_TERRAFORM_SOURCE_SOCKET"], "amazon", [
                edited, {"path": "variables.tf.json", "content": '{"variable": {"name": {}}}'},
            ])
            body["files"] = [{"path": "modules/main.tf", "content": "# Draft"}]
            self.assertEqual(self.client.post(route, json=body, headers=self.headers).status_code, 422)
            worker.assert_called_once()
        plan_id = response.json()["plan_id"]
        self.assertEqual(self.client.get(f"{route}/{plan_id}").json()["stdout"], "native output")
        self.assertEqual(self.client.get(f"{self.source('ubuntu')}/plans/{plan_id}").status_code, 404)
        self.assertEqual((self.runners["amazon"].root / "main.tf").read_bytes(), b"# Preserve CRLF\r\n")
        body["files"][0]["path"] = "unknown.tf"
        self.assertEqual(self.client.post(route, json=body, headers=self.headers).status_code, 422)
        body["revision"] = "a" * 64
        self.assertEqual(self.client.post(route, json=body, headers=self.headers).json()["detail"]["code"], "source_revision_conflict")

    def test_selected_configuration_scopes_source_revision_and_preview(self):
        isolate_management_endpoint(self)
        runner = self.runners["amazon"]
        custom = self.directory / "custom"
        custom.mkdir()
        (custom / "servers.tf").write_text("# Selected configuration")
        (custom / "terraform.tfvars").write_text("hidden")

        def resolve(configuration_id):
            if configuration_id == "default":
                return None
            if configuration_id in ("custom", "worktree"):
                return custom
            raise ExecutionError("configuration_not_found")

        runner.resolve_configuration = resolve
        response = self.client.get(self.source(), params={"configuration_id": "custom"}).json()
        self.assertEqual(response["configuration_id"], "custom")
        self.assertEqual([entry["path"] for entry in response["files"]], ["servers.tf"])
        other = self.client.get(self.source(), params={"configuration_id": "worktree"}).json()
        self.assertNotEqual(response["revision"], other["revision"])
        default = self.client.get(self.source(), params={"configuration_id": "default"}).json()
        self.assertEqual(default["files"][0]["path"], "main.tf")
        self.assertEqual(self.client.get(self.source(), params={"configuration_id": "unknown"}).status_code, 404)
        self.assertEqual(self.client.get(self.source(), params={"configuration_id": "../ubuntu"}).status_code, 422)

        route = self.source() + "/plans"
        body = {"configuration_id": "worktree", "revision": response["revision"], "files": []}
        self.assertEqual(self.client.post(route, json=body, headers=self.headers).status_code, 409)
        body["configuration_id"] = "custom"
        with patch("app.terraform_source_api.preview_result", return_value=WorkerResult(status="ready")) as worker:
            plan = self.client.post(route, json=body, headers=self.headers)
            self.assertEqual(plan.status_code, 202, plan.text)
            self.assertEqual(plan.json()["configuration_id"], "custom")
            worker.assert_called_once_with(os.environ["MGMT_TERRAFORM_SOURCE_SOCKET"], "amazon", [
                {"path": "servers.tf", "content": "# Selected configuration"},
            ])

        result = f"{route}/{plan.json()['plan_id']}"
        self.assertEqual(self.client.get(result, params={"configuration_id": "custom"}).json()["configuration_id"], "custom")
        self.assertEqual(self.client.get(result, params={"configuration_id": "worktree"}).status_code, 404)
        self.assertEqual(self.client.get(result).status_code, 404)

    def test_busy_expired_and_interrupted_are_distinct(self):
        isolate_management_endpoint(self)
        runner = self.runners["amazon"]
        payload = {"revision": read_source(runner).revision, "files": []}
        route = self.source() + "/plans"
        with preview_lock(runner.runtime.parent / "source-worker.lock"):
            self.assertEqual(self.client.post(route, json=payload, headers=self.headers).status_code, 409)
        plan_id = str(uuid4())
        path = runner.runtime / "source-preview.json"
        write_runtime_json(path, {"plan_id": plan_id, "status": "planning", "expires_at": (datetime.now(UTC) + timedelta(minutes=1)).isoformat()})
        self.assertEqual(self.client.get(f"{route}/{plan_id}").json()["error"], "source_plan_interrupted")
        write_runtime_json(path, {"plan_id": plan_id, "status": "ready", "expires_at": datetime.now(UTC).isoformat()})
        self.assertEqual(self.client.get(f"{route}/{plan_id}").status_code, 410)
