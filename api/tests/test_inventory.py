import os
from unittest import TestCase
from unittest.mock import patch

import boto3
from botocore.exceptions import CredentialRetrievalError, ProfileNotFound
from botocore.stub import Stubber
from fastapi.testclient import TestClient

from app.main import app
from tests import isolate_management_endpoint

REGION = "eu-west-1"
PROJECT = "test-project"
VPC_ID = "vpc-00000000000000001"
PROD_ENV = {"MGMT_ENV": "prod", "AWS_REGION": REGION, "MGMT_AWS_PROJECT": PROJECT}
PROJECT_PARAMS = {"Filters": [{"Name": "tag:Project", "Values": [PROJECT]}]}
VPC_PARAMS = {"Filters": [{"Name": "vpc-id", "Values": [VPC_ID]}]}
PATH = "/api/inventory/aws"


def vpc(vpc_id=VPC_ID, project=PROJECT):
    return {
        "VpcId": vpc_id, "CidrBlock": "10.82.0.0/16", "State": "available",
        "Tags": [{"Key": "Project", "Value": project}, {"Key": "Name", "Value": "EU network"}],
    }


class InventoryTests(TestCase):
    def setUp(self):
        isolate_management_endpoint(self)
        self.client = TestClient(app)
        self.ec2 = boto3.client("ec2", region_name=REGION, aws_access_key_id="test", aws_secret_access_key="test")
        self.stubber = Stubber(self.ec2)

    def request_with_stub(self, extra_env=None):
        with (
            patch.dict(os.environ, extra_env or PROD_ENV, clear=True),
            patch("app.main.ec2_client", return_value=self.ec2) as get_client,
            self.stubber,
        ):
            response = self.client.get(PATH)
            get_client.assert_called_once_with(REGION)
            self.stubber.assert_no_pending_responses()
        return response

    def test_dev_does_not_call_aws(self):
        with patch.dict(os.environ, {"MGMT_ENV": "dev"}, clear=True), patch("app.main.ec2_client") as get_client:
            self.assertEqual(self.client.get("/api/health").json()["environment"], "dev")
            self.assertEqual(self.client.get(PATH).status_code, 409)
            get_client.assert_not_called()

    def test_prod_requires_explicit_scope(self):
        with patch.dict(os.environ, {"MGMT_ENV": "prod"}, clear=True), patch("app.main.ec2_client") as get_client:
            response = self.client.get(PATH)
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()["detail"]["code"], "AWS_SCOPE_MISSING")
            get_client.assert_not_called()

    def test_waiting_before_terraform_creates_project_vpc(self):
        self.stubber.add_response("describe_vpcs", {"Vpcs": []}, PROJECT_PARAMS)
        response = self.request_with_stub()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        result = response.json()
        self.assertEqual(result["region"], REGION)
        self.assertIsNone(result["vpc"])
        self.assertEqual(result["subnets"], [])
        self.assertEqual(result["instances"], [])

    def test_duplicate_project_vpc_is_not_selected_arbitrarily(self):
        self.stubber.add_response("describe_vpcs", {"Vpcs": [vpc(), vpc("vpc-00000000000000002")]}, PROJECT_PARAMS)
        response = self.request_with_stub()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"]["code"], "AWS_VPC_AMBIGUOUS")

    def test_project_tag_wildcards_are_literal(self):
        self.stubber.add_response("describe_vpcs", {"Vpcs": []}, {"Filters": [{"Name": "tag:Project", "Values": [r"sample\*"]}]})
        response = self.request_with_stub({**PROD_ENV, "MGMT_AWS_PROJECT": "sample*"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["project"], "sample*")

    def test_denied_is_an_error_without_raw_aws_message(self):
        self.stubber.add_client_error("describe_vpcs", service_error_code="UnauthorizedOperation", service_message="test AWS identity", expected_params=PROJECT_PARAMS)
        response = self.request_with_stub()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"]["code"], "AWS_DESCRIBE_FORBIDDEN")
        self.assertNotIn("test AWS identity", response.text)

    def test_profile_and_credential_process_errors_explain_the_connection(self):
        for problem, reason in (
            (ProfileNotFound(profile="private-profile"), "AWS 프로필을 찾을 수 없습니다"),
            (CredentialRetrievalError(provider="custom-process", error_msg="private provider output"),
             "AWS 자격 증명을 불러오지 못했습니다"),
        ):
            with self.subTest(problem=type(problem).__name__), patch.dict(os.environ, PROD_ENV, clear=True), \
                    patch("app.main.ec2_client", side_effect=problem):
                response = self.client.get(PATH)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json()["detail"]["code"], "AWS_CREDENTIALS")
                self.assertIn(reason, response.json()["detail"]["message"])
                self.assertNotIn("private", response.text)

    def test_actual_names_routes_and_paginated_instances(self):
        public = "subnet-00000000000000001"
        private = "subnet-00000000000000002"
        self.stubber.add_response("describe_vpcs", {"Vpcs": [vpc(project="other")], "NextToken": "vpc-page-2"}, PROJECT_PARAMS)
        self.stubber.add_response("describe_vpcs", {"Vpcs": [vpc()]}, {**PROJECT_PARAMS, "NextToken": "vpc-page-2"})
        self.stubber.add_response("describe_route_tables", {"RouteTables": [
            {"RouteTableId": "rtb-1", "Associations": [{"Main": True}], "Routes": [{"DestinationCidrBlock": "0.0.0.0/0", "NatGatewayId": "nat-1", "State": "active"}]},
            {"RouteTableId": "rtb-2", "Associations": [{"SubnetId": public}], "Routes": [{"DestinationIpv6CidrBlock": "::/0", "GatewayId": "igw-1", "State": "active"}]},
        ]}, VPC_PARAMS)
        self.stubber.add_response("describe_subnets", {"Subnets": [
            {"SubnetId": public, "AvailabilityZone": f"{REGION}a", "CidrBlock": "10.82.1.0/24", "State": "available", "Tags": [{"Key": "Name", "Value": "external subnet A"}]},
            {"SubnetId": private, "AvailabilityZone": f"{REGION}b", "CidrBlock": "10.82.2.0/24", "State": "available"},
        ]}, VPC_PARAMS)
        instance_params = {"Filters": [
            *VPC_PARAMS["Filters"],
            {"Name": "instance-state-name", "Values": ["pending", "running", "stopping", "stopped", "shutting-down"]},
        ]}
        self.stubber.add_response("describe_instances", {"Reservations": [{"Instances": [
            {"InstanceId": "i-00000000000000001", "SubnetId": public, "InstanceType": "t3.micro", "State": {"Name": "running"},
             "PrivateIpAddress": "10.82.1.15", "Placement": {"AvailabilityZone": f"{REGION}a"},
             "Tags": [{"Key": "Name", "Value": "frontend ireland"}]},
        ]}], "NextToken": "instance-page-2"}, instance_params)
        self.stubber.add_response("describe_instances", {"Reservations": [{"Instances": [
            {"InstanceId": "i-00000000000000002", "SubnetId": private, "InstanceType": "t3.small", "State": {"Name": "stopped"}},
        ]}]}, {**instance_params, "NextToken": "instance-page-2"})
        self.stubber.add_response("describe_instance_status", {"InstanceStatuses": [{
            "InstanceId": "i-00000000000000001", "SystemStatus": {"Status": "ok"},
            "InstanceStatus": {"Status": "impaired"},
        }]}, {"InstanceIds": ["i-00000000000000001"], "IncludeAllInstances": True})
        response = self.request_with_stub()
        self.assertEqual(response.status_code, 200)
        snapshot = response.json()
        self.assertEqual(snapshot["source"], "aws")
        self.assertEqual(snapshot["vpc"]["name"], "EU network")
        self.assertEqual([(item["name"], item["exposure"]) for item in snapshot["subnets"]], [("external subnet A", "public"), (None, "private")])
        self.assertEqual([(item["name"], item["state"], item["subnet_id"]) for item in snapshot["instances"]], [
            ("frontend ireland", "running", public), (None, "stopped", private),
        ])
        self.assertEqual([item["aws_status_checks"] for item in snapshot["instances"]], [
            {"status": "observed", "system": "ok", "instance": "impaired"},
            {"status": "not_applicable", "system": None, "instance": None},
        ])
