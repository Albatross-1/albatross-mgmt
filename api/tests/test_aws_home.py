import json
import os
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

import boto3
import psycopg
from botocore.stub import Stubber
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo

from app.aws_free_tier import FreeTierCredit, FreeTierUsage, main as initialize_free_tier
from app.aws_resource_summary import EC2_LIVE_STATES, NAT_LIVE_STATES, ResourceCounts
from app.main import app
from tests import isolate_management_endpoint


SUMMARY = "/api/aws/resources/summary"
USAGE = "/api/aws/free-tier-usage"
ORIGIN = "http://127.0.0.1:8080"
ACCOUNT = "111111111111"
OTHER_ACCOUNT = "222222222222"
TEST_DSN = os.getenv("ALBATROSS_FREE_TIER_TEST_DSN")
NOVEMBER = datetime(2026, 11, 29, 10, 0, tzinfo=UTC)
DECEMBER = datetime(2026, 12, 1, tzinfo=UTC)
UNAVAILABLE_CREDIT = FreeTierCredit(status="unavailable")
ACTIVE_PLAN = {"accountPlanType": "PAID", "accountPlanStatus": "ACTIVE"}


def fixture_client(service: str, region: str = "us-east-1"):
    return boto3.client(service, region_name=region, aws_access_key_id="fixture", aws_secret_access_key="fixture")


class ResourceSummaryTests(TestCase):
    def setUp(self):
        isolate_management_endpoint(self)
        directory = Path(self.enterContext(TemporaryDirectory()))
        registry = directory / "stacks.json"
        registry.write_text(json.dumps({"default_stack_id": "amazon", "stacks": [
            {"stack_id": stack, "project": stack, "display_name": stack, "region": "ap-northeast-2"}
            for stack in ("amazon", "ubuntu")
        ]}))
        self.enterContext(patch.dict(os.environ, {"MGMT_ENV": "prod", "MGMT_STACKS_FILE": str(registry)}))
        self.enterContext(patch("app.aws_resource_summary.region_cache", {}))
        self.client = TestClient(app, base_url=ORIGIN)

    def test_registered_region_is_deduplicated_and_only_describe_pages_are_counted(self):
        ec2 = fixture_client("ec2", "ap-northeast-2")
        elb = fixture_client("elbv2", "ap-northeast-2")
        with (Stubber(ec2) as ec2_stubs, Stubber(elb) as elb_stubs,
              patch("app.main.ec2_client", return_value=ec2) as ec2_factory,
              patch("app.main.elb_client", return_value=elb) as elb_factory):
            ec2_stubs.add_response("describe_instances", {"Reservations": [{"Instances": [
                {"InstanceId": "i-1", "State": {"Name": "running"}},
                {"InstanceId": "i-2", "State": {"Name": "stopped"}},
                {"InstanceId": "i-3", "State": {"Name": "terminated"}},
            ]}]}, {"MaxResults": 100, "Filters": [
                {"Name": "instance-state-name", "Values": sorted(EC2_LIVE_STATES)},
            ]})
            ec2_stubs.add_response("describe_vpcs", {"Vpcs": [{"VpcId": "vpc-1"}], "NextToken": "next"},
                                   {"MaxResults": 100})
            ec2_stubs.add_response("describe_vpcs", {"Vpcs": [{"VpcId": "vpc-2"}]},
                                   {"MaxResults": 100, "NextToken": "next"})
            ec2_stubs.add_response("describe_subnets", {"Subnets": [{"SubnetId": "subnet-1"}]}, {"MaxResults": 100})
            ec2_stubs.add_response("describe_nat_gateways", {"NatGateways": [
                {"NatGatewayId": "nat-1", "State": "available"}, {"NatGatewayId": "nat-2", "State": "deleted"},
            ]}, {"MaxResults": 100, "Filter": [{"Name": "state", "Values": sorted(NAT_LIVE_STATES)}]})
            elb_stubs.add_response("describe_load_balancers", {"LoadBalancers": [
                {"LoadBalancerArn": "arn:fixture:one", "Type": "application"},
                {"LoadBalancerArn": "arn:fixture:two", "Type": "network"},
            ]}, {"PageSize": 100})
            first = self.client.get(SUMMARY)
            self.assertEqual(first.status_code, 200, first.text)
            self.assertEqual(self.client.get(SUMMARY).json(), first.json())
            ec2_factory.assert_called_once_with("ap-northeast-2")
            elb_factory.assert_called_once_with("ap-northeast-2")
            ec2_stubs.assert_no_pending_responses()
            elb_stubs.assert_no_pending_responses()
        region, = first.json()["regions"]
        self.assertEqual((region["region"], region["status"]), ("ap-northeast-2", "ready"))
        self.assertEqual(region["counts"], {"vpcs": 2, "subnets": 1, "ec2_running": 1,
                                           "ec2_other": 1, "nat_gateways": 1, "load_balancers": 2})

    def test_sixty_second_cache_distinguishes_zero_from_failed_refresh(self):
        zero = ResourceCounts(vpcs=0, subnets=0, ec2_running=0, ec2_other=0, nat_gateways=0, load_balancers=0)
        with (patch("app.aws_resource_summary.monotonic", return_value=0) as clock,
              patch("app.main.ec2_client"), patch("app.main.elb_client"),
              patch("app.aws_resource_summary.count_resources", side_effect=[zero, KeyError("response")]) as collect):
            first = self.client.get(SUMMARY).json()["regions"][0]
            self.assertEqual(first["status"], "ready")
            self.assertEqual(first["counts"], zero.model_dump())
            clock.return_value = 59
            self.assertEqual(self.client.get(SUMMARY).json()["regions"][0], first)
            clock.return_value = 60
            failed = self.client.get(SUMMARY).json()["regions"][0]
            self.assertEqual((failed["status"], failed["counts"]), ("unavailable", None))
            self.assertEqual(collect.call_count, 2)


class AuthAndScopeTests(TestCase):
    def test_routes_require_the_operator_session(self):
        client = TestClient(app, base_url=ORIGIN)
        with (patch.dict(os.environ, {"MGMT_ENV": "prod"}), patch("app.aws_free_tier.boto3.Session") as aws,
              patch("app.aws_free_tier.connect") as database, patch("app.main.ec2_client") as ec2):
            self.assertEqual(client.get(SUMMARY).status_code, 401)
            self.assertEqual(client.get(USAGE).status_code, 401)
            self.assertEqual(client.post(f"{USAGE}/refresh", headers={"Origin": ORIGIN}).status_code, 401)
            aws.assert_not_called()
            database.assert_not_called()
            ec2.assert_not_called()

    def test_team_login_uses_active_local_profile_even_without_terraform_targets(self):
        isolate_management_endpoint(self)
        client = TestClient(app, base_url=ORIGIN)
        root = Path(self.enterContext(TemporaryDirectory()))
        registry = root / "targets.json"
        registry.write_text("[]")
        home = root / "login-home"
        home.mkdir()
        config = home / "config"
        with (patch.dict(os.environ, {"MGMT_ENV": "prod", "MGMT_AWS_ACCOUNT_ID": "",
                                     "AWS_PROFILE": "albatross-team", "AWS_CONFIG_FILE": str(root / "config"),
                                     "MGMT_TERRAFORM_TARGETS_FILE": str(registry)}),
              patch("app.aws_free_tier.load_snapshot", return_value={"billing_month": "2026-12"}) as load,
              patch("app.aws_free_tier.boto3.Session") as aws):
            for account in (ACCOUNT, OTHER_ACCOUNT):
                config.write_text(f"[profile albatross]\nlogin_session=arn:aws:iam::{account}:user/test\n")
                response = client.get(USAGE)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["status"], "not_collected")
                self.assertEqual(load.call_args.args[0], account)
            load.reset_mock()
            registry.write_text(json.dumps([{"aws_account_id": ACCOUNT}]))
            with patch.dict(os.environ, {"MGMT_AWS_ACCOUNT_ID": ACCOUNT}):
                self.assertEqual(client.get(USAGE).status_code, 503)
            config.unlink()
            self.assertEqual(client.get(USAGE).status_code, 503)
            for invalid in ("invalid", "[profile other]\nlogin_session=arn:aws:iam::111111111111:root",
                            "[profile albatross]\nlogin_session=not-an-arn"):
                config.write_text(invalid)
                self.assertEqual(client.get(USAGE).status_code, 503)
            load.assert_not_called()
            aws.assert_not_called()

    def test_missing_or_mixed_config_cannot_choose_another_account(self):
        isolate_management_endpoint(self)
        client = TestClient(app, base_url=ORIGIN)
        directory = Path(self.enterContext(TemporaryDirectory()))
        registry = directory / "targets.json"
        with (patch.dict(os.environ, {"MGMT_ENV": "prod", "MGMT_AWS_ACCOUNT_ID": "",
                                     "MGMT_TERRAFORM_TARGETS_FILE": str(registry)}),
              patch("app.aws_free_tier.load_snapshot") as load, patch("app.aws_free_tier.boto3.Session") as aws):
            for entry in ([], [ACCOUNT, OTHER_ACCOUNT], [ACCOUNT, None]):
                registry.write_text(json.dumps([{"aws_account_id": account} for account in entry]))
                response = client.get(USAGE)
                self.assertEqual((response.status_code, response.json()["detail"]["code"]),
                                 (503, "FREE_TIER_ACCOUNT_UNCONFIGURED"))
            load.assert_not_called()
            registry.write_text(json.dumps([{"aws_account_id": ACCOUNT}, {"workload_aws_account_id": ACCOUNT}]))
            load.return_value = {"billing_month": "2026-11", "status": "not_collected"}
            self.assertEqual(client.get(USAGE).status_code, 200)
            self.assertEqual(load.call_args.args[0], ACCOUNT)
            aws.assert_not_called()


@skipUnless(TEST_DSN, "Set ALBATROSS_FREE_TIER_TEST_DSN to an isolated PostgreSQL database")
class FreeTierCacheTests(TestCase):
    def setUp(self):
        isolate_management_endpoint(self)
        schema_name = f"free_tier_test_{uuid4().hex}"
        self.schema = sql.Identifier(schema_name)
        with psycopg.connect(TEST_DSN, autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(self.schema))
        self.addCleanup(self.drop_schema)
        self.dsn = make_conninfo(TEST_DSN, options=f"-c search_path={schema_name}")
        self.enterContext(patch.dict(os.environ, {"MGMT_ENV": "prod", "MGMT_DB_DSN": self.dsn,
                                                 "MGMT_AWS_ACCOUNT_ID": ACCOUNT, "MGMT_AUTH_ORIGIN": ORIGIN}))
        self.clock = self.enterContext(patch("app.aws_free_tier.utc_now", return_value=NOVEMBER))
        with patch("sys.argv", ["aws_free_tier", "init"]):
            initialize_free_tier()
            initialize_free_tier()
        self.client = TestClient(app, base_url=ORIGIN)

    def drop_schema(self):
        with psycopg.connect(TEST_DSN, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(self.schema))

    def refresh(self):
        return self.client.post(f"{USAGE}/refresh", headers={"Origin": ORIGIN})

    def cached(self):
        response = self.client.get(USAGE)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def aws_clients(self, caller=ACCOUNT):
        identity = fixture_client("sts")
        freetier = fixture_client("freetier")
        identity_stubs = self.enterContext(Stubber(identity))
        identity_stubs.add_response("get_caller_identity", {"UserId": "fixture-account", "Account": caller,
                                                           "Arn": f"arn:aws:iam::{caller}:user/fixture"}, {})
        usage_stubs = self.enterContext(Stubber(freetier))
        session = self.enterContext(patch("app.aws_free_tier.boto3.Session")).return_value
        session.client.side_effect = lambda service, **_: {"sts": identity, "freetier": freetier}[service]
        return usage_stubs, session

    def test_pages_round_trip_and_get_is_db_only_for_account_and_month(self):
        with patch("app.aws_free_tier.boto3.Session") as aws:
            self.assertEqual(self.cached(), {"billing_month": "2026-11", "status": "not_collected",
                                            "collected_at": None, "usages": []})
            cross_origin = self.client.post(f"{USAGE}/refresh", headers={"Origin": "https://other.invalid"})
            self.assertEqual(cross_origin.status_code, 403)
            aws.assert_not_called()
        usage_stubs, session = self.aws_clients()
        usage_stubs.add_response("get_free_tier_usage", {"freeTierUsages": [{
            "service": "EC2", "actualUsageAmount": 0, "forecastedUsageAmount": 19.5,
            "limit": 50, "usageType": "example", "freeTierType": "Always Free",
        }], "nextToken": "next"}, {"maxResults": 1000})
        usage_stubs.add_response("get_free_tier_usage", {"freeTierUsages": [{"service": "Lambda"}]},
                                 {"maxResults": 1000, "nextToken": "next"})
        usage_stubs.add_response("get_account_plan_state", {
            **ACTIVE_PLAN, "accountId": ACCOUNT, "accountPlanRemainingCredits": {"amount": 0, "unit": "USD"},
        }, {})
        response = self.refresh()
        self.assertEqual(response.status_code, 200, response.text)
        snapshot = response.json()
        self.assertEqual(snapshot["status"], "ready")
        self.assertEqual(snapshot["usages"][0]["actual_usage"], 0)
        self.assertEqual(snapshot["usages"][0]["forecast_usage"], 19.5)
        self.assertEqual(snapshot["usages"][0]["usage_type"], "example")
        self.assertIsNone(snapshot["usages"][0]["region"])
        self.assertEqual(snapshot["usages"][1]["service"], "Lambda")
        self.assertIsNone(snapshot["usages"][1]["actual_usage"])
        self.assertEqual(snapshot["credit"], {"status": "ready", "remaining_amount": 0, "currency": "USD",
                                              "collected_at": "2026-11-29T10:00:00Z"})
        self.assertEqual(self.cached(), snapshot)
        usage_stubs.assert_no_pending_responses()
        self.assertEqual([call.args[0] for call in session.client.call_args_list], ["sts", "freetier"])
        with patch.dict(os.environ, {"MGMT_AWS_ACCOUNT_ID": OTHER_ACCOUNT}):
            self.assertEqual(self.cached()["status"], "not_collected")
            self.assertNotIn("credit", self.cached())
        self.clock.return_value = DECEMBER
        self.assertEqual(self.cached()["billing_month"], "2026-12")
        self.assertEqual(self.cached()["status"], "not_collected")
        self.assertEqual(session.client.call_count, 2)

    def test_optional_credit_failure_still_saves_usage(self):
        for error_code in ("AccessDeniedException", "ResourceNotFoundException", "InternalServerException", None, "wrong_account"):
            with self.subTest(error_code=error_code):
                stubs, _ = self.aws_clients()
                stubs.add_response("get_free_tier_usage", {"freeTierUsages": [{"service": "EC2"}]}, {"maxResults": 1000})
                if error_code is None:
                    stubs.add_response("get_account_plan_state", {**ACTIVE_PLAN, "accountId": ACCOUNT}, {})
                elif error_code == "wrong_account":
                    stubs.add_response("get_account_plan_state", {
                        **ACTIVE_PLAN, "accountId": OTHER_ACCOUNT,
                        "accountPlanRemainingCredits": {"amount": 100, "unit": "USD"},
                    }, {})
                else:
                    stubs.add_client_error("get_account_plan_state", service_error_code=error_code, expected_params={})
                response = self.refresh()
                self.assertEqual(response.status_code, 200, response.text)
                snapshot = response.json()
                self.assertEqual(snapshot["status"], "ready")
                self.assertEqual(snapshot["usages"][0]["service"], "EC2")
                expected = UNAVAILABLE_CREDIT.model_dump(mode="json")
                reasons = {
                    "AccessDeniedException": "access_denied", "ResourceNotFoundException": "plan_not_found",
                    "InternalServerException": "retry_later", None: "no_balance",
                }
                if error_code in reasons:
                    expected["reason"] = reasons[error_code]
                self.assertEqual(snapshot["credit"], expected)
                self.assertEqual(self.cached(), snapshot)
                stubs.assert_no_pending_responses()

    def test_additive_migration_preserves_existing_rows_and_checks_before_aws(self):
        with psycopg.connect(self.dsn) as conn:
            conn.execute("ALTER TABLE albatross_aws_free_tier_snapshot DROP COLUMN credit")
            conn.execute("INSERT INTO albatross_aws_free_tier_snapshot VALUES (%s, %s, %s, '[{\"service\":\"EC2\"}]')",
                         (ACCOUNT, NOVEMBER.date().replace(day=1), NOVEMBER))
        with patch("app.aws_free_tier.boto3.Session") as aws:
            self.assertEqual(self.refresh().json()["detail"]["code"], "FREE_TIER_CACHE_WRITE_FAILED")
            with patch("sys.argv", ["aws_free_tier", "init"]):
                initialize_free_tier()
                initialize_free_tier()
            snapshot = self.cached()
            self.assertEqual(snapshot["status"], "ready")
            self.assertEqual(snapshot["usages"][0]["service"], "EC2")
            self.assertNotIn("credit", snapshot)
            aws.assert_not_called()

    def test_preserves_last_success_on_partial_provider_or_database_failure(self):
        with patch("app.aws_free_tier.fetch_usage_and_credit", return_value=([], UNAVAILABLE_CREDIT)):
            initial = self.refresh()
        self.assertEqual((initial.status_code, initial.json()["status"], initial.json()["usages"]), (200, "ready", []))
        usage_stubs, _ = self.aws_clients()
        usage_stubs.add_response("get_free_tier_usage", {"freeTierUsages": [{"service": "EC2"}], "nextToken": "next"},
                                 {"maxResults": 1000})
        usage_stubs.add_client_error("get_free_tier_usage", service_error_code="AccessDeniedException",
                                    expected_params={"maxResults": 1000, "nextToken": "next"})
        forbidden = self.refresh()
        self.assertEqual((forbidden.status_code, forbidden.json()["detail"]["code"]), (503, "FREE_TIER_AWS_FORBIDDEN"))
        usage_stubs.assert_no_pending_responses()
        self.assertEqual(self.cached(), initial.json())
        with psycopg.connect(self.dsn) as conn:
            conn.execute("ALTER TABLE albatross_aws_free_tier_snapshot ADD CHECK (jsonb_array_length(usages) = 0)")
        with patch("app.aws_free_tier.fetch_usage_and_credit", return_value=([FreeTierUsage(service="EC2")], UNAVAILABLE_CREDIT)):
            write_error = self.refresh()
        self.assertEqual((write_error.status_code, write_error.json()["detail"]["code"]),
                         (503, "FREE_TIER_CACHE_WRITE_FAILED"))
        self.assertEqual(self.cached(), initial.json())

    def test_concurrent_refresh_and_month_boundary_do_not_write(self):
        with (psycopg.connect(self.dsn) as conn, patch("app.aws_free_tier.fetch_usage_and_credit") as fetch):
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"albatross.free_tier.{ACCOUNT}",))
            locked = self.refresh()
            self.assertEqual((locked.status_code, locked.json()["detail"]["code"]),
                             (409, "FREE_TIER_REFRESH_IN_PROGRESS"))
            fetch.assert_not_called()
        self.clock.side_effect = [NOVEMBER, DECEMBER]
        with patch("app.aws_free_tier.fetch_usage_and_credit", return_value=([], UNAVAILABLE_CREDIT)):
            month_changed = self.refresh()
        self.assertEqual((month_changed.status_code, month_changed.json()["detail"]["code"]),
                         (409, "FREE_TIER_MONTH_CHANGED"))
        self.clock.side_effect = None
        self.assertEqual(self.cached()["status"], "not_collected")

    def test_wrong_aws_account_never_reaches_free_tier_or_writes(self):
        _, session = self.aws_clients(OTHER_ACCOUNT)
        wrong = self.refresh()
        self.assertEqual((wrong.status_code, wrong.json()["detail"]["code"]), (409, "FREE_TIER_ACCOUNT_MISMATCH"))
        self.assertEqual([call.args[0] for call in session.client.call_args_list], ["sts"])
        self.assertEqual(self.cached()["status"], "not_collected")
