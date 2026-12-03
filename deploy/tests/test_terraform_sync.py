import json
import os
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ssh_enrollment import EnrollmentError


sync = import_module("sync-terraform")


class DeploymentInputTests(TestCase):
    def test_patroni_keeps_the_writer_dns_and_distinguishes_audit_only_nodes(self):
        primary, standby, witness, monitoring = ("i-000001", "i-000002", "i-000003", "i-000004")
        web_a, web_c, api_a, api_c = ("i-000005", "i-000006", "i-000007", "i-000008")
        audited = {
            node: {"address": f"10.2.11.{i}", "ssh_user": "ubuntu", "ssh_port": 22}
            for i, node in enumerate((primary, standby, witness, monitoring, web_a, web_c, api_a, api_c), 1)
        }
        def host(node):
            return {"albatross_node_id": node, "ansible_host": audited[node]["address"], "ansible_user": "ubuntu"}

        inventory = {"all": {"vars": {"db_hostname": "db-writer.lab.internal", "db_app_networks": []},
                             "children": {"db": {"hosts": {primary: host(primary)}},
                                          "db_standby": {"hosts": {standby: host(standby)}},
                                          "web": {"hosts": {web_a: host(web_a), web_c: host(web_c)}},
                                          "api": {"hosts": {api_a: host(api_a), api_c: host(api_c)}}}}}
        values = {
            "management_env": {"AWS_REGION": "ap-northeast-2", "MGMT_AWS_PROJECT": "lab"},
            "alb": {"name": "lab-edge", "dns_name": "lab.example.com", "protocol": "HTTP", "probe_paths": ["/healthz"]},
            "deployment_inventory": inventory,
            "audit_nodes": audited,
            "instances": {node: {"id": node, "role": role, "availability_zone": f"ap-northeast-2{zone}"}
                          for node, role, zone in ((primary, "db", "a"), (standby, "db_standby", "c"),
                                                   (web_a, "web", "a"), (web_c, "web", "c"),
                                                   (api_a, "api", "a"), (api_c, "api", "c"))},
            "target_architecture": {"db_writer_host": "db-writer.lab.internal", "etcd_witness_id": witness,
                                    "monitoring": {"a": {"id": monitoring}}},
        }
        outputs = {key: {"value": item} for key, item in values.items()}
        files = sync.deployment_files(outputs, Path("ops"))
        self.assertEqual(set(json.loads(files["terraform-audit.json"])), set(audited))
        self.assertEqual(set(json.loads(files["deployment.json"])["all"]["children"]), {"db", "db_standby", "web", "api"})
        values["instances"][api_c]["availability_zone"] = "ap-northeast-2a"
        with self.assertRaisesRegex(ValueError, "same two availability zones"):
            sync.deployment_files(outputs, Path("ops"))
        inventory["all"]["vars"]["db_hostname"] = "db-old.lab.internal"
        with self.assertRaisesRegex(ValueError, "writer DNS"):
            sync.deployment_files(outputs, Path("ops"))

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
