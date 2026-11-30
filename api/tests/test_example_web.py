from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.example_web import example_path
from app.main import app


class ExampleWebTests(TestCase):
    def test_only_example_documents_and_static_assets_are_allowed(self):
        for path in ("", "login", "assets/index-abc.js", "assets/fonts/inter.woff2"):
            self.assertEqual(example_path(path), "/" + path)
        for path in ("api/health", "grafana/", "assets/../index.html", "assets/app.js?url=other", "//localhost/"):
            self.assertIsNone(example_path(path))

    @patch("app.main.mode", return_value="prod")
    @patch("app.main.selected_stack")
    def test_blocks_the_management_origin_and_other_stack_hosts(self, selected_stack, _mode):
        client = TestClient(app)
        for host in ("127.0.0.1:8080", "ubuntu.albatross.localhost:8080"):
            response = client.get("/api/stacks/amazon/example/nginx/", headers={"Host": host})
            self.assertEqual(response.status_code, 404)
        selected_stack.assert_not_called()
