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
    def test_loki_inventory_uses_registered_project_ec2_az_and_private_outputs(self):
        node = "i-0123456789abcdef0"
        target = "http://10.150.5.10:3100/loki/api/v1/push"
        monitor_b = "i-0123456789abcdef1"
        monitor_c = "i-0123456789abcdef2"
        west = "i-0123456789abcdef3"
        west_target = "http://10.150.6.10:3100/loki/api/v1/push"
        host = {"albatross_node_id": node, "ansible_host": "10.150.1.4", "ansible_user": "team-user"}
        west_host = {"albatross_node_id": west, "ansible_host": "10.150.2.4", "ansible_user": "team-user"}
        inventory = {"all": {"vars": {"db_hostname": "db.example.internal", "db_app_networks": [],
                                       "loki_push_urls": [west_target, target]},
                             "children": {"web": {"hosts": {node: host, west: west_host}}}}}
        values = {
            "management_env": {"AWS_REGION": "eu-west-1", "MGMT_AWS_PROJECT": "team-example"},
            "alb": {"name": "lab-edge", "dns_name": "lab.example.com", "protocol": "HTTP", "probe_paths": ["/healthz"]},
            "deployment_inventory": inventory,
            "instances": {
                "frontend": {"id": node, "role": "web", "availability_zone": "eu-west-1b"},
                "frontend-west": {"id": west, "role": "web", "availability_zone": "eu-west-1c"},
                "monitor-b": {"id": monitor_b, "role": "monitoring", "availability_zone": "eu-west-1b", "private_ip": "10.150.5.10"},
                "monitor-c": {"id": monitor_c, "role": "monitoring", "availability_zone": "eu-west-1c", "private_ip": "10.150.6.10"},
            },
            "audit_nodes": {ident: {"address": f"10.150.{idx}.4", "ssh_user": "team-user", "ssh_port": 22}
                            for idx, ident in enumerate((node, west), 1)},
        }
        outputs = {key: {"value": value} for key, value in values.items()}
        # 구 Terraform 출력이 남아도 감사 서비스 조치 권한만 새 인벤토리로 전달한다.
        values["audit_nodes"][node].update(allow_auditd_repair=True, scap=None)
        host["albatross_scap"] = None
        exported = sync.deployment_files(outputs, Path("ops"))
        published = json.loads(exported["deployment.json"])["all"]
        registered = json.loads(exported["terraform-audit.json"])[node]
        self.assertNotIn("scap", registered)
        self.assertTrue(registered["allow_auditd_repair"])
        self.assertNotIn("albatross_scap", published["children"]["web"]["hosts"][node])
        self.assertEqual(published["vars"]["loki_push_urls"], [target, west_target])
        hosts = published["children"]["web"]["hosts"]
        self.assertEqual(hosts[node]["albatross_loki"], {"az": "eu-west-1b", "host": "frontend",
                         "project": "team-example", "domain": "http://10.150.5.10:3100"})
        self.assertEqual(hosts[west]["albatross_loki"]["domain"], "http://10.150.6.10:3100")
        inventory["all"]["vars"]["loki_push_urls"] = [target]
        published = json.loads(sync.deployment_files(outputs, Path("ops"))["deployment.json"])["all"]
        self.assertNotIn("albatross_loki", published["children"]["web"]["hosts"][west])
        inventory["all"]["vars"]["loki_push_urls"] = ["http://198.51.100.42:3100/loki/api/v1/push"]
        with self.assertRaisesRegex(ValueError, "Loki endpoint"):
            sync.deployment_files(outputs, Path("ops"))
        operation = sync.deployment_files(outputs, Path("ops"), include_loki=False)
        published = json.loads(operation["deployment.json"])["all"]
        self.assertNotIn("loki_push_urls", published["vars"])
        self.assertNotIn("albatross_loki", published["children"]["web"]["hosts"][node])

    def test_single_az_b_monitor_receives_logs_from_every_node_az(self):
        # target-v2: 모니터링은 AZ B 한 대뿐이고, AZ A·C의 모든 노드가 그 Loki로 로그를 보낸다. az 라벨은 노드 자신의 AZ다.
        nodes = {f"{role}-{zone}": (f"i-00000{index}", f"ap-northeast-2{zone}", role)
                 for index, (role, zone) in enumerate((("db", "a"), ("db_standby", "c"), ("web", "a"),
                                                       ("web", "c"), ("api", "a"), ("api", "c")), 1)}
        witness, monitor = "i-000007", "i-000008"
        audited = {ident: {"address": f"10.40.10.{index}", "ssh_user": "ec2-user", "ssh_port": 22}
                   for index, ident in enumerate([*(ident for ident, _, _ in nodes.values()), witness, monitor], 1)}
        audited[monitor]["address"] = "10.40.32.10"
        children = {}
        for ident, _, role in nodes.values():
            children.setdefault(role, {"hosts": {}})["hosts"][ident] = {
                "albatross_node_id": ident, "ansible_host": audited[ident]["address"], "ansible_user": "ec2-user"}
        target = "http://10.40.32.10:3100/loki/api/v1/push"
        values = {
            "management_env": {"AWS_REGION": "ap-northeast-2", "MGMT_AWS_PROJECT": "lab"},
            "alb": {"name": "lab-edge", "dns_name": "lab.example.com", "protocol": "HTTP", "probe_paths": ["/healthz"]},
            "deployment_inventory": {"all": {"vars": {"db_hostname": "db-writer.lab.internal", "db_app_networks": []},
                                             "children": children}},
            "audit_nodes": audited,
            "instances": {name: {"id": ident, "role": role, "availability_zone": az}
                          for name, (ident, az, role) in nodes.items()},
            "target_architecture": {"db_writer_host": "db-writer.lab.internal", "etcd_witness_id": witness,
                                    "monitoring": {"b": {"id": monitor, "ip": "10.40.32.10"}},
                                    "loki_push_urls": [target]},
        }
        outputs = {key: {"value": value} for key, value in values.items()}
        published = json.loads(sync.deployment_files(outputs, Path("ops"))["deployment.json"])["all"]
        self.assertEqual(published["vars"]["loki_push_urls"], [target])
        hosts = {ident: host for group in published["children"].values() for ident, host in group["hosts"].items()}
        self.assertEqual(set(hosts), {ident for ident, _, _ in nodes.values()})
        for name, (ident, az, _) in nodes.items():
            self.assertEqual(hosts[ident]["albatross_loki"], {"az": az, "host": name, "project": "lab",
                                                              "domain": "http://10.40.32.10:3100"})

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
                                    "monitoring": {"a": {"id": monitoring, "ip": audited[monitoring]["address"]}},
                                    "loki_push_urls": [f"http://{audited[monitoring]['address']}:3100/loki/api/v1/push"]},
        }
        outputs = {key: {"value": item} for key, item in values.items()}
        files = sync.deployment_files(outputs, Path("ops"))
        self.assertEqual(set(json.loads(files["terraform-audit.json"])), set(audited))
        groups = json.loads(files["deployment.json"])["all"]["children"]
        self.assertEqual(set(groups), {"db", "db_standby", "web", "api"})
        self.assertEqual(groups["api"]["hosts"][api_a]["albatross_loki"]["az"], "ap-northeast-2a")
        # 모니터링이 한 대면 다른 AZ(c)의 노드도 그 Loki로 보낸다. az 라벨은 노드 자신의 AZ다.
        self.assertEqual(groups["api"]["hosts"][api_c]["albatross_loki"],
                         {"host": api_c, "az": "ap-northeast-2c", "project": "lab",
                          "domain": f"http://{audited[monitoring]['address']}:3100"})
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
