import json
import os
from contextlib import nullcontext
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, quote, urlsplit

from fastapi.testclient import TestClient

from app.main import app
from app.metrics import local_service_observations, service_observations
from tests import isolate_management_endpoint


class MetricsTests(TestCase):
    def setUp(self):
        isolate_management_endpoint(self)
        self.client = TestClient(app)
        self.env = {
            "MGMT_ENV": "prod",
            "MGMT_AWS_PROJECT": "qa-project",
            "MGMT_PROMETHEUS_URL": "http://127.0.0.1:9090/prometheus",
            "MGMT_PROMETHEUS_NODE_LABEL": "ec2_reference",
            "MGMT_PROMETHEUS_PROJECT_LABEL": "managed_stack",
        }

    def query(self, node_id, result):
        payload = {"status": "success", "data": {"resultType": "matrix", "result": result}}
        with (
            patch.dict(os.environ, self.env, clear=True),
            patch("app.metrics.urlopen", side_effect=lambda *args, **kwargs: nullcontext(StringIO(json.dumps(payload)))) as upstream,
        ):
            response = self.client.get(f"/api/metrics/nodes/{quote(node_id, safe='')}")
            return response, urlsplit(upstream.call_args_list[0].args[0])

    def test_reads_dynamic_series_and_filters_identity(self):
        now = int(time())
        labels = {
            "__name__": "custom_service_latency_ms",
            "ec2_reference": "i-01",
            "managed_stack": "qa-project",
            "display_name": "응답 지연",
            "unit": "ms",
            "route": "/checkout",
        }
        response, request = self.query("i-01", [
            {"metric": labels, "values": [[now - 60, "7.3"], [now - 30, "NaN"], [now, "12.2"]]},
            {"metric": {**labels, "ec2_reference": "i-02"}, "values": [[now, "43.1"]]},
            {"metric": {**labels, "managed_stack": "other"}, "values": [[now, "38.5"]]},
        ])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(request.path, "/prometheus/api/v1/query_range")
        query = parse_qs(request.query)
        self.assertEqual(query["query"], ['{ec2_reference="i-01",managed_stack="qa-project"}'])
        self.assertEqual(int(query["end"][0]) - int(query["start"][0]), 900)
        series = response.json()["series"]
        self.assertEqual(len(series), 1)
        self.assertEqual((series[0]["name"], series[0]["unit"], series[0]["latest"]), ("응답 지연", "ms", 12.2))
        self.assertEqual(series[0]["labels"]["route"], "/checkout")
        self.assertIsNone(series[0]["points"][1]["value"])

    def test_quotes_requested_id_and_keeps_empty_data_empty(self):
        node_id = 'node "qa" }'
        response, request = self.query(node_id, [])
        self.assertEqual(response.json()["series"], [])
        self.assertEqual(parse_qs(request.query)["query"], [f'{{ec2_reference={json.dumps(node_id)},managed_stack="qa-project"}}'])

    def test_missing_evaluations_break_the_chart_series(self):
        now = int(time())
        response, _ = self.query("i-01", [{
            "metric": {"__name__": "sample_metric", "ec2_reference": "i-01", "managed_stack": "qa-project"},
            "values": [[now - 300, "30"], [now - 270, "32"], [now - 30, "12"], [now, "15"]],
        }])
        self.assertEqual(response.status_code, 200)
        series = response.json()["series"][0]
        self.assertEqual([point["value"] for point in series["points"]], [30, 32, None, 12, 15])
        self.assertEqual(series["points"][2]["at"], (now - 240) * 1000)
        self.assertEqual(series["latest"], 15)

    def test_optional_display_file_describes_matching_series_and_keeps_unlisted_metrics(self):
        identity = {"ec2_reference": "i-01", "managed_stack": "qa-project"}
        raw = {"__name__": "custom_utilization", "device": "main", **identity}
        now = int(time())
        samples = [[now, "34"]]
        with TemporaryDirectory() as temporary:
            display = Path(temporary) / "metrics.json"
            display.write_text(json.dumps([{
                "match": {"__name__": "custom_utilization", "device": "main"},
                "name": "설비 사용률", "unit": "%", "panel": "usage",
            }]), encoding="utf-8")
            self.env["MGMT_METRICS_DISPLAY_FILE"] = str(display)
            response, _ = self.query("i-01", [
                {"metric": raw, "values": samples},
                {"metric": {**raw, "device": "backup"}, "values": samples},
                {"metric": {**raw, "display_name": "센서 이름", "unit": "ms"}, "values": samples},
            ])
        self.assertEqual(response.status_code, 200)
        series = {item["name"]: item for item in response.json()["series"]}
        self.assertEqual((series["설비 사용률"]["panel"], series["설비 사용률"]["unit"]), ("usage", "%"))
        self.assertEqual(json.loads(series["설비 사용률"]["id"]), raw)
        self.assertIsNone(series["custom_utilization"]["panel"])
        self.assertEqual(series["센서 이름"]["unit"], "ms")

    def test_never_returns_placeholder_on_missing_config_or_failed_query(self):
        with patch.dict(os.environ, {"MGMT_ENV": "prod"}, clear=True):
            self.assertEqual(self.client.get("/api/metrics/nodes/i-01").status_code, 503)
        with patch.dict(os.environ, self.env, clear=True), patch("app.metrics.urlopen", side_effect=OSError("private upstream")):
            response = self.client.get("/api/metrics/nodes/i-01")
            self.assertEqual(response.status_code, 502)
            self.assertNotIn("private upstream", response.text)

    def test_recovery_uses_original_scrape_time_without_exposing_it_on_dashboard(self):
        stamp = time() - 12
        labels = {"__name__": "service_health", "stack": "team", "node": "i-01", "service": "Nginx",
                  "az": "zone-a", "job": "telegraf"}
        check = {"metric": labels, "values": [[stamp - 15, "1"], [stamp, "0"]]}
        collector = {"metric": {**labels, "__name__": "up"}, "values": [[stamp + 3, "1"]]}
        with patch("app.metrics.query_prometheus", return_value=[check]) as query:
            result = service_observations("server", "node", "stack", "team", "service_health", "service",
                                          with_sample_time=True)
            self.assertEqual(query.call_args.args[1:3], ("query", "matrix"))
            self.assertTrue(query.call_args.args[3]["query"].endswith("[45s]"))
            [service] = result.services
            self.assertEqual((service.state, service.sample_at), ("unhealthy", stamp))
            self.assertNotIn("sample_at", result.model_dump()["services"][0])
            query.return_value = [check, collector]
            rows = local_service_observations("server", "node", "stack", "team", "zone-a", {"i-01"},
                                              with_sample_time=True)
            self.assertEqual(query.call_args.args[1:3], ("query", "matrix"))
            self.assertIn('__name__=~"up|service_health"', query.call_args.args[3]["query"])
            self.assertEqual([row.sample_at for row in rows if row.kind == "service"], [stamp])
            query.return_value = [check, check, collector]
            rows = local_service_observations("server", "node", "stack", "team", "zone-a", {"i-01"},
                                              with_sample_time=True)
            self.assertEqual([row.sample_at for row in rows if row.kind == "service"], [None])

    def test_service_health_reads_named_checks_and_filters_project(self):
        env = {**self.env, "MGMT_PROMETHEUS_HEALTH_METRIC": "checks_ready", "MGMT_PROMETHEUS_SERVICE_LABEL": "app_label"}
        labels = {"__name__": "checks_ready", "managed_stack": "qa-project", "ec2_reference": "i-01"}
        result = [
            {"metric": {**labels, "app_label": "Order API"}, "value": [time(), "1"]},
            {"metric": {**labels, "app_label": "Order API", "probe": "db"}, "value": [time(), "0"]},
            {"metric": {**labels, "app_label": "Order API", "check_kind": "collector"}, "value": [time(), "1"]},
            {"metric": {**labels, "app_label": "Cache"}, "value": [time(), "1"]},
            {"metric": {**labels, "app_label": "Proxy"}, "value": [time(), "NaN"]},
            {"metric": {**labels, "managed_stack": "other", "app_label": "Private"}, "value": [time(), "1"]},
        ]
        payload = {"status": "success", "data": {"resultType": "vector", "result": result}}
        with (
            patch.dict(os.environ, env, clear=True),
            patch("app.metrics.urlopen", return_value=nullcontext(StringIO(json.dumps(payload)))) as upstream,
        ):
            response = self.client.get("/api/metrics/service-health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.json()["services"], [
            {"node_id": "i-01", "name": "Cache", "state": "healthy", "kind": "service"},
            {"node_id": "i-01", "name": "Order API", "state": "healthy", "kind": "collector"},
            {"node_id": "i-01", "name": "Order API", "state": "unhealthy", "kind": "service"},
            {"node_id": "i-01", "name": "Proxy", "state": "unknown", "kind": "service"},
        ])
        request = urlsplit(upstream.call_args.args[0])
        self.assertEqual(request.path, "/prometheus/api/v1/query")
        selector = 'checks_ready{managed_stack="qa-project",ec2_reference!="",app_label!=""}'
        self.assertEqual(parse_qs(request.query)["query"], [f"{selector} and (time() - timestamp({selector}) <= 45)"])
