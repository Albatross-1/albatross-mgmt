import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import boto3
from botocore.stub import Stubber
from fastapi.testclient import TestClient

from app.main import app, available_vpc_regions, stack_vpc
from app.stacks import selected_stack
from app.terraform_source_policy import UnsupportedSource, validate_execution_source
from tests import isolate_management_endpoint


ORIGIN = "http://127.0.0.1:8080"
HEADERS = {"Origin": ORIGIN}
REGION = "ap-northeast-2"
VPC = "vpc-0123456789abcdef0"


class StackRegistrationTests(TestCase):
    def setUp(self):
        isolate_management_endpoint(self)
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.seed = self.root / "stacks.json"
        self.seed.write_text('{"default_stack_id":null,"stacks":[]}')
        self.web = self.root / "web-stacks.json"
        catalog = self.root / "catalog"
        for name in ("new-base", "existing-base"):
            source = catalog / name
            source.mkdir(parents=True)
            (source / "main.tf").touch()
            if name.startswith("existing"):
                (source / "albatross-stack.json").write_text('{"vpc_modes":["existing"]}')
        self.enterContext(patch.dict(os.environ, {
            "MGMT_ENV": "prod", "MGMT_AUTH_ORIGIN": ORIGIN, "AWS_REGION": REGION,
            "MGMT_STACKS_FILE": str(self.seed), "MGMT_WEB_STACKS_FILE": str(self.web),
            "MGMT_TERRAFORM_CONFIGURATIONS_DIR": str(catalog),
        }, clear=True))
        self.client = TestClient(app, base_url=ORIGIN)
        self.addCleanup(stack_vpc.cache_clear)
        self.addCleanup(available_vpc_regions.cache_clear)
        self.ec2 = boto3.client("ec2", region_name=REGION, aws_access_key_id="test", aws_secret_access_key="test")
        self.stub = self.enterContext(Stubber(self.ec2))
        self.enterContext(patch("app.main.ec2_client", return_value=self.ec2))

    @staticmethod
    def aws_vpc(*, project=None, vpc_id=VPC):
        tags = [{"Key": "Name", "Value": "Shared network"}]
        if project:
            tags.append({"Key": "Project", "Value": project})
        return {"VpcId": vpc_id, "State": "available", "CidrBlock": "10.0.0.0/16", "Tags": tags}

    def regions(self):
        self.stub.add_response("describe_regions", {"Regions": [{"RegionName": REGION}]}, {"AllRegions": False})

    def test_fresh_directory_and_new_registration_do_not_create_aws_resources(self):
        self.assertEqual(self.client.get("/api/stacks").json(), {"stacks": [], "default_stack_id": None})
        self.assertEqual(self.client.get("/api/stacks/templates").json(), {"configurations": [
            {"id": "existing-base", "label": "existing-base", "vpc_modes": ["existing"]},
            {"id": "new-base", "label": "new-base", "vpc_modes": ["new"]},
        ]})
        fields = {"display_name": " Demo ", "region": REGION, "vpc_mode": "new", "configuration_id": "new-base"}
        self.assertEqual(self.client.post("/api/stacks", json=fields).status_code, 403)
        self.assertFalse(self.web.exists())
        self.regions()
        created = self.client.post("/api/stacks", json=fields, headers=HEADERS)
        self.assertEqual(created.status_code, 201, created.text)
        summary = created.json()
        self.assertEqual((summary["display_name"], summary["vpc_id"], summary["terraform_available"]),
                         ("Demo", None, True))
        stack = selected_stack(summary["stack_id"])
        state = self.root / stack.stack_id / "terraform.tfstate"
        before = state.read_bytes()
        self.assertEqual(json.loads(before)["lineage"], str(stack.terraform_lineage))
        self.assertEqual(json.loads(before)["resources"], [])
        renamed = self.client.patch("/api/stacks/" + stack.stack_id, json={"display_name": "Renamed"}, headers=HEADERS)
        self.assertEqual(renamed.status_code, 200, renamed.text)
        self.assertEqual(renamed.json()["stack_id"], stack.stack_id)
        self.assertEqual(selected_stack(stack.stack_id).display_name, "Renamed")
        self.assertEqual(state.read_bytes(), before)
        self.stub.assert_no_pending_responses()

    def test_linked_vpc_policy_accepts_selected_id_and_rejects_vpc_ownership(self):
        directory = self.root
        readonly_vpc = {"data": {"aws_vpc": {"selected": {"id": "${var.existing_vpc_id}"}}}}
        validate_execution_source(readonly_vpc, directory, directory, protect_vpc=True)
        for source in (
            {"resource": {"aws_vpc": {"external": {}}}},
            {"resource": {"aws_default_route_table": {"external": {}}}},
            {"data": {"aws_vpc": {"external": {"id": "vpc-ffffffff"}}}},
        ):
            with self.subTest(source=source), self.assertRaises(UnsupportedSource):
                validate_execution_source(source, directory, directory, protect_vpc=True)

    def test_paged_listing_registration_observation_and_opt_in_by_exact_vpc_id(self):
        self.regions()
        first = {"Filters": [{"Name": "state", "Values": ["available"]}]}
        other = "vpc-0123456789abcdef1"
        self.stub.add_response("describe_vpcs", {"Vpcs": [self.aws_vpc()], "NextToken": "page-2"}, first)
        self.stub.add_response("describe_vpcs", {"Vpcs": [self.aws_vpc(vpc_id=other)]}, {**first, "NextToken": "page-2"})
        listing = self.client.get("/api/stacks/vpcs", params={"region": REGION})
        self.assertEqual(listing.status_code, 200, listing.text)
        self.assertEqual({item["vpc_id"] for item in listing.json()["vpcs"]}, {VPC, other})
        self.stub.add_response("describe_vpcs", {"Vpcs": [self.aws_vpc()]}, {"VpcIds": [VPC]})
        fields = {"display_name": "Shared", "region": REGION, "vpc_mode": "existing", "vpc_id": VPC}
        created = self.client.post("/api/stacks", json=fields, headers=HEADERS)
        self.assertEqual(created.status_code, 201, created.text)
        stack_id = created.json()["stack_id"]
        self.assertFalse(created.json()["terraform_available"])
        self.assertFalse((self.root / stack_id).exists())
        self.stub.add_response("describe_vpcs", {"Vpcs": [self.aws_vpc()]}, {"VpcIds": [VPC]})
        duplicate = self.client.post("/api/stacks", json=fields, headers=HEADERS)
        self.assertEqual((duplicate.status_code, duplicate.json()["detail"]["code"]), (409, "VPC_ALREADY_REGISTERED"))
        self.stub.add_response("describe_vpcs", {"Vpcs": [self.aws_vpc()]}, {"VpcIds": [VPC]})
        empty = {"Filters": [{"Name": "vpc-id", "Values": [VPC]}]}
        self.stub.add_response("describe_route_tables", {"RouteTables": []}, empty)
        self.stub.add_response("describe_subnets", {"Subnets": []}, empty)
        self.stub.add_response("describe_instances", {"Reservations": []}, {"Filters": [
            *empty["Filters"], {"Name": "instance-state-name", "Values": ["pending", "running", "stopping", "stopped", "shutting-down"]},
        ]})
        self.stub.add_response("describe_internet_gateways", {"InternetGateways": []},
                               {"Filters": [{"Name": "attachment.vpc-id", "Values": [VPC]}]})
        self.stub.add_response("describe_nat_gateways", {"NatGateways": []}, {"Filter": empty["Filters"]})
        inventory = self.client.get("/api/inventory/aws", params={"stack_id": stack_id})
        self.assertEqual(inventory.status_code, 200, inventory.text)
        self.assertEqual(inventory.json()["vpc"]["id"], VPC)
        rejected = self.client.patch(f"/api/stacks/{stack_id}", json={
            "display_name": "Rejected change", "configuration_id": "new-base",
        }, headers=HEADERS)
        self.assertEqual(rejected.status_code, 409, rejected.text)
        self.assertEqual(selected_stack(stack_id).display_name, "Shared")
        self.assertFalse((self.root / stack_id).exists())
        linked = self.client.patch(f"/api/stacks/{stack_id}", json={
            "display_name": "Shared network", "configuration_id": "existing-base",
        }, headers=HEADERS)
        self.assertEqual(linked.status_code, 200, linked.text)
        self.assertTrue(linked.json()["terraform_available"])
        self.assertEqual(linked.json()["configuration_id"], "existing-base")
        self.assertEqual(selected_stack(stack_id).display_name, "Shared network")
        self.assertTrue((self.root / stack_id / "terraform.tfstate").is_file())
        self.stub.assert_no_pending_responses()

    def test_card_settings_updates_only_the_stack_in_the_path(self):
        self.seed.write_text(json.dumps({"default_stack_id": "amazon", "stacks": [
            {"stack_id": "amazon", "display_name": "Amazon Linux 2023", "region": REGION, "project": "albatross-amazon"},
            {"stack_id": "ubuntu", "display_name": "Ubuntu 24.04", "region": REGION, "project": "albatross-ubuntu"},
        ]}))
        original_seed = self.seed.read_bytes()
        changed = self.client.patch("/api/stacks/ubuntu?stack_id=amazon", headers=HEADERS,
                                    json={"display_name": " Ubuntu lab "})
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(changed.json()["stack_id"], "ubuntu")
        self.assertEqual(changed.json()["region"], REGION)
        self.assertEqual(changed.json()["project"], "albatross-ubuntu")
        self.assertEqual(selected_stack("ubuntu").display_name, "Ubuntu lab")
        self.assertEqual(selected_stack("amazon").display_name, "Amazon Linux 2023")
        unknown = self.client.patch("/api/stacks/missing?stack_id=ubuntu", headers=HEADERS,
                                    json={"display_name": "Wrong target"})
        self.assertEqual(unknown.status_code, 404, unknown.text)
        self.assertEqual(self.seed.read_bytes(), original_seed)
        self.stub.assert_no_pending_responses()

    def test_existing_registry_is_read_only_and_permission_error_is_not_empty_list(self):
        self.seed.write_text(json.dumps({"default_stack_id": "amazon", "stacks": [
            {"stack_id": "amazon", "display_name": "Amazon Linux 2023", "region": REGION, "project": "albatross-amazon"},
        ]}))
        before = self.seed.read_bytes()
        rename = self.client.patch("/api/stacks/amazon", json={"display_name": "Amazon project"}, headers=HEADERS)
        self.assertEqual(rename.status_code, 200, rename.text)
        self.assertEqual(selected_stack("amazon").display_name, "Amazon project")
        self.assertEqual(selected_stack("amazon").project, "albatross-amazon")
        self.assertEqual(self.seed.read_bytes(), before)
        self.regions()
        self.stub.add_client_error("describe_vpcs", service_error_code="UnauthorizedOperation",
                                   expected_params={"Filters": [{"Name": "state", "Values": ["available"]}]})
        response = self.client.get("/api/stacks/vpcs", params={"region": REGION})
        self.assertEqual((response.status_code, response.json()["detail"]["code"]), (503, "AWS_DESCRIBE_FORBIDDEN"))
        self.stub.assert_no_pending_responses()
