"""Exercise the deployment artifacts and the observer without EC2 or a real systemd."""

import importlib.util
import io
import json
import os
import subprocess
import sys
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
from urllib.request import ProxyHandler, build_opener

from app import failover_demo_recovery as observer
from app.failover_demo_policy import DemoUnavailable

REPO = Path(__file__).resolve().parents[2]
TARGET = "i-0123456789abcdef0"
ZONES = {"ap-northeast-2b": "i-0123456789abcdef1"}
SCOPE = ("lab", "ap-northeast-2", "vpc-0123456789abcdef0", TARGET)


def load_monitor(os_name):
    script = REPO / "terraform" / ("target-v2-" + os_name) / "monitoring" / "recovery.py"
    spec = importlib.util.spec_from_file_location("test_monitor", script)
    monitor = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, PROJECT="lab", REGION=SCOPE[1], MAX_PER_HOUR="3", COOLDOWN_SECONDS="240"):
        spec.loader.exec_module(monitor)
    monitor.log = Mock()
    return monitor


class AutonomousRecoveryTests(TestCase):
    def test_legacy_pair_requires_matching_metrics_from_both_distinct_monitors(self):
        a, c = SCOPE[1]+"a", SCOPE[1]+"c"
        pair = {a: "i-0123456789abcdef1", c: "i-0123456789abcdef2"}
        with patch.object(observer, "recovery_samples") as samples:
            for check, value in ((observer.require_monitors, 1), (observer.require_manual_monitors, 0)):
                for nodes in (ZONES, pair):
                    samples.return_value = dict.fromkeys(nodes, value)
                    check(*SCOPE, nodes)
                    self.assertEqual(samples.call_args.kwargs.get("auto_flag", False), value == 0)
                for readings in ({a: value}, {c: value}, {a: value, c: 1-value}, {a: value, "x": value}):
                    samples.return_value = readings
                    with self.assertRaises(DemoUnavailable):
                        check(*SCOPE, pair)
                for invalid in ({}, {a: TARGET, c: pair[c]}, {a: pair[c], c: pair[c]},
                                {a: pair[a], SCOPE[1]+"b": pair[c]}, pair | ZONES):
                    samples.reset_mock()
                    with self.assertRaises(DemoUnavailable):
                        check(*SCOPE, invalid)
                    samples.assert_not_called()

    def test_incomplete_inventory_never_collapses_legacy_pair_to_one(self):
        a, c = SCOPE[1]+"a", SCOPE[1]+"c"
        def node(zone, state="running"):
            return SimpleNamespace(id="i-"+zone[-1]*17, availability_zone=zone, state=state, role="monitoring")
        for partner in (node(a), node(c, "pending"), node(c, "stopped"), node(c, "stopping")):
            self.assertFalse(observer.monitor_ids(SimpleNamespace(instances=[node(a), partner])))
        self.assertEqual(set(observer.monitor_ids(SimpleNamespace(instances=[node(a), node(c)]))), {a, c})
        index = {SCOPE[0]: {"zones": {a: {}, c: {}}}}
        with (patch.dict(os.environ, MGMT_PROMETHEUS_SSM_DIR="/fixture"),
              patch.object(observer, "indexed_stacks", return_value=index),
              patch.object(observer, "query_prometheus") as query):
            with self.assertRaises(DemoUnavailable):
                observer.require_monitors(*SCOPE, {a: node(a).id})
            query.assert_not_called()

    def test_command_documents_have_no_start_path_and_fixed_targets(self):
        for prefix, unit in [("", "nginx"), ("api-", "fastapi"), ("db-", "patroni")]:
            doc = json.loads((REPO / "deploy/failover-demo" / (prefix+"ssm-document.json")).read_text())
            self.assertNotIn("restore", doc["parameters"]["Action"]["allowedValues"])
            commands = "\n".join(doc["mainSteps"][0]["inputs"]["runCommand"])
            subprocess.run(["sh", "-n"], input=commands, text=True, check=True)
            pause = commands.split("  pause)\n", 1)[1].split("\n    ;;", 1)[0]
            for forbidden in ("--on-active", "systemctl start", "systemctl restart", "systemctl stop",
                              "--on-calendar", "at now", "pg_ctl promote", "patronictl failover"):
                self.assertNotIn(forbidden, commands)
            self.assertNotIn("systemd-run", pause)
            self.assertIn(unit+".service", pause)
            self.assertIn("terminated_at", pause)
            if prefix == "db-":
                self.assertIn("patroni primary", pause)
                self.assertIn("postmaster.pid", pause)
                self.assertNotIn("systemctl kill", pause)
            else:
                self.assertLess(pause.index("prop Restart"), pause.index("systemctl kill"))
                self.assertIn("NRestarts", pause)
                self.assertIn("systemd_restart_at", pause)

    def test_patroni_preflight_refuses_maintenance_and_foreign_addresses(self):
        doc = json.loads((REPO / "deploy/failover-demo/db-ssm-document.json").read_text())
        # Only run the read-only shell predicate with substitute HTTP/hostname commands.
        commands = "\n".join(doc["mainSteps"][0]["inputs"]["runCommand"])
        predicate = commands.split("\ncase ", 1)[0]
        predicate = predicate.replace("/usr/bin/python3", sys.executable)
        self.assertNotIn("runuser", predicate)
        self.assertNotIn("kill", predicate)
        fixture = """
hostname() { echo "10.0.0.1"; }
curl() { case "$*" in */patroni) printf '%s' "$FIXTURE";; */primary) return 0;; *) return 1;; esac; }
patroni primary
"""
        for address, status, expected in (
            ("10.0.0.1", {"state": "running"}, True),
            ("10.0.0.1", {"state": "running", "pause": True}, False),
            ("10.0.0.1", {"state": "running", "cluster_unlocked": True}, False),
            ("10.0.0.1", {"state": "running", "tags": {"nofailover": True}}, False),
            ("10.0.0.2", {"state": "running"}, False),
        ):
            result = subprocess.run(["sh"], input=predicate + fixture, text=True, capture_output=True,
                                    env={**os.environ, "SSM_Address": address, "FIXTURE": json.dumps(status)})
            self.assertEqual(result.returncode == 0, expected, result.stderr)

    def test_both_monitors_honor_exclusion_limits_and_record_only_accepted_transitions(self):
        for variant in ("amazon", "ubuntu"):
            with self.subTest(variant=variant):
                m = load_monitor(variant)
                node = {"id": TARGET, "name": "unrelated", "az": "ap-northeast-2a", "state": "stopped",
                        "checks": {}, "reason": "", "auto": False}
                m.snapshot.update(ok=True, ready=True, instances=[node])
                m.collect = Mock(return_value=[node])
                m.aws = Mock(return_value={"StartingInstances": [{
                    "InstanceId": TARGET, "PreviousState": {"Name": "stopped"}, "CurrentState": {"Name": "pending"},
                }]})
                label = '{instance_id="' + TARGET + '"}'
                self.assertIn("albatross_recovery_ready" + label + " 0", m.metrics())
                m.recover("InstanceStopped", TARGET)
                node["auto"] = True
                now = m.time.time()
                for times in ([now - 5], [now - 900, now - 600, now - 300]):
                    m.attempts[TARGET] = times
                    m.recover("InstanceStopped", TARGET)
                    self.assertIn("albatross_recovery_ready" + label + " 0", m.metrics())
                m.attempts.clear()
                node["state"] = "terminated"
                m.recover("InstanceStopped", TARGET)
                m.aws.assert_not_called()
                self.assertNotIn("albatross_recovery_start_seconds", m.metrics())
                node["state"] = "running"
                self.assertIn("albatross_recovery_ready" + label + " 1", m.metrics())
                node["state"] = "stopped"
                m.recover("InstanceStopped", TARGET)
                m.aws.assert_called_once_with("start-instances", "--instance-ids", TARGET)
                self.assertIn("albatross_recovery_start_seconds" + label, m.metrics())
                self.assertIn("albatross_recovery_ready" + label + " 0", m.metrics())
                self.assertGreaterEqual(m.last_start[TARGET], now)
                m.last_start.clear()
                m.attempts.clear()
                m.aws.return_value["StartingInstances"][0]["PreviousState"]["Name"] = "pending"
                m.recover("InstanceStopped", TARGET)
                self.assertEqual(m.last_start, {})

    def test_monitor_accepts_grafana_webhook_without_any_management_api(self):
        m = load_monitor("amazon")
        item = {"id": TARGET, "name": "demo", "az": "ap-northeast-2a", "state": "stopped",
                "auto": True, "checks": {}, "reason": ""}
        m.snapshot.update(ok=True, ready=True, instances=[item])
        m.collect = Mock(return_value=[item])
        m.aws = Mock(return_value={"StartingInstances": [{
            "InstanceId": TARGET, "PreviousState": {"Name": "stopped"}, "CurrentState": {"Name": "pending"},
        }]})
        opener = build_opener(ProxyHandler({}))
        with m.ThreadingHTTPServer(("127.0.0.1", 0), m.Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}"

                def notify(status):
                    payload = {"alerts": [{"status": status, "labels": {
                        "alertname": "InstanceStopped", "instance_id": TARGET,
                    }}]}
                    with opener.open(base + "/webhook", json.dumps(payload).encode(), timeout=3) as reply:
                        self.assertEqual(reply.status, 200)

                notify("resolved")
                m.aws.assert_not_called()
                notify("firing")
                notify("firing")
                m.collect.assert_called_with(TARGET)
                m.aws.assert_called_once_with("start-instances", "--instance-ids", TARGET)
                with opener.open(base + "/metrics", timeout=3) as response:
                    self.assertIn('albatross_recovery_start_seconds{instance_id="' + TARGET + '"}',
                                  response.read().decode())
            finally:
                server.shutdown()
                thread.join(timeout=2)

    def test_rule_missing_or_unhealthy_is_not_ready(self):
        m = load_monitor("ubuntu")
        for rule, ready in (({"name": "InstanceStopped", "health": "ok"}, True),
                            ({"name": "InstanceStopped", "health": "error"}, False),
                            ({"name": "InstanceStopped", "health": "ok", "isPaused": True}, False),
                            ({"name": "Other", "health": "ok"}, False)):
            body = json.dumps({"data": {"groups": [{"rules": [rule]}]}})
            with patch.object(m.urllib.request, "urlopen", return_value=io.StringIO(body)):
                self.assertEqual(m.rule_ready(), ready)
        with patch.object(m.urllib.request, "urlopen", side_effect=TimeoutError):
            self.assertFalse(m.rule_ready())

    def test_only_current_scoped_monitors_supply_proof(self):
        now = datetime.now(UTC)
        run = SimpleNamespace(kind="ec2", monitors=ZONES, outage_at=now - timedelta(seconds=40),
                              monitor_start_at=None, ec2_running_at=now - timedelta(seconds=2),
                              stack_id="lab", vpc_id=SCOPE[2], target=SimpleNamespace(id=TARGET))
        with (patch.dict(os.environ, MGMT_PROMETHEUS_SSM_DIR="/fixture"),
              patch.object(observer, "indexed_stacks", return_value={}),
              patch.object(observer, "PrometheusRoutes") as routes,
              patch.object(observer, "query_prometheus") as query):
            routes.return_value.zone.side_effect = lambda az, monitor_ids: (None, az if monitor_ids == {ZONES[az]} else None)
            row = {"metric": {"job": "recovery", "instance_id": TARGET}, "value": [0, "1"]}
            query.return_value = [row]
            observer.require_monitors(*SCOPE, ZONES)
            routes.assert_called_with(Path("/fixture"), *SCOPE[:3], {})
            self.assertIn("albatross_recovery_ready", query.call_args.args[-1]["query"])
            for invalid in ({}, {"ap-northeast-2b": TARGET}, {"ap-northeast-2a": "one", "ap-northeast-2c": "two"}):
                with self.assertRaises(DemoUnavailable):
                    observer.require_monitors(*SCOPE, invalid)
            for value in (now.timestamp(), now.timestamp()-50, "NaN"):
                row["value"][1] = value
                self.assertEqual(observer.monitor_start(run, SCOPE[1], now), {})
            row["value"][1] = now.timestamp()-20
            row["metric"]["instance_id"] = "i-foreign"
            self.assertEqual(observer.monitor_start(run, SCOPE[1], now), {})
            row["metric"]["instance_id"] = TARGET
            self.assertEqual(observer.monitor_start(run, SCOPE[1], now)["monitor_start_at"], now-timedelta(seconds=20))
            query.return_value = [row, row]
            self.assertEqual(observer.monitor_start(run, SCOPE[1], now), {})
