import json
import os
import socket
import time
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

import boto3
from botocore.stub import Stubber
from fastapi.testclient import TestClient

from app.audit_runner import load_settings
from app.inventory import AwsInventory, MultipleProjectVpcs, Vpc
from app.main import app, stack_vpc, traffic_catalog, traffic_state
from tests import isolate_management_endpoint
from app.recovery_status import RecoveryStatus, write_recovery_status

REGION = "eu-west-1"
VPC = "vpc-00000000000000001"
ROCKY_NODE = "i-00000000000000001"
UBUNTU_NODE = "i-00000000000000002"


class StackTests(TestCase):
    def setUp(self):
        isolate_management_endpoint(self)
        self.root = Path(self.enterContext(TemporaryDirectory()))
        config = self.root / "stacks.json"
        self.config = {
            "default_stack_id": "rocky",
            "stacks": [self.registration("ubuntu"), self.registration("rocky")],
        }
        config.write_text(json.dumps(self.config), encoding="utf-8")
        (self.root / "known-hosts").touch()
        for stack, node in (("rocky", ROCKY_NODE), ("ubuntu", UBUNTU_NODE)):
            (self.root / stack).mkdir()
            (self.root / f"{stack}-nodes.json").write_text(json.dumps({node: {
                "name": "same-name", "address": "192.0.2.8", "ssh_user": "ansible", "ssh_port": 22,
            }}), encoding="utf-8")
        self.env = {
            "MGMT_ENV": "prod", "MGMT_STACKS_FILE": str(config),
            "MGMT_AUDIT_REPO": str(self.root), "MGMT_AUDIT_REVISION": "b" * 40,
            "MGMT_AUDIT_KNOWN_HOSTS": str(self.root / "known-hosts"),
        }
        self.enterContext(patch.dict(os.environ, self.env, clear=True))
        self.client = TestClient(app)
        self.addCleanup(stack_vpc.cache_clear)
        self.addCleanup(traffic_catalog.cache_clear)
        self.addCleanup(traffic_state.cache_clear)

    def registration(self, stack):
        return {"stack_id": stack, "display_name": stack.title(), "os": stack, "project": f"test-{stack}",
                "region": REGION, "audit_nodes_file": f"{stack}-nodes.json", "recovery_status_file": f"{stack}/recovery.json",
                "expected_topology_file": f"{stack}/expected.json",
                "database_endpoint": {"hostname": f"db.{stack}.example"}}

    def test_directory_is_default_first_and_distinguishes_uncreated_from_failed_lookup(self):
        existing = Vpc(id=VPC, state="available", name=None, cidrs=[])
        with (
            patch("app.main.ec2_client"),
            patch("app.main.find_vpc", side_effect=[existing, None]),
        ):
            response = self.client.get("/api/stacks")
        payload = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["default_stack_id"], "rocky")
        self.assertEqual([(s["stack_id"], s["vpc_id"], s["vpc_status"]) for s in payload["stacks"]], [
            ("rocky", VPC, "observed"), ("ubuntu", None, "not_created"),
        ])
        self.assertNotIn("audit_nodes_file", response.text)
        stack_vpc.cache_clear()
        with patch("app.main.ec2_client"), patch("app.main.find_vpc", side_effect=[MultipleProjectVpcs(), None]):
            unavailable = self.client.get("/api/stacks").json()["stacks"][0]
        self.assertEqual((unavailable["vpc_id"], unavailable["vpc_status"]), (None, "unavailable"))
        with patch("app.main.ec2_client") as ec2:
            response = self.client.get("/api/inventory/aws?stack_id=unregistered")
        self.assertEqual(response.status_code, 404)
        ec2.assert_not_called()

    def inventory_stub(self):
        # Independent operations can complete in any order. Use a Stubber per operation.
        clients = {}
        paginators = {}

        def stub_for(operation):
            client = boto3.client("ec2", region_name=REGION, aws_access_key_id="test", aws_secret_access_key="test")
            clients[operation] = client
            paginators[operation] = client.get_paginator
            stub = self.enterContext(Stubber(client))
            self.addCleanup(stub.assert_no_pending_responses)
            return stub
        vpc_filter = {"Name": "vpc-id", "Values": [VPC]}
        params = {"Filters": [vpc_filter]}
        stub_for("describe_vpcs").add_response("describe_vpcs", {"Vpcs": [{"VpcId": VPC, "State": "available",
                                                        "Tags": [{"Key": "Project", "Value": "test-ubuntu"}]}]},
                          {"Filters": [{"Name": "tag:Project", "Values": ["test-ubuntu"]}]})
        stub_for("describe_route_tables").add_response("describe_route_tables", {"RouteTables": [
            {"RouteTableId": "rtb-public", "Associations": [
                {"SubnetId": "subnet-public"},
                {"SubnetId": "subnet-pending", "AssociationState": {"State": "associating"}},
            ],
             "Routes": [{"DestinationCidrBlock": "0.0.0.0/0", "GatewayId": "igw-1", "State": "active"}]},
            {"RouteTableId": "rtb-main", "Associations": [{"Main": True}],
             "Routes": [{"DestinationCidrBlock": "0.0.0.0/0", "NatGatewayId": "nat-1", "State": "active"}]},
        ]}, params)
        stub_for("describe_subnets").add_response("describe_subnets", {"Subnets": [
            {"SubnetId": subnet, "AvailabilityZone": REGION + "a", "State": "available", "MapPublicIpOnLaunch": False}
            for subnet in ("subnet-public", "subnet-private", "subnet-pending")
        ]}, params)
        stub_for("describe_instances").add_response("describe_instances", {"Reservations": []}, {"Filters": [
            vpc_filter, {"Name": "instance-state-name", "Values": ["pending", "running", "stopping", "stopped", "shutting-down"]},
        ]})
        stub_for("describe_internet_gateways").add_response("describe_internet_gateways", {"InternetGateways": [
            {"InternetGatewayId": "igw-1", "Attachments": [{"VpcId": VPC, "State": "available"}]},
        ]}, {"Filters": [{"Name": "attachment.vpc-id", "Values": [VPC]}]})
        ec2 = clients["describe_vpcs"]
        self.enterContext(patch.object(ec2, "get_paginator", side_effect=lambda op: paginators[op](op)))
        return ec2, stub_for, vpc_filter

    def test_scoped_topology_returns_real_gateways_and_effective_route_associations(self):
        ec2, stub_for, vpc_filter = self.inventory_stub()
        stub_for("describe_nat_gateways").add_response("describe_nat_gateways", {"NatGateways": [
            {"NatGatewayId": "nat-1", "SubnetId": "subnet-public", "VpcId": VPC, "State": "available"},
        ]}, {"Filter": [vpc_filter]})
        with patch("app.main.ec2_client", return_value=ec2):
            response = self.client.get("/api/inventory/aws?stack_id=ubuntu")
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["stack_id"], "ubuntu")
        self.assertEqual(result["nat_gateways"][0]["subnet_id"], "subnet-public")
        self.assertEqual(result["internet_gateways"][0]["id"], "igw-1")
        pending, private, public = result["subnets"]
        self.assertEqual((pending["exposure"], pending["route_table_id"], pending["default_routes"]), ("unknown", None, []))
        self.assertEqual((private["route_table_id"], private["default_routes"][0]["target_id"]), ("rtb-main", "nat-1"))
        self.assertEqual((public["route_table_id"], public["default_routes"][0]["target_id"]), ("rtb-public", "igw-1"))

    def test_gateway_failure_keeps_observed_topology_and_reports_the_missing_source(self):
        ec2, stub_for, vpc_filter = self.inventory_stub()
        stub_for("describe_nat_gateways").add_client_error("describe_nat_gateways", service_error_code="ServiceUnavailable", http_status_code=503,
                              expected_params={"Filter": [vpc_filter]})
        with patch("app.main.ec2_client", return_value=ec2):
            response = self.client.get("/api/inventory/aws?stack_id=ubuntu")
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["vpc"]["id"], VPC)
        self.assertEqual(result["internet_gateways"][0]["id"], "igw-1")
        self.assertEqual(result["nat_gateways"], [])
        self.assertEqual(result["gateway_status"], {"internet_gateways": "observed", "nat_gateways": "unavailable"})

    def test_switching_stacks_keeps_alb_membership_separate_in_the_same_region(self):
        elb = boto3.client("elbv2", region_name=REGION, aws_access_key_id="test", aws_secret_access_key="test")
        stub = Stubber(elb)
        vpcs = {"test-rocky": VPC, "test-ubuntu": "vpc-00000000000000002"}
        balancers = [{"Type": "application", "VpcId": vpc, "LoadBalancerName": project, "LoadBalancerArn": f"arn:test:{project}"}
                     for project, vpc in vpcs.items()]
        for balancer in balancers:
            stub.add_response("describe_load_balancers", {"LoadBalancers": balancers}, {})
            params = {"LoadBalancerArn": balancer["LoadBalancerArn"]}
            stub.add_response("describe_listeners", {"Listeners": []}, params)
            stub.add_response("describe_target_groups", {"TargetGroups": []}, params)

        def inventory(_client, project, *, vpc_id=None):
            return AwsInventory(region=REGION, project=project, collected_at=datetime.now(UTC), vpc=Vpc(
                id=vpcs[project], state="available", name=None, cidrs=[],
            ), subnets=[], instances=[])

        with (
            stub, patch("app.main.ec2_client"), patch("app.main.elb_client", return_value=elb),
            patch("app.main.query_inventory", side_effect=inventory), patch("app.main.monotonic", return_value=10),
        ):
            for _ in range(2):
                for stack in ("rocky", "ubuntu"):
                    response = self.client.get(f"/api/traffic/alb?stack_id={stack}")
                    self.assertEqual(response.status_code, 200)
                    result = response.json()
                    self.assertEqual((result["stack_id"], result["vpc_id"]), (stack, vpcs[f"test-{stack}"]))
                    self.assertEqual([edge["name"] for edge in result["edges"]], [f"test-{stack}"])
            stub.assert_no_pending_responses()

    def test_audit_worker_enrolls_both_stacks_and_api_uses_selected_membership(self):
        self.assertEqual(set(load_settings().nodes), {ROCKY_NODE, UBUNTU_NODE})
        with patch("app.audit_api.open_audit_store") as store:
            store.return_value.current_runs.return_value = []
            self.assertEqual(self.client.get("/api/audit/runs?stack_id=ubuntu").status_code, 200)
        self.assertEqual(set(store.return_value.current_runs.call_args.args[0]), {UBUNTU_NODE})
        with patch("app.audit_api.open_audit_store") as store:
            store.return_value.current_runs.return_value = []
            self.assertEqual(self.client.get("/api/audit/runs").status_code, 200)
        self.assertEqual(set(store.return_value.current_runs.call_args.args[0]), {ROCKY_NODE})

    @skipUnless(os.name == "posix", "CCE SSM sockets run on Linux")
    def test_automatic_audit_targets_are_shared_by_worker_and_scoped_by_vpc(self):
        fixture = self.config["stacks"][1]
        fixture["vpc_id"] = VPC
        fixture.pop("audit_nodes_file")
        self.config["stacks"][0].pop("audit_nodes_file")
        second_vpc = "vpc-00000000000000002"
        replacement_vpc = "vpc-00000000000000003"
        replacement_node = "i-00000000000000003"
        lineage = "fa92628c-e102-4a4e-b0e1-fb0f8a7d689b"
        (self.root / "stacks.json").write_text(json.dumps(self.config), encoding="utf-8")
        projected = self.root / "cce-web-stacks.json"
        projected.write_text(json.dumps({"stacks": [{
            "stack_id": "web-vpc", "display_name": "Web VPC", "region": REGION, "project": "web-project",
            "vpc_mode": "existing", "vpc_id": second_vpc, "terraform_lineage": lineage,
        }]}), encoding="utf-8")

        def targets(node, vpc, project, serial=None):
            return {"vpc_id": vpc, "region": REGION, "project": project, "terraform_lineage": serial,
                    "observed_at": time.time(), "nodes": {node: {
                        "name": "same-name", "address": "192.0.2.8", "ssh_user": "ubuntu", "ssh_port": 22,
                        "ssm": {"region": REGION, "vpc_id": vpc, "node_id": node, "host_key": "ssh-ed25519 AAAA"},
                    }}}

        for node in (ROCKY_NODE, UBUNTU_NODE, replacement_node):
            relay = self.enterContext(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
            relay.bind(str(self.root / f"cce-{REGION}-{node}.sock"))

        publication = self.root / "cce-targets.json"
        entries = {
            "rocky": targets(ROCKY_NODE, VPC, "test-rocky"),
            "web-vpc": targets(UBUNTU_NODE, second_vpc, "web-project", lineage),
        }
        publication.write_text(json.dumps({"version": 1, "stacks": entries}), encoding="utf-8")
        with patch.dict(os.environ, {"MGMT_WEB_STACKS_FILE": str(projected), "MGMT_AUDIT_SSM_DIR": str(self.root)}):
            with patch("app.audit_api.open_audit_store") as store:
                store.return_value.current_runs.return_value = []
                self.assertEqual(self.client.get("/api/audit/runs?stack_id=web-vpc").status_code, 200)
                self.assertEqual(set(store.return_value.current_runs.call_args.args[0]), {UBUNTU_NODE})
                self.assertEqual(self.client.get("/api/audit/runs?stack_id=rocky").status_code, 200)
                self.assertEqual(set(store.return_value.current_runs.call_args.args[0]), {ROCKY_NODE})

            entries["web-vpc"]["vpc_id"] = VPC
            publication.write_text(json.dumps({"version": 1, "stacks": entries}), encoding="utf-8")
            with patch("app.audit_api.open_audit_store") as store:
                store.return_value.current_runs.return_value = []
                self.assertEqual(self.client.get("/api/audit/runs?stack_id=web-vpc").status_code, 200)
                self.assertEqual(store.return_value.current_runs.call_args.args[0], {})

            fixture["audit_nodes_file"] = "rocky-nodes.json"
            (self.root / "stacks.json").write_text(json.dumps(self.config), encoding="utf-8")
            entries["rocky"] = {**targets(replacement_node, replacement_vpc, "test-rocky"),
                                "registered_vpc_id": VPC}
            entries["web-vpc"] = targets(UBUNTU_NODE, second_vpc, "web-project", lineage)
            publication.write_text(json.dumps({"version": 1, "stacks": entries}), encoding="utf-8")
            self.assertEqual(set(load_settings().nodes), {replacement_node, UBUNTU_NODE})
            with patch("app.audit_api.open_audit_store") as store:
                store.return_value.current_runs.return_value = []
                for stack_id, expected in (("rocky", {replacement_node}), ("web-vpc", {UBUNTU_NODE})):
                    self.assertEqual(self.client.get(f"/api/audit/runs?stack_id={stack_id}").status_code, 200)
                    self.assertEqual(set(store.return_value.current_runs.call_args.args[0]), expected)

            entries["rocky"].update(vpc_id=second_vpc, nodes={}, conflict=True)
            publication.write_text(json.dumps({"version": 1, "stacks": entries}), encoding="utf-8")
            self.assertEqual(set(load_settings().nodes), {UBUNTU_NODE})

    def test_recovery_file_rejects_wrong_project_or_vpc_and_does_not_use_legacy_path(self):
        record = RecoveryStatus(region=REGION, project="test-rocky", vpc_id=VPC, primary_id=ROCKY_NODE,
                                target_id=UBUNTU_NODE, phase="restoring", updated_at=datetime.now(UTC),
                                endpoint="db.rocky.example", backup_id="a" * 32)
        write_recovery_status(self.root / "rocky/recovery.json", record)
        write_recovery_status(self.root / "ubuntu/recovery.json", record)
        legacy = self.root / "legacy.json"
        write_recovery_status(legacy, record.model_copy(update={"project": "test-ubuntu"}))
        with patch.dict(os.environ, {"MGMT_DB_RECOVERY_STATUS_FILE": str(legacy)}):
            path = "/api/database/recovery"
            self.assertEqual(self.client.get(path).json()["target_id"], UBUNTU_NODE)
            self.assertIsNone(self.client.get(path + "?stack_id=ubuntu").json())
            self.assertIsNone(self.client.get(path + "?stack_id=rocky&vpc_id=vpc-2").json())

    def test_expected_topology_is_separate_and_rejects_a_mismatched_artifact(self):
        expected = {"stack_id": "rocky", "revision": "sha-1", "resources": [
            {"key": "aws_vpc.project", "kind": "vpc", "enabled": True, "aws_id": VPC},
        ], "links": []}
        for stack in ("rocky", "ubuntu"):
            (self.root / f"{stack}/expected.json").write_text(json.dumps(expected), encoding="utf-8")
        self.assertEqual(self.client.get("/api/stacks/rocky/expected-topology").json()["source"], "terraform-expected")
        self.assertEqual(self.client.get("/api/stacks/ubuntu/expected-topology").status_code, 503)

    def test_scoped_metric_overview_keeps_rates_and_missing_values_on_the_same_grid(self):
        env = {"MGMT_PROMETHEUS_URL": "http://localhost:9090", "MGMT_PROMETHEUS_NODE_LABEL": "instance_id",
               "MGMT_PROMETHEUS_PROJECT_LABEL": "project"}

        def upstream(_url, _endpoint, _type, parameters):
            query = parameters["query"]
            self.assertIn('project="test-ubuntu"', query)
            self.assertIn(f'instance_id="{UBUNTU_NODE}"', query)
            if "albatross_overview" not in query:
                return []
            cpu_labels = f'{{instance_id="{UBUNTU_NODE}",project="test-ubuntu",cpu="cpu-total"}}'
            self.assertIn(f"0 + (cpu_usage_active{cpu_labels}", query)
            self.assertIn(f"100 - (cpu_usage_idle{cpu_labels}", query)
            self.assertIn('rate(net_bytes_recv', query)
            self.assertIn('rate(net_bytes_sent', query)
            self.assertIn('interface=~"eth.*|en.*"', query)
            end = parameters["end"]
            labels = {"instance_id": UBUNTU_NODE, "project": "test-ubuntu"}
            return [
                {"metric": {**labels, "albatross_overview": "cpu"}, "values": [[end, "22"]]},
                {"metric": {**labels, "albatross_overview": "rx"}, "values": [[end - 30, "5.5"], [end, "8"]]},
                {"metric": {**labels, "albatross_overview": "tx"}, "values": [[end - 30, "3.0"]]},
                {"metric": {**labels, "project": "test-rocky", "albatross_overview": "memory"}, "values": [[end, "99"]]},
            ]

        with patch.dict(os.environ, env), patch("app.metrics.query_prometheus", side_effect=upstream):
            response = self.client.get(f"/api/metrics/nodes/{UBUNTU_NODE}?stack_id=ubuntu")
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["stack_id"], "ubuntu")
        overview = result["overview"]
        self.assertEqual((overview["rx"]["unit"], overview["rx"]["latest"]), ("B/s", 8))
        self.assertEqual((overview["cpu"]["unit"], overview["cpu"]["latest"]), ("%", 22))
        self.assertEqual(overview["tx"]["status"], "missing")
        self.assertIsNone(overview["memory"]["latest"])
        self.assertEqual(overview["tx"]["points"][-1]["at"], overview["rx"]["points"][-1]["at"])
        self.assertIsNone(overview["tx"]["points"][-1]["value"])
        self.assertEqual(result["series"][-2]["id"], "overview.rx")
