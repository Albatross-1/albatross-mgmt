from datetime import UTC, datetime
from unittest import TestCase
from unittest.mock import Mock, patch

from app.database_backup import read_database_backup
from app.db_cutover import BackupManifest, CutoverError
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
    def test_blocks_unmatched_scope_before_opening_s3(self, client):
        for configuration, status in ((None, "not_configured"), (self.configuration | {"vpc_id": "vpc-b"}, "unavailable")):
            with patch("app.database_backup.verified_dashboard_state", return_value=self.state(configuration)):
                self.assertEqual(read_database_backup(self.stack).status, status)
        client.assert_not_called()

    @patch("app.database_backup.boto3.client")
    @patch("app.database_backup.latest_backup", side_effect=CutoverError("no matching backup"))
    def test_preserves_configured_bucket_when_no_backup_is_verified(self, _latest, _client):
        with patch("app.database_backup.verified_dashboard_state", return_value=self.state(self.configuration)):
            result = read_database_backup(self.stack)
        self.assertEqual(result.status, "no_backup")
        self.assertIsNotNone(result.destination)
        self.assertIsNone(result.latest_backup)
