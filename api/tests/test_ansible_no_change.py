import importlib.util
import json
import os
import sys
from contextlib import contextmanager, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Event
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch
from uuid import uuid4


@skipUnless(sys.platform == "linux", "The Ansible host worker uses Linux file locking")
class AnsibleNoChangeTest(TestCase):
    def test_ssm_stack_does_not_require_vpn_configuration_or_output(self):
        scripts = Path(__file__).resolve().parents[2] / "deploy/scripts"
        spec = importlib.util.spec_from_file_location("ansible_web_worker", scripts / "ansible-web-worker.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        example = json.loads((scripts / "ansible-web-config.example.json").read_text())
        settings = example["stacks"]["amazon"]
        worker = Mock(config=example)
        stack = module.Stack(worker, "amazon")
        state = b"fixture-state"
        stack.state = Mock(return_value=state)
        vpc = "vpc-0123456789abcdef0"
        outputs = {
            "management_env": {"value": {"AWS_REGION": stack.region, "MGMT_AWS_PROJECT": stack.project}},
            "vpc_id": {"value": vpc},
        }
        stack.aws = Mock(return_value={"Vpcs": [{
            "VpcId": vpc, "CidrBlock": str(stack.network), "Tags": [{"Key": "Project", "Value": stack.project}],
        }]})

        with patch.object(module, "read_json", return_value=outputs):
            self.assertEqual(stack.outputs(), (state, outputs, vpc, None))
        stack.aws.assert_called_once_with("ec2", "describe-vpcs", "--vpc-ids", vpc)
        with self.assertRaisesRegex(ValueError, "requires SSM"):
            module.Stack(worker, "amazon", {**settings, "management_transport": "vpn"})

    def test_inventory_excludes_verified_stopped_nodes_from_service_connections(self):
        path = Path(__file__).resolve().parents[2] / "deploy" / "scripts" / "ansible-web-worker.py"
        spec = importlib.util.spec_from_file_location("ansible_web_worker", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        vpc = "vpc-fixture"
        entries = {
            "i-d0": ("10.0.0.5", "db"), "i-a0": ("10.0.0.6", "api"),
            "i-a1": ("10.0.0.7", "api"), "i-b0": ("10.0.0.8", "web"),
        }
        groups = {}
        live = {}
        for node, (address, role) in entries.items():
            groups.setdefault(role, {"hosts": {}})["hosts"][node] = {"ansible_host": address, "ansible_port": 22}
            live[node] = {
                "VpcId": vpc, "PrivateIpAddress": address, "State": {"Name": "running"},
                "Tags": [{"Key": "Project", "Value": "lab"}, {"Key": "Role", "Value": role}],
            }
        live["i-a0"]["State"]["Name"] = "stopped"
        stack = module.Stack.__new__(module.Stack)
        stack.project = "lab"
        stack.network = module.ipaddress.IPv4Network("10.0.0.0/24")
        stack.worker = Mock()
        stack.worker.sync.deployment_files.return_value = {
            "deployment.json": json.dumps({"all": {"vars": {}, "children": groups}})
        }
        stack.live_nodes = Mock(return_value=live)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            inventory, stopped = stack.inventory({}, vpc, root)
            self.assertEqual(inventory, entries)
            self.assertEqual(stopped, {"i-a0"})
            playbook_groups = json.loads((root / "deployment.json").read_text())["all"]["children"]
            self.assertEqual(set(playbook_groups["api"]["hosts"]), {"i-a1"})
            with self.assertRaisesRegex(module.Blocked, "^ec2_stopped$"):
                stack.inventory({}, vpc, root, action="start")
            live["i-a0"]["State"]["Name"] = "pending"
            with self.assertRaisesRegex(module.Blocked, "^ec2_state_changing$"):
                stack.inventory({}, vpc, root, action="stop")
            live["i-a0"]["State"]["Name"] = "stopped"
            live["i-a0"]["PrivateIpAddress"] = "10.0.0.99"
            with self.assertRaisesRegex(module.Blocked, "^inventory_mismatch$"):
                stack.inventory({}, vpc, root, action="stop")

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
            stack.config = {"ssh_key": key, "vault": root / "unavailable-vault", "vault_password": root / "unavailable-password"}
            stack.outputs.return_value = (b"state", {}, "vpc-fixture", None)
            stack.state.return_value = b"state"
            stack.active_database.return_value = "db"
            stack.connections.return_value = nullcontext({"db": 50422})

            def inventory(_outputs, _vpc, workspace, *, action):
                self.assertEqual(action, "stop")
                (workspace / "deployment.json").write_text(json.dumps(
                    {"all": {"children": {"db": {"hosts": {"db": {"ansible_ssh_common_args": ""}}}}}},
                ))
                return {"db": ("10.0.0.5", "db"), "api": ("10.0.0.6", "api")}, {"api"}

            stack.inventory.side_effect = inventory
            stack.stopped_targets.return_value = {"api"}
            run = {"action": "stop", "source_files": {}}
            record = Mock()
            with worker.prepare(run, stack, root, record) as (state, targets, db, stopped):
                self.assertEqual((state, db, stopped), (b"state", "db", {"api"}))
                self.assertEqual(set(targets), {"db", "api"})
                host = json.loads((root / "deployment.json").read_text())["all"]["children"]["db"]["hosts"]["db"]
                self.assertEqual(host["ansible_port"], 50422)
                self.assertIn("-o HostName=127.0.0.1", host["ansible_ssh_common_args"])
            record.assert_any_call("transport", "succeeded", "ssm_transport_verified")
            record.assert_any_call("inventory", "succeeded", "ssm_ssh_verified")
            stack.connections.assert_called_once_with("vpc-fixture", {"db": ("10.0.0.5", "db")}, root)
            worker.exec_playbook.assert_called_once_with(run, stack, root, "/trusted/verify.yml", tag="identity")
            stack.active_database.assert_not_called()

            stack.stopped_targets.return_value = set()
            with TemporaryDirectory() as changed:
                with self.assertRaisesRegex(module.Blocked, "^ec2_state_changing$"):
                    with worker.prepare(run, stack, Path(changed), Mock()):
                        pass

    def test_degraded_observation_and_stop_use_only_service_roles_on_running_ec2(self):
        path = Path(__file__).resolve().parents[2] / "deploy" / "scripts" / "ansible-web-worker.py"
        spec = importlib.util.spec_from_file_location("ansible_web_worker", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        worker = module.Worker.__new__(module.Worker)
        worker.service = Mock()
        worker.exec_playbook = Mock(return_value=0)
        targets = {
            "db-a": ("10.0.0.5", "db"), "db-c": ("10.0.0.6", "db_standby"),
            "api-a": ("10.0.0.7", "api"), "web-a": ("10.0.0.8", "web"),
        }
        stopped = {"db-a", "api-a"}
        with TemporaryDirectory() as folder:
            root = Path(folder)
            progress = root / "progress"
            progress.mkdir()
            sample = json.dumps({"installed": True, "unit": "active", "listening": True})
            (progress / "patroni-db-c.json").write_text(sample)
            (progress / "nginx-web-a.json").write_text(sample)
            result = worker.inspect_services({}, "stack", root, targets, "db-a", stopped)
            self.assertEqual(result, ("partial", True, False))
            worker.exec_playbook.assert_called_once_with({}, "stack", root, "/trusted/lifecycle.yml", variables={
                "lifecycle_hosts": ["db-c", "web-a"],
                "lifecycle_targets": {"db-c": {"unit": "patroni", "port": 5432},
                                      "web-a": {"unit": "nginx", "port": 80}},
                "lifecycle_action": "observe",
            })
            worker.exec_playbook.reset_mock()
            self.assertEqual(worker.inspect_services({}, "stack", root, targets, "db-a", set(targets))[0], "stopped")
            worker.exec_playbook.assert_not_called()

            record = Mock()
            worker.stop({}, "stack", root, "db-a", record, patroni=True, running_roles={"db_standby", "web"})
            self.assertEqual([call.args[3] for call in worker.service.call_args_list], ["nginx", "postgresql"])
            record.assert_any_call("fastapi_stop", "skipped", "ec2_stopped")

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

    def test_read_only_verification_waits_for_postgresql_then_overlaps_fastapi_and_nginx(self):
        module = load_worker()
        worker = module.Worker.__new__(module.Worker)
        worker.service = Mock()

        for fail in (False, True):
            with self.subTest(fail=fail):
                joined = Barrier(2, timeout=4)
                record = Mock()

                def execute(_run, _stack, _root, _playbook, *, tag):
                    if tag == "postgresql":
                        return 0
                    record.assert_any_call("postgresql_verify", "succeeded", "postgresql_verified")
                    joined.wait()
                    return int(fail and tag == "fastapi")

                worker.exec_playbook = Mock(side_effect=execute)
                args = ({}, "stack", Path("runtime"), "db-a", record)
                if fail:
                    with self.assertRaisesRegex(module.Blocked, "^service_verification_failed$") as error:
                        worker.verify_services(*args)
                    self.assertEqual(error.exception.step, "fastapi_verify")
                    record.assert_any_call("fastapi_verify", "failed", "service_verification_failed")
                else:
                    worker.verify_services(*args)
                    record.assert_any_call("fastapi_verify", "succeeded", "fastapi_verified")
                record.assert_any_call("nginx_verify", "succeeded", "nginx_verified")
                self.assertEqual(worker.exec_playbook.call_count, 3)
        worker.service.assert_not_called()

    def test_installed_start_configures_timezone_before_any_unit_and_fails_closed(self):
        module = load_worker()
        for rc in (0, 1):
            with self.subTest(rc=rc):
                worker = module.Worker.__new__(module.Worker)
                calls = Mock()
                worker.exec_playbook = calls.playbook
                worker.exec_playbook.return_value = rc
                worker.verify_services = calls.start
                args = ({}, "stack", Path("runtime"), {"db-a": ("node", "db")}, "db-a", Mock())
                if rc:
                    with self.assertRaises(module.Blocked):
                        worker.start(*args, installed=True)
                    worker.verify_services.assert_not_called()
                else:
                    worker.start(*args, installed=True)
                    worker.verify_services.assert_called_once()
                worker.exec_playbook.assert_called_once_with(*args[:3], "prepare-hosts.yml", tag="timezone")
                self.assertEqual(calls.mock_calls[0][0], "playbook")

    def test_installed_patroni_configures_activity_before_regular_start(self):
        module = load_worker()
        worker = module.Worker.__new__(module.Worker)
        calls = []
        worker.exec_playbook = Mock(side_effect=lambda *args, **kw: calls.append(args[3]) or 0)
        worker.verify_services = Mock(side_effect=lambda *a, **kw: calls.append("start"))
        targets = {"first": ("node", "db"), "second": ("other", "db_standby")}
        with TemporaryDirectory() as root:
            source = Path(root) / "source"
            source.mkdir()
            (source / "prepare-postgres-activity.yml").touch()
            worker.start({}, "stack", Path(root), targets, "first", Mock(), installed=True)
        self.assertEqual(calls, ["prepare-hosts.yml", "prepare-postgres-activity.yml", "start"])

    def test_failed_optional_observer_warns_but_does_not_block_existing_service(self):
        module = load_worker()
        worker = module.Worker.__new__(module.Worker)
        worker.exec_playbook = Mock(side_effect=[0, 2])
        worker.verify_services = Mock()
        publish = Mock()
        targets = {"first": ("node", "db"), "second": ("other", "db_standby")}
        with TemporaryDirectory() as root:
            source = Path(root) / "source"
            source.mkdir()
            (source / "prepare-postgres-activity.yml").touch()
            worker.start({"publish_console": publish}, "stack", Path(root), targets, "first", Mock(), installed=True)
        worker.verify_services.assert_called_once()
        publish.assert_called_once()
        self.assertIn("수집", publish.call_args.args[1])

    def test_starting_existing_services_keeps_each_start_before_its_verification(self):
        module = load_worker()
        worker = module.Worker.__new__(module.Worker)
        actions = []
        worker.service = Mock(side_effect=lambda *args, **kwargs: actions.append(("start", args[3])))
        worker.exec_playbook = Mock(side_effect=lambda *args, tag: actions.append(("verify", tag)) or 0)
        worker.verify_services({}, "stack", Path("runtime"), "db-a", Mock(), start=True)
        self.assertEqual(actions, [
            ("start", "postgresql"), ("verify", "postgresql"),
            ("start", "fastapi"), ("verify", "fastapi"),
            ("start", "nginx"), ("verify", "nginx"),
        ])

    def test_verification_uses_remaining_operation_time_and_cleans_up_on_timeout(self):
        module = load_worker()
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "source").mkdir()
            for name in ("vault", "vault-password"):
                (root / name).touch()
            worker = module.Worker.__new__(module.Worker)
            worker.config = {"workspace_state": root}
            worker.container = Mock(return_value=["fixture"])
            worker.remove_container = Mock()
            stack = Mock()
            stack.config = {
                "ssh_key": root / "ssh", "vault": root / "vault", "vault_password": root / "vault-password",
                "distribution": "Amazon", "release": "2023",
            }
            run = {"run_id": str(uuid4()), "deadline": 480.0}
            process = Mock()
            process.poll.return_value = None
            process.wait.side_effect = module.subprocess.TimeoutExpired("fixture", 1)

            def relay(_command, _publish, *, wait, **_options):
                return wait(process)

            with patch.object(module, "relay_command", side_effect=relay) as runner:
                with patch.object(module.time, "monotonic", side_effect=[478.5, 478.5, 479.5, 480.0]):
                    with self.assertRaisesRegex(module.Blocked, "^ansible_timeout$"):
                        worker.exec_playbook(run, stack, root, "/trusted/verify.yml", tag="nginx")
                self.assertEqual([call.kwargs["timeout"] for call in process.wait.call_args_list], [1, 0.5])
                worker.remove_container.assert_called_once_with(f"albatross-ansible-deploy-{run['run_id']}-nginx")

                with patch.object(module.time, "monotonic", return_value=480.0):
                    with self.assertRaisesRegex(module.Blocked, "^ansible_timeout$"):
                        worker.exec_playbook(run, stack, root, "/trusted/verify.yml", tag="fastapi")
                runner.assert_called_once()

    def test_deploy_streams_playbook_output_and_ignores_legacy_telegraf_artifact(self):
        path = Path(__file__).resolve().parents[2] / "deploy" / "scripts" / "ansible-web-worker.py"
        spec = importlib.util.spec_from_file_location("ansible_web_worker", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("source", "artifacts"):
                (root / name).mkdir()
            for name in ("vault", "vault-password"):
                (root / name).touch()
            worker = module.Worker.__new__(module.Worker)
            worker.config = {
                "artifacts": root / "artifacts", "github_releases": True, "workspace_state": root,
            }
            worker.container = Mock(return_value=["fixture"])
            worker.remove_container = Mock()
            worker.releases = Mock(DOWNLOAD_WINDOW=30)
            stack = Mock(project="amazon")
            stack.config = {
                "ssh_key": root / "ssh", "vault": root / "vault", "vault_password": root / "vault-password",
                "distribution": "Amazon", "release": "2023",
            }
            run = {"run_id": str(uuid4()), "vpc_id": "vpc-fixture"}
            worker.container.return_value = [sys.executable, "-c", "pass"]
            self.assertEqual(worker.exec_playbook(run, stack, root, "deploy.yml"), 0)
            args = worker.container.call_args.args
            self.assertEqual(json.loads(args[-1][-1])["api_uv_binary"], "/usr/local/bin/uv")
            self.assertNotIn("-v", args[-1])

            override_uv = (root / "artifacts/uv", "/assets/uv")
            override_uv[0].touch()
            artifact = (root / "artifacts/telegraf", "/assets/telegraf")
            artifact[0].touch()
            (root / "source/deploy-observability.yml").touch()
            events = []
            run["publish_console"] = lambda stream, line: events.append((stream, line))
            worker.container.return_value = [
                sys.executable, "-c",
                "import sys; print('stdout', flush=True); print('stderr', file=sys.stderr); sys.exit(1)",
            ]
            self.assertEqual(worker.exec_playbook(run, stack, root, "deploy.yml"), 1)
            args = worker.container.call_args.args
            self.assertEqual(json.loads(args[-1][-1])["api_uv_binary"], "/assets/uv")
            self.assertIn(override_uv, args[4])
            self.assertNotIn(artifact, args[4])
            self.assertNotIn("telegraf_binary", json.loads(args[-1][-1]))
            self.assertIn("-v", args[-1])
            self.assertCountEqual(events, [("stdout", "stdout\n"), ("stderr", "stderr\n")])

            logs = list((root / "playbook-logs").glob(f"{run['run_id']}-*.log"))
            self.assertEqual(len(logs), 2)
            for log in logs:
                self.assertEqual(log.stat().st_mode & 0o777, 0o600)
            contents = [log.read_text() for log in logs]
            self.assertIn("playbook=deploy.yml\n\nexit_code=0\n", contents)
            failed = next(log for log in contents if "exit_code=1" in log)
            self.assertCountEqual(failed.splitlines(), ["playbook=deploy.yml", "stdout", "stderr", "", "exit_code=1"])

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
                stack.config = {"web_binding": True}
                stack.reserve.return_value = nullcontext()
                stack.state.return_value = b"state"
                worker.stacks = {stack.id: stack}
                worker.console = Path(folder).resolve()
                worker.workspace = Mock()
                worker.uid = f"{os.getuid()}:{os.getgid()}"
                worker.revision = "a" * 64
                def prepare(run, stack, root, record):
                    (root / "source/tasks").mkdir(parents=True)
                    (root / "source/deploy-observability.yml").touch()
                    (root / "source/tasks/telegraf-nginx-log-access.yml").touch()
                    (root / "deployment.json").write_text('{"all":{"children":{}}}')
                    targets = {
                        "web-a": ("10.0.1.10", "web"),
                        "api-a": ("10.0.1.11", "api"),
                        "db-a": ("10.0.1.12", "db"),
                    }
                    return nullcontext((b"state", targets, "database", set()))

                worker.prepare = prepare
                worker.exec_playbook = Mock(return_value=0)
                worker.inspect_services = Mock(return_value=(observed, True, False))
                worker.prepare_release = Mock()
                worker.verify_services = Mock()
                worker.service = Mock()
                run_id = str(uuid4())
                with patch.object(module.time, "monotonic", return_value=100.0):
                    worker.deploy({"run_id": run_id, "stack_id": stack.id, "source_kind": "release",
                                   "source_revision": worker.revision, "action": action, "vpc_id": "vpc-fixture"})
                worker.inspect_services.assert_called_once()
                run = worker.inspect_services.call_args.args[0]
                self.assertEqual(run["deadline"], 580.0)
                if action == "start":
                    self.assertIs(worker.verify_services.call_args.args[0], run)
                worker.prepare_release.assert_not_called()
                worker.exec_playbook.assert_not_called()
                worker.service.assert_not_called()
                self.assertEqual(worker.verify_services.call_count, int(action == "start"))
                worker.workspace.record.assert_any_call(
                    run_id, "deployment", "succeeded", outcome, finished="succeeded",
                    recovery_nodes=["web-a", "api-a"] if action == "start" else [],
                )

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
            worker.prepare = Mock(return_value=nullcontext((b"state", {}, "database", set())))
            worker.inspect_services = Mock(return_value=("stopped", True, False))
            worker.prepare_release = Mock(return_value=nullcontext())
            worker.start = Mock()
            worker.ensure_vault = Mock(return_value=False)
            files = {"deploy.yml": "# fixed source"}
            worker.deploy({"run_id": str(uuid4()), "stack_id": stack.id, "source_kind": "worktree",
                           "source_revision": module.digest(files), "source_files": files,
                           "action": "start", "vpc_id": "vpc-fixture"})
            worker.start.assert_called_once()
            self.assertFalse(worker.start.call_args.kwargs["installed"])



    def test_first_patroni_start_bootstraps_before_starting_services_and_deploying(self):
        module = load_worker()
        worker = module.Worker.__new__(module.Worker)
        actions = []
        worker.bootstrap_patroni = Mock(side_effect=lambda *args: actions.append("bootstrap"))
        worker.service = Mock(side_effect=lambda *args, **kwargs: actions.append("service"))
        worker.exec_playbook = Mock(side_effect=lambda *args, **kwargs: actions.append(args[3]) or 0)
        worker.verify_services = Mock()
        targets = {"db-a": ("10.0.1.2", "db"), "db-c": ("10.0.2.2", "db_standby")}
        run = {"vpc_id": "vpc-fixture", "run_id": str(uuid4())}
        worker.start(run, Mock(), Path("runtime"), targets, "db-a", Mock(), installed=False)
        self.assertEqual(actions, ["bootstrap", "service", "deploy.yml"])

    def test_cold_preparation_overlaps_bootstrap_and_checks_metrics_after_web_setup(self):
        module = load_worker()
        worker = module.Worker.__new__(module.Worker)
        started = Barrier(3, timeout=5)
        web_prepared = Event()
        record = Mock()

        def playbook(_run, _stack, _root, dispatch, *, tag, **options):
            self.assertEqual(dispatch, module.WORKLOAD_PREPARATION)
            self.assertTrue(options["variables"]["albatross_workload_staging"])
            if tag in {"api", "web"}:
                started.wait()
            if tag == "web":
                web_prepared.set()
            if tag == "metrics":
                self.assertTrue(web_prepared.is_set())
            return 0

        worker.exec_playbook = Mock(side_effect=playbook)
        def bootstrap(*args):
            started.wait()
            return True

        worker.bootstrap_patroni = Mock(side_effect=bootstrap)
        self.assertTrue(worker.prepare_first_start({}, Mock(), Path("runtime"), {}, record))
        self.assertEqual({call.kwargs["tag"] for call in worker.exec_playbook.call_args_list}, {"api", "web", "metrics"})
        record.assert_any_call("telegraf", "succeeded", "ansible_succeeded")

    def test_cold_start_backs_up_after_api_and_waits_for_the_backup_before_returning(self):
        module = load_worker()
        worker = module.Worker.__new__(module.Worker)
        worker.prepare_first_start = Mock(return_value=True)
        worker.service = Mock()
        backup_started = Event()
        allow_backup_to_finish = Event()
        record = Mock()

        def playbook(run, _stack, root, dispatch, *, on_tick=None, **options):
            if dispatch == "backup-db.yml":
                backup_started.set()
                self.assertTrue(allow_backup_to_finish.wait(5))
                return 0
            self.assertEqual(dispatch, "deploy.yml")
            self.assertTrue(options["variables"]["albatross_workloads_prepared"])
            self.assertTrue(options["variables"]["albatross_run_initial_backup_separately"])
            self.assertFalse(backup_started.is_set())
            (root / "progress" / f"{run['run_id']}.json").write_text(json.dumps({
                "run_id": run["run_id"], "vpc_id": run["vpc_id"],
                "events": [{"step": "fastapi", "status": "succeeded"}],
            }))
            on_tick()
            self.assertTrue(backup_started.wait(5))
            return 0

        def verify(*args, **kwargs):
            self.assertTrue(backup_started.is_set())
            allow_backup_to_finish.set()

        worker.exec_playbook = Mock(side_effect=playbook)
        worker.verify_services = Mock(side_effect=verify)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "source").mkdir()
            (root / "progress").mkdir()
            (root / "source" / module.WORKLOAD_PREPARATION).touch()
            (root / "deployment.json").write_text(json.dumps({"all": {"vars": {"backup_bucket": "fixture-backup"}}}))
            run = {"run_id": str(uuid4()), "vpc_id": "vpc-fixture"}
            worker.start(run, Mock(), root, {"primary": ("primary", "db"), "standby": ("standby", "db_standby")},
                         "primary", record, installed=False)
        worker.service.assert_not_called()
        worker.verify_services.assert_called_once()
        record.assert_any_call("initial_backup", "succeeded", "ansible_succeeded")

    def test_retry_finishes_only_an_incomplete_backup_for_the_same_vpc(self):
        module = load_worker()
        worker = module.Worker.__new__(module.Worker)
        worker.workspace = Mock()
        worker.backup_deployment = Mock()
        stack = Mock()
        record = Mock()
        run = {"run_id": str(uuid4()), "vpc_id": "vpc-current", "retry_of": str(uuid4())}

        for vpc, statuses, expected in (
            ("vpc-previous", ["running"], False),
            ("vpc-current", ["running", "succeeded"], False),
            ("vpc-current", ["running", "failed"], True),
        ):
            with self.subTest(vpc=vpc, statuses=statuses):
                worker.backup_deployment.reset_mock()
                worker.workspace.deployments.return_value = {
                    "vpc_id": vpc, "events": [{"step": "initial_backup", "status": status} for status in statuses],
                }
                worker.retry_initial_backup(run, stack, Path("runtime"), record)
                self.assertEqual(worker.backup_deployment.called, expected)

    def test_existing_patroni_nodes_do_not_enroll_witness_or_bootstrap(self):
        module = load_worker()
        worker = module.Worker.__new__(module.Worker)
        worker.exec_playbook = Mock()
        stack = Mock()
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "progress").mkdir()
            for node in ("db-a", "db-c"):
                (root / "progress" / f"patroni-{node}.json").write_text('{"installed": true}')
            worker.bootstrap_patroni({}, stack, root, {
                "db-a": ("10.0.1.2", "db"), "db-c": ("10.0.2.2", "db_standby")
            }, Mock())
        stack.patroni_members.assert_not_called()
        worker.exec_playbook.assert_not_called()

    def test_database_bootstrap_inventory_is_readable_by_the_runner_uid(self):
        module = load_worker()
        worker = module.Worker.__new__(module.Worker)
        vpc = "vpc-11111111"
        primary, replica, witness = "i-11111111", "i-22222222", "i-33333333"
        members = {primary: "10.0.1.2", replica: "10.0.2.2", witness: "10.0.3.2"}
        stack = Mock(known_hosts="existing")
        stack.patroni_members.return_value = (witness, members)
        worker.patroni_bundle = Mock(return_value=Path("encrypted.yml"))

        @contextmanager
        def connect(_vpc, _nodes, directory):
            (directory / "known-hosts").write_text("witness host key")
            yield {witness: 2244}

        def execute(_run, _stack, root, _playbook, **_credentials):
            inventory = root / "db-ha" / "inventory.json"
            self.assertEqual(inventory.stat().st_mode & 0o777, 0o644)
            groups = json.loads(inventory.read_text())["all"]["children"]
            enrolled = groups["etcd_bootstrap"]["hosts"][witness]
            self.assertEqual(enrolled["ansible_port"], 2244)
            self.assertIn(f"HostKeyAlias={witness}", enrolled["ansible_ssh_common_args"])
            return 0

        stack.connections.side_effect = connect
        worker.exec_playbook = Mock(side_effect=execute)
        targets = {primary: (members[primary], "db"), replica: (members[replica], "db_standby")}
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "source").mkdir()
            (root / "source" / "deploy-patroni-bootstrap.yml").touch()
            (root / "progress").mkdir()
            (root / "known-hosts").write_text("existing keys")
            groups = {}
            for node, (address, role) in targets.items():
                (root / "progress" / f"patroni-{node}.json").write_text('{"installed": false}')
                groups[role] = {"hosts": {node: {
                    "ansible_host": address, "ansible_ssh_common_args": f"-o HostKeyAlias={node}",
                }}}
            (root / "deployment.json").write_text(json.dumps({"all": {"children": groups}}))
            worker.bootstrap_patroni({"vpc_id": vpc}, stack, root, targets, Mock())
        worker.exec_playbook.assert_called_once()
        self.assertEqual(stack.known_hosts, "existing")

    def test_database_bootstrap_rejects_a_witness_from_another_vpc(self):
        module = load_worker()
        from ipaddress import IPv4Network
        stack = module.Stack.__new__(module.Stack)
        stack.network = IPv4Network("10.0.0.0/16")
        stack.project = "albatross"
        vpc = "vpc-11111111"
        witness = "i-11111111"
        stack.outputs = Mock(return_value=(b"state", {"target_architecture": {"value": {
            "etcd_witness_id": witness, "etcd_members": {
                "primary": "10.0.1.2", "standby": "10.0.2.2", "witness": "10.0.3.2",
            },
        }}}, vpc, None))
        ec2 = {"InstanceId": witness, "VpcId": "vpc-22222222", "PrivateIpAddress": "10.0.3.2",
               "State": {"Name": "running"}, "Tags": [{"Key": "Project", "Value": "albatross"},
                                                     {"Key": "Role", "Value": "etcd"}]}
        stack.aws = Mock(return_value={"Reservations": [{"Instances": [ec2]}]})
        database = {"i-22222222": "10.0.1.2", "i-33333333": "10.0.2.2"}
        with self.assertRaisesRegex(module.Blocked, "database_bootstrap_topology"):
            stack.patroni_members(vpc, database)
        ec2["VpcId"] = vpc
        self.assertEqual(stack.patroni_members(vpc, database), (witness, {**database, witness: "10.0.3.2"}))


def load_worker():
    path = Path(__file__).resolve().parents[2] / "deploy" / "scripts" / "ansible-web-worker.py"
    spec = importlib.util.spec_from_file_location("ansible_web_worker", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@skipUnless(sys.platform == "linux", "The Ansible host worker uses Linux file locking")
class VaultGenerationTest(TestCase):
    def setUp(self):
        self.module = load_worker()
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.directory = self.root / "recovery" / "amazon"
        self.vault = self.directory / "workloads.vault.yml"
        self.password = self.directory / "vault-password"
        self.worker = self.module.Worker.__new__(self.module.Worker)
        self.worker.uid = f"{os.getuid()}:{os.getgid()}"
        self.worker.workspace = Mock()
        self.worker.workspace.has_successful_start.return_value = False
        self.worker.container = Mock(side_effect=lambda *arguments: ["docker", *arguments[-1]])
        self.worker.remove_container = Mock()
        self.stack = Mock()
        self.stack.id = "amazon"
        self.stack.config = {"vault": str(self.vault), "vault_password": str(self.password), "vault_generate": True}
        self.run = {"run_id": str(uuid4())}

    def encrypt(self, arguments, **_options):
        # ansible-vault 컨테이너 대신 같은 위치의 평문을 암호화된 것처럼 바꾼다.
        work = Path(self.worker.container.call_args.args[4][0][0])
        vault = work / self.vault.name
        vault.write_text("$ANSIBLE_VAULT;1.1;AES256\n" + vault.read_text())

    def test_creates_encrypted_vault_and_password_for_first_start(self):
        self.directory.mkdir(parents=True)
        with patch.object(self.module, "command", side_effect=self.encrypt) as run:
            self.assertTrue(self.worker.ensure_vault(self.run, self.stack, first_start=True))
        self.assertEqual(run.call_args.args[0][:2], ["docker", "encrypt"])
        self.assertEqual(self.worker.container.call_args.args[1], "none")
        for path in (self.vault, self.password):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertTrue(self.vault.read_bytes().startswith(b"$ANSIBLE_VAULT;"))
        self.assertEqual(self.directory.stat().st_mode & 0o777, 0o700)
        self.assertEqual(list(self.directory.parent.glob(".vault-*")), [])

    def test_vault_values_follow_the_agreed_defaults(self):
        captured = {}

        def encrypt(arguments, **options):
            work = Path(self.worker.container.call_args.args[4][0][0])
            captured.update(json.loads((work / self.vault.name).read_text()))
            self.encrypt(arguments)

        with patch.object(self.module, "command", side_effect=encrypt):
            self.worker.ensure_vault(self.run, self.stack, first_start=True)
        self.assertEqual(captured["api_first_superuser"], "admin@example.com")
        self.assertEqual(captured["api_uv_binary"], "/assets/uv")
        self.assertNotIn("telegraf_binary", captured)
        self.assertRegex(captured["db_app_name"], r"^[a-z_][a-z0-9_]{0,62}$")
        self.assertNotEqual(captured["db_app_role"], "postgres")
        passwords = {captured[key] for key in ("db_app_password", "api_secret_key", "api_first_superuser_password")}
        self.assertEqual(len(passwords), 3)

    def test_existing_pair_is_left_untouched(self):
        self.directory.mkdir(parents=True)
        self.vault.write_text("operator vault")
        self.password.write_text("operator password")
        with patch.object(self.module, "command") as run:
            self.assertFalse(self.worker.ensure_vault(self.run, self.stack, first_start=False))
        run.assert_not_called()
        self.assertEqual((self.vault.read_text(), self.password.read_text()), ("operator vault", "operator password"))

    def test_single_file_blocks_without_overwriting_it(self):
        self.directory.mkdir(parents=True)
        for kept in (self.vault, self.password):
            kept.write_text("operator value")
            with self.subTest(kept=kept.name), patch.object(self.module, "command") as run:
                with self.assertRaisesRegex(self.module.Blocked, "^credentials_missing$"):
                    self.worker.ensure_vault(self.run, self.stack, first_start=True)
                run.assert_not_called()
                self.assertEqual(kept.read_text(), "operator value")
                self.assertEqual(sorted(path.name for path in self.directory.iterdir()), [kept.name])
            kept.unlink()

    def test_blocks_when_services_exist_or_a_prior_run_succeeded(self):
        with patch.object(self.module, "command") as run:
            with self.assertRaisesRegex(self.module.Blocked, "^credentials_missing$"):
                self.worker.ensure_vault(self.run, self.stack, first_start=False)
            self.worker.workspace.has_successful_start.return_value = True
            with self.assertRaisesRegex(self.module.Blocked, "^credentials_missing$"):
                self.worker.ensure_vault(self.run, self.stack, first_start=True)
        run.assert_not_called()
        self.assertFalse(self.directory.exists())

    def test_never_generates_for_manual_or_cli_project_credentials(self):
        self.stack.config["vault_generate"] = False
        with self.assertRaisesRegex(self.module.Blocked, "^credentials_missing$"):
            self.worker.ensure_vault(self.run, self.stack, first_start=True)
        del self.stack.config["vault_generate"]
        with self.assertRaisesRegex(self.module.Blocked, "^credentials_missing$"):
            self.worker.ensure_vault(self.run, self.stack, first_start=True)
        self.assertFalse(self.directory.exists())

    def test_failed_encryption_leaves_no_files(self):
        with patch.object(self.module, "command", side_effect=self.module.subprocess.CalledProcessError(1, "docker")):
            with self.assertRaisesRegex(self.module.Blocked, "^vault_generation_failed$"):
                self.worker.ensure_vault(self.run, self.stack, first_start=True)
        self.assertFalse(self.directory.exists())
        self.assertEqual(list(self.directory.parent.glob(".vault-*")), [])

    def test_interrupted_publication_leaves_a_retryable_destination(self):
        def interrupt(_source, destination):
            self.assertEqual(destination, self.directory)
            self.assertFalse(self.directory.exists())
            raise SystemExit

        with patch.object(self.module, "command", side_effect=self.encrypt):
            with patch.object(Path, "rename", autospec=True, side_effect=interrupt), self.assertRaises(SystemExit):
                self.worker.ensure_vault(self.run, self.stack, first_start=True)
            self.assertFalse(self.vault.exists())
            self.assertFalse(self.password.exists())
            self.assertTrue(self.worker.ensure_vault(self.run, self.stack, first_start=True))

    def test_file_that_appears_during_generation_is_not_replaced(self):
        def encrypt(arguments, **options):
            self.encrypt(arguments)
            self.directory.mkdir()
            self.password.write_text("created meanwhile")

        with patch.object(self.module, "command", side_effect=encrypt):
            with self.assertRaisesRegex(self.module.Blocked, "^credentials_missing$"):
                self.worker.ensure_vault(self.run, self.stack, first_start=True)
        self.assertEqual(self.password.read_text(), "created meanwhile")
        self.assertFalse(self.vault.exists())

    def test_can_start_accepts_a_missing_pair_only_when_generation_is_allowed(self):
        config = dict(self.stack.config)
        self.assertTrue(self.module.vault_ready(config))
        self.assertFalse(self.module.vault_ready({**config, "vault_generate": False}))
        self.directory.mkdir(parents=True)
        self.vault.write_text("operator vault")
        self.assertFalse(self.module.vault_ready(config))
        self.password.write_text("operator password")
        self.assertTrue(self.module.vault_ready({**config, "vault_generate": False}))

    def test_patroni_ready_before_application_still_allows_first_vault(self):
        progress = self.root / "progress"
        progress.mkdir()
        self.worker.exec_playbook = Mock(return_value=0)
        targets = {
            "db-a": ("10.0.0.5", "db"), "db-c": ("10.0.0.6", "db_standby"),
            "api-a": ("10.0.0.7", "api"), "web-a": ("10.0.0.8", "web"),
        }
        active = json.dumps({"installed": True, "unit": "active", "listening": True})
        absent = json.dumps({"installed": False, "unit": "inactive", "listening": False})
        for name, sample in (("patroni-db-a", active), ("patroni-db-c", active),
                             ("fastapi-api-a", absent), ("nginx-web-a", absent)):
            (progress / f"{name}.json").write_text(sample)

        self.assertEqual(self.worker.inspect_services(self.run, self.stack, self.root, targets, "db-a", set()),
                         ("partial", False, True))
        (progress / "nginx-web-a.json").write_text(active)
        self.assertEqual(self.worker.inspect_services(self.run, self.stack, self.root, targets, "db-a", set()),
                         ("partial", False, False))

    def test_an_empty_stack_directory_does_not_hide_project_credentials(self):
        self.worker.ops = self.root
        self.worker.roots = {"workspace": self.root}
        self.worker.automatic = {"aws_home": str(self.root), "aws_profile": "default", "run_dir": str(self.root)}
        self.directory.mkdir(parents=True)
        project = self.directory.parent / "previous-project"
        project.mkdir()
        project_vault = project / self.vault.name
        project_vault.write_text("operator vault")
        project.joinpath(self.password.name).write_text("operator password")
        scope = Mock(project=project.name, lineage="lineage", region="ap-northeast-2", vpc_id="vpc-fixture",
                     account="000000000000", cidr="10.0.0.0/16")
        inventory = {"all": {"children": {"web": {"hosts": {"instance": {"ansible_user": "ec2-user"}}}}}}
        state = {"outputs": {"deployment_inventory": {"value": inventory}}}
        with (patch.object(self.module, "web_state_scope", return_value=scope),
              patch.object(self.module, "web_state_root", return_value=self.root),
              patch.object(self.module, "read_state", return_value=state)):
            config = self.worker.web_configuration({"stack_id": self.stack.id})
            self.assertEqual(config["vault"], str(project_vault))
            self.assertFalse(config["vault_generate"])
            self.assertTrue(self.module.vault_ready(config))

            self.password.write_text("stack password")
            config = self.worker.web_configuration({"stack_id": self.stack.id})
            self.assertEqual(config["vault_password"], str(self.password))
            self.assertFalse(self.module.vault_ready(config))

    def test_start_generates_before_the_playbook_and_records_it(self):
        worker = self.worker
        worker.console = self.root
        worker.revision = "a" * 64
        worker.stacks = {self.stack.id: self.stack}
        self.stack.reserve.return_value = nullcontext()
        self.stack.state.return_value = b"state"
        worker.prepare = Mock(return_value=nullcontext((b"state", {}, "database", set())))
        worker.inspect_services = Mock(return_value=("partial", False, True))
        worker.prepare_release = Mock(return_value=nullcontext())
        order = []
        worker.ensure_vault = Mock(side_effect=lambda *a, **kw: order.append("vault") or True)
        worker.start = Mock(side_effect=lambda *a, **k: order.append("start"))
        run_id = str(uuid4())
        worker.deploy({"run_id": run_id, "stack_id": "amazon", "source_kind": "release", "source_revision": worker.revision,
                       "action": "start", "vpc_id": "vpc-fixture"})
        self.assertEqual(order, ["vault", "start"])
        worker.ensure_vault.assert_called_once_with(worker.ensure_vault.call_args.args[0], self.stack, first_start=True)
        worker.workspace.record.assert_any_call(run_id, "deployment", "running", "vault_generated")


class DeploymentStoreHistoryTest(TestCase):
    def test_has_successful_start_ignores_stop_the_current_run_and_other_stacks(self):
        from app.ansible_workflow import DeploymentStore

        with TemporaryDirectory() as folder:
            store = DeploymentStore(folder)
            stop = store.submit("amazon", "stop-before-start", "a" * 64, None, action="stop")["run_id"]
            store.claim_deployment("amazon")
            store.record(stop, "deployment", "succeeded", "already_stopped", finished="succeeded")
            first = store.submit("amazon", "r1", "a" * 64, None)["run_id"]
            self.assertFalse(store.has_successful_start("amazon", first))
            store.claim_deployment("amazon")
            store.record(first, "deployment", "succeeded", "deployment_succeeded", finished="succeeded")
            second = store.submit("amazon", "r2", "a" * 64, None)["run_id"]
            self.assertFalse(store.has_successful_start("amazon", first))
            self.assertTrue(store.has_successful_start("amazon", second))
            self.assertFalse(store.has_successful_start("ubuntu", second))
