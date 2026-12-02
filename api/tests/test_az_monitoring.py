import json
import os
import socketserver
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase, skipUnless
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import boto3
from botocore.stub import Stubber
from fastapi.testclient import TestClient

from app.auth import require_management_access
from app.inventory import Instance, collect_instance_status
from app.main import app
from app.management_host import ManagementHostSampler
from tests import isolate_management_endpoint

REGION = "ap-northeast-2"
ZONE_A, ZONE_B, ZONE_C = (REGION + letter for letter in "abc")
VPC = "vpc-123"
ENV = {"MGMT_ENV": "prod", "MGMT_PROMETHEUS_NODE_LABEL": "instance_id", "MGMT_PROMETHEUS_PROJECT_LABEL": "project"}


def instance(node_id, az, *, role="api", state="running"):
    return Instance(id=node_id, availability_zone=az, name="shared name", subnet_id=None,
                    instance_type="test", state=state, private_ip=None, role=role)


class ManagementHostTests(TestCase):
    def test_prod_auth_required_then_host_is_independent_of_aws(self):
        with TemporaryDirectory() as temp:
            directory = Path(temp)
            (directory / "stat").write_text("cpu 100 0 0 100 0 0 0 0 65 0\n", encoding="ascii")
            (directory / "meminfo").write_text("MemTotal: 2048 kB\nMemAvailable: 512 kB\n", encoding="ascii")
            client = TestClient(app)
            url = "/api/metrics/management-host"
            with (patch.dict(os.environ, {"MGMT_ENV": "prod", "MGMT_HOST_PROC_DIR": temp}, clear=True),
                  patch("app.main.management_host_sampler", ManagementHostSampler()), patch("app.main.ec2_client") as ec2):
                self.assertEqual(client.get(url).status_code, 401)
                with patch.dict(app.dependency_overrides, {require_management_access: lambda: None}):
                    first = client.get(url)
                    self.assertEqual(first.headers["Cache-Control"], "no-store")
                    self.assertEqual(first.json()["status"], "warming_up")
                    self.assertIsNone(first.json()["cpu_percent"])
                    self.assertEqual(first.json()["memory_used_bytes"], 1536 * 1024)
                    self.assertTrue(first.json()["observed_at"].endswith("Z"))
                    (directory / "stat").write_text("cpu 105 0 0 115 0 0 0 0 90 0\n", encoding="ascii")
                    current = client.get(url).json()
                    self.assertEqual((current["status"], current["cpu_percent"]), ("ready", 25))
                    (directory / "stat").unlink()
                    partial = client.get(url).json()
                    self.assertEqual((partial["status"], partial["cpu_percent"], partial["memory_total_bytes"]),
                                     ("unavailable", None, 2048 * 1024))
                ec2.assert_not_called()


class AwsChecksTests(TestCase):
    def test_permission_failure_keeps_ec2_lifecycle(self):
        client = boto3.client("ec2", region_name=REGION, aws_access_key_id="test", aws_secret_access_key="test")
        node = instance("i-123", ZONE_A)
        with Stubber(client) as stub:
            stub.add_client_error("describe_instance_status", "UnauthorizedOperation", service_message="private reason",
                                  expected_params={"InstanceIds": [node.id], "IncludeAllInstances": True})
            collect_instance_status(client, [node])
            stub.assert_no_pending_responses()
        self.assertEqual(node.state, "running")
        self.assertEqual(node.aws_status_checks.model_dump(),
                         {"status": "permission_denied", "system": None, "instance": None})


def vector(name, node_id, az, value, **labels):
    return {"metric": {"__name__": name, "instance_id": node_id, "job": "telegraf", "az": az, **labels},
            "value": [datetime.now(UTC).timestamp(), str(value)]}


class PrometheusHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        self.server.calls.append(query["query"][0])
        if self.server.code != 200:
            self.send_error(self.server.code)
            return
        result_type = "vector" if url.path.endswith("/query") else "matrix"
        if result_type == "vector":
            result = self.server.vectors
        elif "albatross_overview" in query["query"][0] and self.server.overview:
            result = [{"metric": {"instance_id": "i-a", "job": "telegraf", "az": ZONE_A, "albatross_overview": "cpu"},
                       "values": [[int(query["end"][0]), "23"]]}]
        else:
            result = []
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({"status": "success", "data": {"resultType": result_type, "result": result}}).encode())

    def log_message(self, *args):
        pass


@skipUnless(hasattr(socketserver, "UnixStreamServer"), "Requires Linux Unix domain sockets")
class AzMonitoringTests(TestCase):
    def setUp(self):
        isolate_management_endpoint(self)
        self.root = Path(self.enterContext(TemporaryDirectory()))
        registry = self.root / "stacks.json"
        registry.write_text(json.dumps({"default_stack_id": "amazon", "stacks": [
            {"stack_id": "amazon", "display_name": "Amazon", "project": "test.amazon", "region": REGION},
        ]}), encoding="utf-8")
        self.client = TestClient(app)
        self.enterContext(patch.dict(os.environ, {**ENV, "MGMT_STACKS_FILE": str(registry),
                                                  "MGMT_PROMETHEUS_SSM_DIR": str(self.root),
                                                  "MGMT_PROMETHEUS_URL": "http://cannot-fall-back.invalid"}, clear=True))
        self.enterContext(patch("app.main.ec2_client"))
        self.inventory = self.enterContext(patch("app.main.monitoring_inventory"))
        self.inventory.return_value = VPC, [instance("i-a", ZONE_A), instance("i-c", ZONE_C),
                                             instance("i-b", ZONE_B, role="etcd")]
        self.legacy = self.enterContext(patch("app.metrics.urlopen"))
        self.addCleanup(self.legacy.assert_not_called)
        self.a = self.server(ZONE_A)
        self.c = self.server(ZONE_C)
        self.publish()

    def server(self, az):
        server = self.enterContext(socketserver.UnixStreamServer(str(self.root / f"amazon-{az}.sock"), PrometheusHandler))
        server.code, server.calls, server.vectors, server.overview = 200, [], [], False
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 1)
        self.addCleanup(server.shutdown)
        return server

    def publish(self, *, vpc=VPC, state="ready", reason=None, age=0):
        stamp = (datetime.now(UTC) - timedelta(seconds=age)).isoformat()
        zones = {zone: {"state": state, "reason": reason, "checked_at": stamp,
                        "socket": f"amazon-{zone}.sock" if state == "ready" else None,
                        "instance_id": f"i-monitor-{zone[-1]}"} for zone in (ZONE_A, ZONE_C)}
        data = {"version": 1, "stacks": {"amazon": {"region": REGION, "vpc_id": vpc, "zones": zones}}}
        (self.root / "status.json").write_text(json.dumps(data), encoding="utf-8")

    def chart(self, node):
        response = self.client.get(f"/api/metrics/nodes/{node}?stack_id=amazon")
        self.assertEqual(response.status_code, 200)
        return response.json()

    def health(self):
        response = self.client.get("/api/metrics/service-health?stack_id=amazon")
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_a_observed_c_permission_denied_and_b_excluded(self):
        self.a.overview = True
        self.a.vectors = [vector("up", "i-a", ZONE_A, 1), vector("service_health", "i-a", ZONE_A, 0, service="API"),
                          vector("service_health", "i-a", ZONE_A, 0, project="other", service="Wrong project"),
                          vector("service_health", "i-a", ZONE_C, 0, service="Wrong AZ"),
                          vector("service_health", "i-c", ZONE_A, 0, service="Wrong node")]
        self.c.code = 403
        result = self.chart("i-a")
        self.assertEqual(result["monitoring"]["status"], "observed")
        self.assertEqual(result["overview"]["cpu"]["latest"], 23)
        self.assertTrue(all(f'az="{ZONE_A}"' in call for call in self.a.calls))
        self.assertEqual(self.c.calls, [])
        self.assertEqual(self.chart("i-b")["monitoring"]["status"], "not_monitored")
        self.assertEqual(self.client.get("/api/metrics/nodes/i-replaced").status_code, 404)
        services = self.health()
        self.assertEqual({az: data["status"] for az, data in services["az_status"].items()},
                         {ZONE_A: "observed", ZONE_B: "not_monitored", ZONE_C: "permission_denied"})
        self.assertEqual([(row["name"], row["kind"], row["state"]) for row in services["services"]],
                         [("API", "service", "unhealthy"), ("Telegraf", "collector", "healthy")])
        self.assertIn(f'az="{ZONE_C}"', self.c.calls[0])
        self.assertEqual(self.chart("i-c")["monitoring"]["status"], "permission_denied")

    def test_preparing_waiting_collector_failed_and_no_stale_service(self):
        self.publish(state="connecting")
        self.assertEqual(self.chart("i-a")["monitoring"]["status"], "preparing")
        self.assertEqual(self.a.calls, [])
        self.publish()
        empty = self.chart("i-a")
        self.assertEqual((empty["monitoring"]["status"], empty["series"], empty["overview"]), ("awaiting_samples", [], {}))
        self.a.vectors = [vector("up", "i-a", ZONE_A, 0), vector("service_health", "i-a", ZONE_A, 0, service="Previously seen API")]
        self.assertEqual(self.chart("i-a")["monitoring"]["reason"], "scrape_failed")
        result = self.health()
        self.assertEqual(result["node_status"]["i-a"]["status"], "unavailable")
        self.assertEqual([row["kind"] for row in result["services"]], ["collector"])

    def test_rejects_stale_or_other_vpc_and_handles_no_vpc(self):
        self.publish(vpc="vpc-other")
        self.assertEqual(self.chart("i-a")["monitoring"]["reason"], "scope_mismatch")
        self.publish(age=91)
        self.assertEqual(self.chart("i-c")["monitoring"]["reason"], "route_stale")
        self.assertEqual((self.a.calls, self.c.calls), ([], []))
        self.inventory.return_value = None, []
        self.assertEqual(self.health()["az_status"], {})
