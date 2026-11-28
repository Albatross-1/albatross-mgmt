import os
from datetime import UTC, datetime
from unittest import TestCase
from unittest.mock import patch

import boto3
from botocore.stub import Stubber
from fastapi.testclient import TestClient

from app.inventory import AwsInventory
from app.main import app, traffic_catalog, traffic_state
from tests import isolate_management_endpoint
from app.traffic import Edge, Group, GroupHealth, Target, node_token, observe_traffic

REGION = "ap-northeast-2"
VPC = "vpc-00000000000000071"
NODE = "i-00000000000000071"
ARN_PREFIX = f"arn:aws:elasticloadbalancing:{REGION}:123456789012"
EDGE_ARN = f"{ARN_PREFIX}:loadbalancer/app/checkout/0123456789abcdef"
LISTENER = f"{ARN_PREFIX}:listener/app/checkout/0123456789abcdef/0123456789abcdef"
GROUP_ARN = f"{ARN_PREFIX}:targetgroup/checkout-api/0123456789abcdef"


class TrafficTests(TestCase):
    def setUp(self):
        isolate_management_endpoint(self)

    def tearDown(self):
        traffic_catalog.cache_clear()
        traffic_state.cache_clear()

    def test_route_targets_are_provided_by_aws_and_scoped_to_project_vpc(self):
        elb = boto3.client("elbv2", region_name=REGION, aws_access_key_id="fake", aws_secret_access_key="fake")
        stub = Stubber(elb)
        stub.add_response("describe_load_balancers", {"LoadBalancers": [
            {"Type": "application", "VpcId": "vpc-00000000000000072", "LoadBalancerName": "other-edge"},
            {"Type": "application", "VpcId": VPC, "LoadBalancerName": "checkout", "LoadBalancerArn": EDGE_ARN,
             "AvailabilityZones": [{"ZoneName": REGION + "c", "SubnetId": "subnet-edge"}],
             "Scheme": "internet-facing", "State": {"Code": "active"}},
        ]}, {})
        stub.add_response("describe_listeners", {"Listeners": [
            {"ListenerArn": LISTENER, "Protocol": "HTTPS", "Port": 443},
        ]}, {"LoadBalancerArn": EDGE_ARN})
        stub.add_response("describe_rules", {"Rules": [{
            "RuleArn": f"{LISTENER}/rule",
            "Conditions": [{"Field": "path-pattern", "PathPatternConfig": {"Values": ["/orders/*"]}}],
            "IsDefault": False,
            "Actions": [{"Type": "forward", "ForwardConfig": {"TargetGroups": [{"TargetGroupArn": GROUP_ARN, "Weight": 55}]}}],
        }]}, {"ListenerArn": LISTENER})
        stub.add_response("describe_target_groups", {"TargetGroups": [{
            "TargetGroupArn": GROUP_ARN, "TargetGroupName": "orders-prod", "VpcId": VPC,
            "Port": 8000, "TargetType": "instance",
        }]}, {"LoadBalancerArn": EDGE_ARN})
        stub.add_response("describe_target_health", {"TargetHealthDescriptions": [{
            "Target": {"Id": NODE, "Port": 8000}, "TargetHealth": {"State": "unused", "Reason": "Target.InvalidState"},
        }]}, {"TargetGroupArn": GROUP_ARN})
        inventory = AwsInventory.model_validate({
            "region": REGION, "project": "acceptance", "collected_at": datetime.now(UTC),
            "vpc": {"id": VPC, "name": None, "cidrs": [], "state": "available"}, "subnets": [],
            "instances": [{"id": NODE, "name": "주문 인스턴스", "state": "stopped", "subnet_id": None,
                           "availability_zone": REGION + "c", "instance_type": "t3.micro", "private_ip": "10.2.0.15"}],
        })
        with (
            stub, patch.dict(os.environ, {"MGMT_ENV": "prod", "AWS_REGION": REGION, "MGMT_AWS_PROJECT": "acceptance"}, clear=True),
            patch("app.main.elb_client", return_value=elb), patch("app.main.ec2_client"),
            patch("app.main.query_inventory", return_value=inventory),
        ):
            response = TestClient(app).get("/api/traffic/alb")
            stub.assert_no_pending_responses()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        data = response.json()
        edge = data["edges"][0]
        self.assertEqual(edge["name"], "checkout")
        self.assertEqual((edge["subnet_ids"], edge["scheme"], edge["state"]), (["subnet-edge"], "internet-facing", "active"))
        self.assertEqual(edge["listeners"][0]["arn"], LISTENER)
        self.assertEqual(edge["groups"][0]["name"], "orders-prod")
        route = edge["listeners"][0]["routes"][0]
        self.assertEqual(route["paths"], ["/orders/*"])
        self.assertEqual(route["forward"][0]["weight"], 55)
        self.assertEqual(data["health"][0]["targets"][0]["zone"], REGION + "c")
        self.assertEqual(data["health"][0]["targets"][0]["node_id"], NODE)
        self.assertEqual(data["health"][0]["targets"][0]["state"], "unused")
        self.assertEqual(data["health"][0]["targets"][0]["reason"], "Target.InvalidState")
        self.assertEqual(data["probes"], [])

    def test_probe_uses_response_identity_and_does_not_follow_redirects(self):
        edge = Edge(arn=EDGE_ARN, name="checkout", listeners=[], groups=[
            Group(arn=GROUP_ARN, name="api", port=8000, target_type="instance"),
        ])
        health = [GroupHealth(group_arn=GROUP_ARN, targets=[
            Target(id=NODE, port=8000, node_id=NODE, zone=REGION + "a", state="healthy"),
        ])]
        with patch("app.traffic.http.client.HTTPSConnection") as client:
            reply = client.return_value.getresponse.return_value
            reply.status = 200
            reply.getheader.return_value = node_token(NODE)
            probes = observe_traffic("https://example.invalid", '["/ready"]', "checkout", [edge], health)
            self.assertEqual((probes[0].outcome, probes[0].node_id), ("observed", NODE))
            reply.status = 302
            reply.getheader.return_value = ""
            probes = observe_traffic("https://example.invalid", '["/ready"]', "checkout", [edge], health)
            self.assertEqual((probes[0].outcome, probes[0].status_code), ("unidentified", 302))
            self.assertEqual(client.return_value.request.call_count, 2)
            with self.assertRaises(ValueError):
                observe_traffic("https://example.invalid", '["//other.invalid/path"]', "checkout", [edge], health)

    def test_database_probe_uses_the_observed_server_address(self):
        edge = Edge(arn=EDGE_ARN, name="checkout", listeners=[], groups=[
            Group(arn=GROUP_ARN, name="api", port=8000, target_type="instance"),
        ])
        health = [GroupHealth(group_arn=GROUP_ARN, targets=[
            Target(id=NODE, port=8000, node_id=NODE, zone=REGION + "a", state="healthy"),
        ])]
        database_token = node_token("10.48.2.20")
        headers = {"X-Albatross-Node": node_token(NODE), "X-Albatross-Database": database_token}
        with patch("app.traffic.http.client.HTTPSConnection") as client:
            reply = client.return_value.getresponse.return_value
            reply.getheader.side_effect = headers.get
            reply.status = 200
            requested = []
            client.return_value.request.side_effect = lambda *_, **__: requested.append(datetime.now(UTC))
            probes = observe_traffic("https://example.invalid", '["/db-ready"]', "checkout", [edge], health,
                                     {database_token: "restore-db"}, api_nodes={NODE})
            self.assertEqual((probes[0].database_state, probes[0].database_node_id), ("connected", "restore-db"))
            self.assertLessEqual(probes[0].started_at, requested[0])
            unrelated = observe_traffic("https://example.invalid", '["/db-ready"]', "checkout", [edge], health,
                                        {database_token: "restore-db"}, api_nodes=set())
            self.assertEqual((unrelated[0].node_id, unrelated[0].database_state), (NODE, None))
            headers["X-Albatross-Database"] = "unavailable"
            reply.status = 503
            probes = observe_traffic("https://example.invalid", '["/db-ready"]', "checkout", [edge], health)
            self.assertEqual((probes[0].database_state, probes[0].database_node_id), ("unavailable", None))
