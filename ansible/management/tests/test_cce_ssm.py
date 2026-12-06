import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, Mock, patch

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "ansible/management"), str(ROOT / "api/app")]
from cce_ssm import discover, refresh, registered_vpc


REGION = "eu-west-1"
ACCOUNT = "111122223333"
LINEAGE = "fa92628c-e102-4a4e-b0e1-fb0f8a7d689b"
OLD_VPC, NEW_VPC, OTHER_VPC = (f"vpc-{number:017x}" for number in range(1, 4))
OLD_NODE, NEW_NODE, OTHER_NODE = (f"i-{number:017x}" for number in range(1, 4))


def write_json(path, document):
    path.write_text(json.dumps(document), encoding="utf-8")


class CceDiscoveryTests(TestCase):
    def test_only_online_linux_members_of_the_selected_vpc_are_published(self):
        first = "vpc-00000000000000001"
        second = "vpc-00000000000000002"
        owner = "111122223333"
        running = "i-00000000000000001"
        stopped = "i-00000000000000002"
        foreign = "i-00000000000000003"
        offline = "i-00000000000000004"

        def instance(node, vpc, state="running"):
            return {"InstanceId": node, "VpcId": vpc, "State": {"Name": state}, "PrivateIpAddress": "10.0.0.7"}

        def service(node, status="Online"):
            return {"InstanceId": node, "PlatformName": "Ubuntu", "PingStatus": status}

        controller = Mock()
        controller.aws.side_effect = [
            {"Vpcs": [{"VpcId": first, "OwnerId": owner, "State": "available"}]},
            {"Reservations": [{"OwnerId": owner, "Instances": [
                instance(running, first), instance(stopped, first, "stopped"),
                instance(foreign, second), instance(offline, first),
            ]}]},
            {"InstanceInformationList": [service(running), service(foreign), service(offline, "ConnectionLost")]},
        ]
        self.assertEqual(discover(controller, first, owner), {
            running: {"name": running, "address": "10.0.0.7", "ssh_port": 22, "ssh_user": "ubuntu"},
        })
        self.assertIn(f"Name=vpc-id,Values={first}", controller.aws.call_args_list[1].args)
        self.assertNotIn(foreign, controller.aws.call_args_list[2].args[-1])

    def test_does_not_discover_instances_when_the_vpc_identity_changed(self):
        controller = Mock()
        controller.aws.return_value = {"Vpcs": [{
            "VpcId": "vpc-00000000000000002", "OwnerId": "111122223333", "State": "available",
        }]}
        with self.assertRaisesRegex(ValueError, "registration"):
            discover(controller, "vpc-00000000000000001")
        controller.aws.assert_called_once()


class CceReplacementTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory(prefix="cce-vpc-"))).resolve()
        workspace = root / "terraform"
        self.state = workspace / "assigned-root" / "terraform.tfstate"
        self.state.parent.mkdir(parents=True)
        (root / "inventory").mkdir()
        self.args = SimpleNamespace(ops=root, work=root, publication=root, region=None, stack=None,
                                    checkout=None, state=None)
        self.stack = {"stack_id": "test", "region": REGION, "project": "team-test", "vpc_id": OLD_VPC}
        self.other = {"stack_id": "other", "region": REGION, "project": "team-other", "vpc_id": OTHER_VPC,
                      "vpc_mode": "existing", "vpc_owner": ACCOUNT, "vpc_project": "team-other"}
        write_json(root / "inventory/stacks.json", {"stacks": [self.stack]})
        write_json(workspace / "web-stacks.json", {"stacks": [self.other]})
        write_json(workspace / "targets.json", [{**self.stack, "workload_aws_account_id": ACCOUNT,
                                                 "lineage": LINEAGE, "root": "/srv/team-terraform/assigned-root"}])

    def own_vpc(self, vpc, serial=1, account=ACCOUNT, lineage=LINEAGE):
        project = self.stack["project"]
        write_json(self.state, {
            "version": 4, "serial": serial, "lineage": lineage,
            "outputs": {"vpc_id": {"value": vpc}, "management_env": {
                "value": {"AWS_REGION": REGION, "MGMT_AWS_PROJECT": project},
            }},
            "resources": [{"mode": "managed", "type": "aws_vpc", "instances": [{"attributes": {
                "id": vpc, "owner_id": account, "arn": f"arn:aws:ec2:{REGION}:{account}:vpc/{vpc}",
                "tags": {"Project": project}, "cidr_block": "10.40.0.0/16",
            }}]}],
        })

    def test_existing_web_vpc_follows_only_its_bound_state(self):
        attached = {**self.stack, "vpc_mode": "existing", "vpc_owner": ACCOUNT,
                    "terraform_lineage": LINEAGE, "state_source": "workspace:assigned-root"}
        self.own_vpc(NEW_VPC, serial=2)
        self.assertEqual(registered_vpc(self.args, attached), (NEW_VPC, ACCOUNT, "team-test"))
        self.assertEqual(registered_vpc(self.args, self.other)[0], OTHER_VPC)

        self.own_vpc(NEW_VPC, account="999988887777")
        with self.assertRaisesRegex(ValueError, "VPC changed"):
            registered_vpc(self.args, attached)
        self.own_vpc(NEW_VPC, lineage="37a424d4-7a66-4bdf-8ed3-b32f4ba099c0")
        with self.assertRaisesRegex(ValueError, "state scope changed"):
            registered_vpc(self.args, attached)
        with self.assertRaisesRegex(ValueError, "registered target"):
            registered_vpc(self.args, self.stack)

    def test_replacing_a_static_stacks_vpc_retires_old_nodes_and_preserves_other_stack(self):
        nodes = {OLD_VPC: OLD_NODE, NEW_VPC: NEW_NODE, OTHER_VPC: OTHER_NODE}
        publications = self.args.publication

        def aws(service, operation, *arguments):
            if (service, operation) == ("ec2", "describe-vpcs"):
                vpc = arguments[1]
                project = "team-other" if vpc == OTHER_VPC else "team-test"
                return {"Vpcs": [{"VpcId": vpc, "OwnerId": ACCOUNT, "State": "available",
                                   "Tags": [{"Key": "Project", "Value": project}]}]}
            if (service, operation) == ("ec2", "describe-instances"):
                vpc = arguments[1].split("=")[-1]
                return {"Reservations": [{"OwnerId": ACCOUNT, "Instances": [{
                    "VpcId": vpc, "InstanceId": nodes[vpc], "PrivateIpAddress": "10.40.0.7",
                    "State": {"Name": "running"},
                }]}]}
            if (service, operation) == ("ssm", "describe-instance-information"):
                return {"InstanceInformationList": [{"InstanceId": arguments[1].split("=")[-1],
                                                      "PingStatus": "Online", "PlatformName": "Ubuntu"}]}
            raise AssertionError((service, operation))

        controller = Mock()
        controller.aws.side_effect = aws
        forwarding = MagicMock()
        forwarding.return_value.__enter__.return_value.read_host_keys.side_effect = (
            lambda node_ids, **_: dict.fromkeys(node_ids, "ssh-ed25519 AAAA")
        )
        connections, keys = {}, {}

        def publish_after(state_vpc, serial):
            self.own_vpc(state_vpc, serial=serial)
            refresh(self.args, lambda row: controller, forwarding, write_json, connections, keys)
            return json.loads((publications / "cce-targets.json").read_bytes())["stacks"]

        with patch("cce_ssm.Connection"):
            initial = publish_after(OLD_VPC, 1)
            self.assertEqual(set(initial["test"]["nodes"]), {OLD_NODE})
            old_connection = connections[REGION, OLD_VPC, OLD_NODE]
            replaced = publish_after(NEW_VPC, 2)
            self.assertEqual((replaced["test"]["registered_vpc_id"], replaced["test"]["vpc_id"]), (OLD_VPC, NEW_VPC))
            self.assertEqual(set(replaced["test"]["nodes"]), {NEW_NODE})
            self.assertEqual(set(replaced["other"]["nodes"]), {OTHER_NODE})
            old_connection.close.assert_called_once()
            self.assertNotIn((REGION, OLD_VPC, OLD_NODE), connections)

            controller.aws.reset_mock()
            self.args.stack = "test"
            conflict = publish_after(OTHER_VPC, 3)
            self.assertTrue(conflict["test"]["conflict"])
            self.assertEqual(conflict["test"]["nodes"], {})
            controller.aws.assert_not_called()

            self.args.stack = None
            conflict = publish_after(OTHER_VPC, 3)
            self.assertEqual(conflict["test"]["nodes"], {})
            self.assertEqual(set(conflict["other"]["nodes"]), {OTHER_NODE})
