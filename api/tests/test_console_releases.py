import importlib.util
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.ansible_workflow import DeploymentStore, TEAM_IMAGES
from app.main import app
from tests import isolate_management_endpoint

ROUTE = "/api/management/releases"


class ConsoleReleaseTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.releases = self.root / "releases"
        self.releases.mkdir()
        self.client = TestClient(app)
        self.enterContext(patch.dict(os.environ, {
            "MGMT_ENV": "prod", "MGMT_ANSIBLE_WEB_STATE_DIR": str(self.root),
        }))
        path = Path(__file__).resolve().parents[2] / "deploy/scripts/ansible-web-worker.py"
        spec = importlib.util.spec_from_file_location("ansible_web_worker", path)
        worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(worker)
        self.report = worker.Worker.observe_console_release
        self.worker = SimpleNamespace(ops=self.root, workspace=DeploymentStore(self.root))

    def stage(self, version):
        folder = self.releases / version
        folder.mkdir(exist_ok=True)
        payload = {"version": version, "source": "1" * 40, "ignored": "internal-only", "images": {
            key: "ghcr.io/albatross-1/albatross-mgmt-" + ("web" if role == "web" else "api") + "@sha256:" + "a" * 64
            for role, key in TEAM_IMAGES.items()
        }}
        (folder / "release.json").write_text(json.dumps(payload))

    def confirm(self, version):
        pending = self.releases / "candidate.json"
        pending.write_text(json.dumps({"version": version, "root": "internal-only"}))
        pending.replace(self.releases / "active-compose.json")
        self.report(self.worker)

    def test_auth_even_when_no_history(self):
        self.assertEqual(self.client.get(ROUTE).status_code, 401)

    def test_only_confirmed_releases_per_vm_including_rollback(self):
        isolate_management_endpoint(self)
        self.stage("v0.1.49")
        self.stage("v0.1.50")
        self.report(self.worker)
        self.assertEqual(self.client.get(ROUTE).json(), [])
        for version in ["v0.1.49", "v0.1.49", "v0.1.50", "v0.1.49"]:
            self.confirm(version)
        result = self.client.get(ROUTE)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.headers["cache-control"], "no-store")
        self.assertNotIn("internal-only", result.text)
        self.assertEqual([entry["version"] for entry in result.json()], ["v0.1.49", "v0.1.50", "v0.1.49"])
        self.assertEqual(set(result.json()[0]["images"]), {"web", "api", "worker", "ansible"})
        with patch.dict(os.environ, {"MGMT_ANSIBLE_WEB_STATE_DIR": str(self.root / "other")}):
            self.assertEqual(self.client.get(ROUTE).json(), [])
            self.assertFalse((self.root / "other").exists())

    def test_cap_and_invalid_candidates_do_not_replace_last_good_record(self):
        isolate_management_endpoint(self)
        for n in range(25):
            self.stage(f"v0.1.{n}")
            self.confirm(f"v0.1.{n}")
        self.confirm("../../other")
        self.confirm("v0.1.99")
        self.stage("v0.1.99")
        path = self.releases / "v0.1.99/release.json"
        path.write_text(path.read_text().replace("ghcr.io", "not-the-team-registry"))
        self.report(self.worker)
        history = self.client.get(ROUTE).json()
        self.assertEqual(len(history), 20)
        self.assertEqual(history[0]["version"], "v0.1.24")
        self.assertEqual(history[-1]["version"], "v0.1.5")
