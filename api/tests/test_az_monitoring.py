import json
import os
import re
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
from app.inventory import Instance, Vpc, collect_instance_status
from app.main import app
from app.observations.az_scope import monitoring_inventory
from app.management_host import ManagementHostSampler
from app.observations.cache import ObservationCache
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
        if "instance=~" in query["query"][0] and result_type == "vector":
            result = getattr(self.server, "monitor_checks", [])
        elif "process_resident_memory_bytes" in query["query"][0]:
            result = [{"metric": labels, "values": [[int(query["end"][0]), value]]}
                      for labels, value in getattr(self.server, "process_metrics", [])]
        elif result_type == "vector":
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


class LokiHandler(PrometheusHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        self.server.calls.append(url)
        if self.server.code != 200:
            self.send_error(self.server.code)
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({"status": "success", "data": {
            "resultType": "streams", "result": self.server.streams,
        }}).encode())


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
        self.enterContext(patch("app.observations.az_scope.aws_client"))
        self.inventory = self.enterContext(patch("app.observations.az_scope.monitoring_inventory"))
        self.inventory.return_value = VPC, [instance("i-a", ZONE_A), instance("i-c", ZONE_C),
                                             instance("i-b", ZONE_B, role="etcd")]
        self.legacy = self.enterContext(patch("app.metrics.urlopen"))
        self.addCleanup(self.legacy.assert_not_called)
        self.a = self.server(ZONE_A)
        self.c = self.server(ZONE_C)
        self.publish()

    def server(self, az, *, loki=False):
        suffix = "-loki" if loki else ""
        handler = LokiHandler if loki else PrometheusHandler
        server = self.enterContext(socketserver.UnixStreamServer(str(self.root / f"amazon-{az}{suffix}.sock"), handler))
        server.code, server.calls, server.vectors, server.overview = 200, [], [], False
        server.streams = []
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 1)
        self.addCleanup(server.shutdown)
        return server

    def publish(self, *, vpc=VPC, state="ready", reason=None, age=0, loki=False):
        stamp = (datetime.now(UTC) - timedelta(seconds=age)).isoformat()
        zones = {zone: {"state": state, "reason": reason, "checked_at": stamp,
                        "socket": f"amazon-{zone}.sock" if state == "ready" else None,
                        "instance_id": f"i-monitor-{zone[-1]}"} for zone in (ZONE_A, ZONE_C)}
        if loki:
            for az, record in zones.items():
                record["loki"] = {**record, "socket": f"amazon-{az}-loki.sock"}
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

    def add_monitors(self):
        for az, ip in ((ZONE_A, "10.0.1.10"), (ZONE_C, "10.0.3.10")):
            self.inventory.return_value[1].append(
                instance(f"i-monitor-{az[-1]}", az, role="monitoring").model_copy(update={"private_ip": ip})
            )

    def logs(self, node):
        response = self.client.get(f"/api/stacks/amazon/nodes/{node}/logs")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        return response.json()

    def test_same_stack_monitoring_follows_replacement_after_shared_cache_expires(self):
        self.inventory.side_effect = monitoring_inventory
        replacement = "vpc-456"
        old_vpc = Vpc(id=VPC, name=None, state="available", cidrs=[])
        new_vpc = old_vpc.model_copy(update={"id": replacement})
        log_server = self.server(ZONE_A, loki=True)
        with (patch("app.observations.aws_inventory.vpc_observations", ObservationCache(capacity=32, ttl=4)),
              patch("app.observations.cache.monotonic", return_value=10) as clock,
              patch("app.observations.aws_inventory.find_vpc", return_value=old_vpc) as find,
              patch("app.observations.aws_inventory.instances_in_vpc",
                    side_effect=([instance("i-old", ZONE_A)],
                                 [instance("i-a", ZONE_A), instance("i-monitor-a", ZONE_A, role="monitoring")]))):
            self.assertEqual(self.health()["vpc_id"], VPC)
            find.return_value = new_vpc
            self.publish(vpc=replacement, loki=True)
            clock.return_value = 13.9
            self.assertEqual(self.health()["vpc_id"], VPC)
            self.assertEqual(find.call_count, 1)

            clock.return_value = 14
            self.a.overview = True
            self.a.vectors = [vector("up", "i-a", ZONE_A, 1), vector("service_health", "i-a", ZONE_A, 1, service="FastAPI")]
            stamp = str(int(datetime.now(UTC).timestamp() * 1_000_000_000) - 1_000_000)
            log_server.streams = [{
                "stream": {"instance_id": "i-a", "az": ZONE_A, "unit": "api.service"},
                "values": [[stamp, "new VPC"]],
            }]
            health = self.health()
            self.assertEqual(health["vpc_id"], replacement)
            self.assertTrue(any(row["node_id"] == "i-a" and row["name"] == "FastAPI" and row["state"] == "healthy"
                                for row in health["services"]))
            self.assertEqual(self.chart("i-a")["overview"]["cpu"]["latest"], 23)
            self.assertEqual(self.logs("i-a")["sources"][0]["lines"][0]["message"], "new VPC")
            self.assertEqual(self.client.get("/api/stacks/amazon/nodes/i-old/logs").status_code, 404)
            self.assertEqual(find.call_count, 2)

    def test_web_vpc_checks_monitors_against_selected_vpc_inventory(self):
        registry = Path(os.environ["MGMT_STACKS_FILE"])
        seed = json.loads(registry.read_bytes())
        selected_vpc = "vpc-0123456789abcdef0"
        seed["stacks"][0].update(vpc_mode="existing", vpc_id=selected_vpc)
        registry.write_text(json.dumps(seed), encoding="utf-8")
        self.inventory.return_value = selected_vpc, self.inventory.return_value[1]
        self.add_monitors()
        logs = self.server(ZONE_A, loki=True)
        self.publish(loki=True, vpc=selected_vpc)
        status_file = self.root / "status.json"
        index = json.loads(status_file.read_bytes())
        selected = index["stacks"]["amazon"]
        selected["project"] = "from-aws-vpc"
        selected["zones"][ZONE_A]["instance_id"] = "i-monitor-from-another-vpc"
        selected["zones"][ZONE_A]["loki"]["instance_id"] = "i-monitor-from-another-vpc"
        status_file.write_text(json.dumps(index))
        self.assertEqual(self.chart("i-a")["monitoring"]["reason"], "monitor_identity_mismatch")
        self.assertEqual(self.logs("i-a")["reason"], "monitor_identity_mismatch")
        self.assertEqual((self.a.calls, logs.calls), ([], []))
        selected["zones"][ZONE_A]["instance_id"] = "i-monitor-a"
        selected["zones"][ZONE_A]["loki"]["instance_id"] = "i-monitor-a"
        status_file.write_text(json.dumps(index))
        self.logs("i-a")
        self.assertEqual(len(logs.calls), 1)

    def test_loki_uses_only_its_own_az_and_exact_node_scope(self):
        self.add_monitors()
        a_logs, c_logs = self.server(ZONE_A, loki=True), self.server(ZONE_C, loki=True)
        self.publish(loki=True)
        timestamp = str(int(datetime.now(UTC).timestamp() * 1_000_000_000) - 1_000_000)
        a_logs.streams = [
            {"stream": labels, "values": [[timestamp, line]]}
            for labels, line in (
                ({"instance_id": "i-a", "az": ZONE_A, "project": "test.amazon", "unit": "api.service"}, "valid"),
                ({"instance_id": "i-c", "az": ZONE_A}, "foreign node"),
                ({"instance_id": "i-a", "az": ZONE_C}, "foreign AZ"),
                ({"instance_id": "i-a", "project": "wrong"}, "foreign project"),
                ({"host": "shared name"}, "previous same-name node"),
            )
        ]
        result = self.logs("i-a")
        self.assertEqual((result["availability_zone"], result["status"], result["source"]), (ZONE_A, "observed", "loki"))
        self.assertEqual([line["message"] for source in result["sources"] for line in source["lines"]], ["valid"])
        self.assertEqual(parse_qs(a_logs.calls[0].query)["query"], ['{instance_id="i-a"}'])
        self.assertEqual((c_logs.calls, self.a.calls, self.c.calls), ([], [], []))
        self.assertEqual((self.logs("i-c")["status"], self.logs("i-c")["sources"]), ("observed", []))
        self.assertEqual(self.logs("i-b")["status"], "not_monitored")
        self.assertEqual(self.client.get("/api/stacks/amazon/nodes/i-old/logs").status_code, 404)
        c_logs.code = 403
        self.assertEqual(self.logs("i-c")["status"], "permission_denied")
        self.assertEqual(self.logs("i-a")["status"], "observed")

    def test_loki_opt_in_filter_hides_only_successful_probes_before_limiting(self):
        self.add_monitors()
        self.inventory.return_value[1].append(instance("i-web", ZONE_A, role="web"))
        server = self.server(ZONE_A, loki=True)
        self.publish(loki=True)
        stamp = str(int(datetime.now(UTC).timestamp() * 1_000_000_000) - 1_000_000)
        for node, unit, prefix, path, other in (
            ("i-web", "nginx.access", "127.0.0.1 - - [12/Dec/2026:10:18:15 +0000]", "/healthz", "/nginx_status"),
            ("i-a", "fastapi.service", "INFO:     10.0.0.1:5000 -", "/api/v1/utils/db-readiness/", "/api/v1/utils/health-check"),
        ):
            lines = [f'{prefix} "GET {path} HTTP/1.1" 200 OK', f'{prefix} "HEAD {other}?probe=1 HTTP/2" 204 -',
                     f'{prefix} "GET {path} HTTP/1.1" 503 unavailable', f'{prefix} "GET {path}-info HTTP/1.1" 200 OK',
                     f'error text "GET {path} HTTP/1.1" 200 OK', f'{prefix} "POST {path} HTTP/1.1" 200 OK']
            server.streams = [{"stream": {"instance_id": node, "unit": unit, "collector": "albatross-telegraf"},
                               "values": [[stamp, f'message="{line}" '] for line in lines]}]
            original = self.logs(node)["sources"][0]["lines"]
            self.assertEqual([row["message"] for row in original], lines)
            url = f"/api/stacks/amazon/nodes/{node}/logs"
            self.assertEqual(self.client.get(url + "?include_health=true").json()["sources"][0]["lines"], original)
            result = self.client.get(url + "?include_health=false").json()
            self.assertEqual(result["sources"][0]["lines"], original[2:])
            parameters = parse_qs(server.calls[-1].query)
            self.assertIn(" !~ ", parameters["query"][0])
            self.assertEqual(parameters["limit"], ["200"])

    def test_telegraf_quotes_filter_at_loki_and_preserve_failures_in_api(self):
        self.add_monitors()
        self.inventory.return_value[1].append(instance("i-web", ZONE_A, role="web"))
        server = self.server(ZONE_A, loki=True)
        self.publish(loki=True)
        stamp = str(int(datetime.now(UTC).timestamp() * 1_000_000_000) - 1_000_000)
        for node, unit, prefix, path, other in (
            ("i-web", "nginx.access", "127.0.0.1 - - [17/Dec/2026:19:48:30 +0900]", "/healthz", "/nginx_status"),
            ("i-a", "fastapi.service", "10.0.0.1:5000 - - [2026-12-17 19:48:30.123+09:00]",
             "/api/v1/utils/health-check/", "/api/v1/utils/db-readiness/"),
        ):
            with self.subTest(unit=unit):
                messages = [
                    rf'{prefix} \"GET {path} HTTP/1.1\" 200 3 \"-\" \"Telegraf/1.41.0\"',
                    rf'{prefix} \"HEAD {other}?probe=1 HTTP/2\" 204 -',
                    rf'{prefix} \"GET {path} HTTP/1.1\" 301 redirect',
                    rf'{prefix} \"GET {path} HTTP/1.1\" 401 unauthorized',
                    rf'{prefix} \"HEAD {other} HTTP/2\" 503 unavailable',
                    rf'{prefix} \"POST {path} HTTP/1.1\" 200 OK',
                    rf'{prefix} \"GET /?from={path} HTTP/1.1\" 200 OK',
                    rf'error while handling \"GET {path} HTTP/1.1\" 200',
                ]
                raw = [f'message="{line}" ' for line in messages]
                server.streams = [{"stream": {"instance_id": node, "unit": unit, "collector": "albatross-telegraf"},
                                   "values": [[stamp, line] for line in raw]}]
                url = f"/api/stacks/amazon/nodes/{node}/logs"
                full = self.client.get(url + "?include_health=true").json()["sources"][0]["lines"]
                self.assertEqual([row["message"] for row in full], messages)
                filtered = self.client.get(url + "?include_health=false").json()["sources"][0]["lines"]
                self.assertEqual(filtered, full[2:])
                # 모의 Loki는 모든 줄을 돌려주므로, 실제로 보낸 LogQL도 원본 수집 형식에 대조한다.
                query = parse_qs(server.calls[-1].query)["query"][0]
                exclude = re.compile(json.loads(query.split(" !~ ")[1]))
                self.assertEqual([line for line in raw if not exclude.search(line)], raw[2:])

    def test_telegraf_quotes_count_business_requests_and_exclude_probe_agents(self):
        self.add_monitors()
        self.inventory.return_value[1].append(instance("i-web", ZONE_A, role="web"))
        a = self.server(ZONE_A, loki=True)
        self.server(ZONE_C, loki=True)
        self.publish(loki=True)
        stamp = str(int(datetime.now(UTC).timestamp() * 1_000_000_000) - 1_000_000)

        def stream(node, unit, requests):
            return {"stream": {"instance_id": node, "unit": unit, "collector": "albatross-telegraf"},
                    "values": [[stamp, rf'message="127.0.0.1 - - [now] \"{path} HTTP/1.1\" {code} 3 \"-\" \"{agent}\"" ']
                               for path, code, agent in requests]}

        a.streams = [
            stream("i-web", "nginx.access", [
                ("GET /", 200, "Mozilla/5.0"), ("GET /items?view=list", 304, "Mozilla/5.0"),
                ("GET /", 200, "ELB-HealthChecker/2.0"), ("GET /", 200, "kube-probe/1.0"),
                ("GET /", 200, "Amazon-Route53-Health-Check-Service/1.0"),
                ("GET /healthz", 200, "curl"), ("GET /style.css", 200, "Mozilla/5.0"),
            ]),
            stream("i-a", "fastapi.service", [
                ("GET /api/v1/items/?skip=0", 200, "Mozilla/5.0"), ("POST /api/v1/items/", 201, "Mozilla/5.0"),
                ("POST /api/v1/login/access-token", 401, "Mozilla/5.0"),
                ("GET /api/v1/utils/db-readiness/", 503, "curl"),
            ]),
        ]
        response = self.client.get("/api/stacks/amazon/request-activity").json()
        counts = {row["node_id"]: (row["succeeded"], row["total"]) for row in response["nodes"]}
        self.assertEqual(counts["i-web"], (2, 2))
        self.assertEqual(counts["i-a"], (2, 3))
        query = parse_qs(a.calls[-1].query)["query"][0]
        include, exclude = map(json.loads, query.split(" |~ ")[1].split(" !~ "))
        for item, expected in zip(a.streams, (2, 3)):
            raw = [line for _, line in item["values"]]
            selected = [line for line in raw if re.search(include, line) and not re.search(exclude, line)]
            self.assertEqual(selected, raw[:expected])

    def test_request_activity_separates_page_and_api_filters_node_and_returns_no_log_text(self):
        self.add_monitors()
        self.inventory.return_value[1].append(instance("i-web", ZONE_A, role="web", state="stopped"))
        a, c = self.server(ZONE_A, loki=True), self.server(ZONE_C, loki=True)
        self.publish(loki=True)
        now = int(datetime.now(UTC).timestamp() * 1_000_000_000)

        def stream(node, unit, requests, **labels):
            prefix = "INFO:     10.1.2.3:4567 -" if unit == "fastapi.service" else "127.0.0.1 - - [12/Dec/2026:10:18:15 +0000]"
            return {"stream": {"instance_id": node, "unit": unit, "collector": "albatross-telegraf", **labels},
                    "values": [[str(now - age * 1_000_000_000), f'message="{prefix} "{path} HTTP/1.1" {code} OK" ']
                               for age, path, code in requests]}

        item = "/api/v1/items/c106fd8b-4577-48d0-84a0-8b750274f57d"
        login = [(8, "POST /api/v1/login/access-token", 401)]
        a.streams = [
            stream("i-a", "fastapi.service", login + [
                (2, "PUT " + item, 200), (6, "POST /api/v1/items/", 201), (4, "GET /api/v1/items/?skip=0", 500),
                (1, "GET /api/v1/utils/db-readiness/", 503), (1, "GET /api/v1/users/me", 200),
                (1, "GET /api/v1/items/unrelated", 200), (301, "DELETE " + item, 204)]),
            stream("i-web", "nginx.access", [(5, "GET /login?token=private-value", 304), (9, "GET /", 200),
                                             (1, "GET /assets/index.js", 200), (1, "GET /healthz", 200),
                                             (1, "GET /api/v1/items/", 200), (1, "HEAD /", 200)]),
            {"stream": {"instance_id": "i-web", "unit": "nginx.access", "collector": "albatross-telegraf"},
             "values": [[str(now), 'message="10.0.0.1 - - [today] "GET / HTTP/1.1" 200 1 "-" "ELB-HealthChecker/2.0"" ']]},
            stream("i-a", "other.service", login), stream("i-web", "fastapi.service", login),
            stream("i-a", "fastapi.service", login, project="other"),
            stream("i-a", "fastapi.service", login, az=ZONE_C), stream("i-c", "fastapi.service", login),
            stream("i-foreign", "fastapi.service", login)]
        response = self.client.get("/api/stacks/amazon/request-activity")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        for private in ("private-value", "/api/v1/", "10.1.2.3", item):
            self.assertNotIn(private, response.text)
        result = response.json()
        self.assertEqual((result["stack_id"], result["vpc_id"], result["window_seconds"]), ("amazon", VPC, 300))
        items = {node["node_id"]: node for node in result["nodes"]}
        self.assertEqual(set(items), {"i-web", "i-a", "i-c"})
        for key, success, total, last in (("i-a", 2, 4, 200), ("i-web", 2, 2, 304), ("i-c", 0, 0, None)):
            node = items[key]
            self.assertEqual((node["status"], node["succeeded"], node["total"], node["last_status"]),
                             ("observed", success, total, last))
            self.assertEqual(bool(node["last_request_at"]), bool(total))
            self.assertFalse(node["truncated"])
        self.assertEqual((len(a.calls), len(c.calls), self.a.calls, self.c.calls), (1, 1, [], []))
        query = parse_qs(a.calls[0].query)
        self.assertIn(" |~ ", query["query"][0])
        self.assertIn("instance_id=~", query["query"][0])
        self.assertEqual(int(query["end"][0]) - int(query["start"][0]), 300 * 1_000_000_000)

    def test_activity_requires_auth_reports_partial_and_distinguishes_absent_vpc(self):
        url = "/api/stacks/amazon/request-activity"
        with patch.dict(app.dependency_overrides, {}, clear=True):
            self.assertEqual(self.client.get(url).status_code, 401)
        self.add_monitors()
        a, c = self.server(ZONE_A, loki=True), self.server(ZONE_C, loki=True)
        c.code = 403
        self.publish(loki=True)
        stamp = str(int(datetime.now(UTC).timestamp() * 1_000_000_000) - 1_000_000)
        a.streams = [{"stream": {"instance_id": "i-a", "unit": "fastapi.service"},
                      "values": [[stamp, 'INFO:     127.0.0.1:1 - "POST /api/v1/users/signup HTTP/1.1" 201 Created']]}]
        with patch("app.request_activity.ZONE_LIMIT", 1):
            first, second = self.client.get(url).json()["nodes"]
        self.assertEqual((first["status"], first["total"], first["truncated"]), ("observed", 1, True))
        self.assertEqual((second["status"], second["total"], second["succeeded"]), ("permission_denied", None, None))
        self.publish(loki=True, vpc="vpc-other")
        for node in self.client.get(url).json()["nodes"]:
            self.assertNotEqual(node["status"], "observed")
            self.assertIsNone(node["total"])
        self.assertEqual((len(a.calls), len(c.calls)), (1, 1))
        self.inventory.return_value = None, []
        result = self.client.get(url).json()
        self.assertIsNone(result["vpc_id"])
        self.assertEqual(result["nodes"], [])

    def test_loki_displays_telegraf_body_and_preserves_other_streams(self):
        self.add_monitors()
        server = self.server(ZONE_A, loki=True)
        self.publish(loki=True)
        stamp = str(int(datetime.now(UTC).timestamp() * 1_000_000_000) - 1_000_000)
        body = '경로 "a\\b"\n둘째 줄  '
        labels = {"instance_id": "i-a", "az": ZONE_A, "project": "test.amazon"}
        server.streams = [
            {"stream": {**labels, "unit": "fastapi.service", "collector": "albatross-telegraf"},
             "values": [[stamp, f'message="{body}" ']]},
            {"stream": {**labels, "unit": "external.service"}, "values": [[stamp, 'message="literal" ']]},
        ]
        result = self.logs("i-a")
        self.assertEqual({source["stream"]: source["lines"][0]["message"] for source in result["sources"]},
                         {"fastapi.service": body, "external.service": 'message="literal" '})

    def test_monitor_uses_its_scrape_endpoints_and_keeps_process_metrics_separate(self):
        self.add_monitors()
        self.a.monitor_checks = [
            {"metric": {"__name__": "up", "job": job, "instance": address}, "value": [0, value]}
            for job, address, value in (
                ("prometheus", "10.0.1.10:9090", "1"),
                ("grafana", "10.0.1.10:3000", "1"),
                ("loki", "10.0.1.10:3100", "0"),
                ("loki", "10.0.3.10:3100", "1"),
            )
        ]
        self.a.process_metrics = [
            ({"job": "prometheus", "instance": "10.0.1.10:9090", "__name__": "process_resident_memory_bytes"}, "100"),
            ({"job": "prometheus", "instance": "10.0.3.10:9090", "__name__": "process_resident_memory_bytes"}, "999"),
        ]
        checks = self.health()
        self.assertEqual(checks["node_status"]["i-monitor-a"]["status"], "observed")
        self.assertEqual({row["name"]: row["state"] for row in checks["services"] if row["node_id"] == "i-monitor-a"},
                         {"Prometheus": "healthy", "Grafana": "healthy", "Loki": "unhealthy"})
        snapshot = self.chart("i-monitor-a")
        self.assertEqual(snapshot["monitoring"]["reason"], "no_host_exporter")
        self.assertEqual((snapshot["series"], snapshot["overview"]), ([], {}))
        self.assertEqual([series["latest"] for series in snapshot["process_series"]], [100])

    def test_single_az_b_monitor_serves_metrics_and_logs_for_every_node_az(self):
        # target-v2: 모니터링은 AZ B 한 대뿐이고, AZ A·C 노드의 지표·서비스 상태·로그를 모두 이 서버에서 읽는다.
        vpc = "vpc-0123456789abcdef0"
        registry = Path(os.environ["MGMT_STACKS_FILE"])
        seed = json.loads(registry.read_bytes())
        seed["stacks"][0].update(vpc_mode="existing", vpc_id=vpc)
        registry.write_text(json.dumps(seed), encoding="utf-8")
        self.inventory.return_value = vpc, self.inventory.return_value[1]
        self.inventory.return_value[1].append(
            instance("i-monitor-b", ZONE_B, role="monitoring").model_copy(update={"private_ip": "10.0.2.10"}))
        b, b_logs = self.server(ZONE_B), self.server(ZONE_B, loki=True)
        stamp = datetime.now(UTC).isoformat()
        route = {"state": "ready", "reason": None, "checked_at": stamp, "instance_id": "i-monitor-b"}
        (self.root / "status.json").write_text(json.dumps({"version": 1, "stacks": {"amazon": {
            "region": REGION, "vpc_id": vpc, "zones": {ZONE_B: {
                **route, "socket": f"amazon-{ZONE_B}.sock", "loki": {**route, "socket": f"amazon-{ZONE_B}-loki.sock"},
            }},
        }}}), encoding="utf-8")

        b.overview = True
        chart_a, chart_c = self.chart("i-a"), self.chart("i-c")
        self.assertEqual(chart_a["overview"]["cpu"]["latest"], 23)
        self.assertEqual(chart_a["monitoring"], {"availability_zone": ZONE_A, "status": "observed", "reason": None})
        self.assertEqual((chart_c["monitoring"]["availability_zone"], chart_c["monitoring"]["status"]),
                         (ZONE_C, "awaiting_samples"))
        self.assertTrue(any(f'az="{ZONE_C}"' in call for call in b.calls))

        b.vectors = [vector("up", node, az, 1) for node, az in (("i-a", ZONE_A), ("i-c", ZONE_C))] + [
            vector("service_health", node, az, 1, service="FastAPI") for node, az in (("i-a", ZONE_A), ("i-c", ZONE_C))]
        health = self.health()
        for node, az in (("i-a", ZONE_A), ("i-c", ZONE_C)):
            self.assertEqual(health["node_status"][node], {"availability_zone": az, "status": "observed", "reason": None})
            self.assertEqual(health["az_status"][az]["status"], "observed")
            self.assertTrue(any(row["node_id"] == node and row["name"] == "FastAPI" and row["state"] == "healthy"
                                for row in health["services"]))

        now = str(int(datetime.now(UTC).timestamp() * 1_000_000_000) - 1_000_000)
        b_logs.streams = [{"stream": {"instance_id": node, "az": az, "unit": "api.service"}, "values": [[now, text]]}
                          for node, az, text in (("i-a", ZONE_A, "from a"), ("i-c", ZONE_C, "from c"))]
        for node, az, text in (("i-a", ZONE_A, "from a"), ("i-c", ZONE_C, "from c")):
            result = self.logs(node)
            self.assertEqual((result["availability_zone"], result["status"]), (az, "observed"))
            self.assertEqual([line["message"] for source in result["sources"] for line in source["lines"]], [text])
        self.assertEqual(len(b_logs.calls), 2)
        self.assertEqual(self.logs("i-b")["status"], "not_monitored")
        self.assertEqual((self.a.calls, self.c.calls), ([], []))

    def test_overview_view_queries_only_normalized_metrics_in_the_selected_az(self):
        self.a.overview = True
        response = self.client.get("/api/metrics/nodes/i-a?stack_id=amazon&view=overview")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["overview"]["cpu"]["latest"], 23)
        self.assertEqual(len(self.a.calls), 1)
        self.assertIn('az="' + ZONE_A + '"', self.a.calls[0])
        self.assertEqual(self.c.calls, [])
        self.assertEqual(self.health()["vpc_id"], VPC)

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
