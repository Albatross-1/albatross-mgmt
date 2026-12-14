import hashlib
import json
import os
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import auth, recovery_api
from app.ansible_workflow import DeploymentStore
from app.stacks import StackConfig
from app.terraform_execution import ExecutionError

from test_recovery_workflow import ACCOUNT, INSTANCE, IP, MANUAL, OTHER, VPC, aws_instance, checks


BASE = "/api/stacks/fixture/recovery"
ORIGIN = "http://testserver"


class RecoveryApiTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.stack = StackConfig(stack_id="fixture", display_name="Fixture", project="project",
                                 region="ap-northeast-2", vpc_id=VPC, vpc_owner=ACCOUNT)
        roles = {"web": INSTANCE, "api": INSTANCE, "db": INSTANCE, "db_standby": OTHER}
        (root / "terraform.tfstate").write_text(json.dumps({
            "outputs": {
                "vpc_id": {"value": VPC},
                "deployment_inventory": {"value": {"all": {"children": {
                    role: {"hosts": {instance: {"ansible_host": IP}}} for role, instance in roles.items()
                }}}},
            },
        }), encoding="utf-8")
        state_digest = hashlib.sha256((root / "terraform.tfstate").read_bytes()).hexdigest()
        self.reserve = Mock(side_effect=nullcontext)
        self.runner = SimpleNamespace(root=root, reserve=self.reserve,
                                      target=SimpleNamespace(workload_aws_account_id=ACCOUNT),
                                      verified_state=lambda: SimpleNamespace(digest=state_digest))
        self.store = DeploymentStore(root)
        start = self.store.submit(self.stack.stack_id, str(uuid4()), "fixture", None)
        self.store.claim_deployment(self.stack.stack_id)
        self.store.record(start["run_id"], "deployment", "succeeded", "verified", vpc=VPC, finished="succeeded")
        self.store.recovery_heartbeat([self.stack.stack_id])
        self.ec2 = Mock(spec_set=["describe_vpcs", "describe_instances", "describe_instance_status", "start_instances"])
        self.ec2.describe_vpcs.return_value = {"Vpcs": [{"VpcId": VPC, "OwnerId": ACCOUNT}]}
        self.ec2.describe_instances.return_value = aws_instance(tags=MANUAL)
        self.ec2.describe_instance_status.return_value = checks()
        self.monitoring = Mock(return_value=SimpleNamespace(services=[]))
        self.traffic = Mock(return_value=SimpleNamespace(vpc_id=VPC, edges=[], health=[]))

        self.enterContext(patch.dict(os.environ, {
            "MGMT_ENV": "prod", "MGMT_AUTH_ORIGIN": ORIGIN, "AWS_EC2_METADATA_DISABLED": "true",
            "MGMT_ANSIBLE_WEB_STATE_DIR": str(root),
        }))
        self.enterContext(patch.object(auth, "session_is_active", return_value=True))
        self.enterContext(patch.object(recovery_api, "selected_stack",
                                      side_effect=lambda stack_id: self.stack if stack_id == self.stack.stack_id else None))
        self.enterContext(patch.object(recovery_api, "service_store", return_value=self.store))
        self.load_runner = self.enterContext(patch.object(recovery_api, "load_runner", return_value=self.runner))
        self.enterContext(patch.object(recovery_api, "demo_active", return_value=False))
        app = FastAPI()
        app.include_router(recovery_api.make_router(lambda _: self.ec2, self.monitoring, self.traffic))
        self.client = self.enterContext(TestClient(app))
        self.client.cookies.set(auth.SESSION_COOKIE, "a" * 43)
        self.addCleanup(self.ec2.start_instances.assert_not_called)

    def register_new_vpc(self, *, matching_lineage=True):
        lineage = uuid4()
        self.stack = self.stack.model_copy(update={
            "vpc_mode": "new", "configuration_id": "target-v2-amazon",
            "terraform_lineage": lineage, "vpc_id": None, "vpc_owner": None,
        })
        base = self.runner.root
        state = json.loads((base / "terraform.tfstate").read_bytes())
        state.update({
            "version": 4, "serial": 1,
            "lineage": str(lineage if matching_lineage else uuid4()),
            "resources": [{"mode": "managed", "type": "aws_vpc", "instances": [{"attributes": {
                "id": VPC, "owner_id": ACCOUNT, "cidr_block": "10.0.0.0/16",
                "arn": f"arn:aws:ec2:{self.stack.region}:{ACCOUNT}:vpc/{VPC}",
                "tags": {"Project": self.stack.project},
            }}]}],
        })
        state["outputs"]["management_env"] = {"value": {
            "AWS_REGION": self.stack.region, "MGMT_AWS_PROJECT": self.stack.project,
        }}
        self.runner.root = base / self.stack.stack_id
        self.runner.root.mkdir()
        path = self.runner.root / "terraform.tfstate"
        path.write_text(json.dumps(state), encoding="utf-8")
        self.runner.verified_state = lambda: SimpleNamespace(digest=hashlib.sha256(path.read_bytes()).hexdigest())
        self.runner.target.workload_aws_account_id = None
        self.enterContext(patch.dict(os.environ, {"MGMT_WEB_STACKS_FILE": str(base / "web-stacks.json")}))

    def status(self, instance_id=INSTANCE):
        return self.client.get(BASE + "/targets", params={"instance_id": instance_id})

    def submit(self, action="start_ec2", key=None, origin=ORIGIN, **extra):
        return self.client.post(
            BASE + "/runs", headers={"Origin": origin, "Idempotency-Key": str(key or uuid4())},
            json={"instance_id": INSTANCE, "action": action, **extra},
        )

    def expect(self, response, status):
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def set_policy(self, revision, *, auto_restart=True, maintenance=False, origin=ORIGIN, instance=INSTANCE, vpc=VPC):
        return self.client.put(
            f"{BASE}/targets/{instance}/policy", headers={"Origin": origin},
            json={"vpc": vpc, "revision": revision, "auto_restart": auto_restart, "maintenance": maintenance},
        )

    def service_failure(self, role, state):
        name, port = ("Nginx", 80) if role == "web" else ("FastAPI", 8000)
        self.ec2.describe_instances.return_value = aws_instance(role=role, state="running")
        self.monitoring.return_value.services = [
            SimpleNamespace(kind="service", state=state, node_id=INSTANCE, name=name,
                            sample_at=datetime.now(UTC).timestamp() - 20),
        ]
        group = "fixture-service-group"
        self.traffic.return_value = SimpleNamespace(
            vpc_id=VPC, edges=[SimpleNamespace(groups=[SimpleNamespace(arn=group)])],
            health=[SimpleNamespace(group_arn=group, targets=[
                SimpleNamespace(id=INSTANCE, node_id=INSTANCE, port=port, state="unhealthy"),
            ])],
        )

    def test_automatic_policy_is_scoped_and_explicitly_enabled(self):
        default = self.expect(self.status(), 200)["policy"]
        self.assertFalse(default["auto_restart"])
        self.assertFalse(default["automatic_available"])
        self.expect(self.set_policy(0, origin="http://different.invalid"), 403)
        self.expect(self.set_policy(0, vpc="vpc-1123456789abcdef0"), 409)
        self.ec2.describe_instances.return_value = aws_instance(role="db")
        self.expect(self.set_policy(0), 404)
        self.ec2.describe_instances.return_value = aws_instance()
        policy = self.expect(self.set_policy(0), 200)
        self.assertTrue(policy["auto_restart"])
        self.expect(self.set_policy(0, maintenance=True), 409)
        self.assertEqual(self.expect(self.status(), 200)["policy"], policy)

    def test_auto_recovery_requires_consecutive_failures_and_a_compatible_worker(self):
        self.service_failure("web", "unhealthy")
        self.expect(self.set_policy(0), 200)
        poll = lambda previous: recovery_api.poll_automatic_recovery(previous, lambda _: self.ec2, self.monitoring, self.traffic)
        self.assertEqual(poll({}), {})
        self.store.recovery_heartbeat(["fixture"], automatic=True)
        self.ec2.describe_instances.return_value = aws_instance(state="running", tags={"Name": "web-a"})
        previous = poll({})
        self.assertTrue(previous)
        self.assertEqual(self.store.recent_recovery("fixture"), [])
        first = self.monitoring.return_value.services[0].sample_at
        previous = poll(previous)  # Same scrape, even though ALB is still unhealthy.
        self.assertEqual(self.store.recent_recovery("fixture"), [])
        self.monitoring.return_value.services[0].sample_at += 15
        poll(previous)
        [run] = self.expect(self.client.get(BASE + "/runs"), 200)["runs"]
        self.assertEqual((run["instance_id"], run["action"], run["trigger_kind"], run["status"]),
                         (INSTANCE, "restart_nginx", "automatic", "queued"))
        self.assertEqual(run["evidence"]["server_name"], "web-a")
        self.assertEqual(run["evidence"]["first_observed_at"], datetime.fromtimestamp(first, UTC).isoformat())
        self.assertEqual(run["evidence"]["observed_at"], datetime.fromtimestamp(first + 15, UTC).isoformat())
        self.assertTrue(self.expect(self.set_policy(1, maintenance=True), 200)["maintenance"])
        self.assertIsNone(self.store.claim_recovery("fixture"))
        self.assertEqual(self.store.recovery_run("fixture", run["run_id"])["code"], "maintenance_active")
        self.assertEqual(poll(previous), {})

    def test_fastapi_auto_recovery_ignores_db_only_failure_and_starts_for_liveness_failure(self):
        self.store.recovery_heartbeat(["fixture"], automatic=True)
        self.service_failure("api", "healthy")
        self.expect(self.set_policy(0), 200)
        poll = lambda previous: recovery_api.poll_automatic_recovery(previous, lambda _: self.ec2, self.monitoring, self.traffic)
        self.assertEqual(poll(poll({})), {})
        self.assertEqual(self.store.recent_recovery("fixture"), [])
        self.service_failure("api", "unhealthy")
        previous = poll({})
        self.monitoring.return_value.services[0].sample_at += 15
        poll(previous)
        [run] = self.store.recent_recovery("fixture")
        self.assertEqual((run["action"], run["trigger_kind"]), ("restart_fastapi", "automatic"))

    def test_auto_recovery_requires_same_group_and_target_on_distinct_scrapes(self):
        self.store.recovery_heartbeat(["fixture"], automatic=True)
        self.service_failure("web", "unhealthy")
        self.expect(self.set_policy(0), 200)
        def poll(previous):
            return recovery_api.poll_automatic_recovery(previous, lambda _: self.ec2, self.monitoring, self.traffic)

        previous = poll({})
        service = self.monitoring.return_value.services[0]
        traffic = self.traffic.return_value
        service.sample_at += 5
        traffic.edges[0].groups[0].arn = traffic.health[0].group_arn = "new-group"
        previous = poll(previous)
        service.sample_at += 5
        traffic.health[0].targets[0].id = IP
        previous = poll(previous)
        self.assertEqual(self.store.recent_recovery("fixture"), [])
        service.sample_at += 5
        poll(previous)
        [run] = self.store.recent_recovery("fixture")
        self.assertEqual(json.loads(run["targets"]),
                         [{"id": IP, "arn": "new-group", "port": 80, "state": "unhealthy"}])

    def test_missing_or_older_scrape_does_not_count_as_another_failure(self):
        self.store.recovery_heartbeat(["fixture"], automatic=True)
        self.service_failure("web", "unhealthy")
        self.expect(self.set_policy(0), 200)
        def poll(previous):
            return recovery_api.poll_automatic_recovery(previous, lambda _: self.ec2, self.monitoring, self.traffic)

        first = poll({})
        service = self.monitoring.return_value.services[0]
        service.sample_at -= 1
        self.assertEqual(poll(first), {})
        service.sample_at = None
        self.assertEqual(poll(first), {})
        self.assertEqual(self.store.recent_recovery("fixture"), [])

    def test_service_counts_ignore_non_changes_and_are_scoped(self):
        self.service_failure("web", "unhealthy")
        for outcome in ("already_healthy", "service_recovered", "database_not_ready"):
            run = self.expect(self.submit("restart_nginx"), 202)
            self.store.claim_recovery("fixture")
            self.store.record_recovery(run["run_id"], outcome,
                                       "failed" if outcome == "database_not_ready" else "succeeded")
        self.assertEqual(self.expect(self.status(), 200)["counts"], {"manual": 1, "automatic": 0})
        self.assertEqual(self.store.restart_counts("other", VPC, INSTANCE)["manual"], 0)
        self.assertEqual(self.store.restart_counts("fixture", "other", INSTANCE)["manual"], 0)
        self.assertEqual(self.store.restart_counts("fixture", VPC, OTHER)["manual"], 0)

    def test_summary_spans_the_full_vpc_and_excludes_pending_work_from_mean(self):
        self.service_failure("web", "unhealthy")
        empty = self.expect(self.client.get(BASE + "/runs"), 200)["summary"]
        self.assertEqual(empty["total"], 0)
        self.assertIsNone(empty["mean_seconds"])
        for index in range(14):
            run = self.expect(self.submit("restart_nginx"), 202)
            self.store.claim_recovery("fixture")
            status = "succeeded" if index < 12 else "failed" if index == 12 else "verification_required"
            self.store.record_recovery(run["run_id"], "service_recovered" if index < 12 else "target_changed", status)
        with self.store.transaction(write=True) as db:
            db.execute("""UPDATE recovery_runs SET created_at='2026-01-01T23:59:59.999900+00:00',
                updated_at='2026-01-02T00:00:31.010000+00:00' WHERE status='succeeded'""")
        self.expect(self.submit("restart_nginx"), 202)
        history = self.expect(self.client.get(BASE + "/runs"), 200)
        self.assertEqual(len(history["runs"]), 12)
        self.assertEqual(history["summary"], {
            "total": 15, "succeeded": 12, "failed": 1, "unverified": 1, "mean_seconds": 32,
        })
        self.assertEqual(self.store.recovery_summary("fixture", "other")["total"], 0)
        self.assertEqual(self.store.recovery_summary("other", VPC)["total"], 0)

    def test_demo_blocks_automatic_and_manual_restart(self):
        self.service_failure("web", "unhealthy")
        self.store.recovery_heartbeat(["fixture"], automatic=True)
        self.expect(self.set_policy(0), 200)
        with patch.object(recovery_api, "demo_active", return_value=True):
            self.assertEqual(self.expect(self.status(), 200)["reason"], "failover_demo_busy")
            self.expect(self.submit("restart_nginx"), 409)
            poll = recovery_api.poll_automatic_recovery
            self.assertEqual(poll({}, lambda _: self.ec2, self.monitoring, self.traffic), {})
            self.assertEqual(self.store.recent_recovery("fixture"), [])

    def test_new_vpc_uses_applied_state_for_recovery_and_history(self):
        self.register_new_vpc()
        candidate = self.expect(self.status(), 200)
        self.assertEqual((candidate["vpc"], candidate["action"]), (VPC, "start_ec2"))
        run = self.expect(self.submit(), 202)
        self.assertEqual(run["vpc"], VPC)
        history = self.expect(self.client.get(BASE + "/runs"), 200)
        self.assertEqual(history["runs"], [run])
        self.assertEqual(history["events"][run["run_id"]], [{"at": run["created_at"], "code": "queued"}])
        self.assertEqual(self.expect(self.client.get(BASE + "/runs/" + run["run_id"]), 200), run)
        self.load_runner.assert_called_with(self.stack)

    def test_new_vpc_rejects_state_from_another_lineage(self):
        self.register_new_vpc(matching_lineage=False)
        self.assertEqual(self.expect(self.status(), 409)["detail"]["code"], "recovery_unavailable")
        self.assertEqual(self.expect(self.submit(), 409)["detail"]["code"], "recovery_unavailable")
        self.ec2.describe_vpcs.assert_not_called()
        self.load_runner.assert_not_called()

    def test_new_vpc_queues_nginx_restart_only_after_matching_the_aws_account(self):
        self.register_new_vpc()
        self.ec2.describe_instances.return_value = aws_instance(role="web", state="running")
        group_arn = "fixture-web-group"
        self.traffic.return_value = SimpleNamespace(
            vpc_id=VPC, edges=[SimpleNamespace(groups=[SimpleNamespace(arn=group_arn)])],
            health=[SimpleNamespace(group_arn=group_arn, targets=[
                SimpleNamespace(id=INSTANCE, node_id=INSTANCE, port=80, state="unhealthy"),
            ])],
        )
        self.ec2.describe_vpcs.return_value["Vpcs"][0]["OwnerId"] = "222222222222"
        self.assertEqual(self.expect(self.status(), 404)["detail"]["code"], "target_unregistered")
        self.ec2.describe_instances.assert_not_called()

        self.ec2.describe_vpcs.return_value["Vpcs"][0]["OwnerId"] = ACCOUNT
        self.assertEqual(self.expect(self.status(), 200)["action"], "restart_nginx")
        run = self.expect(self.submit(action="restart_nginx"), 202)
        self.assertEqual((run["vpc"], run["instance_id"], run["action"]), (VPC, INSTANCE, "restart_nginx"))
        self.assertEqual(run["evidence"]["target_states"], ["unhealthy"])

    def test_new_vpc_accepts_start_only_for_the_registered_stopped_database_members(self):
        self.register_new_vpc()
        for role, instance in (("db", INSTANCE), ("db_standby", OTHER)):
            with self.subTest(role=role):
                self.ec2.describe_instances.return_value = aws_instance(role, "running", MANUAL, instance=instance)
                target = self.expect(self.status(instance), 200)
                self.assertEqual((target["action"], target["reason"]), (None, "ec2_already_running"))
                self.assertEqual(self.expect(self.submit(instance_id=instance), 409)["detail"]["code"],
                                 "ec2_already_running")

                self.ec2.describe_instances.return_value = aws_instance(role, instance=instance)
                self.assertEqual(self.expect(self.status(instance), 200)["reason"], "manual_start_disabled")

                self.ec2.describe_instances.return_value = aws_instance(role, tags=MANUAL, instance=instance)
                self.assertEqual(self.expect(self.status(instance), 200)["action"], "start_ec2")
                rejected = self.expect(self.submit(action="restart_fastapi", instance_id=instance), 409)
                self.assertEqual(rejected["detail"]["code"], "action_changed")
                run = self.expect(self.submit(instance_id=instance), 202)
                self.assertEqual((run["instance_id"], run["role"], run["action"]), (instance, role, "start_ec2"))
                self.assertEqual(self.store.claim_recovery("fixture")["run_id"], run["run_id"])
                self.store.record_recovery(run["run_id"], "ec2_started", "succeeded")
        self.monitoring.assert_not_called()
        self.traffic.assert_not_called()

    def test_stopped_database_member_must_be_in_the_matching_terraform_group(self):
        self.ec2.describe_instances.return_value = aws_instance("db_standby", tags=MANUAL, instance=INSTANCE)
        self.assertEqual(self.expect(self.submit(), 404)["detail"]["code"], "target_unregistered")

    def test_scope_accepts_one_start_and_replays_while_execution_lock_is_held(self):
        candidate = self.status()
        self.assertEqual(self.expect(candidate, 200)["action"], "start_ec2")
        self.assertEqual(candidate.headers["Cache-Control"], "no-store")
        self.monitoring.assert_not_called()
        self.traffic.assert_not_called()
        key = uuid4()
        run = self.expect(self.submit(key=key), 202)
        self.assertEqual(run["status"], "queued")
        self.reserve.side_effect = ExecutionError("state_busy")
        self.assertEqual(self.expect(self.submit(key=key), 202), run)
        self.assertEqual(self.expect(self.client.get(BASE + "/runs"), 200)["runs"], [run])
        self.assertEqual(self.expect(self.client.get(BASE + "/runs/" + run["run_id"]), 200), run)
        self.assertNotIn("account", run)
        self.assertNotIn("state_digest", run)

    def test_requires_session_same_origin_uuid_and_allowed_payload(self):
        self.client.cookies.clear()
        self.expect(self.submit(), 401)
        self.client.cookies.set(auth.SESSION_COOKIE, "a" * 43)
        self.expect(self.submit(origin="http://different.invalid"), 403)
        self.expect(self.submit(key="invalid"), 422)
        self.expect(self.submit(action="reboot_ec2"), 422)
        self.expect(self.submit(command="unexpected"), 422)
        self.ec2.describe_vpcs.assert_not_called()
        self.assertEqual(self.expect(self.client.get(BASE + "/runs"), 200)["runs"], [])

    def test_rechecks_current_scope_and_operating_intent_before_queueing(self):
        self.assertEqual(self.expect(self.status(), 200)["action"], "start_ec2")
        self.ec2.describe_instances.return_value = aws_instance(account="222222222222", tags=MANUAL)
        self.assertEqual(self.expect(self.submit(), 404)["detail"]["code"], "target_unregistered")
        self.store.submit("fixture", str(uuid4()), "fixture", None, action="stop")
        self.assertEqual(self.expect(self.submit(), 409)["detail"]["code"], "deployment_busy")
        self.store.claim_deployment("fixture")
        stop = self.store.active("fixture")
        self.store.record(stop["run_id"], "deployment", "succeeded", "verified", vpc=VPC, finished="succeeded")
        self.assertEqual(self.expect(self.submit(), 409)["detail"]["code"], "intent_stopped")

    def test_checks_selected_fastapi_target_with_real_http_routing(self):
        self.ec2.describe_instances.return_value = aws_instance(role="api", state="running")
        self.monitoring.return_value.services = [
            SimpleNamespace(kind="collector", state="unhealthy", node_id=INSTANCE, name="Telegraf"),
        ]
        group_arn = "fixture-api-group"
        self.traffic.return_value = SimpleNamespace(
            vpc_id=VPC, edges=[SimpleNamespace(groups=[SimpleNamespace(arn=group_arn)])],
            health=[SimpleNamespace(group_arn=group_arn, targets=[
                SimpleNamespace(id=INSTANCE, node_id=INSTANCE, port=8000, state="healthy"),
                SimpleNamespace(id=OTHER, node_id=OTHER, port=8000, state="unhealthy"),
            ])],
        )
        self.assertIsNone(self.expect(self.status(), 200)["action"])
        self.traffic.return_value.health[0].targets[0].state = "unhealthy"
        self.assertEqual(self.expect(self.status(), 200)["action"], "restart_fastapi")
        self.assertEqual(self.expect(self.submit(action="restart_nginx"), 409)["detail"]["code"], "action_changed")
        run = self.expect(self.submit(action="restart_fastapi"), 202)
        self.assertEqual(run["evidence"]["target_states"], ["unhealthy"])
        stored = self.store.recovery_run("fixture", run["run_id"])
        self.assertEqual([target["id"] for target in json.loads(stored["targets"])], [INSTANCE])
