from datetime import UTC, datetime, timedelta
from unittest import TestCase
from unittest.mock import Mock, patch

import boto3
from botocore.credentials import Credentials, RefreshableCredentials

from app import aws_clients as aws
from app import failover_demo, main


class TeamSessionTests(TestCase):
    def setUp(self):
        self.addCleanup(aws.clear_clients)
        self.now = datetime.now(UTC)
        self.refresh = Mock(side_effect=self.metadata)
        self.session = self.session_for("albatross-team")
        self.enterContext(patch.object(boto3, "DEFAULT_SESSION", self.session))

    def metadata(self):
        return dict(access_key="test", secret_key="fixture", token="fixture",
                    expiry_time=(self.now + timedelta(minutes=15)).isoformat())

    def session_for(self, name):
        session = Mock(profile_name=name)
        session._session.get_scoped_config.return_value = {"credential_process": aws._TEAM_EXPORT}
        session.get_credentials.return_value = RefreshableCredentials.create_from_metadata(
            self.metadata(), self.refresh, "custom-process")
        session.get_credentials.return_value._time_fetcher = lambda: self.now
        return session

    def test_refresh_is_bounded_not_per_signature(self):
        creds = self.session.get_credentials()
        main.ec2_client("region")
        failover_demo.client("fis", "region")
        self.now += timedelta(minutes=8)
        for _ in range(18):
            creds.get_frozen_credentials()
        self.refresh.assert_not_called()
        self.now += timedelta(minutes=4)
        creds.get_frozen_credentials()
        self.refresh.assert_called_once()
        self.now += timedelta(minutes=14)
        self.refresh.side_effect = RuntimeError("expired helper")
        with self.assertRaisesRegex(RuntimeError, "expired helper"):
            creds.get_frozen_credentials()

    def test_other_login_methods_keep_the_sdk_defaults(self):
        for variant in ("manual", "custom-command", "static", "assume-role"):
            with self.subTest(variant=variant):
                session = self.session_for("default" if variant == "manual" else "albatross-team")
                if variant == "custom-command":
                    session._session.get_scoped_config.return_value = {"credential_process": "user-helper"}
                if variant == "static":
                    session.get_credentials.return_value = Credentials("test", "fixture")
                if variant == "assume-role":
                    session.get_credentials.return_value.method = "assume-role"
                creds = session.get_credentials()
                before = dict(vars(creds))
                aws._use_team_refresh_window(session)
                self.assertEqual(vars(creds), before)

    def test_login_change_also_replaces_demo_clients_and_existing_login_hooks_work(self):
        first = failover_demo.client("sts", "region")
        self.assertIs(first, failover_demo.client("sts", "region"))
        second = self.session_for("albatross-team")
        boto3.DEFAULT_SESSION = second
        self.assertIsNot(first, failover_demo.client("sts", "region"))
        self.assertEqual(second.client.call_count, 1)
        main.ec2_client.cache_clear()
        main.elb_client.cache_clear()
        failover_demo.client("sts", "region")
        self.assertEqual(second.client.call_count, 2)
