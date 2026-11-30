import os
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ssh_enrollment import EnrollmentError


sync = import_module("sync-terraform")


class DeploymentInputTests(TestCase):
    def test_host_uses_mgmt_profile_and_existing_aws_paths(self):
        with TemporaryDirectory() as directory, patch.dict(os.environ, {"AWS_CONFIG_FILE": "/fixture/custom"}, clear=True):
            ops = Path(directory)
            configs = ops / "aws"
            configs.mkdir()
            (configs / "config").touch()
            (configs / "credentials").touch()
            environment = sync.aws_environment(ops, "mgmt-lab")
            self.assertEqual(environment, {
                "AWS_PROFILE": "mgmt-lab",
                "AWS_CONFIG_FILE": "/fixture/custom",
                "AWS_SHARED_CREDENTIALS_FILE": str(configs / "credentials"),
            })

    def test_reports_an_unregistered_az_or_recovery_node_before_publishing_inventory(self):
        east, west = "i-000001", "i-000002"
        audit_east = {"address": "10.2.11.4", "ssh_user": "ubuntu", "ssh_port": 22}
        host_east = {"albatross_node_id": east, "ansible_host": audit_east["address"], "ansible_user": "ubuntu"}
        inventory = {"all": {"vars": {"db_hostname": "db.test.internal", "db_app_networks": []},
                             "children": {"api": {"hosts": {east: host_east}}}}}
        values = {
            "management_env": {"AWS_REGION": "ap-northeast-2", "MGMT_AWS_PROJECT": "lab"},
            "alb": {"name": "lab-edge", "dns_name": "lab.example.com", "protocol": "HTTP", "probe_paths": ["/healthz"]},
            "instances": {"api-east": {"role": "api", "availability_zone": "ap-northeast-2a", "id": east},
                          "api-west": {"role": "api", "availability_zone": "ap-northeast-2c", "id": west}},
            "deployment_inventory": inventory,
            "audit_nodes": {east: audit_east},
            "database_recovery": {"restore_ids": ["i-000003"]},
        }
        outputs = {key: {"value": value} for key, value in values.items()}
        with self.assertRaisesRegex(EnrollmentError, "ap-northeast-2c/api"):
            sync.deployment_files(outputs, Path("ops"))

        audit_west = {**audit_east, "address": "10.2.12.4"}
        values["audit_nodes"][west] = audit_west
        inventory["all"]["children"]["api"]["hosts"][west] = {
            **host_east, "albatross_node_id": west, "ansible_host": audit_west["address"],
        }
        with self.assertRaisesRegex(EnrollmentError, "recovery on i-000003"):
            sync.deployment_files(outputs, Path("ops"))
