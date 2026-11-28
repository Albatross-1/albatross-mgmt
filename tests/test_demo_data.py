import os
from unittest import TestCase
from unittest.mock import call, patch

import psycopg
from fastapi.testclient import TestClient

from app.main import app
from tests import isolate_management_endpoint


class DemoDataTests(TestCase):
    def setUp(self):
        isolate_management_endpoint(self)
        self.client = self.enterContext(TestClient(app))

    def test_dev_reads_environment_and_per_node_metrics(self):
        environment = {"initialNodeId": "demo-node", "nodes": [{"id": "demo-node", "name": "DB fixture"}]}
        metrics = {"series": [{"name": "CPU 사용률", "latest": 42}]}
        with (
            patch.dict(os.environ, {"MGMT_ENV": "dev"}, clear=True),
            patch("app.main.read_demo_data", side_effect=[environment, metrics]) as read,
        ):
            for path, payload in [
                ("/api/demo/environment", environment),
                ("/api/demo/metrics/demo-node", metrics),
            ]:
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), payload)
                self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertEqual(read.call_args_list, [call("environment"), call("metrics", node_id="demo-node")])

    def test_prod_rejects_demo_requests_before_reading_database(self):
        with (
            patch.dict(os.environ, {"MGMT_ENV": "prod"}, clear=True),
            patch("app.demo_data.psycopg.connect") as connect,
        ):
            for path in ["/api/demo/environment", "/api/demo/metrics/demo-node"]:
                response = self.client.get(path)
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response.json()["detail"]["code"], "DEMO_DISABLED")
            connect.assert_not_called()

    def test_missing_metric_is_distinct_from_a_missing_fixture_document(self):
        with (
            patch.dict(os.environ, {"MGMT_ENV": "dev", "MGMT_DB_DSN": "dbname=isolated_test"}, clear=True),
            patch("app.demo_data.psycopg.connect") as connect,
        ):
            execute = connect.return_value.__enter__.return_value.execute
            execute.return_value.fetchone.side_effect = [(None,), None]
            missing = self.client.get("/api/demo/metrics/missing-node")
            self.assertEqual(missing.status_code, 404)
            self.assertEqual(missing.json()["detail"]["code"], "DEMO_NODE_NOT_FOUND")
            unavailable = self.client.get("/api/demo/metrics/missing-node")
            self.assertEqual(unavailable.status_code, 503)
            self.assertEqual(unavailable.json()["detail"]["code"], "DEMO_DATA_UNAVAILABLE")
            self.assertEqual(execute.call_args.args[1], ("missing-node", "metrics"))

    def test_database_failure_returns_a_redacted_demo_error(self):
        with (
            patch.dict(os.environ, {"MGMT_ENV": "dev", "MGMT_DB_DSN": "dbname=isolated_test"}, clear=True),
            patch("app.demo_data.psycopg.connect", side_effect=psycopg.OperationalError("connection details")),
        ):
            response = self.client.get("/api/demo/environment")
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()["detail"]["code"], "DEMO_DATA_UNAVAILABLE")
            self.assertNotIn("connection details", response.text)
