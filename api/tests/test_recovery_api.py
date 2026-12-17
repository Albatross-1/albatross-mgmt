import hashlib
import json
import os
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.recovery import service as recovery_service
from app import auth, recovery_api, failover_demo as demo, failover_demo_recovery as monitors
from botocore.exceptions import ClientError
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
        self.ec2 = Mock(spec_set=["describe_vpcs", "describe_instances", "describe_instance_status", "start_instances",
                                  "create_tags", "delete_tags"])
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
        self.enterContext(patch.object(recovery_service, "selected_stack",
                                      side_effect=lambda stack_id: self.stack if stack_id == self.stack.stack_id else None))
        self.enterContext(patch.object(recovery_service, "service_store", return_value=self.store))
        self.load_runner = self.enterContext(patch.object(recovery_api, "load_runner", return_value=self.runner))
        self.enterContext(patch.object(recovery_service, "load_runner", self.load_runner))
        self.enterContext(patch.object(recovery_service, "demo_active", return_value=False))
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

    def test_server_switch_compare_and_set_does_not_change_service_policy(self):
        target = aws_instance(state="running")
        node = target["Reservations"][0]["Instances"][0]
        node["RootDeviceType"] = "ebs"
        self.ec2.describe_instances.return_value = target
        self.ec2.create_tags.side_effect = lambda Resources, Tags: node["Tags"].extend(Tags)
        self.ec2.delete_tags.side_effect = lambda Resources, Tags: [node["Tags"].remove(t) for t in Tags]

        def switch(expected, origin=ORIGIN):
            return self.client.put(f"{BASE}/targets/{INSTANCE}/server-policy", headers={"Origin": origin},
                                   json=dict(vpc=VPC, expected=expected, automatic=expected == "manual"))

        policy = self.status().json()["policy"]
        self.expect(switch("automatic", "http://elsewhere"), 403)
        with patch.object(recovery_service, "demo_active", return_value=True):
            self.expect(switch("automatic"), 409)
        self.ec2.create_tags.assert_not_called()
        self.assertEqual(self.expect(switch("automatic"), 200)["server_mode"], "manual")
        self.expect(switch("automatic"), 409)
        self.assertEqual(self.status().json()["server_mode"], "manual")
        self.assertEqual(self.expect(switch("manual"), 200)["server_mode"], "automatic")
        self.assertEqual(self.status().json()["policy"], policy)
        node["Tags"].append({"Key": "AutoRecover", "Value": "false"})
        self.expect(switch("automatic"), 409)
        self.assertEqual(self.status().json()["server_mode"], "custom")
        for mutate in (self.ec2.create_tags, self.ec2.delete_tags):
            mutate.assert_called_once_with(Resources=[INSTANCE], Tags=[{"Key": k, "Value": v} for k, v in MANUAL.items()])

    def test_manual_server_demo_allows_only_observed_stopped_target(self):
        run = SimpleNamespace(stack_id="fixture", vpc_id=VPC, target=SimpleNamespace(id=OTHER),
                              manual_start=True, kind="ec2", outage_at=datetime.now(UTC), provider_id="fis",
                              run_id=uuid4())
        with patch.object(recovery_service, "demo_active", return_value=True), patch.object(recovery_service, "DemoStore") as demos:
            demos.return_value.active_for.return_value = run
            self.expect(self.submit(), 409)
            run.target.id = INSTANCE
            run.manual_start = False
            self.expect(self.submit(), 409)
            run.manual_start = True
            target = self.expect(self.status(), 200)
            self.assertEqual(target["action"], "start_ec2")
            self.assertEqual(target["manual_demo_id"], str(run.run_id))
            self.assertEqual(datetime.fromisoformat(target["manual_until"]), run.outage_at + timedelta(minutes=15))
            self.expect(self.submit(demo_id=str(uuid4())), 409)
            key = uuid4()
            accepted = self.expect(self.submit(key=key, demo_id=str(run.run_id)), 202)
            self.assertEqual(accepted["evidence"]["drill_id"], str(run.run_id))
            self.expect(self.submit(key=key, demo_id=str(uuid4())), 409)
            self.expect(self.submit(), 409)
            with patch("app.failover.evidence.selected_stack", return_value=self.stack), patch(
                    "app.failover.evidence.service_store", return_value=self.store):
                linked = demo.with_manual_request(self.manual_run(run.outage_at, run.run_id))
                self.assertEqual(linked.restore_requested_at.isoformat(), accepted["created_at"])
                self.assertIsNone(demo.with_manual_request(self.manual_run(run.outage_at)).restore_requested_at)
            self.assertEqual(self.store.claim_recovery("fixture")["run_id"], accepted["run_id"])
            self.store.record_recovery(accepted["run_id"], "ec2_started", "succeeded")
            self.assertEqual(self.store.server_counts("fixture", VPC, INSTANCE)["manual"], 1)

    def manual_run(self, at, ident=None):
        return demo.DemoRun(run_id=ident or uuid4(), stack_id="fixture", vpc_id=VPC,
                            target=demo.DemoNode(id=INSTANCE, name="web-a", zone="a"),
                            kind="ec2", manual_start=True, provider_id="fis", phase="running",
                            edge_arn="edge", group_arn="group", started_at=at-timedelta(seconds=30), outage_at=at)

    def test_expired_or_changed_demo_cannot_fall_back_to_an_unlinked_start(self):
        run = self.manual_run(datetime.now(UTC) - timedelta(minutes=16))
        self.expect(self.submit(demo_id=str(run.run_id)), 409)
        with patch.object(recovery_service, "demo_active", return_value=True), patch.object(recovery_service, "DemoStore") as demos:
            demos.return_value.active_for.return_value = run
            self.assertIsNone(self.status().json()["action"])
            self.expect(self.submit(demo_id=str(run.run_id)), 409)
        self.assertFalse(self.store.recent_recovery("fixture"))

    def test_wait_and_post_start_observation_apply_to_manual_ec2_only(self):
        at = datetime.now(UTC)
        run = self.manual_run(at)
        route = SimpleNamespace(edge_arn="edge", group_arn="group", node=SimpleNamespace(id=INSTANCE, state="stopped"),
                                eligible=lambda _: False, response=lambda *a, **k: None)
        later = lambda current, minutes: demo.update_observation(current, route, "completed", at + timedelta(minutes=minutes))
        self.assertEqual(later(run, 6).phase, "restoring")
        self.assertEqual(later(run, 15).phase, "unverified")
        late = run.model_copy(update={"restore_requested_at": at + timedelta(minutes=14)})
        self.assertEqual(later(late, 17).phase, "restoring")
        self.assertEqual(later(late, 19).phase, "unverified")
        self.assertEqual(later(run.model_copy(update={"manual_start": False}), 6).phase, "unverified")
        self.assertEqual(demo.observation_deadline(run.model_copy(update={"kind": "service"})),
                         run.started_at + timedelta(minutes=5))
        from app.failover_demo_state import observations
        self.assertIn("restore_requested", [event.kind for event in observations(late)])

    def test_manual_replica_choice_is_frozen_and_requires_manual_monitor_before_fis(self):
        self._manual_replica_check(dual=False)

    def test_manual_replica_rechecks_both_legacy_monitors_before_fis(self):
        self._manual_replica_check(dual=True)

    def _manual_replica_check(self, *, dual):
        def node(ident, zone):
            return SimpleNamespace(id=ident, state="running", name=ident, availability_zone=zone)
        primary, replica = node(OTHER, "c"), node(INSTANCE, "a")
        route = demo.DatabaseRoute("arn:aws:elb", "arn:aws:group", primary, replica, node("w", "b"),
                                   node("api", "c"), {OTHER: "healthy", INSTANCE: "unhealthy"}, "EXT1234")
        config = SimpleNamespace(vpc_id=VPC)
        azs = {"b": "monitor"}
        store, fis = Mock(), Mock()
        store.latest.return_value = {}
        store.active_for.return_value = store.read.return_value = None
        store.update.side_effect = lambda _, updated: updated
        fis.start_experiment.return_value = {"experiment": {"id": "exp1"}}
        self.enable_pair()
        self.ec2.describe_instances.return_value = aws_instance("db", "running", MANUAL)
        self.ec2.describe_instances.return_value["Reservations"][0]["Instances"][0]["RootDeviceType"] = "ebs"
        dry = Mock(wraps=self.ec2)
        dry.start_instances.side_effect = ClientError({"Error": {"Code": "DryRunOperation"}}, "StartInstances")
        for attr, value in {"selected_stack": self.stack, "service_store": self.store, "DemoStore": store,
                            "load_runner": self.runner, "optional_configurations": {}, "database_ready": True,
                            "verify_observation_documents": None, "verify_service_recovery": None,
                            "selected_fis_template": "EXT1234"}.items():
            self.enterContext(patch.object(demo, attr, return_value=value))
        self.enterContext(patch.object(demo, "client", side_effect=lambda k, _: {"ec2": dry, "fis": fis, "ssm": Mock()}[k]))
        self.enterContext(patch.object(demo, "resolve_selection", side_effect=lambda *args:
                                       demo.ResolvedDemo(config, route, ACCOUNT, azs)))
        samples = self.enterContext(patch.object(monitors, "recovery_samples", return_value={"b": 1}))
        app = FastAPI()
        app.include_router(demo.make_router(None, None, lambda _: self.ec2, None))
        cli = self.enterContext(TestClient(app))
        cli.cookies.set(auth.SESSION_COOKIE, "a" * 43)
        path = "/api/stacks/fixture/failover-demo"
        scope = dict(vpc_id=VPC, node_id=INSTANCE, workload="db")
        def start(**kwargs):
            return cli.post(path, headers={"Origin": ORIGIN, "Idempotency-Key": str(uuid4())},
                            json=dict(**scope, kind="ec2", standby_id=OTHER, manual_start=True, **kwargs))
        view = self.expect(cli.get(path, params=dict(scope, unified=True)), 200)["workloads"]["db"]
        self.assertTrue(view["replica_target"] and view["manual_start"])
        self.assertFalse(view["ec2_enabled"])
        self.expect(start(replica_target=True), 409)
        for missing in ({}, {"a": 0}):
            samples.return_value = missing
            self.expect(start(replica_target=True), 409)
        for invalid in ({}, {"b": INSTANCE}, {"a": "first", "c": "second"}):
            with self.assertRaises(monitors.DemoUnavailable):
                monitors.require_manual_monitors("fixture", self.stack.region, VPC, INSTANCE, invalid)
        samples.return_value = {"b": 0}
        self.expect(start(replica_target=False), 409)
        fis.start_experiment.assert_not_called()
        self.assertTrue(self.expect(cli.get(path, params=dict(scope, unified=True)), 200)["workloads"]["db"]["ec2_enabled"])
        if dual:
            # On an older A/C deployment a stale automatic flag must also block FIS at submit.
            a, c = self.stack.region+"a", self.stack.region+"c"
            azs.clear()
            azs.update({a: "i-aaaaaaaaaaaaaaaaa", c: "i-ccccccccccccccccc"})
            samples.return_value = {a: 0, c: 0}
            self.assertTrue(self.expect(cli.get(path, params=dict(scope, unified=True)), 200)["workloads"]["db"]["ec2_enabled"])
            samples.return_value = {a: 0, c: 1}
            self.expect(start(replica_target=True), 409)
            fis.start_experiment.assert_not_called()
            samples.return_value = {a: 0, c: 0}
        run = self.expect(start(replica_target=True), 202)
        self.assertEqual(run["target"]["id"], INSTANCE)
        self.assertEqual(run["standby"]["id"], OTHER)
        self.assertTrue(run["manual_start"] and run["replica_target"])
        self.assertEqual(run["monitors"], {})
        dry.start_instances.assert_called_with(InstanceIds=[INSTANCE], DryRun=True)
        fis.start_experiment.assert_called_once()

    def enable_pair(self):
        path = self.runner.root / "terraform.tfstate"
        state = json.loads(path.read_bytes())
        state["outputs"]["target_architecture"] = {"value": {"etcd_witness_id": "i-0123456789abcdef0"}}
        path.write_text(json.dumps(state), encoding="utf8")
        self.runner.verified_state = lambda: SimpleNamespace(digest=hashlib.sha256(path.read_bytes()).hexdigest())
        self.store.recovery_heartbeat(["fixture"], automatic=True, drills=True)

    def test_recovery_az_snapshot_includes_both_postgres_roles_and_preserves_scope(self):
        from app.observations import routes
        from app.metrics import ServiceSnapshot, ServiceObservation

        self.enable_pair()
        nodes = [SimpleNamespace(role=role, id=node) for role, node in (
            ("web", "web"), ("api", "api"), ("db", INSTANCE), ("db_standby", OTHER),
            ("monitoring", "monitor"), ("db_restore", "restore"), ("etcd", "witness"))]
        monitor = Mock()
        monitor.routes.vpc_id = VPC
        states = {INSTANCE: "healthy", OTHER: "healthy"}

        def snapshot(requested, *, with_sample_time):
            self.assertEqual(requested, nodes[:4] if with_sample_time else nodes)
            return ServiceSnapshot(collected_at=datetime.now(UTC), services=[
                ServiceObservation(node_id=n.id, name="PostgreSQL", state=states[n.id],
                                   sample_at=1234.0 if with_sample_time else None)
                for n in requested if n.id in states
            ])

        monitor.services.side_effect = snapshot
        self.enterContext(patch.object(routes, "monitoring_directory", return_value="az"))
        self.enterContext(patch.object(routes, "scoped_az_monitoring", return_value=(monitor, nodes)))
        self.monitoring.side_effect = lambda stack: routes.read_service_health(stack, with_sample_time=True)
        self.assertEqual(len(routes.read_service_health(self.stack).services), 2)
        for role, instance in (("db", INSTANCE), ("db_standby", OTHER)):
            self.ec2.describe_instances.return_value = aws_instance(role, "running", instance=instance)
            self.ec2.describe_instance_status.return_value = checks(instance)
            self.expect(self.set_policy(0, instance=instance), 200)
            self.assertEqual(self.status(instance).json()["reason"], "already_healthy")
            self.assertEqual(recovery_service.evidence_for(self.stack, instance, role, self.monitoring, self.traffic),
                             ("healthy", [], 1234.0))
            states[instance] = "unhealthy"
            self.assertEqual(self.status(instance).json()["action"], "start_patroni")
            del states[instance]
            self.assertEqual(self.status(instance).json()["reason"], "monitoring_unavailable")
            states[instance] = "healthy"
        monitor.routes.vpc_id = "vpc-00000000000000000"
        self.assertEqual(self.status(OTHER).json()["reason"], "monitoring_unavailable")
        self.traffic.assert_not_called()

    def test_paired_db_service_independent_of_writer_health(self):
        self.enable_pair()
        for role, instance in (("db", INSTANCE), ("db_standby", OTHER)):
            self.ec2.describe_instances.return_value = aws_instance(role, "running", instance=instance)
            self.ec2.describe_instance_status.return_value = checks(instance)
            self.expect(self.set_policy(0, instance=instance), 200)
            row = SimpleNamespace(kind="service", name="PostgreSQL", state="healthy", node_id=instance)
            self.monitoring.return_value.services = [row]
            self.assertEqual(self.status(instance).json()["reason"], "already_healthy")
            row.state = "unhealthy"
            self.assertEqual(self.status(instance).json()["action"], "start_patroni")
        self.traffic.assert_not_called()

    def test_db_drill_needs_writer_and_quorum_then_links_auto_recovery_once(self):
        self.enable_pair()
        self.ec2.describe_instances.return_value = aws_instance("db", "running")
        row = SimpleNamespace(kind="service", name="PostgreSQL", state="healthy", node_id=INSTANCE,
                              sample_at=datetime.now(UTC).timestamp() - 30)
        self.monitoring.return_value.services = [row]
        self.expect(self.set_policy(0), 200)
        route = SimpleNamespace(ready=lambda: True, node=SimpleNamespace(id=OTHER),
                                standby=SimpleNamespace(id=INSTANCE), group_arn="writer")
        data = dict(vpc=VPC, instance_id=INSTANCE, role="db", revision=1, kind="fault")
        app = FastAPI()
        app.include_router(recovery_api.make_router(lambda _: self.ec2, self.monitoring, self.traffic, Mock(), Mock()))
        self.client = self.enterContext(TestClient(app))
        self.client.cookies.set(auth.SESSION_COOKIE, "a" * 43)
        with patch.object(recovery_api, "client"), patch.object(recovery_api, "verify_observation_documents"), \
                patch.object(recovery_api, "resolve_selection", return_value=SimpleNamespace(route=route)), \
                patch.object(recovery_api, "database_ready", return_value=False) as ready:
            self.expect(self.drill(data), 409)
            ready.return_value = True
            drill = self.expect(self.drill(data), 202)
        claimed = self.store.claim_drill("fixture")
        self.assertEqual(json.loads(claimed["targets"]), [{"id": OTHER, "peer": INSTANCE, "arn": "writer"}])
        self.store.drill_result(claimed["run_id"], "service_down", "waiting", incident=datetime.now(UTC).isoformat())
        row.state = "unhealthy"
        def poll(previous):
            return recovery_service.poll_automatic_recovery(previous, lambda _: self.ec2, self.monitoring, self.traffic)
        samples = poll(poll({}))
        self.assertFalse(self.status().json()["runs"])
        row.sample_at += 10
        poll(samples)
        runs = self.status().json()["runs"]
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["action"], "start_patroni")
        self.assertEqual(runs[0]["evidence"]["drill_id"], drill["run_id"])

    def test_db_failover_round_trip_counts_only_the_rejoined_server_once(self):
        from app.failover_demo_state import observations

        def member(ident, zone, ip):
            return SimpleNamespace(id=ident, state="running", name=f"db-{zone}",
                                   availability_zone=f"ap-northeast-2{zone}", private_ip=ip)

        a = member(INSTANCE, "a", "10.0.1.10")
        c = member(OTHER, "c", "10.0.2.10")
        probe = SimpleNamespace(id="api", name="api", state="running", availability_zone="ap-northeast-2a")
        arn = f"arn:aws:elasticloadbalancing:{self.stack.region}:{ACCOUNT}:targetgroup/db/123"
        self.enterContext(patch.object(demo, "selected_stack", return_value=self.stack))
        self.enterContext(patch.object(demo, "service_store", return_value=self.store))
        diagnostic = self.enterContext(patch("app.failover_demo_checks.diagnostic"))

        for old, new in ((a, c), (c, a)):
            with self.subTest(target=old.name):
                old.state = "stopped"
                route = demo.DatabaseRoute("edge", arn, old, new, Mock(), probe,
                                           {old.id: "unused", new.id: "healthy"}, None)
                run = demo.DemoRun(
                    run_id=uuid4(), stack_id="fixture", vpc_id=VPC, kind="ec2", workload="db",
                    target=demo.demo_node(old), standby=demo.demo_node(new), edge_arn="edge",
                    group_arn=arn, provider_id="experiment", autonomous=True,
                    started_at=datetime.now(UTC) - timedelta(seconds=30),
                )
                diagnostic.side_effect = [
                    {"role": "primary"},
                    {"written_and_rolled_back": True, "server_address": old.private_ip},
                    {"written_and_rolled_back": True, "server_address": new.private_ip},
                    {"role": "streaming", "upstream_address": old.private_ip},
                    {"role": "streaming", "upstream_address": new.private_ip},
                ]
                run = demo.update_observation(run, route, "running", run.started_at + timedelta(seconds=5))
                run = demo.update_observation(run, route, "running", datetime.now(UTC))
                self.assertIsNotNone(run.db_promoted_at)
                run = demo.update_observation(run, route, "running", datetime.now(UTC))
                self.assertIsNone(run.db_write)
                run = demo.update_observation(run, route, "running", datetime.now(UTC))
                self.assertEqual(run.db_write.node.id, new.id)

                old.state = "running"
                route.health[old.id] = "unhealthy"
                run = run.model_copy(update={"monitor_start_at": datetime.now(UTC), "ec2_running_at": datetime.now(UTC)})
                run = demo.update_observation(run, route, "completed", datetime.now(UTC))
                self.assertEqual(run.phase, "restoring")
                demo.sync_server_recovery(run)
                self.assertEqual(self.store.server_counts("fixture", VPC, old.id)["automatic"], 0)
                run = demo.update_observation(run, route, "completed", datetime.now(UTC))
                self.assertEqual(run.phase, "completed")
                events = {event.kind: event for event in observations(run)}
                self.assertEqual(events["db_promoted"].standby.id, new.id)
                self.assertEqual(events["db_replica_rejoined"].target.id, old.id)
                demo.sync_server_recovery(run)
                demo.sync_server_recovery(run)
                self.assertEqual(self.store.server_counts("fixture", VPC, old.id), {"automatic": 1, "manual": 0})
                self.assertEqual(self.store.restart_counts("fixture", VPC, old.id), {"automatic": 0, "manual": 0})
        self.assertEqual(self.store.recovery_summary("fixture", VPC)["total"], 2)

    def test_server_demo_new_vpc_imports_once_only_for_current_terraform_scope(self):
        from app.failover_demo import sync_server_recovery
        from app.failover_demo_state import DemoNode, DemoResponse, DemoRun

        self.register_new_vpc()
        registry = Path(os.environ["MGMT_WEB_STACKS_FILE"])
        registry.write_text(json.dumps({"stacks": [self.stack.model_dump(mode="json")]}), encoding="utf-8")
        self.enterContext(patch.dict(os.environ, {"MGMT_STACKS_FILE": ""}))
        self.enterContext(patch("app.failover_demo.service_store", return_value=self.store))
        at = datetime.now(UTC)
        node = DemoNode(id=INSTANCE, name="web-a", zone="ap-northeast-2a")
        arn = f"arn:aws:elasticloadbalancing:{self.stack.region}:{ACCOUNT}:targetgroup/web/123"
        demo = DemoRun(
            run_id=uuid4(), stack_id="fixture", vpc_id=VPC, target=node, kind="ec2", edge_arn="edge",
            group_arn=arn, phase="completed", started_at=at, outage_at=at + timedelta(seconds=5),
            monitor_start_at=at + timedelta(seconds=25), ec2_running_at=at + timedelta(seconds=40),
            recovered_response=DemoResponse(node=node, http_status=200, requested_at=at + timedelta(seconds=45)),
            finished_at=at + timedelta(seconds=46),
        )
        for invalid in ({"vpc_id": "vpc-1123456789abcdef0"}, {"group_arn": arn.replace(ACCOUNT, "222222222222")},
                        {"group_arn": arn.replace(self.stack.region, "us-east-1")}):
            sync_server_recovery(demo.model_copy(update=invalid))
        path = self.runner.root / "terraform.tfstate"
        original = path.read_bytes()
        path.unlink()
        sync_server_recovery(demo)
        path.write_text(json.dumps({**json.loads(original), "lineage": str(uuid4())}), encoding="utf-8")
        sync_server_recovery(demo)
        self.assertEqual(self.store.recent_recovery("fixture"), [])
        path.write_bytes(original)
        sync_server_recovery(demo)
        sync_server_recovery(demo)
        self.assertEqual(self.store.server_counts("fixture", VPC, INSTANCE), {"automatic": 1, "manual": 0})
        self.assertEqual(self.store.restart_counts("fixture", VPC, INSTANCE), {"automatic": 0, "manual": 0})
        self.assertEqual(self.store.recovery_summary("fixture", VPC)["total"], 1)
        self.assertIsNone(self.store.claim_recovery("fixture"))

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

    def prepare_drill(self, role="web", maintenance=False, automatic=True):
        self.store.recovery_heartbeat(["fixture"], automatic=True, drills=True)
        self.service_failure(role, "healthy")
        self.expect(self.set_policy(0, auto_restart=automatic, maintenance=maintenance), 200)
        group = self.traffic.return_value.health[0]
        group.targets[0].state = "healthy"
        group.targets.append(SimpleNamespace(node_id=OTHER, id=OTHER, port=group.targets[0].port, state="healthy"))
        return dict(vpc=VPC, instance_id=INSTANCE, role=role, revision=1, kind="fault")

    def drill(self, data, key=None, origin=ORIGIN):
        return self.client.post(BASE + "/drills", json=data,
                                headers={"Origin": origin, "Idempotency-Key": str(key or uuid4())})

    def test_drill_after_automatic_application_releases(self):
        from app.deployments.releases import enqueue

        self.register_new_vpc()
        data = self.prepare_drill()
        for role in ("web", "api"):
            with self.store.transaction(write=True) as db:
                enqueue(db, "fixture", VPC, role, "a" * 40, "digest")
            self.assertEqual(self.expect(self.status(), 200)["reason"], "deployment_busy")
            self.expect(self.drill(data), 409)
            update = self.store.claim_deployment("fixture")
            self.store.record(update["run_id"], "deployment", "succeeded", "verified", finished="succeeded")
            self.assertEqual(self.expect(self.status(), 200)["reason"], "already_healthy")
        job = self.expect(self.drill(data), 202)
        self.assertEqual(self.store.claim_drill("fixture")["run_id"], job["run_id"])
        self.assertEqual(self.store.recovery_intent("fixture", VPC), "running")

    def test_observer_scopes_confirmed_service_drill_to_its_target_and_time(self):
        from app.observations.incident_rules import Reading
        from app.observations.incident_store import context_for

        log = Mock()
        log.execute.side_effect = lambda sql, *_: Mock(fetchone=lambda: (None,)) if "to_regclass" in sql else []
        job = self.expect(self.drill(self.prepare_drill("api")), 202)
        self.store.claim_drill("fixture")
        # Move past the deployment grace period in setUp.
        at = datetime.now(UTC) + timedelta(seconds=40)
        self.assertFalse(context_for(log, self.stack, at).demos)
        self.store.drill_result(job["run_id"], "service_down", "waiting", incident=at.isoformat())
        node = SimpleNamespace(id=INSTANCE, role="api")
        failed = Reading(at.timestamp(), "failed", "Telegraf")
        context = context_for(log, self.stack, at)
        self.assertEqual(context.origin(node, "FastAPI", failed), "demo")
        self.assertEqual(context.origin(node, "ec2", failed), "incident")
        self.assertEqual(context.origin(SimpleNamespace(id=OTHER, role="api"), "FastAPI", failed), "incident")
        before = Reading(at.timestamp() - 1, "failed", "Telegraf")
        self.assertEqual(context.origin(node, "FastAPI", before), "incident")
        for other_scope in (dict(vpc_id="vpc-12345678"), dict(stack_id="other"), dict(vpc_owner="000000000002")):
            self.assertFalse(context_for(log, self.stack.model_copy(update=other_scope), at).demos)
        with patch("app.ansible_workflow.now", return_value=(at + timedelta(seconds=10)).isoformat()):
            self.store.close_external_drill(job["run_id"])
        later = at + timedelta(minutes=1)
        self.assertEqual(context_for(log, self.stack, later).origin(node, "FastAPI", failed), "demo")
        self.assertEqual(context_for(log, self.stack, later).origin(
            node, "FastAPI", Reading(later.timestamp(), "failed", "Telegraf")), "incident")

    def test_fault_is_linked_only_once_and_counts_only_real_recovery(self):
        data = self.prepare_drill("api", automatic=False)
        key = uuid4()
        self.expect(self.drill(data, origin="http://bad.invalid"), 403)
        self.expect(self.drill(dict(data, role="web")), 409)
        self.expect(self.drill(dict(data, vpc="vpc-1123456789abcdef0")), 409)
        job = self.expect(self.drill(data, key), 202)
        self.assertEqual(self.expect(self.drill(data, key), 202), job)
        self.expect(self.drill(data), 409)
        self.expect(self.set_policy(1), 409)
        self.assertEqual(self.store.claim_drill("fixture")["run_id"], job["run_id"])
        self.assertIsNone(self.store.claim_drill("fixture"))
        at = datetime.now(UTC).isoformat()
        self.store.drill_result(job["run_id"], "service_down", "waiting", sample={"at": at, "service": False}, incident=at)
        self.assertTrue(self.store.recovery_busy("fixture", waiting_vpc=VPC))
        self.assertFalse(self.store.recovery_busy("fixture"))
        self.service_failure("api", "unhealthy")
        self.assertEqual(self.store.automatic_recovery_targets(), [])
        result = self.expect(self.submit(action="restart_fastapi"), 202)
        self.assertEqual(result["evidence"]["origin"], "simulation")
        self.assertEqual(result["evidence"]["incident_at"], at)
        self.assertEqual(result["evidence"]["drill_id"], job["run_id"])
        self.assertEqual(result["evidence"]["drill_requested_at"], job["created_at"])
        self.assertIs(result["evidence"]["service_stop_confirmed"], True)
        self.assertNotIn("samples", result["evidence"])
        self.store.claim_recovery("fixture")
        for _ in range(2):
            self.store.record_recovery(result["run_id"], "service_recovered", "succeeded")
        self.assertEqual(self.store.restart_counts("fixture", VPC, INSTANCE), {"automatic": 0, "manual": 1})
        self.assertEqual(self.store.waiting_drills(), [])
        self.assertEqual(self.expect(self.client.get(BASE + "/drills"), 200)["items"][0]["status"], "recovered")

    def test_drill_uses_existing_two_sample_auto_path(self):
        data = self.prepare_drill()
        job = self.expect(self.drill(data), 202)
        self.store.claim_drill("fixture")
        self.store.drill_result(job["run_id"], "service_down", "waiting", incident=datetime.now(UTC).isoformat())
        self.service_failure("web", "unhealthy")
        def poll(previous):
            return recovery_service.poll_automatic_recovery(previous, lambda _: self.ec2, self.monitoring, self.traffic)
        previous = poll({})
        self.assertFalse(self.store.claim_recovery("fixture"))
        self.monitoring.return_value.services[0].sample_at += 15
        poll(previous)
        run = self.store.claim_recovery("fixture")
        self.assertEqual(run["trigger_kind"], "automatic")
        self.assertEqual(json.loads(run["evidence"])["drill_id"], job["run_id"])
        self.assertIs(json.loads(run["evidence"])["service_stop_confirmed"], False)
        self.store.record_recovery(run["run_id"], "service_recovered", "succeeded")
        self.assertEqual(self.store.restart_counts("fixture", VPC, INSTANCE)["automatic"], 1)

    def test_load_limits_scope_stop_and_policy(self):
        body = dict(self.prepare_drill(maintenance=True), kind="combined", cpu=40, memory=50, seconds=60)
        for bad in ({"cpu": 71}, {"cpu": True}, {"memory": 66}, {"seconds": 181}, {"seconds": 29},
                    {"kind": "fault"}, {"cmd": "extra"}, {"role": "db"}):
            self.expect(self.drill(dict(body, **bad)), 422)
        self.traffic.return_value.health[0].targets[1].state = "unhealthy"
        self.expect(self.drill(body), 409)
        self.traffic.return_value.health[0].targets[1].state = "healthy"
        job = self.expect(self.drill(body), 202)
        self.store.claim_drill("fixture")
        self.expect(self.set_policy(1, maintenance=False), 409)
        path = BASE + "/drills/" + job["run_id"] + "/stop"
        self.expect(self.client.post(path, headers={"Origin": "http://bad.invalid"}), 403)
        self.expect(self.client.post(path, headers={"Origin": ORIGIN}), 200)
        self.assertTrue(self.store.drill_cancelled(job["run_id"]))
        self.store.drill_result(job["run_id"], "cancelled", "stopped", {"phase": "stopped"})
        self.assertEqual(self.expect(self.client.get(BASE + "/drills"), 200)["count"], 1)
        self.assertTrue(self.expect(self.set_policy(1, maintenance=False), 200)["auto_restart"])
        self.expect(self.drill(dict(body, revision=2)), 409)

    def test_waiting_load_links_recovery_without_enabling_auto_restart(self):
        data = self.prepare_drill(maintenance=True, automatic=False)
        job = self.expect(self.drill(dict(data, kind="cpu", cpu=35, seconds=60)), 202)
        self.store.claim_drill("fixture")
        self.store.drill_result(job["run_id"], "not_normalized", "waiting", incident=datetime.now(UTC).isoformat())
        self.service_failure("web", "unhealthy")
        result = self.expect(self.submit(action="restart_nginx"), 202)
        self.assertEqual(result["evidence"]["origin"], "maintenance")
        self.assertEqual(result["evidence"]["drill_id"], job["run_id"])
        self.store.claim_recovery("fixture")
        self.store.record_recovery(result["run_id"], "service_recovered", "succeeded")
        self.assertFalse(self.expect(self.set_policy(1, auto_restart=False, maintenance=False), 200)["auto_restart"])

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
        poll = lambda previous: recovery_service.poll_automatic_recovery(previous, lambda _: self.ec2, self.monitoring, self.traffic)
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
        poll = lambda previous: recovery_service.poll_automatic_recovery(previous, lambda _: self.ec2, self.monitoring, self.traffic)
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
            return recovery_service.poll_automatic_recovery(previous, lambda _: self.ec2, self.monitoring, self.traffic)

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
            return recovery_service.poll_automatic_recovery(previous, lambda _: self.ec2, self.monitoring, self.traffic)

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
        with patch.object(recovery_service, "demo_active", return_value=True):
            self.assertEqual(self.expect(self.status(), 200)["reason"], "failover_demo_busy")
            self.expect(self.submit("restart_nginx"), 409)
            poll = recovery_service.poll_automatic_recovery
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
