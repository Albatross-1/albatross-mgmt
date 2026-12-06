import sys
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "ansible/management"), str(ROOT / "api/app")]
from cce_ssm import discover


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
