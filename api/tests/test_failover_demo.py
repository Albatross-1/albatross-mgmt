import json
import os
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch
from uuid import uuid4

from botocore.exceptions import ClientError, EndpointConnectionError
from botocore.session import get_session
from botocore.validate import validate_parameters
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import failover_demo as demo
from app import failover_demo_recovery as recovery
from app.failover_demo_state import demo_active
from app import failover_demo_routes as routes
from app import failover_demo_selection as selection
from app.auth import require_session
from app.failover_demo_state import DemoStore, connect
from app.inventory import AwsInventory, Instance, Vpc
from app.stacks import AlbProbeSettings, StackConfig
from app.traffic import Edge, Forward, Group, Listener, Probe, Route, node_token

VPC = "vpc-0123456789abcdef0"
OTHER_VPC = "vpc-0123456789abcdef1"
WEST = "i-0123456789abcdef0"
EAST = "i-0123456789abcdef1"
API_WEST = "i-0123456789abcdef2"
API_EAST = "i-0123456789abcdef3"
DB_WEST = "i-0123456789abcdef4"
DB_EAST = "i-0123456789abcdef5"
WITNESS = "i-0123456789abcdef6"
DB_IPS = {DB_WEST: "10.0.2.4", DB_EAST: "10.0.3.5"}
ACCOUNT = "111122223333"
REGION = "ap-northeast-2"
MONITORS = {REGION+"b": "i-0123456789abcdef7"}
ALB_DNS = f"test-alb-0001.{REGION}.elb.amazonaws.com"
EDGE = f"arn:aws:elasticloadbalancing:{REGION}:{ACCOUNT}:loadbalancer/app/test/1"
GROUP = f"arn:aws:elasticloadbalancing:{REGION}:{ACCOUNT}:targetgroup/test-web/2"
API_GROUP = GROUP.replace("-web", "-api")
NLB = EDGE.replace("/app/test/", "/net/fixture-db/")
DB_GROUP = GROUP.replace("test-web", "fixture-dbw")
INTERNAL_EDGE = EDGE.replace("/app/test/", "/app/fixture-int/")
PROXY_GROUP = GROUP.replace("test-web", "fixture-apiproxy")
TARGET_ARN = f"arn:aws:ec2:{REGION}:{ACCOUNT}:instance/{WEST}"
TEMPLATE_ID = "EXT1234"
ORIGIN = {"Origin": "http://testserver"}
TEST_DSN = os.getenv("ALBATROSS_FAILOVER_TEST_DSN")


def fis_template(node_id=WEST):
    path = Path(__file__).resolve().parents[2] / "deploy/failover-demo/fis-template.example.json"
    template = json.loads(path.read_bytes())
    template["targets"]["WebInstance"]["resourceArns"] = [TARGET_ARN.replace(WEST, node_id)]
    return template


def document_fixture(name):
    files = {routes.DOCUMENTS["web"]: "ssm-document.json", routes.DOCUMENTS["api"]: "api-ssm-document.json",
             routes.DOCUMENTS["db"]: "db-ssm-document.json", routes.PROXY_DOCUMENT: "api-proxy-ssm-document.json"}
    path = Path(__file__).resolve().parents[2] / "deploy/failover-demo" / files[name]
    return {"DocumentType": "Command", "Status": "Active", "DocumentVersion": "1", "Content": path.read_text()}


class DemoPolicyTests(TestCase):
    def test_admits_one_recoverable_fis_target_and_rejects_other_actions(self):
        demo.verify_fis_template(fis_template(), TARGET_ARN)
        for change in ("foreign", "multi", "shutdown", "scheduled_restart", "terminate"):
            with self.subTest(change=change):
                template = fis_template()
                targets = template["targets"]["WebInstance"]
                action = template["actions"]["StopWeb"]
                if change == "foreign":
                    targets["resourceArns"] = [TARGET_ARN.replace(WEST, EAST)]
                elif change == "multi":
                    targets["resourceArns"].append(TARGET_ARN.replace(WEST, EAST))
                elif change == "shutdown":
                    action["parameters"]["skipOsShutdown"] = "true"
                elif change == "scheduled_restart":
                    action["parameters"]["startInstancesAfterDuration"] = "PT1M"
                else:
                    action["actionId"] = "aws:ec2:terminate-instances"
                with self.assertRaises(demo.DemoUnavailable):
                    demo.verify_fis_template(template, TARGET_ARN)


    def test_version_one_command_bodies_match_the_team_files(self):
        for name in (*routes.DOCUMENTS.values(), routes.PROXY_DOCUMENT):
            with self.subTest(name=name):
                document = document_fixture(name)
                ssm = Mock(get_document=Mock(return_value=document))
                selection.verify_document(ssm, name)
                ssm.get_document.assert_called_once_with(Name=name, DocumentVersion="1", DocumentFormat="JSON")
                tampered = json.loads(document["Content"])
                tampered["mainSteps"].clear()
                document["Content"] = json.dumps(tampered)
                with self.assertRaisesRegex(demo.DemoUnavailable, "팀 공용 문서"):
                    selection.verify_document(ssm, name)


@skipUnless(TEST_DSN, "Requires a disposable PostgreSQL via ALBATROSS_FAILOVER_TEST_DSN")
class DemoIntegrationTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.send_command_input = get_session().get_service_model("ssm").operation_model("SendCommand").input_shape

    def setUp(self):
        self.temp = temp = Path(self.enterContext(TemporaryDirectory()))
        self.stack_id = "demo-" + uuid4().hex[:10]
        self.stack = StackConfig(stack_id=self.stack_id, display_name="실습", region=REGION, project="fixture",
                                 vpc_id=VPC, alb_probe=AlbProbeSettings(name="test-alb", origin="https://fixture.invalid",
                                                                      paths=["/healthz"]))
        self.config = temp / "failover-demo.json"
        self.config.write_text(json.dumps({
            self.stack_id: {"vpc_id": VPC, "node_id": WEST, "fis_template_id": TEMPLATE_ID},
        }), encoding="utf-8")
        self.enterContext(patch.dict(os.environ, MGMT_ENV="prod", MGMT_DB_DSN=TEST_DSN, MGMT_AUTH_ORIGIN="http://testserver"))
        self.enterContext(patch.object(demo, "CONFIG", self.config))
        self.enterContext(patch.object(demo, "selected_stack", side_effect=lambda stack_id: self.stack if stack_id == self.stack_id else None))
        self.enterContext(patch.object(demo, "service_store", return_value=None))
        self.enterContext(patch.object(demo, "load_runner", side_effect=demo.ExecutionError("stack_observation_only")))
        self.ssm, self.fis, self.ec2, self.elb, self.sts = Mock(), Mock(), Mock(), Mock(), Mock()
        self.enterContext(patch.object(demo, "client", side_effect=lambda service, region: {
            "ssm": self.ssm, "fis": self.fis, "sts": self.sts,
        }[service]))
        self.enterContext(patch("app.failover.provider.client", demo.client))
        self.enterContext(patch("app.failover.evidence.selected_stack", demo.selected_stack))
        self.enterContext(patch("app.failover.evidence.service_store", demo.service_store))
        self.ssm.describe_instance_information.return_value = {"InstanceInformationList": [
            {"InstanceId": WEST, "PingStatus": "Online", "PlatformType": "Linux", "AgentVersion": "3.3.2746.0"},
        ]}
        self.ssm.send_command.return_value = {"Command": {"CommandId": "command-1"}}
        self.ssm.get_document.side_effect = lambda Name, **_: document_fixture(Name)
        self.ssm.get_command_invocation.side_effect = lambda **_: self.fault_result()
        self.samples = self.enterContext(patch.object(recovery, "recovery_samples", side_effect=self.monitor_samples))
        self.fault_at = None
        self.fis.get_experiment_template.return_value = {"experimentTemplate": fis_template()}
        self.fis.start_experiment.return_value = {"experiment": {"id": "experiment-1"}}
        self.fis.get_experiment.return_value = {"experiment": {"state": {"status": "running"}}}
        self.ec2.describe_instances.return_value = {"Reservations": [{"OwnerId": ACCOUNT, "Instances": [
            {"InstanceId": WEST, "VpcId": VPC, "RootDeviceType": "ebs", "State": {"Name": "running"}},
        ]}]}
        self.west_state, self.west_health, self.east_health = "running", "healthy", "healthy"
        self.workloads = False
        self.elb.describe_target_health.side_effect = lambda **_: {"TargetHealthDescriptions": [
            {"Target": {"Id": WEST, "Port": 80}, "TargetHealth": {"State": self.west_health}},
            {"Target": {"Id": EAST, "Port": 80}, "TargetHealth": {"State": self.east_health}},
        ]}
        self.probes = self.enterContext(patch.object(routes, "observe_traffic"))
        self.probes.return_value = [self.probe(WEST)]
        self.catalog = Mock(side_effect=self.catalog_data)
        self.app = FastAPI()
        self.app.include_router(demo.make_router(self.catalog, self.catalog, lambda _: self.ec2, lambda _: self.elb))
        self.app.dependency_overrides[require_session] = lambda: b"fixture"
        self.http = self.enterContext(TestClient(self.app))
        self.base = f"/api/stacks/{self.stack_id}/failover-demo"
        DemoStore()
        self.addCleanup(self.clear_fixture)

    def fault_result(self):
        if self.fault_at is None:
            self.fault_at = datetime.now(UTC).timestamp()
        return {"Status": "Success", "ResponseCode": 0, "StandardOutputContent": json.dumps({
            "terminated_at": self.fault_at, "systemd_restart_at": self.fault_at + 0.000001,
        })}

    def monitor_samples(self, stack_id, region, vpc_id, target, monitors, *, before_stop):
        self.assertEqual((stack_id, region, vpc_id, monitors), (self.stack_id, REGION, VPC, MONITORS))
        if before_stop:
            return dict.fromkeys(MONITORS, 1.0)
        run = DemoStore().active_for(stack_id, vpc_id)
        self.assertEqual(run.target.id, target)
        if self.west_state != "running" or getattr(self, "states", {}).get(target, "running") != "running":
            return {}
        return {REGION+"b": run.outage_at.timestamp() + 0.000001}

    def clear_fixture(self):
        with connect(TEST_DSN) as connection:
            connection.execute("""DELETE FROM public.albatross_failover_demo_event WHERE run_id IN
                (SELECT run_id FROM public.albatross_failover_demo_run WHERE stack_id = %s)""", (self.stack_id,))
            connection.execute("DELETE FROM public.albatross_failover_demo_run WHERE stack_id = %s", (self.stack_id,))

    @staticmethod
    def probe(node_id, at=None, status=200, path="/healthz", edge=EDGE):
        return Probe(path=path, outcome="observed", started_at=at or datetime.now(UTC),
                     node_id=node_id, edge_arn=edge, status_code=status)

    def catalog_data(self, _):
        nodes = [Instance(id=instance_id, name=name, subnet_id=None, availability_zone=f"{REGION}{az}", instance_type="fixture",
                          private_ip=None, state=state, role="web") for instance_id, name, az, state in (
            (WEST, "api-c", "a", self.west_state), (EAST, None, "c", "running"),
        )]
        nodes.extend(Instance(id=node, name=zone, subnet_id=None, availability_zone=zone, instance_type="fixture",
                              private_ip=None, state="running", role="monitoring") for zone, node in MONITORS.items())
        vpc = Vpc(id=VPC, name="fixture", state="available", cidrs=["10.0.0.0/16"])
        inventory = AwsInventory(region=REGION, project="fixture", vpc=vpc, subnets=[], instances=nodes,
                                 collected_at=datetime.now(UTC))
        edge = Edge(arn=EDGE, name="test-alb", scheme="internet-facing", state="active", dns_name=ALB_DNS,
                    listeners=[Listener(protocol="HTTPS", port=443, routes=[
                        Route(id="route", default=True, paths=[], hosts=[], other_conditions=[],
                              forward=[Forward(group_arn=GROUP)]),
                    ])], groups=[Group(arn=GROUP, name="test-web", port=80, target_type="instance")])
        if self.workloads:
            return self.add_workloads(inventory, edge)
        return inventory, [edge]

    def start(self, kind="service", *, headers=None, node=WEST, vpc=VPC, key=None, workload=None, standby=None):
        if not self.workloads:
            self.probes.return_value = [self.probe(WEST)]
        body = {"kind": kind, "node_id": node, "vpc_id": vpc}
        if workload:
            body["workload"] = workload
            body["standby_id"] = standby
        return self.http.post(self.base, json=body,
                              headers={**(ORIGIN if headers is None else headers), "Idempotency-Key": key or str(uuid4())})

    def configure_workloads(self, *, proxied=False):
        self.workloads, self.proxied = True, proxied
        self.api_responder = API_WEST
        self.api_health = {API_WEST: "healthy", API_EAST: "healthy"}
        self.db_health = {DB_WEST: "healthy", DB_EAST: "unhealthy"}
        self.states = {}
        self.db_roles = {DB_WEST: "primary", DB_EAST: "streaming"}
        self.db_writer, self.voters = DB_WEST, 3
        self.upstream_address = None
        self.invocations = {}
        api = {"node_id": API_WEST, "fis_template_id": "EXTApi"}
        if proxied:
            api["proxy_probe_node_id"] = WEST
        entry = json.loads(self.config.read_text(encoding="utf-8"))
        entry[self.stack_id].update(api=api, db={"members": {DB_WEST: "EXTDbWest", DB_EAST: "EXTDbEast"},
                                                "writer_probe_node_id": API_EAST})
        self.config.write_text(json.dumps(entry), encoding="utf-8")
        self.probes.side_effect = lambda _, paths, *__args, **__kwargs: (
            [self.probe(self.api_responder, path=routes.API_PATH)] if json.loads(paths) == [routes.API_PATH]
            else [self.probe(WEST)]
        )
        self.elb.describe_target_health.side_effect = self.group_health
        self.elb.describe_load_balancers.return_value = {"LoadBalancers": [
            {"LoadBalancerArn": NLB, "Type": "network", "Scheme": "internal", "VpcId": VPC, "State": {"Code": "active"}},
        ]}
        elb_pages = {
            "describe_target_groups": {"TargetGroups": [{"TargetGroupArn": DB_GROUP, "VpcId": VPC,
                "TargetType": "instance", "Protocol": "TCP", "Port": 5432, "HealthCheckProtocol": "HTTP",
                "HealthCheckPort": "8008", "HealthCheckPath": "/primary", "Matcher": {"HttpCode": "200"}}]},
            "describe_listeners": {"Listeners": [{"Protocol": "TCP", "Port": 5432,
                "DefaultActions": [{"Type": "forward", "TargetGroupArn": DB_GROUP}]}]},
        }
        self.elb.get_paginator.side_effect = lambda name: Mock(paginate=Mock(return_value=[elb_pages[name]]))
        self.ec2.describe_instances.side_effect = lambda InstanceIds: {"Reservations": [{"OwnerId": ACCOUNT, "Instances": [
            {"InstanceId": InstanceIds[0], "VpcId": VPC, "RootDeviceType": "ebs", "State": {"Name": "running"}},
        ]}]}
        self.fis.get_experiment_template.side_effect = lambda id: {"experimentTemplate": fis_template({
            TEMPLATE_ID: WEST, "EXTApi": API_WEST, "EXTDbWest": DB_WEST, "EXTDbEast": DB_EAST,
        }[id])}
        self.ssm.describe_instance_information.side_effect = lambda Filters: {"InstanceInformationList": [
            {"InstanceId": Filters[0]["Values"][0], "PingStatus": "Online", "PlatformType": "Linux", "AgentVersion": "3.3.2746.0"},
        ]}
        self.ssm.send_command.side_effect = self.demo_command
        self.ssm.get_command_invocation.side_effect = lambda CommandId, **_: self.invocations[CommandId]

    def add_workloads(self, inventory, edge):
        for node_id, name, role, zone, address in (
            (API_WEST, "custom-first", "api", "a", "10.0.1.2"), (API_EAST, "db-a", "api", "c", "10.0.1.3"),
            (DB_WEST, "custom-replica", "db", "a", DB_IPS[DB_WEST]), (DB_EAST, None, "db_standby", "c", DB_IPS[DB_EAST]),
            (WITNESS, "etcd-b", "etcd", "b", "10.0.4.6"),
        ):
            inventory.instances.append(Instance(id=node_id, name=name, role=role, subnet_id=None, instance_type="fixture",
                availability_zone=REGION + zone, private_ip=address, state=self.states.get(node_id, "running")))
        if self.proxied:
            internal = Edge(arn=INTERNAL_EDGE, name="fixture-int", scheme="internal", state="active",
                dns_name=f"internal-fixture-int-4321.{REGION}.elb.amazonaws.com", listeners=[Listener(protocol="HTTP", port=80,
                    routes=[Route(id="default", default=True, paths=[], hosts=[], other_conditions=[],
                                  forward=[Forward(group_arn=PROXY_GROUP)])])],
                groups=[Group(arn=PROXY_GROUP, name="fixture-apiproxy", port=8181, target_type="ip")])
            return inventory, [edge, internal]
        edge.groups.append(Group(arn=API_GROUP, name="test-api", port=8000, target_type="instance"))
        edge.listeners[0].routes.append(Route(id="api-rule", default=False, paths=["/api", "/api/*"], hosts=[],
            other_conditions=[], forward=[Forward(group_arn=API_GROUP)]))
        return inventory, [edge]

    def group_health(self, TargetGroupArn):
        ports_and_nodes = {GROUP: (80, {WEST: self.west_health, EAST: self.east_health}), API_GROUP: (8000, self.api_health),
            DB_GROUP: (5432, self.db_health), PROXY_GROUP: (8181, {"10.0.1.10": "healthy", "10.0.1.11": "healthy"})}
        port, nodes = ports_and_nodes[TargetGroupArn]
        return {"TargetHealthDescriptions": [{"Target": {"Id": node_id, "Port": port}, "TargetHealth": {"State": status}}
                                             for node_id, status in nodes.items()]}

    def demo_command(self, **request):
        # Use the SDK's local model so mocks cannot accept a whole Instance in InstanceIds.
        validate_parameters(request, self.send_command_input)
        (node,) = request["InstanceIds"]
        (action,) = request["Parameters"]["Action"]
        document = request["DocumentName"]
        data = {}
        if action == "quorum":
            self.assertEqual(document, routes.DOCUMENTS["db"])
            self.assertEqual([node], [key for key, state in self.db_health.items() if state == "healthy"])
            data = {"healthy_voters": self.voters}
        elif action == "writer":
            data = {"server_address": DB_IPS.get(self.db_writer), "written_and_rolled_back": True}
        elif action == "inspect" and document == routes.DOCUMENTS["db"]:
            data = {"role": self.db_roles.get(node)}
            if data["role"] == "streaming":
                peer = next((member for member, role in self.db_roles.items() if role == "primary"), None)
                data["upstream_address"] = self.upstream_address or DB_IPS.get(peer)
        elif action == "inspect":
            response = self.api_responder if document == routes.PROXY_DOCUMENT else node
            data = {"http_status": 200, "node_token": node_token(response)}
        command = str(uuid4())
        self.invocations[command] = {"Status": "Success", "ResponseCode": 0, "StandardOutputContent": json.dumps(data)}
        if action == "pause":
            self.invocations[command] = self.fault_result()
        return {"Command": {"CommandId": command}}

    def observe(self):
        demo.collect_running_demos(self.catalog, lambda _: self.elb, lambda _: self.ec2)

    def timeline(self, vpc=VPC):
        response = self.http.get(self.base + "/timeline", params={"vpc_id": vpc})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_service_and_ec2_buttons_are_session_origin_and_scope_checked(self):
        self.app.dependency_overrides.clear()
        self.assertEqual(self.start().status_code, 401)
        self.app.dependency_overrides[require_session] = lambda: b"fixture"
        self.assertEqual(self.start(headers={"Origin": "https://unrelated.invalid"}).status_code, 403)
        self.assertEqual(self.start(node=EAST).status_code, 409)
        self.assertEqual(self.start(vpc=OTHER_VPC).status_code, 409)
        self.east_health = "unhealthy"
        self.assertEqual(self.start().status_code, 409)
        self.ssm.send_command.assert_not_called()
        self.fis.start_experiment.assert_not_called()
        self.assertEqual(self.timeline(), [])

    def test_selected_node_uses_its_registration_and_timeline_survives_vpc_change(self):
        self.config.write_text(json.dumps({self.stack_id: {
            "vpc_id": VPC,
            "web": [{"node_id": WEST, "fis_template_id": TEMPLATE_ID}, {"node_id": EAST}],
        }}), encoding="utf-8")
        self.ssm.describe_instance_information.return_value = {"InstanceInformationList": [
            {"InstanceId": EAST, "PingStatus": "Online", "PlatformType": "Linux", "AgentVersion": "3.3.2746.0"},
        ]}
        selected = self.http.get(self.base, params={"node_id": EAST}).json()["workloads"]["web"]
        self.assertEqual(selected["target"]["id"], EAST)
        self.assertTrue(selected["service_enabled"])
        self.assertFalse(selected["ec2_enabled"])
        self.assertEqual(self.start("ec2", node=EAST).status_code, 409)
        self.fis.start_experiment.assert_not_called()

        start = self.start(node=EAST)
        self.assertEqual(start.status_code, 202, start.text)
        self.ssm.send_command.assert_called_once()
        self.assertEqual(self.ssm.send_command.call_args.kwargs["InstanceIds"], [EAST])
        west = self.http.get(self.base, params={"node_id": WEST}).json()
        self.assertFalse(west["workloads"]["web"]["service_enabled"])
        self.assertEqual(west["active_run"]["target"]["id"], EAST)

        self.config.unlink()
        self.stack = self.stack.model_copy(update={"vpc_id": OTHER_VPC})
        response = self.http.get(self.base + "/timeline")
        self.assertEqual(response.status_code, 200, response.text)
        history = response.json()
        self.assertEqual({event["kind"] for event in history}, {"requested", "accepted"})
        self.assertTrue(all(event["target"]["id"] == EAST and event["vpc_id"] == VPC for event in history))
        self.assertEqual(self.timeline(VPC), history)
        self.assertEqual(self.timeline(OTHER_VPC), [])

    def test_unconfigured_views_do_not_call_aws(self):
        self.config.unlink()
        response = self.http.get(self.base)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["service_enabled"])
        self.catalog.assert_not_called()

    def managed_stack(self, node_ids=(WEST, EAST)):
        self.config.unlink()
        lineage = uuid4()
        self.stack = self.stack.model_copy(update={
            "vpc_mode": "new", "vpc_id": None, "configuration_id": "another-team-configuration",
            "terraform_lineage": lineage, "alb_probe": None,
        })
        workspace = self.temp / self.stack_id
        workspace.mkdir()
        self.enterContext(patch.dict(os.environ, MGMT_WEB_STACKS_FILE=str(self.temp / "web-stacks.json")))
        state = {
            "version": 4, "serial": 1, "lineage": str(lineage),
            "outputs": {
                "management_env": {"value": {"AWS_REGION": REGION, "MGMT_AWS_PROJECT": "fixture"}},
                "vpc_id": {"value": VPC}, "public_url": {"value": "https://fixture.invalid"},
                "alb": {"value": {"name": "test-alb", "dns_name": ALB_DNS}},
            },
            "resources": [
                {"type": "aws_vpc", "mode": "managed", "instances": [{"attributes": {
                    "id": VPC, "owner_id": ACCOUNT, "arn": f"arn:aws:ec2:{REGION}:{ACCOUNT}:vpc/{VPC}",
                    "tags": {"Project": "fixture"}, "cidr_block": "10.0.0.0/16",
                }}]},
                {"type": "aws_instance", "mode": "managed",
                 "instances": [{"attributes": {"id": node_id}} for node_id in (*node_ids, *MONITORS.values())]},
            ],
        }
        (workspace / "terraform.tfstate").write_text(json.dumps(state), encoding="utf-8")
        self.ec2.describe_vpcs.return_value = {"Vpcs": [
            {"VpcId": VPC, "OwnerId": ACCOUNT, "State": "available", "Tags": [{"Key": "Project", "Value": "fixture"}]},
        ]}
        self.sts.get_caller_identity.return_value = {"Account": ACCOUNT}
        self.ec2.describe_instances.side_effect = lambda InstanceIds: {"Reservations": [{"OwnerId": ACCOUNT, "Instances": [
            {"InstanceId": InstanceIds[0], "VpcId": VPC, "RootDeviceType": "ebs", "State": {"Name": "running"}},
        ]}]}
        demo.load_runner.side_effect = None
        demo.load_runner.return_value = Mock(reserve=Mock(side_effect=nullcontext))
        self.ssm.describe_instance_information.side_effect = lambda Filters: {"InstanceInformationList": [
            {"InstanceId": Filters[0]["Values"][0], "PingStatus": "Online", "PlatformType": "Linux",
             "AgentVersion": "3.3.2746.0"},
        ]}
        self.ssm.get_document.side_effect = lambda Name, **_: document_fixture(Name)
        self.fis_templates = []
        self.fis.get_paginator.return_value.paginate.side_effect = lambda: iter([{"experimentTemplates": self.fis_templates}])

    def approval(self, *, node=WEST, template_id=TEMPLATE_ID):
        template = fis_template(node)
        template["roleArn"] = f"arn:aws:iam::{ACCOUNT}:role/albatross-lab"
        self.fis_templates.append({"id": template_id, "tags": template["tags"]})
        return template

    def selected_view(self, node=WEST, *, vpc=VPC, workload="web"):
        scope = {"node_id": node, "vpc_id": vpc, "workload": workload}
        response = self.http.get(self.base, params=scope)
        self.assertEqual(response.status_code, 200, response.text)
        view = response.json()
        self.assertEqual(view["scope"], scope)
        self.assertEqual(view["vpc_id"], vpc)
        return view

    def test_selection_uses_actual_node_without_an_inventory_file_and_records_recovery(self):
        self.managed_stack()
        selected = self.selected_view(node=EAST)["workloads"]["web"]
        self.assertEqual(selected["target"]["id"], EAST)
        self.assertEqual(self.catalog.call_args.args[0].vpc_id, VPC)
        self.assertEqual(self.probes.call_args.kwargs["bind_alb"], True)
        self.assertTrue(selected["service_enabled"])
        self.assertFalse(selected["ec2_enabled"])
        self.assertIn("FIS", selected["ec2_message"])
        self.ssm.send_command.assert_not_called()
        self.fis.start_experiment.assert_not_called()

        key = str(uuid4())
        result = self.start(workload="web", node=EAST, key=key)
        self.assertEqual(result.status_code, 202, result.text)
        read_path = f"{self.base}/runs/{key}"
        scope = {"vpc_id": VPC, "node_id": EAST, "workload": "web"}
        before_queries = self.catalog.call_count
        progress = self.http.get(read_path, params=scope)
        self.assertEqual(progress.status_code, 200)
        self.assertEqual(progress.json()["run_id"], key)
        self.assertTrue(demo_active(self.stack_id))
        for mismatch in ({"node_id": WEST}, {"vpc_id": OTHER_VPC}, {"workload": "api"}):
            self.assertEqual(self.http.get(read_path, params={**scope, **mismatch}).status_code, 404)
        self.assertEqual(self.catalog.call_count, before_queries)
        self.assertEqual(self.start(workload="web", node=EAST, key=key).json()["run_id"], key)
        self.assertEqual(self.start(workload="web", node=WEST, key=key).status_code, 409)
        self.ssm.send_command.assert_called_once()
        self.assertEqual(self.ssm.send_command.call_args.kwargs["InstanceIds"], [EAST])

        self.east_health = "unhealthy"
        self.observe()
        self.probes.return_value = [self.probe(WEST)]
        self.observe()
        self.east_health = "healthy"
        self.probes.return_value = [self.probe(EAST)]
        self.observe()
        self.assertEqual(self.selected_view(node=EAST)["run"]["phase"], "completed")
        self.assertEqual({event["kind"] for event in self.timeline()},
                         {"requested", "accepted", "service_down", "systemd_restart", "other_response", "service_up", "completed"})

    def test_unmanaged_or_mismatched_scope_never_dispatches(self):
        self.managed_stack(node_ids=(WEST,))
        for node, vpc, workload in ((EAST, VPC, "web"), (WEST, OTHER_VPC, "web"), (WEST, VPC, "api")):
            with self.subTest(node=node, vpc=vpc, workload=workload):
                view = self.selected_view(node, vpc=vpc, workload=workload)["workloads"][workload]
                self.assertFalse(view["service_enabled"])
                self.assertFalse(view["ec2_enabled"])
                self.assertEqual(self.start(workload=workload, node=node, vpc=vpc).status_code, 409)
        self.sts.get_caller_identity.return_value = {"Account": "444455556666"}
        self.assertIn("AWS 인증 계정", self.selected_view()["message"])
        self.assertEqual(self.start().status_code, 409)
        self.assertEqual(self.http.get(self.base, params={"vpc_id": VPC, "node_id": WEST}).status_code, 422)
        self.ssm.send_command.assert_not_called()
        self.fis.start_experiment.assert_not_called()

    def test_ec2_with_missing_service_document_uses_only_the_exact_approved_template(self):
        self.managed_stack()
        self.ssm.get_document.side_effect = ClientError({"Error": {"Code": "InvalidDocument"}}, "GetDocument")
        foreign = self.approval(node=EAST, template_id="EXTOther")
        chosen = self.approval()
        lookup = {"EXTOther": foreign, TEMPLATE_ID: chosen}
        self.fis.get_experiment_template.side_effect = lambda id: {"experimentTemplate": lookup[id]}
        selected = self.selected_view()["workloads"]["web"]
        self.assertFalse(selected["service_enabled"])
        self.assertIn("SSM", selected["message"])
        self.assertTrue(selected["ec2_enabled"])
        self.assertEqual(self.start().status_code, 409)
        # Change the provider template after the status response and before approval.
        chosen["actions"]["StopWeb"]["parameters"]["startInstancesAfterDuration"] = "PT2M"
        self.assertEqual(self.start("ec2").status_code, 409)
        self.fis.start_experiment.assert_not_called()
        chosen["actions"]["StopWeb"]["parameters"].pop("startInstancesAfterDuration")
        submitted = self.start("ec2")
        self.assertEqual(submitted.status_code, 202, submitted.text)
        self.fis.start_experiment.assert_called_once_with(experimentTemplateId=TEMPLATE_ID,
            clientToken=submitted.json()["run_id"], tags={"AlbatrossDemoRun": submitted.json()["run_id"]})
        self.ssm.send_command.assert_not_called()

    def test_rebuilt_stack_checks_one_live_template_and_rejects_retargeting(self):
        self.managed_stack()
        path = self.temp / self.stack_id / "terraform.tfstate"
        state = json.loads(path.read_text())
        state["resources"].append({
            "mode": "managed", "type": "aws_fis_experiment_template", "name": "demo",
            "instances": [{"attributes": {"id": TEMPLATE_ID, "tags": {"AlbatrossFailoverNode": EAST}}}],
        })
        path.write_text(json.dumps(state))
        template = self.approval(node=EAST)
        template["tags"].update(AlbatrossFailoverVpc=VPC, AlbatrossFailoverNode=EAST)
        self.fis.get_experiment_template.return_value = {"experimentTemplate": template}
        view = self.selected_view(EAST)
        self.assertTrue(view["ec2_enabled"] and view["service_enabled"])
        self.fis.get_paginator.assert_not_called()
        self.fis.get_experiment_template.assert_called_once_with(id=TEMPLATE_ID)
        self.fis.start_experiment.assert_not_called()
        missing = ClientError({"Error": {"Code": "ResourceNotFoundException"}}, "GetExperimentTemplate")
        with patch.object(self.fis, "get_experiment_template", side_effect=missing):
            unavailable = self.selected_view(EAST)["workloads"]["web"]
            self.assertTrue(unavailable["service_enabled"])
            self.assertFalse(unavailable["ec2_enabled"])
            self.assertIn("사라졌습니다", unavailable["ec2_message"])
            self.assertEqual(self.start("ec2", node=EAST).status_code, 409)
        for wrong in ({"AlbatrossFailoverNode": WEST}, {"AlbatrossFailoverVpc": OTHER_VPC}):
            with patch.dict(template["tags"], wrong):
                self.assertEqual(self.start("ec2", node=EAST).status_code, 409)
        with patch.dict(template["targets"]["WebInstance"], {"resourceArns": [TARGET_ARN]}):
            self.assertFalse(self.selected_view(EAST)["ec2_enabled"])
            self.assertEqual(self.start("ec2", node=EAST).status_code, 409)
        self.fis.start_experiment.assert_not_called()
        result = self.start("ec2", node=EAST)
        self.assertEqual(result.status_code, 202, result.text)
        self.assertEqual(result.json()["target"]["id"], EAST)
        self.fis.start_experiment.assert_called_once()
        self.assertEqual(self.fis.start_experiment.call_args.kwargs["experimentTemplateId"], TEMPLATE_ID)
        self.ssm.send_command.assert_not_called()

    def test_lab_certificate_is_bound_to_the_selected_alb_and_never_to_public_dns(self):
        self.managed_stack()
        path = self.temp / self.stack_id / "terraform.tfstate"
        state = json.loads(path.read_text())
        public = state["outputs"].pop("public_url")
        path.write_text(json.dumps(state))
        self.assertFalse(self.selected_view()["service_enabled"])
        certificate = "-----BEGIN CERTIFICATE-----\nfixture\n-----END CERTIFICATE-----"
        item = {"index_key": "alb", "attributes": {"cert_pem": certificate}}
        state["resources"].append({"mode": "managed", "type": "tls_self_signed_cert",
                                   "name": "lab", "instances": [item]})
        path.write_text(json.dumps(state))
        view = self.selected_view()
        self.assertTrue(view["service_enabled"])
        self.assertNotIn("BEGIN CERTIFICATE", json.dumps(view))
        self.assertEqual(self.probes.call_args.args[0], "https://albatross.lab")
        self.assertEqual(self.probes.call_args.kwargs["lab_certificate"], certificate)
        self.assertTrue(self.probes.call_args.kwargs["bind_alb"])
        state["outputs"]["public_url"] = public
        path.write_text(json.dumps(state))
        self.assertTrue(self.selected_view()["service_enabled"])
        self.assertIsNone(self.probes.call_args.kwargs["lab_certificate"])
        del state["outputs"]["public_url"]
        item["index_key"] = "vpn"
        path.write_text(json.dumps(state))
        self.assertEqual(self.start().status_code, 409)
        self.ssm.send_command.assert_not_called()

    def test_missing_peer_probe_or_fis_does_not_send_a_stop(self):
        self.managed_stack()
        self.fis_templates.append({"id": TEMPLATE_ID, "tags": {
            "AlbatrossFailoverDemo": "true", "AlbatrossFailoverVpc": OTHER_VPC}})
        self.assertTrue(self.selected_view()["service_enabled"])
        self.fis.get_experiment_template.assert_not_called()
        self.assertEqual(self.start("ec2").status_code, 409)
        self.east_health = "unhealthy"
        self.assertIn("다른 가용 영역", self.selected_view()["message"])
        self.assertEqual(self.start().status_code, 409)
        self.east_health = "healthy"
        self.probes.side_effect = lambda *args, **kwargs: []
        self.assertIn("443", self.selected_view()["message"])
        self.assertEqual(self.start().status_code, 409)
        self.ssm.send_command.assert_not_called()
        self.fis.start_experiment.assert_not_called()

    def test_selected_db_primary_is_quietly_read_and_must_match_again_on_approval(self):
        self.configure_workloads()
        self.managed_stack(node_ids=(WEST, EAST, API_WEST, API_EAST, DB_WEST, DB_EAST, WITNESS))
        selected = self.selected_view(node=DB_WEST, workload="db")["workloads"]["db"]
        self.assertEqual((selected["target"]["id"], selected["standby"]["id"]), (DB_WEST, DB_EAST))
        self.assertEqual(selected["primary"]["id"], DB_WEST)
        peer = self.selected_view(node=DB_EAST, workload="db")["workloads"]["db"]
        self.assertIsNone(peer["target"])
        self.assertEqual(peer["primary"]["id"], DB_WEST)
        self.assertFalse(peer["service_enabled"] or peer["ec2_enabled"])
        self.assertTrue(selected["service_enabled"])
        self.ssm.send_command.assert_not_called()
        self.db_health = {DB_WEST: "unhealthy", DB_EAST: "healthy"}
        switched = self.selected_view(node=DB_WEST, workload="db")["workloads"]["db"]
        self.assertEqual(switched["primary"]["id"], DB_EAST)
        self.assertIsNone(switched["target"])
        self.assertEqual(self.start(node=DB_WEST, workload="db", standby=DB_EAST).status_code, 409)
        self.ssm.send_command.assert_not_called()
        self.fis.start_experiment.assert_not_called()

    def test_display_names_do_not_choose_the_nodes(self):
        self.configure_workloads()
        self.db_health = {DB_WEST: "unhealthy", DB_EAST: "healthy"}
        view = self.http.get(self.base).json()["workloads"]
        self.assertEqual((view["web"]["target"]["id"], view["web"]["target"]["name"]), (WEST, "api-c"))
        self.assertEqual((view["api"]["target"]["id"], view["api"]["target"]["name"]), (API_WEST, "custom-first"))
        self.assertEqual((view["db"]["target"]["id"], view["db"]["target"]["name"]), (DB_EAST, DB_EAST))
        self.ssm.send_command.assert_not_called()
        self.fis.start_experiment.assert_not_called()

    def test_service_persists_outage_and_only_later_real_alb_evidence(self):
        key = str(uuid4())
        submitted = self.start(key=key)
        self.assertEqual(submitted.status_code, 202, submitted.text)
        self.assertEqual(self.start(key=key).json()["run_id"], key)
        self.assertEqual(self.start("ec2").status_code, 409)
        self.ssm.send_command.assert_called_once()
        self.assertEqual(self.ssm.send_command.call_args.kwargs["InstanceIds"], [WEST])
        self.assertEqual(self.ssm.send_command.call_args.kwargs["Parameters"], {"Action": ["pause"]})
        self.assertIsNone(submitted.json()["outage_at"])
        self.west_health = "unhealthy"
        self.probes.return_value = [self.probe(EAST, datetime.now(UTC) - timedelta(seconds=2))]
        demo.collect_running_demos(self.catalog, lambda _: self.elb, lambda _: self.ec2)
        self.assertIn("service_down", [event["kind"] for event in self.timeline()])
        self.assertNotIn("other_response", [event["kind"] for event in self.timeline()])
        self.probes.return_value = [self.probe(EAST, status=503)]
        demo.collect_running_demos(self.catalog, lambda _: self.elb, lambda _: self.ec2)
        self.assertNotIn("other_response", [event["kind"] for event in self.timeline()])
        self.probes.return_value = [self.probe(EAST)]
        demo.collect_running_demos(self.catalog, lambda _: self.elb, lambda _: self.ec2)
        self.west_health = "healthy"
        self.probes.return_value = [self.probe(WEST)]
        demo.collect_running_demos(self.catalog, lambda _: self.elb, lambda _: self.ec2)
        response = self.http.get(self.base)
        self.assertEqual(response.json()["run"]["phase"], "completed", response.text)
        events = self.timeline()
        self.assertEqual({event["kind"] for event in events},
                         {"requested", "accepted", "service_down", "systemd_restart", "other_response", "service_up", "completed"})
        self.assertEqual(len(events), 7)
        self.assertEqual(self.timeline(OTHER_VPC), [])

    def test_uncertain_ssm_submission_reconciles_without_sending_another_command(self):
        key = str(uuid4())
        self.ssm.send_command.side_effect = EndpointConnectionError(endpoint_url="https://fixture.invalid")
        submitted = self.start(key=key)
        self.assertEqual(submitted.status_code, 202, submitted.text)
        self.assertEqual(submitted.json()["phase"], "requested")
        self.ssm.get_command_invocation.side_effect = lambda **_: {"Status": "InProgress"}
        self.ssm.list_commands.return_value = {"Commands": [
            {"CommandId": "unrelated-command", "Comment": "another job", "InstanceIds": [WEST]},
            {"CommandId": "actual-command", "Comment": f"Albatross demo {key} pause", "InstanceIds": [WEST]},
        ]}
        future = Mock(wraps=datetime)
        future.now.return_value = datetime.now(UTC) + timedelta(seconds=11)
        with patch.object(demo, "datetime", future):
            self.assertEqual(self.http.get(self.base).json()["run"]["provider_id"], "actual-command")
        self.assertEqual(self.start(key=key).json()["provider_id"], "actual-command")
        self.ssm.send_command.assert_called_once()
        self.assertEqual({event["kind"] for event in self.timeline()}, {"requested", "accepted"})

    def test_ec2_separates_provider_completion_restart_and_web_recovery(self):
        self.fis.get_experiment_template.return_value["experimentTemplate"]["targets"]["WebInstance"]["resourceArns"] = [
            TARGET_ARN.replace(WEST, EAST)
        ]
        self.assertEqual(self.start("ec2").status_code, 409)
        self.fis.start_experiment.assert_not_called()
        self.fis.get_experiment_template.return_value["experimentTemplate"] = fis_template()
        submitted = self.start("ec2")
        self.assertEqual(submitted.status_code, 202, submitted.text)
        self.fis.start_experiment.assert_called_once_with(experimentTemplateId=TEMPLATE_ID,
            clientToken=submitted.json()["run_id"], tags={"AlbatrossDemoRun": submitted.json()["run_id"]})
        self.west_state, self.west_health = "stopped", "unused"
        self.assertTrue(self.http.get(self.base).json()["run"]["outage_at"])
        self.probes.return_value = [self.probe(EAST)]
        self.http.get(self.base).raise_for_status()
        restore_url = self.base + "/" + submitted.json()["run_id"] + "/restore"
        self.assertEqual(self.http.post(restore_url, headers=ORIGIN).status_code, 404)
        self.ec2.start_instances.assert_not_called()
        self.west_state = "running"
        self.fis.get_experiment.return_value["experiment"]["state"]["status"] = "completed"
        self.http.get(self.base).raise_for_status()
        events = {event["kind"]: event for event in self.timeline()}
        self.assertIn("ec2_running", events)
        self.assertEqual(events["monitor_start"]["monitor_zone"], REGION+"b")
        self.assertLess(events["ec2_down"]["observed_at"], events["monitor_start"]["observed_at"])
        self.assertLess(events["monitor_start"]["observed_at"], events["ec2_running"]["observed_at"])
        self.assertNotIn("web_rejoined", [event["kind"] for event in self.timeline()])
        self.west_health = "healthy"
        self.probes.return_value = [self.probe(WEST)]
        self.assertEqual(self.http.get(self.base).json()["run"]["phase"], "completed")
        self.assertIn("web_rejoined", [event["kind"] for event in self.timeline()])

    def test_fastapi_service_uses_its_own_route_and_locks_other_workloads(self):
        self.configure_workloads()
        key = str(uuid4())
        submitted = self.start(workload="api", node=API_WEST, key=key)
        self.assertEqual(submitted.status_code, 202, submitted.text)
        self.assertEqual(submitted.json()["group_arn"], API_GROUP)
        self.assertEqual(self.ssm.send_command.call_args.kwargs["DocumentName"], routes.DOCUMENTS["api"])
        self.assertEqual(self.start(workload="api", node=API_WEST, key=key).json()["run_id"], key)
        self.assertEqual(self.start(key=key).status_code, 409)
        self.assertEqual(self.start(workload="db", node=DB_WEST, standby=DB_EAST).status_code, 409)
        self.ssm.send_command.assert_called_once()
        self.api_health[API_WEST] = "unhealthy"
        view = self.http.get(self.base).json()
        self.assertEqual(view["active_run"]["workload"], "api")
        self.assertFalse(view["workloads"]["web"]["service_enabled"])
        self.assertFalse(view["workloads"]["db"]["ec2_enabled"])

        self.api_responder = EAST
        self.observe()
        self.observe()
        self.assertIn("service_down", {item["kind"] for item in self.timeline()})
        self.assertNotIn("other_response", {item["kind"] for item in self.timeline()})
        self.api_responder = API_EAST
        self.observe()
        self.api_health[API_WEST], self.api_responder = "healthy", API_WEST
        self.observe()
        view = self.http.get(self.base).json()
        self.assertEqual(view["workloads"]["api"]["run"]["phase"], "completed")
        events = {item["kind"]: item for item in self.timeline()}
        self.assertEqual({item["workload"] for item in events.values()}, {"api"})
        self.assertEqual(events["other_response"]["response"]["node"]["id"], API_EAST)
        self.assertEqual(events["service_up"]["response"]["node"]["id"], API_WEST)
        self.assertEqual(self.timeline(OTHER_VPC), [])

    def test_private_fastapi_observation_requires_a_proxy_reply_from_a_real_api_node(self):
        self.configure_workloads(proxied=True)
        self.assertTrue(self.http.get(self.base).json()["workloads"]["api"]["ec2_enabled"])
        self.ssm.send_command.assert_not_called()
        self.api_responder = EAST
        self.assertEqual(self.start("ec2", workload="api", node=API_WEST).status_code, 409)
        self.fis.start_experiment.assert_not_called()
        self.api_responder = API_WEST
        started = self.start("ec2", workload="api", node=API_WEST)
        self.assertEqual(started.status_code, 202, started.text)
        self.assertEqual(started.json()["group_arn"], PROXY_GROUP)
        self.assertEqual(self.fis.start_experiment.call_args.kwargs["experimentTemplateId"], "EXTApi")
        self.states[API_WEST], self.api_responder = "stopped", API_EAST
        self.observe()
        self.observe()
        self.states[API_WEST], self.api_responder = "running", API_WEST
        self.fis.get_experiment.return_value = {"experiment": {"state": {"status": "completed"}}}
        self.observe()
        events = {item["kind"]: item for item in self.timeline()}
        self.assertIn("api_rejoined", events)
        self.assertIn("ec2_running", events)
        self.assertEqual(events["other_response"]["response"]["node"]["id"], API_EAST)
        self.assertEqual(events["completed"]["workload"], "api")

    def test_private_fastapi_fis_completion_without_actual_response_keeps_observing(self):
        self.configure_workloads(proxied=True)
        started = self.start("ec2", workload="api", node=API_WEST)
        self.assertEqual(started.status_code, 202, started.text)
        self.api_responder = WEST
        self.fis.get_experiment.return_value = {"experiment": {"state": {"status": "completed"}}}
        self.observe()
        self.assertEqual(self.http.get(self.base).json()["active_run"]["phase"], "restoring")
        self.api_responder = API_WEST
        self.observe()
        self.assertTrue(self.http.get(self.base).json()["active_run"])
        with patch("app.failover.evidence.OBSERVATION_WINDOW", timedelta(0)):
            self.observe()
        self.assertEqual(self.http.get(self.base).json()["workloads"]["api"]["run"]["phase"], "unverified")
        self.assertNotIn("completed", {item["kind"] for item in self.timeline()})

    def test_db_approval_rechecks_current_primary_streaming_quorum_and_app_write(self):
        self.configure_workloads()
        request = {"workload": "db", "node": DB_WEST, "standby": DB_EAST}
        initial = self.http.get(self.base).json()["workloads"]["db"]
        self.assertEqual((initial["target"]["id"], initial["standby"]["id"]), (DB_WEST, DB_EAST))
        self.assertEqual(self.start(workload="db", node=DB_EAST, standby=DB_WEST).status_code, 409)
        self.ssm.send_command.assert_not_called()
        self.voters = 2
        self.assertEqual(self.start(**request).status_code, 409)
        self.voters, self.db_roles[DB_EAST] = 3, "waiting"
        self.assertEqual(self.start(**request).status_code, 409)
        self.db_roles[DB_EAST], self.db_writer = "streaming", DB_EAST
        self.assertEqual(self.start(**request).status_code, 409)
        self.assertFalse(any(call.kwargs["Parameters"]["Action"] == ["pause"] for call in self.ssm.send_command.call_args_list))
        self.assertEqual(self.timeline(), [])
        self.db_writer = DB_WEST
        started = self.start(**request)
        self.assertEqual(started.status_code, 202, started.text)
        self.assertEqual(started.json()["standby"]["id"], DB_EAST)
        self.assertEqual(self.ssm.send_command.call_args.kwargs["InstanceIds"], [DB_WEST])
        self.assertEqual(self.ssm.send_command.call_args.kwargs["DocumentName"], routes.DOCUMENTS["db"])
        self.assertEqual(self.ssm.send_command.call_args.kwargs["Parameters"], {"Action": ["pause"], "Address": [DB_IPS[DB_WEST]]})

    def test_db_service_promotion_writer_and_replica_are_distinct_persisted_events(self):
        self.configure_workloads()
        run = self.start(workload="db", node=DB_WEST, standby=DB_EAST).json()
        self.db_health = {DB_WEST: "unhealthy", DB_EAST: "healthy"}
        self.db_roles = {DB_WEST: "waiting", DB_EAST: "primary"}
        self.observe()
        self.observe()
        self.assertEqual({item["kind"] for item in self.timeline()}, {"requested", "accepted", "service_down", "db_promoted"})
        self.observe()
        self.assertNotIn("db_writer_verified", {item["kind"] for item in self.timeline()})
        self.db_writer = DB_EAST
        self.observe()
        self.assertEqual(self.http.get(self.base).json()["active_run"]["phase"], "restoring")
        restore = f"{self.base}/{run['run_id']}/restore"
        self.assertEqual(self.http.post(restore, headers=ORIGIN).status_code, 404)
        self.assertFalse(any(call.kwargs["Parameters"]["Action"] == ["restore"] for call in self.ssm.send_command.call_args_list))
        self.db_roles[DB_WEST] = "streaming"
        self.upstream_address = "10.0.2.97"
        self.observe()
        self.assertNotIn("db_replica_rejoined", {item["kind"] for item in self.timeline()})
        self.upstream_address = None
        self.observe()
        self.observe()
        rows = self.timeline()
        events = {item["kind"]: item for item in rows}
        self.assertEqual(len(events), len(rows))
        self.assertIn("completed", events)
        self.assertEqual(events["db_writer_verified"]["db_write"]["node"]["id"], DB_EAST)
        self.assertEqual(events["db_writer_verified"]["db_write"]["via"]["id"], API_EAST)
        self.assertLess(events["db_promoted"]["observed_at"], events["db_writer_verified"]["observed_at"])
        self.assertLess(events["db_writer_verified"]["observed_at"], events["db_replica_rejoined"]["observed_at"])
        latest = self.http.get(self.base).json()["workloads"]["db"]
        self.assertEqual(latest["target"]["id"], DB_EAST)
        self.assertEqual(latest["run"]["target"]["id"], DB_WEST)

    def test_db_ec2_uses_the_current_primary_template_and_running_does_not_mean_replica(self):
        self.configure_workloads()
        self.db_health = {DB_WEST: "unhealthy", DB_EAST: "healthy"}
        self.db_roles = {DB_WEST: "streaming", DB_EAST: "primary"}
        self.db_writer = DB_EAST
        accepted = self.start("ec2", workload="db", node=DB_EAST, standby=DB_WEST)
        self.assertEqual(accepted.status_code, 202, accepted.text)
        self.assertEqual(self.fis.start_experiment.call_args.kwargs["experimentTemplateId"], "EXTDbEast")
        self.states[DB_EAST] = "stopped"
        self.db_health = {DB_WEST: "healthy", DB_EAST: "unused"}
        self.db_roles = {DB_WEST: "primary", DB_EAST: "waiting"}
        self.observe()
        self.observe()
        self.db_writer = DB_WEST
        self.observe()
        self.states[DB_EAST] = "running"
        self.fis.get_experiment.return_value = {"experiment": {"state": {"status": "completed"}}}
        self.observe()
        events = {item["kind"] for item in self.timeline()}
        self.assertTrue({"ec2_down", "ec2_running", "db_promoted", "db_writer_verified"} <= events)
        self.assertFalse({"completed", "db_replica_rejoined"} & events)
        self.db_roles[DB_EAST] = "streaming"
        self.observe()
        self.assertEqual(self.http.get(self.base).json()["workloads"]["db"]["run"]["phase"], "completed")

    def test_saved_web_rows_without_workload_still_update_and_reopen(self):
        submitted = self.start().json()
        with connect(TEST_DSN) as connection:
            connection.execute("UPDATE public.albatross_failover_demo_run SET record = record - 'workload' - 'standby' WHERE run_id = %s",
                               (submitted["run_id"],))
            connection.execute("UPDATE public.albatross_failover_demo_event SET evidence = evidence - 'workload' WHERE run_id = %s",
                               (submitted["run_id"],))
        self.west_health = "unhealthy"
        run = self.http.get(self.base).json()["run"]
        self.assertEqual(run["workload"], "web")
        self.assertIsNotNone(run["outage_at"])
        self.assertEqual({event["workload"] for event in self.timeline()}, {"web"})


    def test_fast_recovery_is_not_a_failover(self):
        self.start().raise_for_status()
        self.observe()
        self.probes.return_value = [self.probe(EAST)]
        self.observe()
        self.probes.return_value = [self.probe(WEST)]
        self.observe()
        events = {item["kind"] for item in self.timeline()}
        self.assertTrue({"service_down", "systemd_restart", "service_up", "unverified"} <= events)
        self.assertFalse({"completed", "other_response"} & events)
        self.ssm.send_command.assert_called_once()
        self.assertFalse(demo_active(self.stack_id))

    def test_old_document_and_unproven_outage(self):
        with patch.object(self.ssm, "get_document", return_value={}) as check:
            self.assertEqual(self.start().status_code, 409)
            check.assert_called_once()
        self.ssm.send_command.assert_not_called()
        self.ssm.get_command_invocation.side_effect = lambda **_: {"Status": "Success", "ResponseCode": 0}
        self.start().raise_for_status()
        self.west_health = "unhealthy"
        self.observe()
        self.assertEqual({item["kind"] for item in self.timeline()}, {"requested", "accepted", "unverified"})

    def test_original_primary_returns_without_switch(self):
        self.configure_workloads()
        self.start(workload="db", node=DB_WEST, standby=DB_EAST).raise_for_status()
        self.db_roles[DB_EAST] = "waiting"
        self.observe()
        self.assertTrue(demo_active(self.stack_id))
        self.db_roles[DB_EAST] = "streaming"
        self.observe()
        events = {event["kind"] for event in self.timeline()}
        self.assertTrue({"service_down", "db_primary_returned", "unverified"} <= events)
        self.assertFalse({"db_promoted", "db_replica_rejoined", "completed"} & events)

    def test_legacy_pair_is_rechecked_at_submission_and_recorded_for_recovery(self):
        pair = {REGION+"a": "i-0123456789abcdef7", REGION+"c": "i-0123456789abcdef8"}
        with (patch.dict(MONITORS, pair, clear=True),
              patch.object(recovery, "recovery_samples", return_value=dict.fromkeys(pair, 1)) as samples):
            self.assertTrue(self.selected_view()["ec2_enabled"])
            samples.return_value = {REGION+"a": 1}
            self.assertEqual(self.start("ec2").status_code, 409)
            self.fis.start_experiment.assert_not_called()
            self.assertTrue(self.selected_view()["service_enabled"])
            samples.return_value = dict.fromkeys(pair, 1)
            self.start("ec2").raise_for_status()
            self.assertEqual(DemoStore().active_for(self.stack_id, VPC).monitors, pair)
            self.fis.start_experiment.assert_called_once()

    def test_missing_or_disabled_monitors_block_only_ec2_and_are_rechecked(self):
        self.assertTrue(self.selected_view()["ec2_enabled"])
        for samples in ({}, {REGION+"b": 0}, {REGION+"a": 1}):
            with patch.object(recovery, "recovery_samples", return_value=samples):
                self.assertFalse(self.selected_view()["ec2_enabled"])
                self.assertTrue(self.selected_view()["service_enabled"])
                self.assertEqual(self.start("ec2").status_code, 409)
        instance = self.ec2.describe_instances.return_value["Reservations"][0]["Instances"][0]
        instance["Tags"] = [{"Key": "AutoRecover", "Value": "false"}]
        self.assertIn("AutoRecover", self.selected_view()["ec2_message"])
        self.assertEqual(self.start("ec2").status_code, 409)
        self.fis.start_experiment.assert_not_called()

    def test_ec2_manual_start_or_old_monitor_evidence_does_not_prove_recovery(self):
        self.start("ec2").raise_for_status()
        self.fis.get_experiment.return_value = {"experiment": {"state": {"status": "completed"}}}
        self.observe()
        self.assertTrue(demo_active(self.stack_id))
        self.west_state, self.west_health = "stopped", "unused"
        self.observe()
        self.probes.return_value = [self.probe(EAST)]
        self.observe()
        self.west_state, self.west_health = "running", "healthy"
        self.probes.return_value = [self.probe(WEST)]
        with patch.object(recovery, "recovery_samples", return_value={REGION+"b": 1}):
            self.observe()
            self.assertTrue(demo_active(self.stack_id))
            with patch("app.failover.evidence.OBSERVATION_WINDOW", timedelta(0)):
                self.observe()
        events = {event["kind"] for event in self.timeline()}
        self.assertTrue({"ec2_running", "web_rejoined", "unverified"} <= events)
        self.assertFalse({"completed", "monitor_start"} & events)
        self.ec2.start_instances.assert_not_called()

    def test_monitoring_loss_expires_without_restoring_from_management(self):
        self.start().raise_for_status()
        self.catalog.side_effect = OSError("unavailable")
        with patch("app.failover.evidence.OBSERVATION_WINDOW", timedelta(0)):
            self.observe()
        self.assertFalse(demo_active(self.stack_id))
        self.assertIn("unverified", {event["kind"] for event in self.timeline()})
        self.ssm.send_command.assert_called_once()
