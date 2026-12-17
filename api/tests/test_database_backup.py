import json
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from app.backup_timer import configured_calendar
from app.deployments.context import DeploymentSource
from app.database_backup import read_backup_schedule, read_database_backup
from app.db_cutover import BackupManifest, CutoverError, RecoveryConfig
from app.stacks import StackConfig


class DatabaseBackupTests(TestCase):
    stack = StackConfig(stack_id="amazon", display_name="Amazon", project="project-a", region="ap-northeast-2")
    configuration = {"backup_bucket": "project-a-db", "backup_region": "ap-northeast-2", "backup_project": "project-a",
                     "hosted_zone_id": "zone", "primary_id": "i-a", "primary_private_ip": "10.0.0.1",
                     "restore_ids": [], "vpc_id": "vpc-a"}
    resources = [
        {"mode": "managed", "type": kind, "instances": [{"attributes": {"id": identifier}}]}
        for kind, identifier in (("aws_vpc", "vpc-a"), ("aws_instance", "i-a"), ("aws_s3_bucket", "project-a-db"))
    ]

    def state(self, configuration):
        return "rev", {"outputs": {"database_recovery": {"value": configuration}}, "resources": self.resources}

    @patch("app.database_backup.boto3.client")
    @patch("app.database_backup.latest_backup")
    def test_publishes_only_scoped_verified_backup_evidence(self, latest, client):
        client.return_value = Mock(spec=["close"])
        latest.return_value = BackupManifest.model_validate({
            "schema": 1, "project": "project-a", "source_instance_id": "i-a", "database": "app",
            "backup_id": "0" * 32, "archive_sha256": "f" * 64, "created_at": datetime(2026, 11, 28, tzinfo=UTC),
        })
        with patch("app.database_backup.verified_dashboard_state", return_value=self.state(self.configuration)):
            response = read_database_backup(self.stack)
        self.assertEqual((response.status, response.vpc_id), ("verified", "vpc-a"))
        self.assertEqual(response.destination.bucket_name, "project-a-db")
        self.assertEqual(response.latest_backup.source_instance_id, "i-a")
        self.assertNotIn("archive_sha256", response.model_dump_json())
        client.return_value.close.assert_called_once_with()

    @patch("app.database_backup.boto3.client")
    @patch("app.database_backup.latest_backup")
    def test_backup_view_accepts_a_promoted_standby_from_the_registered_state(self, latest, client):
        _, state = self.state(self.configuration)
        state["outputs"]["instances"] = {"value": {
            "db-c": {"id": "i-b", "role": "db_standby"},
            "unregistered": {"id": "i-x", "role": "db_standby"},
        }}
        state["resources"] = [*state["resources"], {
            "mode": "managed", "type": "aws_instance", "instances": [{"attributes": {"id": "i-b"}}],
        }]
        latest.return_value = BackupManifest.model_validate({
            "schema": 1, "project": "project-a", "source_instance_id": "i-b", "database": "app",
            "backup_id": "0" * 32, "archive_sha256": "f" * 64,
        })
        with patch("app.database_backup.verified_dashboard_state", return_value=("rev", state)):
            response = read_database_backup(self.stack)
        self.assertEqual(response.latest_backup.source_instance_id, "i-b")
        self.assertEqual(latest.call_args.kwargs["enrolled_sources"], {"i-a", "i-b"})

    @patch("app.database_backup.boto3.client")
    def test_blocks_unmatched_scope_before_opening_s3(self, client):
        for configuration, status in ((None, "not_configured"), (self.configuration | {"vpc_id": "vpc-b"}, "unavailable")):
            with patch("app.database_backup.verified_dashboard_state", return_value=self.state(configuration)):
                self.assertEqual(read_database_backup(self.stack).status, status)
        client.assert_not_called()

    @patch("app.database_backup.boto3.client")
    def test_detached_backup_is_absent_even_with_a_stale_recovery_output(self, client):
        revision, state = self.state(self.configuration)
        state["resources"] = [item for item in state["resources"] if item["type"] != "aws_s3_bucket"]
        with (patch("app.database_backup.verified_dashboard_state", return_value=(revision, state)),
              patch("app.database_backup.database_dsn", return_value="fixture"),
              patch("app.database_backup.TerraformRunStore") as store):
            store.return_value.retained_backup_buckets.return_value = []
            response = read_database_backup(self.stack)
        self.assertEqual(response.status, "not_configured")
        self.assertIsNone(response.destination)
        self.assertIsNone(response.vpc_id)
        client.assert_not_called()

    @patch("app.database_backup.boto3.client")
    @patch("app.database_backup.latest_backup", side_effect=CutoverError("no matching backup"))
    def test_preserved_backup_remains_visible_when_destroy_failed_and_vpc_is_still_managed(self, latest, _client):
        revision, state = self.state(self.configuration)
        state["resources"] = [resource for resource in state["resources"] if resource["type"] != "aws_s3_bucket"]
        with (patch("app.database_backup.verified_dashboard_state", return_value=(revision, state)),
              patch("app.database_backup.database_dsn", return_value="fixture"),
              patch("app.database_backup.TerraformRunStore") as store):
            history = store.return_value.retained_backup_buckets
            history.return_value = [self.configuration["backup_bucket"]]
            observed = read_database_backup(self.stack)
            self.assertEqual((observed.status, observed.vpc_id), ("no_backup", "vpc-a"))
            self.assertEqual(observed.destination.bucket_name, self.configuration["backup_bucket"])
            history.assert_called_once_with("amazon", incomplete_only=True)

            history.reset_mock()
            state["resources"] = []
            self.assertIsNone(read_database_backup(self.stack).destination)
            history.assert_not_called()
        latest.assert_called_once()

    @patch("app.database_backup.boto3.client")
    @patch("app.database_backup.latest_backup", side_effect=CutoverError("no matching backup"))
    def test_reconnected_backup_is_visible_only_for_the_current_vpc(self, latest, _client):
        revision, state = self.state(self.configuration)
        state["resources"] = [item for item in state["resources"] if item["type"] != "aws_s3_bucket"]
        with patch("app.database_backup.verified_dashboard_state", return_value=(revision, state)):
            state["outputs"]["retained_database_backup_bucket"] = {"value": "another-vpcs-backup"}
            self.assertEqual(read_database_backup(self.stack).status, "not_configured")
            state["outputs"]["retained_database_backup_bucket"] = {"value": self.configuration["backup_bucket"]}
            result = read_database_backup(self.stack)
            self.assertEqual((result.status, result.vpc_id), ("no_backup", "vpc-a"))
            self.assertEqual(result.destination.bucket_name, self.configuration["backup_bucket"])
            state["resources"] = []
            self.assertIsNone(read_database_backup(self.stack).destination)
        latest.assert_called_once()

    @patch("app.database_backup.boto3.client")
    @patch("app.database_backup.latest_backup", side_effect=CutoverError("no matching backup"))
    def test_preserves_configured_bucket_when_no_backup_is_verified(self, _latest, _client):
        with patch("app.database_backup.verified_dashboard_state", return_value=self.state(self.configuration)):
            result = read_database_backup(self.stack)
        self.assertEqual(result.status, "no_backup")
        self.assertIsNotNone(result.destination)
        self.assertIsNone(result.latest_backup)

    def test_schedule_requires_the_exact_vpc_and_primary_instance(self):
        recovery = RecoveryConfig.model_validate(self.configuration)
        with TemporaryDirectory() as directory:
            path = Path(directory, "timer.json")
            stack = self.stack.model_copy(update={"database_backup_schedule_file": path})
            self.assertIsNone(read_backup_schedule(stack, recovery))
            body = {"vpc_id": "vpc-a", "source_instance_id": "i-a", "status": "active", "enabled": True,
                    "on_calendar": "*-*-* 03:00:00 Asia/Seoul", "observed_at": "2026-11-29T01:00:00+09:00"}
            path.write_text(json.dumps(body))
            result = read_backup_schedule(stack, recovery)
            self.assertEqual(result.on_calendar, body["on_calendar"])
            self.assertNotIn("source_instance_id", result.model_dump())
            path.write_text(json.dumps(body | {"source_instance_id": "i-b"}))
            self.assertIsNotNone(read_backup_schedule(stack, recovery, {"i-a", "i-b"}))
            self.assertIsNone(read_backup_schedule(stack, recovery, {"i-a"}))
            for entry in ({"vpc_id": "vpc-b"}, {"source_instance_id": "i-b"}, {"observed_at": "2026-11-29T01:00:00"}):
                path.write_text(json.dumps(body | entry))
                self.assertIsNone(read_backup_schedule(stack, recovery))

    def test_configuration_uses_the_service_playbook_for_the_same_registered_vpc(self):
        deployed = Path(__file__).resolve().parents[2] / "ansible/deployment"
        source = DeploymentSource("release", str(deployed), "vpc-a")
        with patch("app.backup_timer.resolve_source", return_value=source):
            self.assertEqual(configured_calendar(self.stack, "vpc-a"), "*-*-* 03:00:00 Asia/Seoul")
            self.assertIsNone(configured_calendar(self.stack, "vpc-b"))
        with TemporaryDirectory() as folder:
            path = Path(folder, "backup-db.yml")
            template = (deployed / "backup-db.yml").read_text().replace("03:00:00", "21:30:00")
            with patch("app.backup_timer.resolve_source", return_value=DeploymentSource("release", folder, "vpc-a")):
                path.write_text(template)
                self.assertEqual(configured_calendar(self.stack, "vpc-a"), "*-*-* 21:30:00 Asia/Seoul")
                for bad in ("no: [", template.replace("21:30:00", "{{ time }}"), template.replace("backup.timer", "other.timer")):
                    path.write_text(bad)
                    self.assertIsNone(configured_calendar(self.stack, "vpc-a"))

    @patch("app.database_backup.boto3.client")
    @patch("app.database_backup.latest_backup", side_effect=CutoverError("empty"))
    def test_actual_timer_wins_over_fallback_and_does_not_depend_on_a_dump(self, _latest, _client):
        _, state = self.state(self.configuration)
        with (
            TemporaryDirectory() as folder,
            patch("app.database_backup.verified_dashboard_state", return_value=("rev", state)),
            patch("app.database_backup.configured_calendar", return_value="daily") as config,
        ):
            path = Path(folder, "timer.json")
            stack = self.stack.model_copy(update={"database_backup_schedule_file": path})
            fallback = read_database_backup(stack)
            self.assertEqual(fallback.configured_on_calendar, "daily")
            self.assertIsNone(fallback.schedule)
            path.write_text(json.dumps({"vpc_id": "vpc-a", "source_instance_id": "i-a", "enabled": False,
                                        "status": "inactive", "observed_at": "2026-12-17T01:00:00+09:00"}))
            live = read_database_backup(stack)
            self.assertIsNone(live.configured_on_calendar)
            self.assertFalse(live.schedule.enabled)
            config.assert_called_once_with(stack, "vpc-a")
