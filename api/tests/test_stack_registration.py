import hashlib
import json
import os
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import boto3
from botocore.stub import Stubber
from fastapi.testclient import TestClient

from app.db_cutover import BackupManifest
from app.main import app, available_vpc_regions, stack_vpc
from app.ansible_workflow import DeploymentStore
from app.stack_state import WORKER_INDEX
from app.stacks import selected_stack
from app.terraform_execution import ExecutionError, load_runner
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
            mode = "existing" if name.startswith("existing") else "new"
            (source / "albatross-stack.json").write_text(json.dumps({"vpc_modes": [mode]}))
        self.enterContext(patch.dict(os.environ, {
            "MGMT_ENV": "prod", "MGMT_AUTH_ORIGIN": ORIGIN, "AWS_REGION": REGION,
            "HOME": str(self.root),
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

    def owned_workspace(self, name, *, account="123456789012", project="lab", vpc_id=VPC):
        root = self.root / name
        root.mkdir()
        (root / "main.tf").write_text('resource "aws_vpc" "main" {}')
        lineage = str(uuid4())
        state = root / "terraform.tfstate"
        state.write_text(json.dumps({
            "version": 4, "serial": 22, "lineage": lineage,
            "outputs": {"management_env": {"value": {"AWS_REGION": REGION, "MGMT_AWS_PROJECT": project}},
                        "vpc_id": {"value": vpc_id}},
            "resources": [{"mode": "managed", "type": "aws_vpc", "instances": [{"attributes": {
                "arn": f"arn:aws:ec2:{REGION}:{account}:vpc/{vpc_id}", "id": vpc_id,
                "owner_id": account, "cidr_block": "10.0.0.0/16", "tags": {},
                "tags_all": {"Project": project},
            }}]}],
        }))
        return state, lineage

    def legacy_stack(self, *, with_configuration=False):
        # 이전 버전의 등록부를 재현한다. 새 스택 등록 API에는 VPC ID를 보내지 않는다.
        stack_id = "stack-0123456789ab"
        self.web.write_text(json.dumps({"stacks": [{
            "stack_id": stack_id, "display_name": "Shared", "region": REGION, "project": stack_id,
            "vpc_mode": "existing", "vpc_id": VPC, "terraform_lineage": str(uuid4()),
        }]}))
        if with_configuration:
            updated = self.client.patch(f"/api/stacks/{stack_id}", headers=HEADERS,
                                        json={"configuration_id": "existing-base"})
            self.assertEqual(updated.status_code, 200, updated.text)
        return stack_id

    def list_legacy_workspace(self):
        self.legacy_stack()
        runtime = self.root / "runs"
        runtime.mkdir()
        vpc = {**self.aws_vpc(project="lab"), "OwnerId": "123456789012"}
        for _ in range(2):  # 원본 state 대조와 목록 관측
            self.stub.add_response("describe_vpcs", {"Vpcs": [vpc]}, {"VpcIds": [VPC]})
        with patch.dict(os.environ, MGMT_TERRAFORM_RUN_DIR=str(runtime)):
            listed = self.client.get("/api/stacks")
        self.assertEqual(listed.status_code, 200, listed.text)
        self.stub.assert_no_pending_responses()
        return listed.json()["stacks"][0]

    def test_existing_vpc_reuses_the_only_matching_original_state(self):
        state, lineage = self.owned_workspace("cli-workspace")
        self.owned_workspace("different-account", account="987654321012")
        before = state.read_bytes()
        result = self.list_legacy_workspace()
        stack = selected_stack(result["stack_id"])
        self.assertTrue(result["terraform_available"])
        self.assertEqual(result["configuration_id"], "worktree")
        self.assertEqual((stack.state_source, str(stack.terraform_lineage), stack.project),
                         ("workspace:cli-workspace", lineage, "lab"))
        self.assertFalse((self.root / stack.stack_id).exists())
        self.assertEqual(state.read_bytes(), before)
        self.stub.assert_no_pending_responses()
        runs = self.root / "runs"
        with (patch.dict(os.environ, MGMT_TERRAFORM_RUN_DIR=str(runs), MGMT_TERRAFORM_ORIGIN=ORIGIN),
              patch("app.terraform_execution.shutil.which", return_value="/bin/terraform")):
            runner = load_runner(stack)
            self.assertEqual(runner.root, state.parent)
            self.assertEqual(runner.configurations()["active_configuration_id"], "worktree")
            self.stub.add_response("describe_vpcs", {
                "Vpcs": [{**self.aws_vpc(project="lab"), "OwnerId": "123456789012"}],
            }, {"VpcIds": [VPC]})
            with patch.object(runner, "aws_session") as session:
                session.return_value.client.return_value = self.ec2
                runner.check_bound_vpc()
                session.return_value.client.assert_called_once_with("ec2", region_name=REGION)
            self.stub.assert_no_pending_responses()
            same_vpc = {"resource_changes": [], "planned_values": {"outputs": {"vpc_id": {"value": VPC}}}}
            runner.inspect_plan(same_vpc)
            same_vpc["planned_values"]["outputs"]["vpc_id"]["value"] = "vpc-00000000000000000"
            with self.assertRaisesRegex(ExecutionError, "configuration_scope"):
                runner.inspect_plan(same_vpc)

    def test_ambiguous_states_keep_an_existing_vpc_in_observation_mode(self):
        self.owned_workspace("one")
        self.owned_workspace("two")
        result = self.list_legacy_workspace()
        self.assertFalse(result["terraform_available"])
        self.assertIsNone(selected_stack(result["stack_id"]).state_source)

    def test_deployment_uses_matching_state_and_worker_even_without_a_named_stack_allowlist(self):
        state, lineage = self.owned_workspace("deployment")
        result = self.list_legacy_workspace()
        stack_id = result["stack_id"]
        workspace = self.root / "ansible"
        runs = self.root / "runs"
        workspace.mkdir()
        self.enterContext(patch.dict(os.environ, {
            "MGMT_TERRAFORM_RUN_DIR": str(runs), "MGMT_TERRAFORM_ORIGIN": ORIGIN,
            "MGMT_ANSIBLE_WEB_STATE_DIR": str(workspace),
        }))
        self.enterContext(patch("app.terraform_execution.shutil.which", return_value="/bin/terraform"))
        entry = {"revision": "a" * 64, "lineage": lineage, "vpc_id": VPC, "can_start": True}
        index = {"version": 1, "observed_at": time(), "stacks": {stack_id: entry}}
        status_file = workspace / WORKER_INDEX
        status_file.write_text(json.dumps(index))
        route = f"/api/stacks/{stack_id}/ansible/deployments"
        store = DeploymentStore(workspace)
        fingerprint = hashlib.sha256(state.read_bytes()).hexdigest()
        store.observe(stack_id, fingerprint, "vpc-00000000000000000", "running", "services_observed")
        self.assertFalse(self.client.get(route).json()["lifecycle"]["can_start"])
        store.observe(stack_id, fingerprint, VPC, "running", "services_observed")
        lifecycle = self.client.get(route).json()["lifecycle"]
        self.assertTrue(lifecycle["can_start"])
        self.assertTrue(lifecycle["can_stop"])
        self.assertEqual(lifecycle["vpc_id"], VPC)

        request_headers = {**HEADERS, "X-Albatross-Ansible": "1", "Idempotency-Key": str(uuid4())}
        store.observe(stack_id, fingerprint, VPC, "unknown", "inventory_mismatch")
        rejected = self.client.post(route, json={"action": "stop"}, headers=request_headers)
        self.assertEqual(rejected.status_code, 409)
        self.assertEqual(rejected.json()["detail"]["reason_code"], "inventory_mismatch")
        self.assertIsNone(store.active(stack_id))

        store.observe(stack_id, fingerprint, VPC, "partial", "ec2_stopped")
        lifecycle = self.client.get(route).json()["lifecycle"]
        self.assertFalse(lifecycle["can_start"])
        self.assertTrue(lifecycle["can_stop"])
        self.assertEqual(lifecycle["start_block_code"], "ec2_stopped")
        self.assertIsNone(lifecycle["stop_block_code"])
        rejected = self.client.post(route, json={"action": "start"}, headers=request_headers)
        self.assertEqual(rejected.status_code, 409)
        self.assertEqual(rejected.json()["detail"]["reason_code"], "ec2_stopped")
        self.assertIsNone(store.active(stack_id))

        queued = self.client.post(route, json={"action": "stop"}, headers=request_headers)
        self.assertEqual(queued.status_code, 202, queued.text)
        self.assertEqual(store.active(stack_id)["action"], "stop")
        lifecycle = self.client.get(route).json()["lifecycle"]
        self.assertEqual(lifecycle["start_block_code"], "deployment_busy")
        self.assertEqual(lifecycle["stop_block_code"], "deployment_busy")
        full = self.client.get(route).json()
        self.assertNotIn("previous_count", full)
        self.assertEqual(self.client.get(route + "?latest_only=true").json(),
                         {**full, "previous_count": 0})

        entry["vpc_id"] = "vpc-00000000000000000"
        status_file.write_text(json.dumps(index))
        self.assertEqual(self.client.get(route).status_code, 503)

    def test_old_web_card_can_acquire_the_original_state_without_replacing_its_placeholder(self):
        stack_id = self.legacy_stack(with_configuration=True)
        placeholder = self.root / stack_id / "terraform.tfstate"
        empty = placeholder.read_bytes()
        state, lineage = self.owned_workspace("later")
        before = state.read_bytes()
        runtime = self.root / "runs"
        runtime.mkdir()
        self.enterContext(patch.dict(os.environ, {"MGMT_TERRAFORM_RUN_DIR": str(runtime)}))
        vpc = {**self.aws_vpc(project="lab"), "OwnerId": "123456789012"}
        self.stub.add_response("describe_vpcs", {"Vpcs": [vpc]}, {"VpcIds": [VPC]})
        self.stub.add_response("describe_vpcs", {"Vpcs": [vpc]}, {"VpcIds": [VPC]})
        listed = self.client.get("/api/stacks")
        self.assertEqual(listed.status_code, 200, listed.text)
        updated = selected_stack(stack_id)
        self.assertEqual((updated.state_source, str(updated.terraform_lineage)), ("workspace:later", lineage))
        self.assertEqual(placeholder.read_bytes(), empty)
        self.assertEqual(state.read_bytes(), before)
        self.stub.assert_no_pending_responses()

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

    def test_vpc_discovery_and_registration_are_removed(self):
        fields = {"display_name": "Shared", "region": REGION}
        with patch("app.main.ec2_client") as ec2:
            listing = self.client.get("/api/stacks/vpcs", params={"region": REGION})
            self.assertIn(listing.status_code, (404, 405))
            for extra in ({"vpc_mode": "existing", "vpc_id": VPC}, {"vpc_mode": "existing"}, {"vpc_id": VPC},
                          {"vpc_mode": "new", "configuration_id": "new-base", "vpc_id": VPC}):
                with self.subTest(extra=extra):
                    response = self.client.post("/api/stacks", headers=HEADERS, json={**fields, **extra})
                    self.assertEqual(response.status_code, 422, response.text)
            ec2.assert_not_called()
        self.assertFalse(self.web.exists())
        self.assertFalse(list(self.root.glob("stack-*")))

    def test_new_stack_needs_only_name_and_region_without_aws_discovery(self):
        with patch("app.main.ec2_client") as ec2:
            regions = self.client.get("/api/stacks/vpc-regions?terraform_only=true")
            self.assertIn(REGION, regions.json()["regions"])
            response = self.client.post("/api/stacks", headers=HEADERS, json={"display_name": "운영", "region": REGION})
            self.assertEqual(response.status_code, 201, response.text)
            ec2.assert_not_called()
        stack = selected_stack(response.json()["stack_id"])
        self.assertEqual((stack.vpc_mode, stack.vpc_id, stack.configuration_id), ("pending", None, None))
        self.assertEqual(json.loads((self.root / stack.stack_id / "terraform.tfstate").read_text())["resources"], [])

    def test_legacy_vpc_supports_inventory_and_compatible_terraform_settings(self):
        stack_id = self.legacy_stack()
        self.assertFalse((self.root / stack_id).exists())
        self.stub.add_response("describe_vpcs", {"Vpcs": [self.aws_vpc()]}, {"VpcIds": [VPC]})
        empty = {"Filters": [{"Name": "vpc-id", "Values": [VPC]}]}
        self.stub.add_response("describe_instances", {"Reservations": []}, {"Filters": [
            *empty["Filters"], {"Name": "instance-state-name", "Values": ["pending", "running", "stopping", "stopped", "shutting-down"]},
        ]})
        network_calls = {
            "describe_route_tables": ("RouteTables", empty),
            "describe_subnets": ("Subnets", empty),
            "describe_internet_gateways": ("InternetGateways", {"Filters": [{"Name": "attachment.vpc-id", "Values": [VPC]}]}),
            "describe_nat_gateways": ("NatGateways", {"Filter": empty["Filters"]}),
        }
        with ExitStack() as context:
            get_paginators = {}
            for operation, (key, params) in network_calls.items():
                client = boto3.client("ec2", region_name=REGION, aws_access_key_id="test", aws_secret_access_key="test")
                stub = context.enter_context(Stubber(client))
                context.callback(stub.assert_no_pending_responses)
                stub.add_response(operation, {key: []}, params)
                get_paginators[operation] = client.get_paginator
            existing = self.ec2.get_paginator
            context.enter_context(patch.object(self.ec2, "get_paginator",
                                                side_effect=lambda op: get_paginators.get(op, existing)(op)))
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

    def test_hiding_a_card_preserves_its_registration_and_state(self):
        hidden = self.legacy_stack(with_configuration=True)
        self.stub.add_response("describe_vpcs", {"Vpcs": [self.aws_vpc()]}, {"VpcIds": [VPC]})
        self.assertEqual(self.client.get("/api/stacks").json()["default_stack_id"], hidden)
        resource = self.root / hidden / "terraform.tfstate"
        previous_state, previous_registry = resource.read_bytes(), self.web.read_bytes()
        self.regions()
        created = self.client.post("/api/stacks", headers=HEADERS, json={
            "display_name": "Current", "vpc_mode": "new", "region": REGION, "configuration_id": "new-base",
        })
        self.assertEqual(created.status_code, 201, created.text)
        visible = created.json()["stack_id"]
        registered = self.web.read_bytes()
        self.assertNotEqual(registered, previous_registry)
        path = f"/api/stacks/{hidden}/visibility"
        self.assertEqual(self.client.patch(path, headers={"Origin": "https://other.invalid"}, json={"hidden": True}).status_code, 403)
        self.assertEqual(self.client.patch(path, headers=HEADERS, json={"hidden": "true"}).status_code, 422)
        for _ in range(2):
            self.assertEqual(self.client.patch(path, headers=HEADERS, json={"hidden": True}).json(), {"hidden": True})
        with patch("app.main.stack_vpc", return_value=None) as observe:
            listed = self.client.get("/api/stacks")
            self.assertEqual(listed.headers["X-Albatross-Stack-Visibility"], "1")
            self.assertEqual([stack["stack_id"] for stack in listed.json()["stacks"]], [visible])
            self.assertEqual([stack["stack_id"] for stack in listed.json()["hidden_stacks"]], [hidden])
            self.assertEqual(listed.json()["default_stack_id"], visible)
            self.assertEqual([call.args[1] for call in observe.call_args_list], [visible])
            restored = self.client.patch(path, headers=HEADERS, json={"hidden": False})
            self.assertEqual(restored.json(), {"hidden": False})
            listed = self.client.get("/api/stacks").json()
            self.assertEqual([stack["stack_id"] for stack in listed["stacks"]], [hidden, visible])
            self.assertNotIn("hidden_stacks", listed)
        self.assertEqual(self.web.read_bytes(), registered)
        self.assertEqual(resource.read_bytes(), previous_state)
        self.stub.assert_no_pending_responses()

    def test_display_name_only_update_keeps_the_linked_state_and_s3_backup(self):
        state, _ = self.owned_workspace("existing")
        contents = json.loads(state.read_bytes())
        instance = "i-00000000000000001"
        bucket = "lab-db-backup"
        contents["outputs"]["database_recovery"] = {"value": {
            "backup_bucket": bucket, "backup_region": REGION, "backup_project": "lab", "hosted_zone_id": "zone",
            "primary_id": instance, "primary_private_ip": "10.0.0.8", "restore_ids": [], "vpc_id": VPC,
        }}
        contents["resources"].extend(
            {"mode": "managed", "type": kind, "instances": [{"attributes": {"id": identifier}}]}
            for kind, identifier in (("aws_instance", instance), ("aws_s3_bucket", bucket))
        )
        state.write_text(json.dumps(contents))
        before = state.read_bytes()
        stack_id = self.list_legacy_workspace()["stack_id"]
        original = selected_stack(stack_id)
        runs = self.root / "runs"
        manifest = BackupManifest.model_validate({
            "schema": 1, "project": "lab", "source_instance_id": instance, "database": "app",
            "backup_id": "0" * 32, "archive_sha256": "f" * 64,
        })
        with (
            patch.dict(os.environ, MGMT_TERRAFORM_RUN_DIR=str(runs), MGMT_TERRAFORM_ORIGIN=ORIGIN),
            patch("app.terraform_execution.shutil.which", return_value="/bin/terraform"),
            patch("app.database_backup.boto3.client"),
            patch("app.database_backup.latest_backup", return_value=manifest) as latest_backup,
        ):
            url = f"/api/stacks/{stack_id}"
            initial = self.client.get(url + "/database-backup").json()
            rename = self.client.patch(url, headers=HEADERS, json={"display_name": "새 이름"})
            self.assertEqual(rename.status_code, 200, rename.text)
            renamed = self.client.get(url + "/database-backup").json()

        self.assertEqual(selected_stack(stack_id), original.model_copy(update={"display_name": "새 이름"}))
        self.assertEqual(state.read_bytes(), before)
        self.assertEqual((renamed["status"], renamed["vpc_id"]), ("verified", VPC))
        self.assertEqual(renamed["destination"], initial["destination"])
        self.assertEqual(renamed["destination"]["bucket_name"], bucket)
        self.assertEqual(renamed["latest_backup"]["backup_id"], initial["latest_backup"]["backup_id"])
        self.assertEqual(latest_backup.call_args_list[0].args[1], latest_backup.call_args_list[1].args[1])
        self.stub.assert_no_pending_responses()

    def test_existing_registry_is_read_only_and_permission_error_preserves_the_stack(self):
        self.seed.write_text(json.dumps({"default_stack_id": "amazon", "stacks": [
            {"stack_id": "amazon", "display_name": "Amazon Linux 2023", "region": REGION, "project": "albatross-amazon"},
        ]}))
        before = self.seed.read_bytes()
        rename = self.client.patch("/api/stacks/amazon", json={"display_name": "Amazon project"}, headers=HEADERS)
        self.assertEqual(rename.status_code, 200, rename.text)
        self.assertEqual(selected_stack("amazon").display_name, "Amazon project")
        self.assertEqual(selected_stack("amazon").project, "albatross-amazon")
        self.assertEqual(self.seed.read_bytes(), before)
        self.stub.add_client_error("describe_vpcs", service_error_code="UnauthorizedOperation")
        listed = self.client.get("/api/stacks")
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(listed.json()["stacks"][0]["vpc_status"], "unavailable")
        self.stub.assert_no_pending_responses()
