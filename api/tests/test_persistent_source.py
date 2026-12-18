"""공통 백업 소스의 변경, 기존 state 보존과 승인 경계 회귀 검증."""
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from app.stack_removal_s3 import Backup
from app.terraform.contracts import ExecutionError
from app.terraform.persistent_plan import plan_backup, selected_backup_profile
from app.terraform.persistent_source import DATABASE_BACKUP, RESOURCES
from app.terraform.persistent_state import PersistentState, checksum


SOURCE = Path(__file__).resolve().parents[2] / "terraform"
ACCOUNT = "123456789012"
PROJECT = "stack-0123456789ab"
BUCKET = f"albatross-db-{ACCOUNT}-stack-0123-0123456789ab"


class PersistentSourceTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.catalog = root / "catalog"
        self.shared = self.catalog / "persistent" / DATABASE_BACKUP
        self.enterContext(patch.dict(os.environ, {"MGMT_TERRAFORM_CONFIGURATIONS_DIR": str(self.catalog)}))
        self.shared.mkdir(parents=True)
        for name in ("main.tf", ".terraform.lock.hcl"):
            shutil.copyfile(SOURCE / "persistent" / DATABASE_BACKUP / name, self.shared / name)
        target = SimpleNamespace(stack_id=PROJECT, project=PROJECT, region="ap-northeast-2", lineage=uuid4(),
                                 web_managed=True, terraform_only=False, bound_vpc_id=None, vpc_id=None)
        self.runner = SimpleNamespace(target=target, runtime=root / "run", plugin_cache=root / "cache",
                                      root=root / "infra", aws_session=Mock(side_effect=AssertionError))
        self.runner.root.mkdir()
        self.runner.runtime.mkdir()
        self.backup = PersistentState(self.runner, None, ACCOUNT, BUCKET)
        self.run = self.enterContext(patch.object(PersistentState, "run"))

    def test_team_sets_select_shared_profile_and_generic_never_opts_in(self):
        for name in ("amazon", "ubuntu", "target-v2-amazon", "target-v2-ubuntu"):
            self.assertEqual(selected_backup_profile(self.runner, SOURCE / name), DATABASE_BACKUP)
        descriptor = self.catalog / "albatross-stack.json"
        self.assertIsNone(selected_backup_profile(self.runner, self.catalog))
        descriptor.write_text('{"vpc_modes":["new"]}')
        self.assertIsNone(selected_backup_profile(self.runner, self.catalog))
        descriptor.write_text('{"persistent":"../database-backup"}')
        with self.assertRaisesRegex(ExecutionError, "persistent_scope"):
            selected_backup_profile(self.runner, self.catalog)
        self.runner.target.terraform_only = True
        self.assertIsNone(selected_backup_profile(self.runner, self.catalog))

    def test_no_fallback_or_external_links(self):
        main = self.shared / "main.tf"
        other = main.rename(self.catalog / "external.tf")
        for mode in ("missing", "symbolic", "hard"):
            with self.subTest(mode=mode):
                if mode == "symbolic":
                    main.symlink_to(other)
                elif mode == "hard":
                    main.hardlink_to(other)
                with self.assertRaisesRegex(ExecutionError, "persistent_source_unavailable"):
                    self.backup.prepare(DATABASE_BACKUP)
                main.unlink(missing_ok=True)
        other.rename(main)
        outside = self.shared.rename(self.catalog / "outside")
        self.shared.symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ExecutionError, "persistent_source_unavailable"):
            self.backup.prepare(DATABASE_BACKUP)
        self.run.assert_not_called()
        self.assertFalse(self.backup.folder.exists())

    def test_invalid_source_never_initializes_terraform(self):
        main = self.shared / "main.tf"
        valid = main.read_text()
        for content in (valid.replace("hashicorp/aws", "untrusted/aws"),
                        valid.replace("required_version", 'backend "s3" {}\n  required_version'),
                        valid.replace("force_destroy", 'provisioner "local-exec" {}\n  force_destroy'),
                        valid + '\nresource "aws_vpc" "other" {}\n'):
            main.write_text(content)
            with self.assertRaisesRegex(ExecutionError, "persistent_source_invalid"):
                self.backup.prepare(DATABASE_BACKUP)
        self.run.assert_not_called()

    def test_existing_combined_state_stays_in_place_without_shared_files(self):
        state = self.runner.root / "terraform.tfstate"
        state.write_text(json.dumps({"resources": [{"type": "aws_s3_bucket", "name": "database",
                                                    "instances": [{}]}]}))
        original = state.read_bytes()
        (self.shared / "main.tf").unlink()
        self.assertEqual(plan_backup(self.runner, None, self.catalog, None, None, profile=DATABASE_BACKUP), [])
        self.assertEqual(state.read_bytes(), original)
        self.runner.aws_session.assert_not_called()
        self.assertFalse(self.backup.folder.exists())

    def seed_separate_state(self):
        self.backup.folder.mkdir(parents=True)
        (self.backup.folder / "terraform.tfvars.json").write_text(json.dumps(self.backup.params))
        resources = [{"type": address.split(".")[0], "mode": "managed", "name": "database",
                      "instances": [{"attributes": {"bucket": BUCKET}}]} for address in sorted(RESOURCES)]
        self.backup.state.write_text(json.dumps({"version": 4, "lineage": str(uuid4()), "resources": resources}))

    def test_existing_backup_uses_same_state_for_deletion_without_target_folder(self):
        self.seed_separate_state()
        original = self.backup.state.read_bytes()
        identity = {"bucket": BUCKET, "account": ACCOUNT}
        removal = Backup(Mock(), identity, self.runner.runtime / "stack-removal.json", [])
        with patch.object(PersistentState, "plan", return_value=("a" * 64, [])) as plan:
            result = removal.prepare_destroy(self.runner, None, "review")
        plan.assert_called_once_with("delete")
        self.assertFalse(result["imported"])
        self.assertEqual(self.backup.state.read_bytes(), original)
        self.assertEqual((self.backup.folder / "main.tf").read_bytes(), (self.shared / "main.tf").read_bytes())
        self.assertFalse((self.shared / "terraform.tfstate").exists())

    def test_replan_reads_changes_without_replacing_existing_backup_state(self):
        self.seed_separate_state()
        original = self.backup.state.read_bytes()
        self.backup.prepare(DATABASE_BACKUP)
        main = self.shared / "main.tf"
        main.write_text(main.read_text().replace('"SecureTransport"', '"RequireTLS"', 1))
        self.backup.prepare(DATABASE_BACKUP)
        self.assertIn("RequireTLS", (self.backup.folder / "main.tf").read_text())
        self.assertEqual(self.backup.state.read_bytes(), original)
        self.assertEqual(self.run.call_count, 2)
        self.runner.aws_session.assert_not_called()

    def test_edit_between_plan_and_apply_requires_new_plan(self):
        self.backup.prepare(DATABASE_BACKUP)
        self.run.reset_mock()
        for kind, name in (("create", "main.tf"), ("import", "main.tf"), ("delete", ".terraform.lock.hcl")):
            plan = self.backup.folder / f"{kind}.tfplan"
            plan.write_bytes(b"reviewed")
            source = self.shared / name
            original = source.read_bytes()
            source.write_bytes(original + b"\n# edited\n")
            record = Mock()
            with self.assertRaisesRegex(ExecutionError, "persistent_plan_changed"):
                self.backup.apply(kind, checksum(plan), before_apply=record)
            record.assert_not_called()
            source.write_bytes(original)
            self.assertEqual(self.backup.verify_plan(kind, checksum(plan)), plan)
        self.run.assert_not_called()
