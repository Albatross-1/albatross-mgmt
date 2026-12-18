import json
import os
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch
from uuid import uuid4

from botocore.exceptions import ClientError
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.deployments.context import DeploymentUnavailable
from app.main import app
from app.stack_removal_s3 import Backup
from app.terraform_configurations import APPROVAL
from app.stack_registration import StackCreate, register_stack
from app.terraform_execution import load_runner
from app.terraform.contracts import ExecutionError
from app.terraform.persistent_plan import backups_enabled, state_bucket
from app.terraform.persistent_state import BUCKET, RESOURCES, inspect_changes
from tests import isolate_management_endpoint

ORIGIN = "http://127.0.0.1:8080"
BUCKET_NAME = "albatross-db-123456789012-stack-abcd-abcdef0123"


class StackRemovalTests(TestCase):
    def setUp(self):
        isolate_management_endpoint(self)
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.registry = self.base / "web-stacks.json"
        runs = self.base / "runs"
        runs.mkdir()
        self.enterContext(patch.dict(os.environ, {
            "HOME": str(self.base), "MGMT_ENV": "prod", "MGMT_AUTH_ORIGIN": ORIGIN,
            "MGMT_WEB_STACKS_FILE": str(self.registry), "MGMT_TERRAFORM_RUN_DIR": str(runs),
            "MGMT_DB_DSN": "unused", "MGMT_ANSIBLE_WEB_STATE_DIR": "",
        }, clear=True))
        self.enterContext(patch("app.terraform_execution.shutil.which", return_value="/bin/terraform"))
        self.store = self.enterContext(patch("app.stack_removal.TerraformRunStore")).return_value
        self.store.list.return_value = []
        self.store.retained_backup_buckets.return_value = []
        self.store.connect.return_value.__enter__.return_value.execute.return_value.fetchone.return_value = None
        self.enterContext(patch("app.service_lifecycle.demo_active", return_value=False))
        self.client = TestClient(app, base_url=ORIGIN)
        self.stack = register_stack(StackCreate(display_name="첫 스택", region="ap-northeast-2"))
        self.other = register_stack(StackCreate(display_name="다른 스택", region="ap-northeast-2"))
        self.sid = self.stack.stack_id
        self.url = "/api/stacks/" + self.sid + "/deletion"
        self.root = self.base / self.sid
        self.state = self.root / "terraform.tfstate"

    def scope(self, mode="new"):
        registry = json.loads(self.registry.read_bytes())
        registry["stacks"][0].update(vpc_mode=mode, configuration_id="fixture")
        self.registry.write_text(json.dumps(registry))
        self.run = SimpleNamespace(stack_id=self.sid, run_id=uuid4(), source="dashboard",
                                   status="succeeded", finished_at=datetime.now(UTC),
                                   events=[SimpleNamespace(source="dashboard", step="destroy", status="succeeded")])
        self.store.list.return_value = [self.run]
        self.store.detail.return_value = self.run

    def preview(self):
        result = self.client.get(self.url)
        self.assertEqual(result.status_code, 200, result.text)
        data = result.json()
        return {"stack_id": self.sid, "fingerprint": data["fingerprint"],
                "bucket": data["backup"]["bucket"] if data["backup"] else None}

    def send(self, body, path="", origin=ORIGIN):
        return self.client.post(self.url + path, json=body, headers={"Origin": origin})

    def test_only_unused_registration_and_its_files_removed(self):
        sibling = self.base / self.other.stack_id / "terraform.tfstate"
        before = sibling.read_bytes()
        body = dict(self.preview(), permanent=True)
        self.assertEqual(self.send(body, origin="http://other.test").status_code, 403)
        self.assertEqual(self.send(dict(body, permanent=False)).status_code, 409)
        self.assertEqual(self.send(dict(body, stack_id=self.other.stack_id)).status_code, 409)
        self.assertEqual(self.send(dict(body, bucket="unknown")).status_code, 409)
        self.assertTrue(self.state.exists())
        self.assertEqual(self.send(body).status_code, 200)
        self.assertFalse(self.root.exists())
        self.assertEqual(sibling.read_bytes(), before)
        self.assertEqual([s["stack_id"] for s in json.loads(self.registry.read_bytes())["stacks"]], [self.other.stack_id])
        self.assertEqual(self.send(body).status_code, 409)

    def test_generic_after_destroy_never_calls_backup(self):
        self.scope("terraform")
        with patch("app.stack_removal.inspect_backup") as lookup:
            self.assertEqual(self.send(dict(self.preview(), permanent=True)).status_code, 200)
            lookup.assert_not_called()
            self.store.retained_backup_buckets.assert_not_called()

    def test_state_lock_and_changed_preview_are_protected(self):
        with load_runner(self.stack, allow_pending=True).reserve():
            self.assertEqual(self.client.get(self.url).status_code, 409)
        body = self.preview()
        self.state.write_text(self.state.read_text() + "\n")
        self.assertEqual(self.send(dict(body, permanent=True)).status_code, 409)
        data = json.loads(self.state.read_bytes())
        data["resources"] = [{"type": "aws_instance"}]
        self.state.write_text(json.dumps(data))
        self.assertEqual(self.client.get(self.url).status_code, 409)
        self.assertTrue(self.state.exists())

    def test_ambiguous_or_active_cannot_remove(self):
        self.scope()
        self.run.status = "running"
        self.assertEqual(self.client.get(self.url).status_code, 409)
        self.run.status = "succeeded"
        self.store.retained_backup_buckets.return_value = ["bucket1", "bucket2"]
        self.assertEqual(self.client.get(self.url).status_code, 409)
        self.assertTrue(self.state.exists())

    def test_link_or_unrelated_file_in_state_root_is_not_deleted(self):
        (self.root / "terraform.tfstate.backup").symlink_to(self.base / self.other.stack_id / "terraform.tfstate")
        self.assertEqual(self.client.get(self.url).status_code, 409)
        self.assertTrue(self.state.exists())

    def test_failed_registry_write_rolls_back_directories(self):
        body = dict(self.preview(), permanent=True)
        with patch("app.stack_removal.write_runtime_json", side_effect=OSError):
            self.assertEqual(self.send(body).status_code, 503)
        self.assertTrue(self.state.exists())
        self.preview()

    def test_split_plan_and_approval_order(self):
        catalog = self.base / "examples"
        source = catalog / "private"
        shared = catalog / "persistent" / "database-backup"
        shared.mkdir(parents=True)
        for name in ("main.tf", ".terraform.lock.hcl"):
            shutil.copyfile(Path(__file__).resolve().parents[2] / "terraform/persistent/database-backup" / name,
                            shared / name)
        with (shared / "main.tf").open("a") as output:
            output.write("\n# 수정된 마운트 원본\n")
        source.mkdir(parents=True)
        (source / "database-backup.tf").write_text(
            'variable "enable_db_backups" {default=true}\n'
            'variable "albatross_retained_db_backup_bucket" {default=null}\n')
        (source / "team.auto.tfvars").write_text('team_defaults = {db_backup_bucket_prefix="albatross-db"}')
        (source / "albatross-stack.json").write_text('{"vpc_modes":["new"],"persistent":"database-backup"}')
        os.environ["MGMT_TERRAFORM_CONFIGURATIONS_DIR"] = str(catalog)
        runner = load_runner(self.stack, allow_pending=True).for_first_folder("private")
        self.enterContext(patch.object(runner, "plan_console", return_value=None))
        self.enterContext(patch.object(runner, "prepare_isolated_root"))
        self.enterContext(patch.object(runner, "update", side_effect=lambda store, run, *args: run))
        self.enterContext(patch("app.terraform.persistent_plan.account_id", return_value="123456789012"))
        init = self.enterContext(patch("app.terraform.persistent_plan.PersistentState.run"))
        backup_plan = self.enterContext(patch("app.terraform.persistent_plan.PersistentState.plan",
                return_value=("a"*64, [(address, "create") for address in sorted(RESOURCES)])))
        order = []

        def infrastructure_plan(lock, path, console, **kwargs):
            path.touch()
            selected = kwargs["retained_backup_bucket"]
            return {"applyable": True, "resource_changes": [],
                    "planned_values": {"outputs": {"retained_database_backup_bucket": {"value": selected}}}}

        def create(persistent, kind, digest):
            self.assertEqual((kind, digest), ("create", "a"*64))
            order.append("backup")
            self.assertEqual((persistent.folder / "main.tf").read_bytes(), (shared / "main.tf").read_bytes())
            persistent.state.write_text(json.dumps({"outputs": {"bucket_name": {"value": persistent.bucket}}}))

        self.enterContext(patch.object(runner, "plan", side_effect=infrastructure_plan))
        self.enterContext(patch("app.terraform.persistent_plan.PersistentState.apply", new=create))
        self.enterContext(patch.object(runner, "command", side_effect=lambda *args, **kwargs: order.append("vpc")))
        request = runner.open_configuration_draft("private", uuid4())
        runner.prepare_configuration_plan(runner.reserve(), request, self.store)
        saved = runner.stored_configuration_plan()
        self.assertEqual(saved.preview.status, "ready", saved.preview.error)
        self.assertEqual(len(saved.preview.changes), 5)
        self.assertEqual(order, [])
        self.assertTrue(saved.preview.persistent_bucket.startswith("albatross-db-123456789012-"))
        init.assert_called_once_with("init", "-input=false", "-no-color", "-backend=false", "-lockfile=readonly")
        backup_plan.assert_called_once_with("create")
        run = SimpleNamespace(run_id=saved.preview.plan_id)
        with runner.reserve() as lock:
            runner.apply_plan(lock, self.store, run, APPROVAL, runner.verified_state(), self.base / "plan", None)
        self.assertEqual(order, ["backup", "vpc"])
        self.assertEqual(runner.applied_configuration().retained_backup_bucket, saved.preview.persistent_bucket)

    def test_separate_state_persists_even_if_backup_is_switched_off(self):
        self.scope()
        runner = load_runner(self.stack, allow_pending=True)
        self.assertIsNone(state_bucket(runner))
        persistent = runner.runtime / "persistent"
        persistent.mkdir(parents=True)
        bucket = f"albatross-db-123456789012-{self.sid[:10]}-123456abcdef"
        inputs = persistent / "terraform.tfvars.json"
        params = {"account": "123456789012", "bucket_name": bucket, "region": self.stack.region, "project": self.sid}
        inputs.write_text(json.dumps(params))
        (persistent / "terraform.tfstate").write_text(json.dumps({
            "version": 4, "lineage": str(uuid4()), "resources": [{
                "mode": "managed", "type": "aws_s3_bucket", "name": "database",
                "instances": [{"attributes": {"bucket": bucket}}]
            }]
        }))
        self.assertEqual(state_bucket(runner), bucket)
        inputs.write_text(json.dumps(dict(params, project=self.other.stack_id)))
        with self.assertRaises(ExecutionError):
            state_bucket(runner)

    def test_other_stack_persistent_reference_blocks_removal(self):
        self.scope()
        self.run.events.insert(1, SimpleNamespace(source="dashboard", step="retain_backup", status="succeeded",
                                                  evidence="backup_bucket_retained", aws_id=BUCKET_NAME))
        self.store.retained_backup_buckets.return_value = [BUCKET_NAME]
        other = load_runner(self.other, allow_pending=True)
        path = other.runtime / "persistent"
        path.mkdir(parents=True)
        (path / "terraform.tfvars.json").write_text(json.dumps({"bucket_name": BUCKET_NAME}))
        with patch("app.stack_removal.inspect_backup") as inspect:
            self.assertEqual(self.client.get(self.url).status_code, 409)
            inspect.assert_not_called()

    def test_backup_enabled_follows_terraform_file_precedence(self):
        (self.base / "database-backup.tf").write_text('variable "enable_db_backups" {default=false}')
        self.assertFalse(backups_enabled(self.base))
        (self.base / "terraform.tfvars").write_text('enable_db_backups = true')
        self.assertTrue(backups_enabled(self.base))
        (self.base / "z.auto.tfvars.json").write_text('{"enable_db_backups":false}')
        self.assertFalse(backups_enabled(self.base))

    def test_unchanged_bucket_needs_approved_review_and_unchanged_versions(self):
        self.scope()
        self.run.events.insert(1, SimpleNamespace(source="dashboard", step="retain_backup", status="succeeded",
                                               evidence="backup_bucket_retained", aws_id=BUCKET_NAME))
        self.run.events.append(self.run.events[0])
        self.store.retained_backup_buckets.return_value = [BUCKET_NAME]
        with patch("app.stack_removal.inspect_backup") as inspect:
            backup = inspect.return_value
            backup.missing = False
            backup.summary.return_value = {"bucket": BUCKET_NAME}
            backup.digest.return_value = "first"
            backup.prepare_destroy.return_value = {"digest": "e"*64}
            body = self.preview()
            self.assertEqual(self.send(body, "/plan").status_code, 200)
            backup.digest.return_value = "second"
            self.assertEqual(self.send(dict(body, permanent=True, plan="e"*64)).status_code, 409)
            self.assertTrue(self.state.exists())
            backup.destroy.assert_not_called()

    def test_only_recent_apply_waits_for_worker(self):
        self.scope()
        self.run.events[0].step = "apply"
        path = "/api/stacks/" + self.sid + "/ansible/deployments"
        with patch("app.ansible_api.deployment_context", side_effect=DeploymentUnavailable("worker_unregistered")), \
                patch("app.ansible_api.TerraformRunStore", return_value=self.store):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["lifecycle"]["code"], "worker_registering")
            self.assertFalse(response.json()["lifecycle"]["can_start"])
            self.run.events[0].step = "destroy"
            self.assertEqual(self.client.get(path).status_code, 503)
            self.run.events[0].step = "apply"
            self.run.finished_at -= timedelta(minutes=3)
            self.assertEqual(self.client.get(path).status_code, 503)


class BackupPlanTests(TestCase):
    def setUp(self):
        self.changes = []
        self.plan = {"complete": True, "resource_changes": self.changes}
        for address in sorted(RESOURCES):
            self.changes.append({"address": address, "provider_name": "registry.terraform.io/hashicorp/aws",
                                 "change": {"actions": ["delete"], "before": {"bucket": BUCKET_NAME,
                                            "force_destroy": address == BUCKET}, "after": None}})

    def test_destroy_only_named_bucket_and_settings(self):
        self.assertEqual(len(inspect_changes(self.plan, BUCKET_NAME, destroy=True)), 5)
        with self.assertRaises(ExecutionError):
            inspect_changes(self.plan, "other", destroy=True)
        self.changes.append(dict(self.changes[0], address="aws_vpc.forbidden"))
        with self.assertRaises(ExecutionError):
            inspect_changes(self.plan, BUCKET_NAME, destroy=True)

    def test_import_cannot_change_remote_settings(self):
        for row in self.changes:
            c = row["change"]
            c.update(actions=["no-op"], importing={"id": BUCKET_NAME}, after=c["before"].copy())
        self.assertEqual(len(inspect_changes(self.plan, BUCKET_NAME, importing=True)), 5)
        self.changes[0]["change"]["actions"] = ["update"]
        self.changes[0]["change"]["after"]["tags"] = {"Project": "other"}
        with self.assertRaises(ExecutionError):
            inspect_changes(self.plan, BUCKET_NAME, importing=True)

    def test_head_after_destroy_waits_without_sending_another_mutation(self):
        s3 = MagicMock()
        backup = Backup(s3, {"account": "123456789012", "bucket": BUCKET_NAME}, None, [])
        not_found = ClientError({"Error": {"Code": "404"}, "ResponseMetadata": {"HTTPStatusCode": 404}},
                                "HeadBucket")
        s3.head_bucket.side_effect = [{}, {}, not_found]
        with patch("app.stack_removal_s3.sleep") as sleep:
            backup.wait_for_absence()
            self.assertEqual(sleep.call_count, 2)
        self.assertEqual([call[0] for call in s3.method_calls], ["head_bucket"]*3)

    def test_still_visible_bucket_preserves_registration(self):
        s3 = MagicMock()
        backup = Backup(s3, {"account": "123456789012", "bucket": BUCKET_NAME}, None, [])
        with patch("app.stack_removal_s3.sleep"), self.assertRaises(HTTPException) as caught:
            backup.wait_for_absence()
        self.assertEqual(caught.exception.detail["code"], "STACK_BACKUP_PENDING")
