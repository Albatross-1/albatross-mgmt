import importlib.util
import json
import os
import sys
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch
from uuid import uuid4


@skipUnless(sys.platform == "linux", "The Ansible host worker uses Linux file locking")
class AnsibleNoChangeTest(TestCase):
    def test_stop_preflight_uses_ssh_without_deployment_assets_or_vault(self):
        path = Path(__file__).resolve().parents[2] / "deploy" / "scripts" / "ansible-web-worker.py"
        spec = importlib.util.spec_from_file_location("ansible_web_worker", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            key = root / "key"
            key.touch()
            worker = module.Worker.__new__(module.Worker)
            worker.config = {"artifacts": root / "unavailable"}
            worker.worktree = True
            worker.probes = {"verify-example-deployment.yml": "---\n"}
            worker.uid = f"{os.getuid()}:{os.getgid()}"
            worker.exec_playbook = Mock(return_value=0)
            stack = Mock()
            stack.transport = "ssm"
            stack.config = {"ssh_key": key, "vault": root / "unavailable-vault", "vault_password": root / "unavailable-password"}
            stack.outputs.return_value = (b"state", {}, "vpc-fixture", None)
            stack.state.return_value = b"state"
            stack.active_database.return_value = "db"
            stack.connections.return_value = nullcontext({"db": 50422})

            def inventory(_outputs, _vpc, workspace, *, include_loki):
                self.assertFalse(include_loki)
                (workspace / "deployment.json").write_text(json.dumps(
                    {"all": {"children": {"db": {"hosts": {"db": {"ansible_ssh_common_args": ""}}}}}},
                ))
                return {"db": ("10.0.0.5", "db")}

            stack.inventory.side_effect = inventory
            run = {"action": "stop", "source_files": {}}
            with worker.prepare(run, stack, root, Mock()) as (state, targets, db):
                self.assertEqual((state, targets, db), (b"state", {"db": ("10.0.0.5", "db")}, "db"))
            worker.exec_playbook.assert_called_once_with(run, stack, root, "/trusted/verify.yml", tag="identity")
            stack.active_database.assert_not_called()

    def test_patroni_service_start_uses_both_enrolled_db_nodes(self):
        path = Path(__file__).resolve().parents[2] / "deploy" / "scripts" / "ansible-web-worker.py"
        spec = importlib.util.spec_from_file_location("ansible_web_worker", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        worker = module.Worker.__new__(module.Worker)
        worker.exec_playbook = Mock(return_value=0)
        worker.service({}, "stack", Path("runtime"), "postgresql", "start", "initial-db", patroni=True)
        worker.exec_playbook.assert_called_once_with({}, "stack", Path("runtime"), "/trusted/lifecycle.yml", variables={
            "lifecycle_hosts": "db:db_standby", "lifecycle_unit": "patroni",
            "lifecycle_port": 5432, "lifecycle_action": "start",
        })

    def test_deploy_mounts_telegraf_only_for_the_legacy_install_playbook(self):
        path = Path(__file__).resolve().parents[2] / "deploy" / "scripts" / "ansible-web-worker.py"
        spec = importlib.util.spec_from_file_location("ansible_web_worker", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("source", "artifacts"):
                (root / name).mkdir()
            for name in ("artifacts/uv", "vault", "vault-password"):
                (root / name).touch()
            worker = module.Worker.__new__(module.Worker)
            worker.config = {"artifacts": root / "artifacts", "github_releases": True}
            worker.container = Mock(return_value=["fixture"])
            worker.remove_container = Mock()
            worker.releases = Mock(DOWNLOAD_WINDOW=30)
            stack = Mock(project="amazon")
            stack.config = {
                "ssh_key": root / "ssh", "vault": root / "vault", "vault_password": root / "vault-password",
                "distribution": "Amazon", "release": "2023",
            }
            run = {"run_id": str(uuid4()), "vpc_id": "vpc-fixture"}
            with patch.object(module.subprocess, "Popen") as launch:
                process = launch.return_value.__enter__.return_value
                process.poll.return_value = process.returncode = 0
                self.assertEqual(worker.exec_playbook(run, stack, root, "deploy.yml"), 0)
                artifact = (root / "artifacts/telegraf", "/assets/telegraf")
                self.assertNotIn(artifact, worker.container.call_args.args[4])

                (root / "source/deploy-observability.yml").touch()
                with self.assertRaisesRegex(module.Blocked, "artifacts_missing"):
                    worker.exec_playbook(run, stack, root, "deploy.yml")
                artifact[0].touch()
                self.assertEqual(worker.exec_playbook(run, stack, root, "deploy.yml"), 0)
                self.assertIn(artifact, worker.container.call_args.args[4])

    def test_host_worker_loads_deployment_helpers_without_extra_pythonpath(self):
        deploy = Path(__file__).resolve().parents[2] / "deploy"
        spec = importlib.util.spec_from_file_location("ansible_web_worker", deploy / "scripts/ansible-web-worker.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        synchronizer = module.load_source("terraform_sync", deploy / "sync-terraform.py")
        self.assertTrue(callable(synchronizer.deployment_files))

    def test_repeated_actions_observe_state_without_sending_change_commands(self):
        path = Path(__file__).resolve().parents[2] / "deploy" / "scripts" / "ansible-web-worker.py"
        spec = importlib.util.spec_from_file_location("ansible_web_worker", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for action, observed, outcome in (("start", "running", "already_running"),
                                          ("stop", "stopped", "already_stopped")):
            with self.subTest(action=action), TemporaryDirectory() as folder:
                worker = module.Worker.__new__(module.Worker)
                stack = Mock()
                stack.id = "amazon"
                stack.reserve.return_value = nullcontext()
                stack.state.return_value = b"state"
                worker.stacks = {stack.id: stack}
                worker.console = Path(folder).resolve()
                worker.workspace = Mock()
                worker.uid = f"{os.getuid()}:{os.getgid()}"
                worker.revision = "a" * 64
                worker.prepare = Mock(return_value=nullcontext((b"state", {}, "database")))
                worker.inspect_services = Mock(return_value=(observed, True))
                worker.prepare_release = Mock()
                worker.verify_services = Mock()
                worker.service = Mock()
                run_id = str(uuid4())
                worker.deploy({"run_id": run_id, "stack_id": stack.id, "source_kind": "release",
                               "source_revision": worker.revision, "action": action, "vpc_id": "vpc-fixture"})
                worker.inspect_services.assert_called_once()
                worker.prepare_release.assert_not_called()
                worker.service.assert_not_called()
                self.assertEqual(worker.verify_services.call_count, int(action == "start"))
                worker.workspace.record.assert_any_call(run_id, "deployment", "succeeded", outcome, finished="succeeded")

    def test_checkout_start_uses_frozen_sources_on_already_installed_stopped_stack(self):
        path = Path(__file__).resolve().parents[2] / "deploy" / "scripts" / "ansible-web-worker.py"
        spec = importlib.util.spec_from_file_location("ansible_web_worker", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with TemporaryDirectory() as folder:
            worker = module.Worker.__new__(module.Worker)
            stack = Mock()
            stack.id = "amazon"
            stack.reserve.return_value = nullcontext()
            stack.state.return_value = b"state"
            worker.stacks = {stack.id: stack}
            worker.console = Path(folder).resolve()
            worker.workspace = Mock()
            worker.uid = f"{os.getuid()}:{os.getgid()}"
            worker.worktree = True
            worker.prepare = Mock(return_value=nullcontext((b"state", {}, "database")))
            worker.inspect_services = Mock(return_value=("stopped", True))
            worker.prepare_release = Mock(return_value=nullcontext())
            worker.start = Mock()
            files = {"deploy.yml": "# fixed source"}
            worker.deploy({"run_id": str(uuid4()), "stack_id": stack.id, "source_kind": "worktree",
                           "source_revision": module.digest(files), "source_files": files,
                           "action": "start", "vpc_id": "vpc-fixture"})
            worker.start.assert_called_once()
            self.assertFalse(worker.start.call_args.kwargs["installed"])
