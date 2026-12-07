import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app
from tests import isolate_management_endpoint
from app.terraform_runs import TerraformEvent, TerraformRunDetail, TerraformRunStore

TEST_DSN = os.getenv("ALBATROSS_TERRAFORM_TEST_DSN")


class TerraformHistoryTests(TestCase):
    def setUp(self):
        isolate_management_endpoint(self)

    @skipUnless(TEST_DSN, "Set ALBATROSS_TERRAFORM_TEST_DSN to an isolated PostgreSQL database")
    def test_replay_is_idempotent_and_read_routes_are_scoped_with_ordered_events(self):
        store = TerraformRunStore(TEST_DSN)
        store.initialize()
        now = datetime.now(UTC)
        suffix = uuid4().hex
        stack_id = f"rocky-{suffix}"
        run = TerraformRunDetail(
            run_id=uuid4(), stack_id=stack_id, source="ci", external_run_id="build-3", revision="sha-1",
            status="running", started_at=now, updated_at=now, events=[TerraformEvent(
                seq=1, source="terraform", step="vpc", status="running", observed_at=now,
                resource_address="aws_vpc.project",
            )],
        )
        end = now + timedelta(seconds=2)
        succeeded = run.model_copy(update={"status": "succeeded", "updated_at": end, "finished_at": end, "events": [
            TerraformEvent(seq=2, source="terraform", step="vpc", status="succeeded", observed_at=end,
                           aws_id="vpc-0123456789abcdef0", evidence="apply_complete"),
            *run.events,
        ]})
        self.addCleanup(self.remove_run, store, run.run_id)
        for snapshot in (run, succeeded, succeeded, run):
            store.record(snapshot)
        with self.assertRaises(ValueError):
            store.record(run.model_copy(update={"events": [run.events[0].model_copy(update={"status": "failed"})]}))

        with TemporaryDirectory() as directory:
            registry = Path(directory) / "stacks.json"
            other_id = f"ubuntu-{suffix}"
            registry.write_text(json.dumps({"default_stack_id": stack_id, "stacks": [
                {"stack_id": identity, "display_name": identity, "project": identity, "region": "ap-northeast-2"}
                for identity in (stack_id, other_id)
            ]}), encoding="utf-8")
            client = TestClient(app)
            with patch.dict(os.environ, {"MGMT_ENV": "prod", "MGMT_DB_DSN": TEST_DSN, "MGMT_STACKS_FILE": str(registry)}):
                path = f"/api/stacks/{stack_id}/terraform/runs"
                other = f"/api/stacks/{other_id}/terraform/runs"
                summary, = client.get(path).json()["runs"]
                self.assertNotIn("events", summary)
                self.assertEqual(summary["status"], "succeeded")
                self.assertIsNone(summary["result_revision"])
                self.assertEqual(client.get(other).json(), {"runs": []})
                self.assertEqual(client.get(f"{other}/{run.run_id}").status_code, 404)
                detail = client.get(f"{path}/{run.run_id}").json()
                self.assertIsNone(detail["result_revision"])
                self.assertEqual([event["seq"] for event in detail["events"]], [1, 2])
                self.assertEqual(detail["events"][-1]["aws_id"], "vpc-0123456789abcdef0")

    @skipUnless(TEST_DSN, "Set ALBATROSS_TERRAFORM_TEST_DSN to an isolated PostgreSQL database")
    def test_retained_backup_lookup_uses_the_latest_retention_for_one_stack(self):
        store = TerraformRunStore(TEST_DSN)
        store.initialize()
        now = datetime.now(UTC)
        stack_id = f"backup-{uuid4().hex}"
        sibling_id = f"backup-{uuid4().hex}"

        def retention(stack, observed_at, *buckets, source="dashboard"):
            run_id = uuid4()
            self.addCleanup(self.remove_run, store, run_id)
            store.record(TerraformRunDetail(
                run_id=run_id, stack_id=stack, source=source, external_run_id=str(run_id), revision="fixture",
                status="failed", started_at=observed_at, finished_at=observed_at, updated_at=observed_at,
                events=[TerraformEvent(
                    seq=seq, source=source, step="retain_backup", status="succeeded", observed_at=observed_at,
                    aws_id=bucket, evidence="backup_bucket_retained",
                ) for seq, bucket in enumerate(buckets, start=1)],
            ))

        self.assertEqual(store.retained_backup_buckets(stack_id), [])
        retention(stack_id, now, "previous-backup")
        retention(stack_id, now + timedelta(seconds=1), "current-backup-a", "current-backup-b")
        retention(sibling_id, now + timedelta(seconds=2), "other-vpc-backup")
        retention(stack_id, now + timedelta(seconds=3), "ci-backup", source="ci")
        self.assertCountEqual(store.retained_backup_buckets(stack_id), ["current-backup-a", "current-backup-b"])
        self.assertEqual(store.retained_backup_buckets(sibling_id), ["other-vpc-backup"])

    @staticmethod
    def remove_run(store, run_id):
        with store.connect() as connection:
            connection.execute("DELETE FROM albatross_terraform_run WHERE run_id = %s", (run_id,))
