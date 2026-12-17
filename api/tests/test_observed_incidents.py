import os
import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi.testclient import TestClient

from app.auth import require_management_access
from app.inventory import AwsStatusChecks, Instance
from app.main import app
from app.observations.incident_rules import Context, Reading, Sample, advance, ec2_reading, pressure
from app.observations.incident_store import IncidentLog, connect
from app.observations.incident_watch import add_workload_data, instances, poll_stack
from app.stacks import StackConfig

DSN = os.getenv("ALBATROSS_FAILOVER_TEST_DSN")
NOW = datetime.now(UTC)
AT = NOW.timestamp()
STACK = StackConfig(stack_id="lab-" + uuid4().hex, project="lab", region="ap-northeast-2",
                    display_name="lab", vpc_id="vpc-01234567", vpc_owner="000000000001")


def node(state="running", *, role="web", check="ok", ident="i-0123456789abcdef0"):
    return Instance(id=ident, name="renamed", availability_zone="ap-northeast-2b", role=role,
                    instance_type="test", state=state, subnet_id=None, private_ip=None,
                    aws_status_checks=AwsStatusChecks(status="observed", instance=check, system="ok"))


def sample(at, state="running", **kwargs):
    item = node(state, **kwargs)
    reading = ec2_reading(item, at)
    return Sample(item, {"ec2": [reading]} if reading else {})


class Detection(unittest.TestCase):
    def test_system_monitor_is_not_its_own_source_of_truth(self):
        snapshot = {}
        changes = advance(snapshot, sample(AT, "stopped", role="monitoring"), Context(), AT)
        self.assertEqual(changes[0]["role"], "monitoring")
        self.assertEqual(changes[0]["phase"], "open")
        for other in (sample(AT+1, "stopped"), sample(AT+2, check="initializing"), sample(AT+3, "pending")):
            self.assertFalse(advance(snapshot, other, Context(), AT+4))
        self.assertEqual(advance(snapshot, sample(AT+5), Context(), AT+5)[0]["phase"], "recovered")

    def test_terminal_not_recovered_or_hidden_by_demo(self):
        demo = Context(demos=[(node().id, "ec2", AT-2, AT+10)])
        previous = {}
        self.assertFalse(advance(previous, sample(AT, "stopped"), demo, AT))
        self.assertFalse(advance(previous, sample(AT+11, "stopped"), Context(), AT+11))
        self.assertEqual(advance(previous, sample(AT+12, "terminated"), demo, AT+12)[0]["phase"], "terminated")
        self.assertTrue(advance({}, sample(AT, "stopped", ident="i-0123456789abcdef1"), demo, AT))
        self.assertTrue(advance({}, sample(AT, "stopped"), Context(demos=[(node().id,"service",AT,AT+2)]), AT))

    def test_approved_work_does_not_hide_unrelated_ec2_outage(self):
        stop = Context(jobs=[("stop", AT-1, AT+20)])
        self.assertEqual(advance({}, sample(AT, "stopped"), stop, AT)[0]["category"], "incident")
        down = Sample(node(), {"Nginx": [Reading(AT-10, "up", "Telegraf", True), Reading(AT, "down", "Telegraf")]})
        self.assertEqual(advance({}, down, stop, AT)[0]["category"], "planned")
        self.assertEqual(advance({}, sample(AT, "terminated"), Context(destroying=True), AT)[0]["category"], "planned")

    def test_outage_requires_evidence_and_replayed_samples_do_not_count(self):
        previous = {}
        def read(stamp, ok):
            item = Sample(node(), {"FastAPI": [Reading(stamp, "up" if ok else "down", "Telegraf", ok)]})
            return advance(previous, item, Context(), stamp)
        self.assertFalse(read(AT, False))
        self.assertFalse(read(AT+10, True))
        self.assertFalse(read(AT+25, False))
        self.assertFalse(read(AT+25, False))
        report = read(AT+40, False)[0]
        self.assertEqual(report["phase"], "open")
        self.assertEqual(datetime.fromisoformat(report["detected_at"]).timestamp(), AT+25)
        self.assertEqual(read(AT+55, True)[0]["id"], report["id"])

    def test_maintenance_scoped_to_service_and_persistent_failure_rechecked(self):
        previous = {}
        job = Context(maintenance={node().id})
        scheduled = Sample(node(), {"Nginx": [Reading(AT-5, "up", "Telegraf", True), Reading(AT, "down", "Telegraf")]})
        self.assertEqual(advance(previous, scheduled, job, AT)[0]["category"], "planned")
        failure = Sample(node(), {"Nginx": [Reading(AT+10, "down", "Telegraf"), Reading(AT+25, "down", "Telegraf")]})
        self.assertEqual(advance(previous, failure, Context(), AT+25)[0]["category"], "incident")
        self.assertEqual(advance({}, sample(AT, "stopped"), job, AT)[0]["category"], "incident")

    def test_monitor_connectivity_is_separate_from_server_failure(self):
        value = Sample(node(role="monitoring"), {"monitor_link": [
            Reading(AT, "link_ok", "SSM", True), *[Reading(AT+i, "link_down", "SSM") for i in (15, 30, 45)]]})
        self.assertEqual(advance({}, value, Context(), AT+45)[0]["category"], "telemetry")

    def test_high_usage_needs_sustained_pre_failure_samples(self):
        high = [(AT-43, 98), (AT-28, 99), (AT-13, 94)]
        for series in (high[:1], high[:2]+[(AT+1, 95)], [(AT-100, 99)]+high[1:], high+[(AT-1, 15)]):
            self.assertFalse(pressure({"cpu": series}, AT)["cpu"]["sustained"])
        self.assertTrue(pressure({"memory": high}, AT)["memory"]["sustained"])
        self.assertFalse(pressure({"memory": high}, AT+120))

    def test_same_id_samples_confined_to_az_and_project(self):
        monitor = SimpleNamespace(node_label="node_id", project_label="project", project="lab")
        target = sample(AT)
        labels = dict(az=target.node.availability_zone, project="lab", job="telegraf", node_id=target.node.id)
        def row(metric, value, **overrides):
            return {"metric": {**labels, "__name__": metric, **overrides},
                    "values": [[AT-i, str(value)] for i in (40,25,10)]}
        rows = [row("cpu_usage_idle", 4, cpu="cpu-total"), row("mem_used_percent", 99, project="other"),
                row("up", 1), row("mem_used_percent", 97, az="other"),
                row("service_health", 1, service="Nginx"), row("service_health", 0, service="FastAPI")]
        add_workload_data(monitor, labels["az"], {target.node.id:target}, rows, AT)
        self.assertEqual(target.load["cpu"][-1][1], 96)
        self.assertFalse(target.load["memory"])
        self.assertIn("Nginx", target.readings)
        self.assertNotIn("FastAPI", target.readings)

    def test_lost_vpc_metadata_on_termination_requires_previously_observed_id(self):
        client = Mock()
        meta = {"InstanceId": node().id, "State": {"Name": "terminated"}}
        page = {"Reservations": [{"OwnerId":STACK.vpc_owner, "Instances":[meta]}]}
        client.get_paginator.return_value.paginate.return_value = [page]
        self.assertFalse(instances(client, STACK, {}))
        self.assertEqual(instances(client, STACK, {node().id:node()})[0].state, "terminated")


@unittest.skipUnless(DSN, "Requires isolated PostgreSQL")
class Database(unittest.TestCase):
    def setUp(self):
        self.stack = STACK.model_copy(update={"stack_id":"lab-" + uuid4().hex})
        self.store = IncidentLog(DSN)

    def tearDown(self):
        with connect(DSN) as db:
            for table in ("albatross_watch_state", "albatross_observed_incident", "albatross_failover_demo_run"):
                db.execute(f"DELETE FROM public.{table} WHERE stack_id=%s", (self.stack.stack_id,))

    def test_round_trip_restart_duplicate_termination_and_scope(self):
        source = sample(AT)
        source.load["memory"] = [(AT-i, 98) for i in (32,17,2)]
        self.store.save(self.stack, [source], NOW)
        for delta, state in ((15,"stopping"),(15,"stopping"),(30,"stopped"),(42,"terminated"),(59,"terminated")):
            IncidentLog(DSN).save(self.stack, [sample(AT+delta,state)], NOW+timedelta(seconds=delta))
        rows = self.store.history(self.stack)["records"]
        self.assertEqual(len(rows), 1)
        self.assertEqual([event["code"] for event in rows[0]["events"]], ["stopped","terminated"])
        self.assertEqual(rows[0]["phase"], "terminated")
        self.assertTrue(rows[0]["pressure"]["memory"]["sustained"])
        self.assertFalse(self.store.history(self.stack,"vpc-12345678")["records"])
        self.assertFalse(self.store.history(self.stack.model_copy(update={"vpc_owner":"000000000002"}))["records"])
        self.assertFalse(self.store.history(STACK)["records"])

    def test_observation_precedes_any_repair_and_is_readable_with_no_current_vpc(self):
        self.store.save(self.stack, [sample(AT, check="impaired")], NOW)
        with patch.dict(os.environ, {"MGMT_ENV":"prod", "MGMT_DB_DSN":DSN}), \
                patch("app.observations.incident_watch.selected_stack", return_value=self.stack.model_copy(update={"vpc_id":None})):
            app.dependency_overrides[require_management_access] = lambda: None
            try:
                result = TestClient(app).get(f"/api/stacks/{self.stack.stack_id}/observed-incidents")
            finally:
                app.dependency_overrides.pop(require_management_access)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()["records"][0]["phase"], "open")
            self.assertEqual(result.headers["cache-control"], "no-store")

    def test_monitor_loss_does_not_depend_on_prometheus(self):
        with patch("app.observations.incident_watch.resolve_scope", return_value=(Mock(),self.stack)), \
                patch("app.observations.incident_watch.instances", return_value=[node("stopped",role="monitoring")]), \
                patch("app.observations.incident_watch.monitoring_directory",return_value="missing"), \
                patch("app.observations.incident_watch.telemetry",side_effect=OSError), \
                patch("app.observations.incident_watch.collect_instance_status"):
            poll_stack(self.stack, self.store)
        [record] = self.store.history(self.stack)["records"]
        self.assertEqual((record["role"], record["phase"]), ("monitoring", "open"))

    def test_aws_delete_after_state_loss_and_missing_not_assumed_terminated(self):
        self.store.save(self.stack, [sample(AT, "terminated")], NOW)
        self.assertFalse(self.store.history(self.stack)["records"])
        self.store.save(self.stack, [sample(AT+1)], NOW+timedelta(seconds=1))
        for delta in (2,3):
            self.store.save(self.stack, [sample(AT+delta,"missing")], NOW+timedelta(seconds=delta))
        [row] = self.store.history(self.stack)["records"]
        self.assertEqual(row["events"][0]["code"],"missing")
        self.assertEqual(row["phase"],"open")

    def test_real_demo_table_matches_only_selected_instance(self):
        from psycopg.types.json import Jsonb
        with connect(DSN) as db:
            db.execute("""INSERT INTO albatross_failover_demo_run VALUES (%s,%s,%s,%s,true,%s)""",
                       (uuid4(),self.stack.stack_id,self.stack.vpc_id,NOW,
                        Jsonb({"target":{"id":node().id},"kind":"ec2"})))
        self.store.save(self.stack, [sample(AT,"stopped"),sample(AT,"stopped",ident="i-0123456789abcdef1")], NOW)
        [row] = self.store.history(self.stack)["records"]
        self.assertEqual(row["instance_id"], "i-0123456789abcdef1")
        self.assertEqual(row["category"], "incident")

    def test_terraform_context_and_shutting_down_replay(self):
        from app.terraform_runs import TerraformRunStore
        TerraformRunStore(DSN).initialize()
        run = uuid4()
        with connect(DSN) as db:
            db.execute("""INSERT INTO albatross_terraform_run
                    (run_id,stack_id,source,external_run_id,revision,status,started_at,updated_at)
                    VALUES (%s,%s,'dashboard',%s,'test','running',%s,%s)""",
                       (run,self.stack.stack_id,str(run),NOW,NOW))
            db.execute("""INSERT INTO albatross_terraform_run_event(run_id,seq,source,step,status,observed_at)
                         VALUES (%s,1,'dashboard','destroy','running',%s)""", (run,NOW))
        try:
            for delta,state in enumerate(("running","shutting-down","shutting-down","terminated")):
                self.store.save(self.stack,[sample(AT+delta,state)],NOW+timedelta(seconds=delta))
            [row] = self.store.history(self.stack)["records"]
            self.assertEqual(row["category"],"planned")
            self.assertEqual(row["phase"],"planned")
        finally:
            with connect(DSN) as db:
                db.execute("DELETE FROM albatross_terraform_run WHERE run_id=%s", (run,))

    def test_startup_after_already_deployed_service_failed(self):
        item = sample(AT)
        item.readings["Nginx"] = [Reading(AT-i, "down","Telegraf") for i in (15,0)]
        with patch("app.observations.incident_store.deployment_context",return_value=(True,[],set(),[])):
            self.store.save(self.stack,[item],NOW)
        [row] = self.store.history(self.stack)["records"]
        self.assertEqual(row["phase"],"open")
        self.assertEqual(row["signal"],"Nginx")
