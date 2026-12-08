import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import stat
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock, skipUnless


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "team-ansible-runtime.py"
SPEC = importlib.util.spec_from_file_location("team_ansible_runtime", SCRIPT)
assert SPEC and SPEC.loader
runtime = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runtime)


@skipUnless(os.name == "posix", "The host rollout runs on Linux")
class RolloutTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.args = SimpleNamespace(
            release_root=self.root / "source", version="v0.2.0", ops_dir=self.root / "ops",
            image="ghcr.io/albatross-1/albatross-mgmt-api:v0.2.0", transaction=self.root / "update.test",
        )
        self.args.ops_dir.mkdir()
        self.args.release_root.mkdir()
        for name in runtime.RUNTIME_FILES:
            target = self.args.release_root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(f"# Release source: {name}\n")
        self.workspace = self.args.ops_dir / "workspace"
        self.workspace.mkdir()
        self.environment = self.root / "worker.env"
        self.config = self.args.ops_dir / "ansible-web.json"
        self.config.write_text(json.dumps({
            "ops": str(self.args.ops_dir), "workspace_state": str(self.workspace),
            "docker": "/usr/local/bin/docker", "container_uid": "1000:1000",
            "ansible_image": "sha256:old", "worktree": True, "ansible_source": "/my/dev/ansible/deployment",
            "stacks": {"amazon": {"aws_profile": "private", "ssh_key": "/my/key", "vault": "/my/vault"}},
        }), encoding="utf-8")
        self.environment.write_text(
            f"# Custom configuration\nALBATROSS_ANSIBLE_CONFIG={self.config}\n"
            "TYPO_FIX_TEST=present\nALBATROSS_ANSIBLE_WORKER=/old/worker.py\nPYTHONPATH=/old/api\n",
            encoding="utf-8",
        )
        self.config.chmod(0o640)
        self.environment.chmod(0o600)
        self.old = [file.read_bytes() for file in (self.environment, self.config)]
        self.permissions = [stat.S_IMODE(file.stat().st_mode) for file in (self.environment, self.config)]
        self.unit = self.enterContext(mock.patch.object(runtime, "unit", side_effect=self.unit_data))
        self.command = self.enterContext(mock.patch.object(runtime, "command", return_value=""))
        self.enterContext(mock.patch.object(runtime.time, "sleep"))
        self.rollout = runtime.Rollout(self.args, self.root / "installed" / "ansible-runtime")

    def unit_data(self, name):
        return True, [self.environment], "${ALBATROSS_ANSIBLE_WORKER} ${ALBATROSS_ANSIBLE_CONFIG}"

    def commands_for_service(self):
        return [entry.args[0][1:] for entry in self.command.call_args_list if entry.args[0][0] == "systemctl"]

    def create_deployment(self, status):
        with sqlite3.connect(self.workspace / "workspace.sqlite3") as connection:
            connection.execute("CREATE TABLE deployments (status TEXT)")
            connection.execute("INSERT INTO deployments VALUES (?)", (status,))

    def assert_original(self):
        self.assertEqual([self.environment.read_bytes(), self.config.read_bytes()], self.old)
        self.assertEqual(self.permissions, [stat.S_IMODE(p.stat().st_mode) for p in (self.environment, self.config)])

    def test_pins_image_and_worker_source_without_rewriting_registration(self):
        self.rollout.prepare()
        self.assert_original()
        probes = [entry.args[0] for entry in self.command.call_args_list]
        smoke = next(args for args in probes if args[1] == "run")
        self.assertIn("none", smoke)
        self.assertNotIn("--volume", smoke)
        self.assertNotIn("--mount", smoke)
        self.assertIn(self.args.image, smoke)
        self.rollout.apply()
        old = json.loads(self.old[1])
        old["ansible_image"] = self.args.image
        self.assertEqual(json.loads(self.config.read_bytes()), old)
        self.assertEqual(stat.S_IMODE(self.config.stat().st_mode), self.permissions[1])
        env = self.environment.read_text()
        self.assertIn("TYPO_FIX_TEST=present", env)
        installed = self.rollout.releases / self.args.version
        self.assertIn(str(installed / runtime.WORKER_PATH), env)
        self.assertIn(str(installed / "api"), env)
        self.assertNotIn(str(self.args.release_root), env)
        self.assertEqual(self.commands_for_service(), [
            ["stop", runtime.WORKER], ["start", runtime.WORKER], ["restart", runtime.SSM],
        ])
        self.rollout.rollback()
        self.assert_original()
        self.assertFalse(self.rollout.directory.exists())

    def test_update_switches_worktree_using_the_api_mount_and_preserves_vm_settings(self):
        original = json.loads(self.config.read_bytes())
        source = self.root / "team checkout" / "ansible" / "deployment"
        source.mkdir(parents=True)
        (source / "deploy.yml").write_text("---\n")
        self.rollout.ansible_source_mode = "worktree"
        self.rollout.worktree_source = source
        self.rollout.prepare()
        self.assert_original()
        self.rollout.apply()
        expected = {
            **original, "ansible_source": str(source), "worktree": True,
            "managed_release_source": False, "ansible_image": self.args.image,
        }
        self.assertEqual(json.loads(self.config.read_bytes()), expected)
        self.rollout.finish()

        self.rollout.ansible_source_mode = None
        self.rollout.prepare()
        self.rollout.apply()
        self.assertEqual(json.loads(self.config.read_bytes()), expected)
        self.rollout.finish()

        self.rollout.ansible_source_mode = "release"
        release = self.args.release_root / "ansible" / "deployment"
        release.mkdir(parents=True)
        (release / "deploy.yml").write_text("---\n")
        self.command.return_value = "a" * 64
        self.rollout.prepare()
        self.rollout.apply()
        self.assertEqual(json.loads(self.config.read_bytes()), {
            **expected, "ansible_source": str(release), "worktree": False,
            "managed_release_source": True, "source_revision": "a" * 64,
        })
        self.rollout.rollback()
        self.assertEqual(json.loads(self.config.read_bytes()), expected)

    def test_rejects_a_worktree_mount_without_the_team_playbook(self):
        self.rollout.ansible_source_mode = "worktree"
        self.rollout.worktree_source = self.root / "team" / "ansible" / "deployment"
        with self.assertRaisesRegex(runtime.RolloutError, "ansible/deployment"):
            self.rollout.prepare()
        self.assert_original()
        self.assertEqual(self.commands_for_service(), [])

    def test_worker_env_remains_compatible_with_legacy_reader_and_dependencies(self):
        packages = "/existing/api/.venv/lib/python3.12/site-packages"
        self.environment.write_text(self.environment.read_text().replace(
            "PYTHONPATH=/old/api\n", f"PYTHONPATH=/old/api:{packages}\n"))
        self.rollout.prepare()
        self.rollout.apply()
        settings = dict(line.split("=", 1) for line in self.environment.read_text().splitlines()
                        if line.startswith(("ALBATROSS_ANSIBLE_WORKER=", "PYTHONPATH=")))
        self.assertTrue(Path(settings["ALBATROSS_ANSIBLE_WORKER"]).is_file())
        self.assertEqual(settings["PYTHONPATH"].split(":"),
                         [str(self.rollout.releases / self.args.version / "api"), packages])

    def test_settings_changed_after_prepare_do_not_get_overwritten(self):
        self.rollout.prepare()
        current = json.loads(self.config.read_bytes())
        current["stacks"]["amazon"]["aws_profile"] = "newly-registered"
        self.config.write_text(json.dumps(current))
        with self.assertRaisesRegex(runtime.RolloutError, "준비 이후"):
            self.rollout.apply()
        self.assertEqual(json.loads(self.config.read_bytes()), current)
        self.assertEqual(self.commands_for_service(), [])

    def test_restarts_only_services_using_updated_configuration(self):
        unrelated = self.root / "other.env"
        self.unit.side_effect = lambda name: self.unit_data(name) if name == runtime.WORKER else (True, [unrelated], "")
        self.rollout.prepare()
        self.rollout.apply()
        self.assertEqual(self.commands_for_service(), [["stop", runtime.WORKER], ["start", runtime.WORKER]])
        self.rollout.finish()
        self.command.reset_mock()
        self.rollout.prepare()
        self.rollout.apply()
        self.assertEqual(self.commands_for_service(), [])
        self.rollout.finish()

    def test_uninstalled_worker_leaves_existing_operations_and_skips_image_probe(self):
        self.unit.side_effect = None
        self.unit.return_value = None
        self.rollout.prepare()
        self.rollout.apply()
        self.command.assert_not_called()
        self.assert_original()
        self.rollout.finish()

    def test_fresh_vm_installs_the_worker_without_enumerating_vpcs_and_can_roll_back(self):
        self.config.unlink()
        self.environment.unlink()
        unit_file = self.root / "systemd" / runtime.WORKER
        unit_file.parent.mkdir()
        (self.args.release_root / "deploy/scripts" / runtime.WORKER).write_text("[Service]\n")
        deployment = self.args.release_root / "ansible/deployment"
        deployment.mkdir(parents=True)
        (deployment / "deploy.yml").write_text("---\n")
        self.rollout.docker = "/usr/local/bin/docker"
        self.addCleanup(self.command.reset_mock)
        self.command.return_value = "a" * 64
        self.unit.side_effect = lambda name: self.unit_data(name) if unit_file.exists() and name == runtime.WORKER else None
        operating = SimpleNamespace(pw_uid=1000, pw_name="operator", pw_dir="/home/operator")
        settings = {"workspace": str(self.workspace), "checkout": "/team", "run_dir": "/runtime",
                    "uid": "1000:1000", "aws_home": "/awshome", "aws_profile": "default"}
        with (mock.patch.object(runtime, "WORKER_UNIT", unit_file),
              mock.patch.object(runtime, "WORKER_ENV", self.environment),
              mock.patch.object(runtime.pwd, "getpwuid", return_value=operating),
              mock.patch.object(self.rollout, "automatic_settings", return_value=settings)):
            self.rollout.prepare()
            self.assertFalse(unit_file.exists())
            self.rollout.apply()
            configured = json.loads(self.config.read_bytes())
            self.assertEqual(configured["stacks"], {})
            self.assertEqual(configured["automatic"]["aws_profile"], "default")
            self.assertEqual(configured["ansible_source"], str(deployment))
            self.assertEqual(configured["ansible_image"], self.args.image)
            self.assertTrue(unit_file.exists())
            self.rollout.rollback()
            self.assertFalse(self.config.exists())
            self.assertFalse(unit_file.exists())
            self.assertTrue(self.workspace.is_dir())

    def test_checks_pending_operations_before_preparing_and_again_before_stopping(self):
        self.create_deployment("queued")
        with self.assertRaises(runtime.Busy):
            self.rollout.prepare()
        self.command.assert_not_called()
        self.assertFalse(self.rollout.directory.exists())
        with sqlite3.connect(self.workspace / "workspace.sqlite3") as connection:
            connection.execute("UPDATE deployments SET status = 'succeeded'")
        self.rollout.prepare()
        with sqlite3.connect(self.workspace / "workspace.sqlite3") as connection:
            connection.execute("UPDATE deployments SET status = 'running'")
        with self.assertRaises(runtime.Busy):
            self.rollout.apply()
        self.assertEqual(self.commands_for_service(), [])
        self.assert_original()

    def test_restores_files_when_new_worker_fails_to_start(self):
        self.rollout.prepare()
        actions = []

        def start_fails_once(*args):
            if args == (runtime.WORKER, "start") and args not in actions:
                actions.append(args)
                raise runtime.RolloutError("new worker failed")
            actions.append(args)

        with mock.patch.object(self.rollout, "service", side_effect=start_fails_once):
            with self.assertRaisesRegex(runtime.RolloutError, "new worker failed"):
                self.rollout.apply()
        self.assert_original()
        self.rollout.rollback()
        self.assertFalse(self.rollout.directory.exists())
