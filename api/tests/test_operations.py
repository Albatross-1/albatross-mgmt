import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app
from tests import isolate_management_endpoint


class OperationRunTests(TestCase):
    def setUp(self):
        isolate_management_endpoint(self)
        self.directory = Path(self.enterContext(TemporaryDirectory())) / "ansible-progress"
        self.enterContext(patch.dict(os.environ, {"MGMT_ANSIBLE_PROGRESS_DIR": str(self.directory)}))
        self.client = TestClient(app)

    def snapshot(self, *, vpc_id="vpc-1", inventory_set="albatross-rocky", kind="deploy"):
        return {
            "run_id": str(uuid4()),
            "kind": kind,
            "vpc_id": vpc_id,
            "inventory_set": inventory_set,
            "status": "running",
            "updated_at": "2026-11-28T12:00:00+09:00",
            "incident_id": str(uuid4()) if kind == "recovery" else None,
            "events": [{
                "seq": 1,
                "step": "restore" if kind == "recovery" else "preflight",
                "status": "running",
                "observed_at": "2026-11-28T12:00:00+09:00",
                "node_id": None,
                "evidence": None,
            }],
        }

    def write_snapshot(self, run):
        self.directory.mkdir(exist_ok=True)
        temporary = self.directory / f".{run['run_id']}.tmp"
        temporary.write_text(json.dumps(run), encoding="utf-8")
        temporary.replace(self.directory / f"{run['run_id']}.json")

    def get_runs(self, vpc_id):
        response = self.client.get("/api/operations/runs", params={"vpc_id": vpc_id})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        return response.json()["runs"]

    def test_historical_deployment_keeps_steps_on_both_sides_of_a_retired_step(self):
        run = self.snapshot()
        run["events"].extend([dict(run["events"][0], step="scap", seq=2),
                              dict(run["events"][0], step="postgresql", seq=3)])
        self.write_snapshot(run)
        saved, = self.get_runs("vpc-1")
        self.assertEqual([item["step"] for item in saved["events"]], ["preflight", "postgresql"])

    def test_reads_latest_atomic_snapshot_and_keeps_vpcs_and_runs_separate(self):
        deployment = self.snapshot()
        recovery = self.snapshot(kind="recovery")
        ubuntu_deployment = self.snapshot(vpc_id="vpc-2", inventory_set="albatross-ubuntu")
        for run in (deployment, recovery, ubuntu_deployment):
            self.write_snapshot(run)

        before = {run["run_id"]: run for run in self.get_runs("vpc-1")}
        self.assertEqual(set(before), {deployment["run_id"], recovery["run_id"]})
        self.assertEqual(before[recovery["run_id"]]["status"], "running")
        self.assertEqual(before[recovery["run_id"]]["incident_id"], recovery["incident_id"])
        self.assertEqual(before[recovery["run_id"]]["events"][0]["observed_at"], "2026-11-28T03:00:00Z")
        self.assertEqual([run["inventory_set"] for run in self.get_runs("vpc-2")], ["albatross-ubuntu"])

        recovery.update(status="failed", updated_at="2026-11-28T03:00:04Z")
        recovery["events"].append({
            "seq": 2, "step": "restore", "status": "failed", "observed_at": recovery["updated_at"],
            "node_id": "i-00000000000000072", "evidence": None,
        })
        self.write_snapshot(recovery)
        latest, older = self.get_runs("vpc-1")
        self.assertEqual(latest, {
            **recovery, "events": [{**recovery["events"][0], "observed_at": "2026-11-28T03:00:00Z"},
                                  recovery["events"][1]],
        })
        self.assertEqual(older, before[deployment["run_id"]])

    def test_reads_only_valid_snapshots_and_exposes_only_progress_fields(self):
        run = self.snapshot()
        run["stdout"] = "raw play output"
        run["events"][0]["stderr"] = "secret password"
        self.write_snapshot(run)
        (self.directory / "database-recovery-status.json").write_text(json.dumps(run), encoding="utf-8")
        (self.directory / f"{uuid4()}.json").write_text(json.dumps(run), encoding="utf-8")
        (self.directory / f"{uuid4()}.json").write_text("{", encoding="utf-8")
        (self.directory / f"{uuid4()}.tmp").write_text(json.dumps(run), encoding="utf-8")
        valid, = self.get_runs("vpc-1")
        self.assertNotIn("stdout", valid)
        self.assertNotIn("stderr", valid["events"][0])

    def test_empty_directory_and_vpc_and_required_filter(self):
        self.assertEqual(self.get_runs("vpc-1"), [])
        self.write_snapshot(self.snapshot())
        self.assertEqual(self.get_runs("vpc-9"), [])
        self.assertEqual(self.client.get("/api/operations/runs").status_code, 422)
        with patch.dict(os.environ, {"MGMT_ANSIBLE_PROGRESS_DIR": ""}):
            self.assertEqual(self.get_runs("vpc-1"), [])
