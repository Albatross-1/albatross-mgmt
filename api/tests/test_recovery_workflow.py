import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from app.ansible_workflow import DeploymentStore, WorkflowError, ec2_checks_ok, operation_for, scoped_instance


INSTANCE = "i-0123456789abcdef0"
OTHER = "i-1123456789abcdef0"
VPC = "vpc-0123456789abcdef0"
ACCOUNT = "111111111111"
STATE = b"test state"
DIGEST = hashlib.sha256(STATE).hexdigest()
IP = "10.0.1.10"
MANUAL = {"AutoRecover": "false", "AlbatrossManualRecovery": "true"}
ROOT = Path(__file__).resolve().parents[2]


def aws_instance(role="web", state="stopped", tags=None, account=ACCOUNT, vpc=VPC, instance=INSTANCE):
    return {"Reservations": [{"OwnerId": account, "Instances": [{
        "InstanceId": instance, "VpcId": vpc, "PrivateIpAddress": IP, "State": {"Name": state},
        "Tags": [{"Key": key, "Value": value} for key, value in {"Project": "project", "Role": role, **(tags or {})}.items()],
    }]}]}


def checks(instance=INSTANCE, system="ok"):
    return {"InstanceStatuses": [{
        "InstanceId": instance, "InstanceState": {"Name": "running"},
        "InstanceStatus": {"Status": "ok"}, "SystemStatus": {"Status": system},
    }]}


class PolicyTests(unittest.TestCase):
    def test_scope_requires_matching_owner_vpc_project_and_ip(self):
        self.assertEqual(scoped_instance(aws_instance(), INSTANCE, ACCOUNT, VPC, "project")[:2], ("stopped", "web"))
        for result, instance, project, ip in (
            (aws_instance(account="222222222222"), INSTANCE, "project", IP),
            (aws_instance(vpc="vpc-1123456789abcdef0"), INSTANCE, "project", IP),
            (aws_instance(role="db_restore"), INSTANCE, "project", IP),
            (aws_instance(role="etcd"), INSTANCE, "project", IP),
            (aws_instance(), INSTANCE, "other", IP),
            (aws_instance(), INSTANCE, "project", "10.0.1.11"),
            (aws_instance(), OTHER, "project", IP),
        ):
            with self.subTest(result=result, instance=instance, ip=ip):
                self.assertIsNone(scoped_instance(result, instance, ACCOUNT, VPC, project, private_ip=ip))

    def test_ec2_start_requires_manual_registration_and_auto_recovery_disabled(self):
        self.assertEqual(operation_for("stopped", "web", MANUAL), ("start_ec2", None))
        for tags in ({}, {"AutoRecover": "false"}, {"AlbatrossManualRecovery": "true"}):
            self.assertEqual(operation_for("stopped", "web", tags), (None, "manual_start_disabled"))
        self.assertIsNone(operation_for("pending", "web", MANUAL)[0])

    def test_restart_requires_service_or_target_failure_and_a_known_registration(self):
        self.assertEqual(operation_for("running", "web", {}, service_state="unhealthy", target_states=["healthy"]),
                         ("restart_nginx", None))
        self.assertEqual(operation_for("running", "api", {}, target_states=["unhealthy"]), ("restart_fastapi", None))
        self.assertIsNone(operation_for("running", "api", {}, service_state="unhealthy")[0])
        self.assertIsNone(operation_for("running", "api", {}, target_states=["initial"])[0])
        self.assertIsNone(operation_for("running", "api", {}, target_states=["healthy"])[0])

    def test_requires_both_ec2_checks_on_requested_node(self):
        self.assertTrue(ec2_checks_ok(checks(), INSTANCE))
        self.assertFalse(ec2_checks_ok(checks(OTHER), INSTANCE))
        self.assertFalse(ec2_checks_ok(checks(system="initializing"), INSTANCE))


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name)
        self.workspace = DeploymentStore(self.path)

    def accept(self, action="start_ec2", role="web", request=None, stack="stack", instance=INSTANCE, targets=()):
        return self.workspace.submit_recovery(
            stack, request or str(uuid4()), instance, action, account=ACCOUNT, vpc=VPC, role=role,
            state_digest=DIGEST, targets=targets, evidence={"ec2_state": "stopped"},
        )

    def running_intent(self):
        start = self.workspace.submit("stack", str(uuid4()), "revision", None)
        self.workspace.claim_deployment("stack")
        self.workspace.record(start["run_id"], "deployment", "succeeded", "ready", vpc=VPC, finished="succeeded")

    def test_server_results_are_attributed_once_and_never_enqueued(self):
        from app.failover_demo import sync_server_recovery
        from app.failover_demo_state import DemoNode, DemoResponse, DemoRun
        at = datetime.now(UTC)
        node = DemoNode(id=INSTANCE, name="web-a", zone="ap-northeast-2a")
        reply = DemoResponse(node=node, http_status=200, requested_at=at + timedelta(seconds=45))
        demo = DemoRun(run_id=uuid4(), stack_id="stack", vpc_id=VPC, target=node, kind="ec2",
                       edge_arn="edge", group_arn=f"arn:aws:elasticloadbalancing:ap-northeast-2:{ACCOUNT}:group",
                       phase="completed", started_at=at, outage_at=at + timedelta(seconds=5),
                       monitor_start_at=at + timedelta(seconds=25), ec2_running_at=at + timedelta(seconds=40),
                       recovered_response=reply, finished_at=at + timedelta(seconds=46))
        stack = SimpleNamespace(vpc_id=VPC, terraform_lineage="lab")
        with patch("app.failover_demo.selected_stack", return_value=stack), \
                patch("app.failover_demo.service_store", return_value=self.workspace):
            for invalid in ({"phase": "running"}, {"phase": "failed"}, {"workload": "db"},
                            {"kind": "service"}, {"monitor_start_at": None}, {"vpc_id": "old"},
                            {"recovered_response": reply.model_copy(update={"http_status": 502})},
                            {"recovered_response": reply.model_copy(update={"node": node.model_copy(update={"id": "peer"})})}):
                sync_server_recovery(demo.model_copy(update=invalid))
            self.assertEqual(self.workspace.recent_recovery("stack"), [])
            sync_server_recovery(demo)
            sync_server_recovery(demo)
        self.assertIsNone(self.workspace.claim_recovery("stack"))
        self.assertEqual([r["code"] for r in self.workspace.recovery_events(str(demo.run_id))],
                         ["monitor_start", "ec2_running", "ec2_recovered"])
        self.assertEqual(self.workspace.server_counts("stack", VPC, INSTANCE), {"manual": 0, "automatic": 1})
        for code in ("ec2_already_starting", "ec2_started"):
            self.accept()
            claimed = self.workspace.claim_recovery("stack")
            self.workspace.record_recovery(claimed["run_id"], code, "succeeded")
        self.assertEqual(self.workspace.server_counts("stack", VPC, INSTANCE), {"manual": 1, "automatic": 1})
        self.assertEqual(self.workspace.server_counts("stack", "old", INSTANCE), {"manual": 0, "automatic": 0})
        self.assertEqual(self.workspace.restart_counts("stack", VPC, INSTANCE), {"manual": 0, "automatic": 0})

    def test_first_deployment_enables_service_recovery_and_preserves_explicit_settings(self):
        self.workspace.set_recovery_policy("stack", VPC, OTHER, auto_restart=False, maintenance=True)
        start = self.workspace.submit("stack", str(uuid4()), "revision", None)
        self.workspace.claim_deployment("stack")
        self.workspace.record(start["run_id"], "terraform", "succeeded", "verified", vpc=VPC)
        self.workspace.record(start["run_id"], "deployment", "succeeded", "ready",
                              finished="succeeded", recovery_nodes=[INSTANCE, OTHER])
        self.assertTrue(self.workspace.recovery_policy("stack", VPC, INSTANCE)["auto_restart"])
        self.assertTrue(self.workspace.recovery_policy("stack", VPC, OTHER)["maintenance"])
        self.assertFalse(self.workspace.recovery_policy("stack", VPC, OTHER)["auto_restart"])

    def test_timeline_tracks_worker_steps_in_order(self):
        run = self.accept()
        self.workspace.claim_recovery("stack")
        self.workspace.record_recovery(run["run_id"], "ec2_checks_pending")
        self.workspace.record_recovery(run["run_id"], "ec2_started", "succeeded")
        self.assertEqual([event["code"] for event in self.workspace.recovery_events(run["run_id"])],
                         ["queued", "preflight", "ec2_checks_pending", "ec2_started"])

    def test_recovery_replays_and_conflicts_with_service_deployment(self):
        key = str(uuid4())
        job = self.accept(request=key)
        self.assertEqual(self.accept(request=key)["run_id"], job["run_id"])
        with self.assertRaisesRegex(WorkflowError, "idempotency_conflict"):
            self.accept(action="restart_nginx", request=key)
        with self.assertRaisesRegex(WorkflowError, "deployment_busy"):
            self.workspace.submit("stack", str(uuid4()), "revision", None)
        self.assertIsNone(self.workspace.claim_deployment("stack"))
        run = self.workspace.claim_recovery("stack")
        self.assertEqual(run["run_id"], job["run_id"])
        self.assertIsNone(self.workspace.claim_recovery("stack"))
        self.assertIsNone(self.workspace.recovery_run("different-stack", job["run_id"]))
        self.workspace.interrupted()
        self.assertEqual(self.workspace.recovery_run("stack", job["run_id"])["status"], "verification_required")
        self.assertFalse(self.workspace.recovery_busy("stack"))

    def test_finished_app_release_does_not_supply_or_override_lifecycle_intent(self):
        from app.deployments.releases import enqueue

        def update(vpc=VPC, result="succeeded"):
            with self.workspace.transaction(write=True) as db:
                enqueue(db, "stack", vpc, "web", "a" * 40, DIGEST)
            run = self.workspace.claim_deployment("stack")
            self.assertEqual(self.workspace.recovery_intent("stack", VPC), "unknown")
            self.workspace.record(run["run_id"], "deployment", result, "done", finished=result)

        def lifecycle(action, result):
            run = self.workspace.submit("stack", str(uuid4()), "revision", None, action=action)
            self.workspace.claim_deployment("stack")
            self.workspace.record(run["run_id"], "deployment", result, "done", vpc=VPC, finished=result)

        update()
        self.assertEqual(self.workspace.recovery_intent("stack", VPC), "unknown")
        self.running_intent()
        update(result="failed")
        self.assertEqual(self.workspace.recovery_intent("stack", VPC), "running")
        update("different-vpc")
        self.assertEqual(self.workspace.recovery_intent("stack", VPC), "unknown")
        lifecycle("stop", "succeeded")
        update()
        self.assertEqual(self.workspace.recovery_intent("stack", VPC), "stopped")
        lifecycle("start", "failed")
        update()
        self.assertEqual(self.workspace.recovery_intent("stack", VPC), "unknown")

    def test_deployment_intent_is_scoped_and_a_stop_request_blocks_immediately(self):
        self.assertEqual(self.workspace.recovery_intent("stack", VPC), "unknown")
        self.running_intent()
        self.assertEqual(self.workspace.recovery_intent("stack", VPC), "running")
        self.assertEqual(self.workspace.recovery_intent("stack", "different-vpc"), "unknown")
        self.workspace.submit("stack", str(uuid4()), "revision", None, action="stop")
        self.assertEqual(self.workspace.recovery_intent("stack", VPC), "stopped")
        with self.assertRaisesRegex(WorkflowError, "deployment_busy"):
            self.accept()

    def test_concurrent_requests_can_claim_only_one_active_operation(self):
        def submit(_):
            try:
                return self.accept()["run_id"]
            except WorkflowError:
                return None
        with ThreadPoolExecutor(max_workers=4) as pool:
            accepted = list(filter(None, pool.map(submit, range(4))))
        self.assertEqual(len(accepted), 1)
        with self.assertRaisesRegex(WorkflowError, "deployment_busy"):
            self.accept(stack="alias")

    def test_heartbeat_is_scoped_and_old_queue_cannot_execute(self):
        self.workspace.recovery_heartbeat(["stack"])
        self.assertTrue(self.workspace.recovery_available("stack"))
        self.assertFalse(self.workspace.recovery_available("other"))
        job = self.accept()
        with self.workspace.transaction(write=True) as connection:
            connection.execute("UPDATE recovery_runs SET created_at='2000-01-01T00:00:00+00:00'")
        self.assertIsNone(self.workspace.claim_recovery("stack"))
        self.assertEqual(self.workspace.recovery_run("stack", job["run_id"])["code"], "queue_expired")

    def test_maintenance_and_automatic_queue_are_scoped_to_each_instance(self):
        for instance in (INSTANCE, OTHER):
            self.workspace.set_recovery_policy("stack", VPC, instance, auto_restart=True, maintenance=False)
        run = self.workspace.submit_recovery("stack", str(uuid4()), INSTANCE, "restart_nginx",
                                             account=ACCOUNT, vpc=VPC, role="web", state_digest=DIGEST,
                                             targets=[], evidence={}, policy_revision=1)
        self.workspace.set_recovery_policy("stack", VPC, OTHER, auto_restart=True, maintenance=True)
        with self.workspace.transaction() as connection:
            # The old worker's query only selects manual queued jobs.
            self.assertIsNone(connection.execute("SELECT 1 FROM recovery_runs WHERE status='queued'").fetchone())
        self.assertEqual(self.workspace.claim_recovery("stack")["run_id"], run["run_id"])


def load_worker():
    spec = importlib.util.spec_from_file_location("ansible_recovery_worker", ROOT / "deploy/scripts/ansible-web-worker.py")
    module = importlib.util.module_from_spec(spec)
    if os.name == "nt":
        # Only the worker's AWS client and execution paths are mocked on Windows.
        with patch.dict(sys.modules, {"fcntl": SimpleNamespace()}):
            spec.loader.exec_module(module)
    else:
        spec.loader.exec_module(module)
    return module


class WorkerTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name)
        self.workspace = DeploymentStore(self.path)
        start = self.workspace.submit("stack", str(uuid4()), "revision", None)
        self.workspace.claim_deployment("stack")
        self.workspace.record(start["run_id"], "deployment", "succeeded", "ready", vpc=VPC, finished="succeeded")
        self.module = load_worker()
        self.worker = self.module.Worker.__new__(self.module.Worker)
        self.worker.workspace = self.workspace
        self.worker.worktree = True
        self.worker.probes = {"verify-example-deployment.yml": "---"}
        self.worker.uid = "1000:1000"
        self.stack = Mock(id="stack", project="project", transport="ssm", config={"ssh_key": __file__})
        self.stack.reserve.return_value = nullcontext()
        self.stack.state.return_value = STATE
        self.worker.stacks = {"stack": self.stack}

    def run_job(self, action, role, instance_state, *, tags=None, targets=(), readiness_code="service_recovered",
                elb_node=INSTANCE, instance=INSTANCE, automatic=False, preflight_state="unhealthy", elb_port=None):
        revision = None
        if automatic:
            self.workspace.set_recovery_policy("stack", VPC, instance, auto_restart=True, maintenance=False)
            revision = self.workspace.recovery_policy("stack", VPC, instance)["revision"]
        requested = self.workspace.submit_recovery(
            "stack", str(uuid4()), instance, action, account=ACCOUNT, role=role, vpc=VPC, state_digest=DIGEST,
            targets=targets, evidence={}, policy_revision=revision,
        )
        job = self.workspace.claim_recovery("stack")
        self.stack.outputs.return_value = (STATE, {
            "deployment_inventory": {"value": {"all": {"children": {
                role: {"hosts": {instance: {"ansible_host": IP}}}
            }}}}
        }, VPC, None)
        responses = {
            "get-caller-identity": {"Account": ACCOUNT},
            "describe-instances": aws_instance(role, instance_state, tags, instance=instance),
            "start-instances": {},
            "describe-instance-status": checks(instance),
            "describe-target-health": {
                "TargetHealthDescriptions": [{"Target": {"Id": elb_node, "Port": 80 if role == "web" else 8000},
                                              "TargetHealth": {"State": "healthy"}}],
            },
        }
        def aws(_, operation, *args):
            if operation == "describe-target-health" and self.worker.exec_playbook.call_count == 1:
                return {"TargetHealthDescriptions": [] if not preflight_state else [{
                    "Target": {"Id": elb_node, "Port": elb_port or (80 if role == "web" else 8000)},
                    "TargetHealth": {"State": preflight_state},
                }]}
            return responses[operation]
        self.stack.aws.side_effect = aws
        self.stack.inventory.return_value = ({instance: (IP, role)}, set())
        self.stack.connections.return_value = nullcontext({})

        def playbook(run, stack, root, dispatch, **kwargs):
            if dispatch == "/trusted/lifecycle.yml":
                self.assertEqual(kwargs["tag"], "recovery")
                self.assertEqual(kwargs["variables"], {"lifecycle_hosts": "all", "lifecycle_action": "recover",
                                                       "recovery_role": role, "recovery_instance": instance,
                                                       "recovery_automatic": automatic})
                (root / "progress/recovery-result.json").write_text(json.dumps({"code": readiness_code}), encoding="utf-8")
            return 0
        self.worker.exec_playbook = Mock(side_effect=playbook)
        with patch.object(self.module.os, "chown", create=True):
            self.worker.recover(job)
        return self.workspace.recovery_run("stack", requested["run_id"])

    def test_worker_dispatches_only_validated_drill_and_always_stops_load(self):
        self.workspace.recovery_heartbeat(["stack"], automatic=True, drills=True)
        self.workspace.set_recovery_policy("stack", VPC, INSTANCE, auto_restart=False, maintenance=True)
        outputs = {"deployment_inventory": {"value": {"all": {"children": {
            "web": {"hosts": {INSTANCE: {"ansible_host": IP}, OTHER: {"ansible_host": "10.0.1.12"}}}
        }}}}}
        self.stack.outputs.return_value = (STATE, outputs, VPC, None)
        self.stack.inventory.return_value = ({INSTANCE: (IP, "web")}, set())
        self.stack.connections.return_value = nullcontext({})
        responses = {"get-caller-identity": {"Account": ACCOUNT}, "describe-instances": aws_instance(state="running"),
                     "describe-instance-status": checks(), "describe-target-health": {"TargetHealthDescriptions": [
                         {"Target": {"Id": node, "Port": 80}, "TargetHealth": {"State": "healthy"}}
                         for node in (INSTANCE, OTHER)]}}
        self.stack.aws.side_effect = lambda service, operation, *args: responses[operation]
        for kind, phase, status in (("cpu", "finished", "completed"), ("memory", "safety", "safety"),
                                    ("combined", "service_failed", "safety"), ("fault", "inactive", "waiting")):
            settings = dict(revision=1, kind=kind, role="web", cpu=40 if kind in {"cpu", "combined"} else 0,
                            memory=45 if kind in {"memory", "combined"} else 0, seconds=60 if kind != "fault" else 0)
            self.workspace.submit_drill("stack", str(uuid4()), VPC, INSTANCE, settings, ACCOUNT, "web", DIGEST,
                                        [{"arn": "test", "id": INSTANCE, "port": 80}], "web-a")
            calls = []

            def execute(run, stack, root, dispatch, **kwargs):
                if kwargs["tag"] == "identity":
                    return 0
                self.assertEqual(kwargs["tag"], "drill")
                op = kwargs["variables"]["drill_op"]
                calls.append(op)
                sample = dict(at=datetime.now(UTC).isoformat(), cpu=22, memory=38, service=op != "fault",
                              phase={"start": "started", "stop": "stopped"}.get(op, phase))
                (root / "progress/drill-result.json").write_text(json.dumps(sample), encoding="utf-8")
                return 0

            self.worker.exec_playbook = execute
            with patch.object(self.module.os, "chown", create=True):
                self.worker.recover(self.workspace.claim_drill("stack"))
            row = self.workspace.drill_history("stack", VPC)[0][0]
            self.assertEqual(row["status"], status, row["code"])
            self.assertEqual(calls, ["fault"] if kind == "fault" else ["start", "poll", "stop"])
        self.assertFalse(self.workspace.recovery_policy("stack", VPC, INSTANCE)["auto_restart"])

    def test_drill_target_program_limits_allocation_and_never_restarts_a_fault(self):
        import textwrap
        source = (ROOT / "deploy/scripts/example-service-lifecycle.yml").read_text(encoding="utf-8")
        program = textwrap.dedent(source.split("            stdin: |\n")[-1].split("          register: drill_result")[0])
        compile(program, "drill-target", "exec")
        for role, unit in [("api", "fastapi.service"), ("web", "nginx.service")]:
            args = ["python", "fault", str(uuid4()), role, "0", "0", "0"]
            namespace = {}
            with patch.object(sys, "argv", args):
                exec(program.split('\nif op == "exercise":')[0], namespace)
            system = Mock(side_effect=["active", "", "inactive"])
            namespace.update(system=system, healthy=lambda: True)
            self.assertFalse(namespace["control"]()["service"])
            self.assertEqual(system.call_args_list[1].args, ("stop", unit))
            self.assertEqual(len(system.call_args_list), 3)
            namespace["memory"] = 65
            for total, free, expected in ((8192, 7000, 512), (512, 300, 44), (512, 230, 0)):
                self.assertEqual(namespace["allocation"]({"MemTotal": total*1024, "MemAvailable": free*1024}), expected)

    def test_patroni_join_requires_a_live_peer_leader_and_confirmed_streaming(self):
        import textwrap
        source = (ROOT / "deploy/scripts/example-service-lifecycle.yml").read_text(encoding="utf-8")
        program = textwrap.dedent(source.split("            stdin: |\n")[-1].split("          register: drill_result")[0])
        for role in ("db", "db_standby"):
            args = ["python", "join", str(uuid4()), role, "0", "0", "0", IP, "10.0.2.10", "10.0.2.10"]
            scope = {}
            with patch.object(sys, "argv", args):
                exec(program.split('\nif op == "exercise":')[0], scope)
            system = Mock(return_value="inactive")
            scope.update(system=system, time=Mock(), patroni=lambda *_: False)
            with self.assertRaisesRegex(ValueError, "peer leader"):
                scope["control"]()
            self.assertEqual(system.call_count, 1)
            system.side_effect = ["inactive", "enabled", "inactive", ""]
            scope.update(patroni=lambda *_: True, streaming=lambda: True)
            self.assertEqual(scope["control"]()["code"], "service_recovered")
            system.assert_called_with("start", "--no-block", "patroni.service")
            system.reset_mock()
            system.side_effect = ["active"]
            scope["streaming"] = lambda: False
            with self.assertRaisesRegex(ValueError, "active Patroni"):
                scope["control"]()
            self.assertEqual(system.call_count, 1)
            scope.update(op="fault", leader=IP, sql=lambda _: "")
            system.side_effect = ["active", "enabled"]
            with patch.object(scope["subprocess"], "run") as stop:
                with self.assertRaisesRegex(ValueError, "not caught up"):
                    scope["control"]()
                stop.assert_not_called()

    def test_stopped_instance_starts_only_once_and_waits_for_checks(self):
        run = self.run_job("start_ec2", "web", "stopped", tags=MANUAL)
        self.assertEqual((run["status"], run["code"]), ("succeeded", "ec2_started"))
        mutations = [call.args for call in self.stack.aws.call_args_list if call.args[1] == "start-instances"]
        self.assertEqual(mutations, [("ec2", "start-instances", "--instance-ids", INSTANCE)])
        self.worker.exec_playbook.assert_not_called()

    def test_database_start_only_calls_aws_for_the_selected_instance(self):
        for role, instance in (("db", INSTANCE), ("db_standby", OTHER)):
            with self.subTest(role=role):
                self.stack.aws.reset_mock()
                run = self.run_job("start_ec2", role, "stopped", tags=MANUAL, instance=instance)
                self.assertEqual((run["status"], run["code"]), ("succeeded", "ec2_started"))
                self.assertEqual([call.args for call in self.stack.aws.call_args_list], [
                    ("sts", "get-caller-identity"),
                    ("ec2", "describe-instances", "--instance-ids", instance),
                    ("ec2", "start-instances", "--instance-ids", instance),
                    ("ec2", "describe-instance-status", "--instance-ids", instance),
                ])
                self.stack.connections.assert_not_called()
                self.worker.exec_playbook.assert_not_called()

    def test_database_job_rejects_service_restart_before_any_aws_call(self):
        for role, action in (("db", "restart_nginx"), ("db_standby", "restart_fastapi")):
            with self.subTest(role=role, action=action):
                run = self.run_job(action, role, "running")
                self.assertEqual((run["status"], run["code"]), ("failed", "target_unregistered"))
                self.stack.aws.assert_not_called()
                self.worker.exec_playbook.assert_not_called()

    def test_claimed_auto_restart_obeys_maintenance_before_issuing_any_aws_call(self):
        self.workspace.set_recovery_policy("stack", VPC, INSTANCE, auto_restart=True, maintenance=False)
        request = self.workspace.submit_recovery("stack", str(uuid4()), INSTANCE, "restart_nginx",
                                                 account=ACCOUNT, vpc=VPC, role="web", state_digest=DIGEST,
                                                 targets=[], evidence={}, policy_revision=1)
        claimed = self.workspace.claim_recovery("stack")
        self.workspace.set_recovery_policy("stack", VPC, INSTANCE, auto_restart=True, maintenance=True)
        self.worker.recover(claimed)
        finished = self.workspace.recovery_run("stack", request["run_id"])
        self.assertEqual((finished["status"], finished["code"]), ("failed", "maintenance_active"))
        self.stack.aws.assert_not_called()

    def test_auto_restart_cooldown_survives_worker_restart(self):
        workspace = self.workspace
        workspace.set_recovery_policy("stack", VPC, INSTANCE, auto_restart=True, maintenance=False)
        args = dict(account=ACCOUNT, vpc=VPC, role="web", state_digest=DIGEST, targets=[], evidence={}, policy_revision=1)
        run = workspace.submit_recovery("stack", str(uuid4()), INSTANCE, "restart_nginx", **args)
        workspace.claim_recovery("stack")
        workspace.record_recovery(run["run_id"], "service_recovered", "succeeded")
        with self.assertRaisesRegex(WorkflowError, "auto_cooldown"):
            DeploymentStore(self.path).submit_recovery("stack", str(uuid4()), INSTANCE, "restart_nginx", **args)

    def test_three_attempts_per_hour_even_after_five_minute_cooldown(self):
        store = self.workspace
        store.set_recovery_policy("stack", VPC, INSTANCE, auto_restart=True, maintenance=False)
        args = dict(account=ACCOUNT, vpc=VPC, role="web", state_digest=DIGEST, targets=[], evidence={}, policy_revision=1)

        def submit():
            return store.submit_recovery("stack", str(uuid4()), INSTANCE, "restart_nginx", **args)

        for age in (45, 30, 15):
            run = submit()
            store.claim_recovery("stack")
            store.record_recovery(run["run_id"], "service_command_failed", "failed")
            with store.transaction(write=True) as db:
                at = (datetime.now(UTC) - timedelta(minutes=age)).isoformat()
                db.execute("UPDATE recovery_runs SET created_at=?, updated_at=? WHERE run_id=?",
                           (at, at, run["run_id"]))
        with self.assertRaisesRegex(WorkflowError, "auto_cooldown"):
            submit()
        with store.transaction(write=True) as db:
            db.execute("UPDATE recovery_runs SET created_at=? WHERE rowid=(SELECT MIN(rowid) FROM recovery_runs)",
                       ((datetime.now(UTC) - timedelta(minutes=61)).isoformat(),))
        self.assertEqual(submit()["trigger_kind"], "automatic")

    def test_removing_manual_registration_before_execution_prevents_start(self):
        run = self.run_job("start_ec2", "web", "stopped")
        self.assertEqual((run["status"], run["code"]), ("failed", "manual_start_disabled"))
        self.assertNotIn("start-instances", [call.args[1] for call in self.stack.aws.call_args_list])

    def test_nginx_only_runs_against_chosen_host_then_checks_its_target(self):
        run = self.run_job("restart_nginx", "web", "running", targets=[{"arn": "target-group", "id": INSTANCE, "port": 80}])
        self.assertEqual((run["status"], run["code"]), ("succeeded", "service_recovered"))
        self.assertEqual(self.stack.inventory.call_args.kwargs, {"action": "recover", "only": INSTANCE})
        self.stack.aws.assert_called_with("elbv2", "describe-target-health", "--target-group-arn", "target-group",
                                          "--targets", f"Id={INSTANCE},Port=80")

    def test_fastapi_reports_database_failure_without_claiming_recovery(self):
        for automatic in (False, True):
            with self.subTest(automatic=automatic):
                run = self.run_job("restart_fastapi", "api", "running", readiness_code="database_not_ready",
                                   targets=[{"arn": "target-group", "id": INSTANCE, "port": 8000}], automatic=automatic)
                self.assertEqual((run["status"], run["code"]), ("failed", "database_not_ready"))
                self.assertEqual(sum(call.args[1] == "describe-target-health" for call in self.stack.aws.call_args_list), 1)
                self.stack.aws.reset_mock()

    def test_registration_must_still_match_before_service_changes(self):
        for mismatch in ({"preflight_state": None}, {"preflight_state": "unused"},
                         {"preflight_state": "draining"}, {"elb_node": OTHER}, {"elb_port": 8080},
                         {"preflight_state": "healthy", "automatic": True}):
            with self.subTest(mismatch=mismatch):
                run = self.run_job("restart_nginx", "web", "running", **mismatch,
                                   targets=[{"arn": "target-group", "id": INSTANCE, "port": 80}])
                self.assertEqual((run["status"], run["code"]), ("failed", "target_changed"))
                self.worker.exec_playbook.assert_called_once()
                self.assertEqual(self.worker.exec_playbook.call_args.kwargs["tag"], "identity")

    def test_auto_restart_checks_ip_target_before_and_after_change(self):
        run = self.run_job("restart_fastapi", "api", "running", automatic=True, elb_node=IP,
                           targets=[{"arn": "target-group", "id": IP, "port": 8000}])
        self.assertEqual(run["code"], "service_recovered")
        self.assertEqual(sum(c.args[1] == "describe-target-health" for c in self.stack.aws.call_args_list), 2)

    def test_fastapi_ready_and_registered_target_healthy_completes(self):
        run = self.run_job("restart_fastapi", "api", "running",
                           targets=[{"arn": "target-group", "id": INSTANCE, "port": 8000}])
        self.assertEqual((run["status"], run["code"]), ("succeeded", "service_recovered"))
        self.stack.aws.assert_called_with("elbv2", "describe-target-health", "--target-group-arn", "target-group",
                                          "--targets", f"Id={INSTANCE},Port=8000")

    def test_healthy_alternate_node_does_not_verify_the_requested_node(self):
        self.stack.aws.return_value = {
            "TargetHealthDescriptions": [{"Target": {"Id": OTHER, "Port": 8000}, "TargetHealth": {"State": "healthy"}}],
        }
        self.assertFalse(self.worker.recovery_targets_healthy(
            self.stack, [{"arn": "target-group", "id": INSTANCE, "port": 8000}],
        ))

    @unittest.skipUnless(all(importlib.util.find_spec(name) for name in ("jinja2", "yaml")),
                         "Requires Ansible templating dependencies")
    def test_healthy_fastapi_with_db_failure_never_selects_the_restart_task(self):
        from jinja2 import Environment
        import yaml

        playbook = yaml.safe_load((ROOT / "deploy/scripts/example-service-lifecycle.yml").read_text(encoding="utf-8"))
        recovery = next(task for task in playbook[0]["tasks"] if "recovery" in task.get("tags", []))
        self.assertIn("never", recovery["tags"])
        self.assertEqual(recovery["when"], "lifecycle_action == 'recover'")
        tasks = {task["name"]: task for task in recovery["block"]}
        environment = Environment()
        environment.filters.update(bool=bool, to_json=json.dumps,
                                   intersect=lambda left, right: set(left) & set(right))
        environment.tests["failed"] = lambda result: result.get("failed", False)
        decision = environment.from_string(tasks["복구 판단"]["ansible.builtin.set_fact"]["recovery_code"])
        restart = environment.compile_expression(tasks["서비스 시작 또는 재시작"]["when"])
        report = environment.from_string(tasks["확인 결과 기록"]["ansible.builtin.copy"]["content"])
        unit = {"rc": 0, "stdout_lines": ["LoadState=loaded", "ActiveState=inactive"]}
        healthy = decision.render(unit=unit, health_before={"status": 200}, recovery_automatic=True).strip()
        self.assertEqual(healthy, "already_healthy")
        self.assertFalse(restart(recovery_code=healthy))
        self.assertEqual(json.loads(report.render(recovery_role="api", recovery_code=healthy, db_after={"status": 503})),
                         {"code": "database_not_ready"})
        down = decision.render(unit=unit, health_before={"status": -1}, recovery_automatic=True).strip()
        self.assertTrue(restart(recovery_code=down))

    @unittest.skipUnless(os.name == "posix" and shutil.which("ansible-playbook"), "Requires Ansible on Linux")
    def test_recovery_playbook_syntax(self):
        subprocess.run(
            ["ansible-playbook", "--syntax-check", "-i", f"{INSTANCE},", "-e",
             json.dumps({"lifecycle_hosts": "all", "lifecycle_action": "recover",
                         "recovery_role": "web", "recovery_instance": INSTANCE}), "--tags", "recovery",
             str(ROOT / "deploy/scripts/example-service-lifecycle.yml")], check=True,
        )
