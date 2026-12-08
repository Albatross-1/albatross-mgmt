import os
from datetime import UTC, datetime, timedelta
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from subprocess import CompletedProcess
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from app.auth import require_management_access
from app.main import app
from app.nginx_recovery import NginxSample, Observation, RecoveryStore, detect_recovery, nginx_samples
from app.stacks import StackConfig, selected_stack

REGION = "ap-northeast-2"
ZONE = REGION + "a"
VPC = "vpc-0123456789abcdef0"
NODE = "i-0123456789abcdef0"
BOOT = uuid4()
NOW = datetime.now(UTC)


def sample(seconds=0, **updates):
    return NginxSample(
        boot_id=BOOT, observed_at=NOW + timedelta(seconds=seconds), active_state="active",
        restarts=0, pid=10, started=100, started_at=NOW - timedelta(minutes=1), healthy_at=NOW + timedelta(seconds=seconds),
    ).model_copy(update=updates)


def observation(value):
    return Observation(node_id=NODE, node_name="web-a", sample=value)


class DetectionTests(TestCase):
    def test_same_node_recovery_without_observing_interruption(self):
        after = sample(5, restarts=1, pid=20, started=200, started_at=NOW + timedelta(seconds=2))
        event = detect_recovery(sample(), observation(after))
        self.assertEqual((event.node_id, event.status, event.restarts_before, event.restarts_after),
                         (NODE, "recovered", 0, 1))
        self.assertEqual(event.restarted_at, after.started_at)
        self.assertEqual(event.response_at, after.observed_at)

    def test_pid_only_is_detected_and_unchanged_or_new_boot_is_ignored(self):
        self.assertIsNone(detect_recovery(sample(), observation(sample(5))))
        self.assertIsNone(detect_recovery(sample(), observation(sample(5, boot_id=uuid4(), pid=20))))
        changed = sample(5, pid=20, started=200, started_at=NOW + timedelta(seconds=1))
        event = detect_recovery(sample(), observation(changed))
        self.assertEqual((event.status, event.restarts_after), ("recovered", 0))

    def test_restart_attempt_followed_by_inactive_is_failed(self):
        attempt = sample(5, active_state="inactive", restarts=1, pid=0, healthy_at=None)
        event = detect_recovery(sample(), observation(attempt))
        self.assertEqual(event.status, "failed")
        self.assertIsNone(event.response_at)

    def test_activation_sample_does_not_lose_new_process_start(self):
        activating = sample(5, active_state="activating", healthy_at=None, restarts=1,
                            pid=20, started=200, started_at=NOW + timedelta(seconds=4))
        pending = detect_recovery(sample(), observation(activating))
        self.assertEqual(pending.status, "pending")
        active = activating.model_copy(update={"active_state": "active", "healthy_at": NOW + timedelta(seconds=10),
                                               "observed_at": NOW + timedelta(seconds=10)})
        event = detect_recovery(activating, observation(active), pending)
        self.assertEqual((event.status, event.id, event.restarted_at), ("recovered", pending.id, active.started_at))

    def test_http_recovery_uses_later_health_sample_and_times_out(self):
        running = sample(5, restarts=1, pid=20, started=200,
                         started_at=NOW + timedelta(seconds=3), healthy_at=None)
        pending = detect_recovery(sample(), observation(running))
        self.assertEqual(pending.status, "pending")
        healthy = running.model_copy(update={"observed_at": NOW + timedelta(seconds=15), "healthy_at": NOW + timedelta(seconds=15)})
        event = detect_recovery(running, observation(healthy), pending)
        self.assertEqual((event.id, event.status, event.response_at), (pending.id, "recovered", healthy.observed_at))
        timeout = running.model_copy(update={"observed_at": NOW + timedelta(seconds=35)})
        self.assertEqual(detect_recovery(running, observation(timeout), pending).status, "failed")


class CollectorTests(TestCase):
    def test_collector_reads_only_nginx_systemd_properties(self):
        path = Path(__file__).resolve().parents[2] / "ansible/deployment/roles/example_web/files/nginx_runtime.py"
        spec = spec_from_file_location("web_health_collector", path)
        collector = module_from_spec(spec)
        spec.loader.exec_module(collector)
        values = "LoadState=loaded\nActiveState=active\nNRestarts=1\nMainPID=42\nExecMainStartTimestampMonotonic=1\n"
        with (patch.object(collector.subprocess, "run", return_value=CompletedProcess([], 0, values)) as systemd,
              patch.object(collector.Path, "read_text", return_value=str(BOOT))):
            lines = collector.collect()
            self.assertTrue(all(line.startswith("nginx_runtime,") for line in lines))
            self.assertIn(f"nginx_runtime,boot_id={BOOT},field=restarts value=1i", lines)
            command = systemd.call_args.args[0]
            self.assertEqual((command[:2], command[-1]), (["systemctl", "show"], "nginx.service"))

    def test_groups_prometheus_samples_by_node_and_discards_incomplete_data(self):
        instant = datetime.now(UTC).timestamp()
        labels = {"__name__": "nginx_runtime", "job": "telegraf", "az": ZONE,
                  "boot_id": str(BOOT), "instance_id": NODE}
        fields = {"active_state": 1, "restarts": 2, "pid": 100, "started": 1_000_000,
                  "started_at": int((instant - 1) * 1e6), "observed_at": int(instant * 1e6)}
        rows = [{"metric": {**labels, "field": field}, "value": [instant, str(value)]}
                for field, value in fields.items()]
        http = {"metric": {"job": "telegraf", "az": ZONE, "instance_id": NODE,
                           "service": "Nginx", "nginx_http_stamp": "1"},
                "value": [instant, str(instant)]}
        with patch("app.nginx_recovery.query_prometheus", return_value=[*rows, http]) as query:
            reading = nginx_samples(None, "instance_id", "project", "project-name", ZONE, {NODE})[NODE]
            self.assertEqual((reading.active_state, reading.restarts, reading.pid), ("active", 2, 100))
            self.assertIn("up{", query.call_args.args[3]["query"])
            self.assertEqual(reading.healthy_at, datetime.fromtimestamp(instant, UTC))
            query.return_value = [http]
            self.assertEqual(nginx_samples(None, "instance_id", "project", "project-name", ZONE, {NODE}), {})
            query.return_value = [*rows, {"metric": {**http["metric"], "instance": "different"}, "value": http["value"]}]
            self.assertIsNone(nginx_samples(None, "instance_id", "project", "project-name", ZONE, {NODE})[NODE].healthy_at)
            query.return_value = rows[:-1]
            self.assertEqual(nginx_samples(None, "instance_id", "project", "project-name", ZONE, {NODE}), {})
            query.return_value = [*rows, rows[-1]]
            self.assertEqual(nginx_samples(None, "instance_id", "project", "project-name", ZONE, {NODE}), {})


@skipUnless(os.getenv("ALBATROSS_FAILOVER_TEST_DSN"), "Requires isolated PostgreSQL")
class HistoryTests(TestCase):
    def test_persists_once_and_serves_only_matching_stack_and_vpc(self):
        dsn = os.environ["ALBATROSS_FAILOVER_TEST_DSN"]
        store = RecoveryStore(dsn)
        stack = StackConfig(stack_id="nginx-" + uuid4().hex[:10], display_name="실습", project="example",
                            region=REGION, vpc_id=VPC)
        store.record(stack.stack_id, VPC, [observation(sample())])
        self.assertEqual(store.history(stack.stack_id, VPC).events, [])
        changed = observation(sample(5, restarts=1, pid=20, started=200, started_at=NOW + timedelta(seconds=2)))
        store.record(stack.stack_id, VPC, [changed])
        store.record(stack.stack_id, VPC, [changed, observation(sample())])
        restored = RecoveryStore(dsn).history(stack.stack_id, VPC)
        self.assertEqual([event.status for event in restored.events], ["recovered"])
        self.assertEqual(restored.nodes[NODE].last_restart_at, changed.sample.started_at)
        self.assertEqual(store.history("other", VPC).events, [])
        with (patch.dict(os.environ, {"MGMT_ENV": "prod", "MGMT_DB_DSN": dsn}),
              patch.dict(app.dependency_overrides, {require_management_access: lambda: None, selected_stack: lambda: stack})):
            client = TestClient(app)
            url = "/api/metrics/nginx-recovery"
            response = client.get(url, params={"vpc_id": VPC})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertEqual(response.json()["events"][0]["id"], str(restored.events[0].id))
            self.assertEqual(client.get(url, params={"vpc_id": "vpc-0123456789abcdef1"}).status_code, 404)
