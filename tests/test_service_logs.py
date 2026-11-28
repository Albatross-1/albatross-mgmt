import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.service_logs import MAX_SNAPSHOT_BYTES
from tests import isolate_management_endpoint


class ServiceLogsTests(TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.root = directory / "service-logs"
        (self.root / "amazon").mkdir(parents=True)
        (self.root / "ubuntu").mkdir()
        registry = directory / "stacks.json"
        registry.write_text(json.dumps({"default_stack_id": "amazon", "stacks": [
            {"stack_id": name, "display_name": name, "project": name, "region": "ap-northeast-2"}
            for name in ("amazon", "ubuntu")
        ]}))
        self.enterContext(patch.dict(os.environ, {
            "MGMT_ENV": "prod", "MGMT_STACKS_FILE": str(registry), "MGMT_SERVICE_LOGS_DIR": str(self.root),
            "MGMT_AUTH_ORIGIN": "http://testserver",
        }))
        self.client = TestClient(app)
        self.snapshot = {
            "stack_id": "amazon", "service": "web", "collected_at": "2026-11-29T00:00:00Z",
            "sources": [{"node": "web-a", "stream": "nginx", "status": "ok", "lines": [
                {"timestamp": None, "message": "sample line"},
            ]}, {"node": "web-c", "stream": "nginx", "status": "unavailable", "lines": []}],
        }
        self.path = self.root / "amazon" / "web.json"

    def write(self):
        self.path.write_text(json.dumps(self.snapshot), encoding="utf-8")

    def test_service_logs_require_the_operator_session(self):
        self.write()
        response = self.client.get("/api/stacks/amazon/service-logs?service=web")
        self.assertEqual(response.status_code, 401)
        refresh = self.client.post("/api/stacks/amazon/service-logs/refresh?service=web",
                                   headers={"Origin": "http://testserver"})
        self.assertEqual(refresh.status_code, 401)

    def test_demo_cannot_read_a_mounted_operational_snapshot(self):
        self.write()
        with patch.dict(os.environ, {"MGMT_ENV": "dev", "MGMT_AUTH_ORIGIN": "",
                                     "MGMT_AUTH_BOOTSTRAP_PASSWORD_FILE": ""}):
            response = self.client.get("/api/stacks/amazon/service-logs?service=web")
        self.assertEqual((response.status_code, response.json()["detail"]["code"]), (404, "SERVICE_LOGS_DISABLED"))

    def test_reads_only_registered_stack_and_service(self):
        isolate_management_endpoint(self)
        self.write()
        response = self.client.get("/api/stacks/amazon/service-logs?service=web")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), self.snapshot)
        self.assertEqual(response.headers["cache-control"], "no-store")
        for path, status in (("/api/stacks/unknown/service-logs?service=web", 404),
                             ("/api/stacks/amazon/service-logs?service=../web", 422),
                             ("/api/stacks/ubuntu/service-logs?service=web", 503),
                             ("/api/stacks/amazon/service-logs?service=proxy", 503)):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, status)

    def test_rejects_mismatched_and_oversized_snapshots(self):
        isolate_management_endpoint(self)
        self.snapshot["stack_id"] = "ubuntu"
        self.write()
        url = "/api/stacks/amazon/service-logs?service=web"
        mismatch = self.client.get(url)
        self.assertEqual((mismatch.status_code, mismatch.json()["detail"]["code"]), (503, "SERVICE_LOGS_UNAVAILABLE"))
        self.path.write_bytes(bytes(MAX_SNAPSHOT_BYTES + 1))
        self.assertEqual(self.client.get(url).status_code, 503)

    def test_manual_refresh_collects_before_returning_the_snapshot(self):
        isolate_management_endpoint(self)
        self.write()
        url = "/api/stacks/amazon/service-logs/refresh?service=web"

        def publish(*_):
            self.snapshot["sources"][0]["node_id"] = "i-web-a"
            self.snapshot["sources"][0]["lines"].append({"id": "latest", "timestamp": None, "message": "new request"})
            self.write()

        with patch("app.service_logs.refresh_snapshot", side_effect=publish) as collector:
            self.assertEqual(self.client.post(url, headers={"Origin": "https://other.test"}).status_code, 403)
            collector.assert_not_called()
            response = self.client.post(url, headers={"Origin": "http://testserver"})
            collector.assert_called_once_with(self.root, "amazon", "web")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), self.snapshot)
        self.assertEqual(response.headers["cache-control"], "no-store")

    def test_manual_refresh_reports_collector_unavailable(self):
        isolate_management_endpoint(self)
        self.write()
        response = self.client.post("/api/stacks/amazon/service-logs/refresh?service=web",
                                    headers={"Origin": "http://testserver"})
        self.assertEqual((response.status_code, response.json()["detail"]["code"]), (503, "SERVICE_LOGS_UNAVAILABLE"))
