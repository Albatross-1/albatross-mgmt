from unittest import TestCase
from unittest.mock import patch

from app.terraform_topology import topology_from_state


def resource(kind, *items, mode="managed"):
    return {"mode": mode, "type": kind, "instances": [{"attributes": item} for item in items]}


class TerraformTopologyTests(TestCase):
    def test_exposes_current_managed_ids_and_subnet_associations_only(self):
        state = {"outputs": {"secret": {"value": "sensitive"}}, "resources": [
            resource("aws_vpc", {"id": "vpc-001", "tags": {"secret": "sensitive"}}),
            resource("aws_subnet", {"id": "subnet-001"}, {"id": "subnet-002"}),
            resource("aws_route_table", {"id": "rtb-001"}),
            resource("aws_route_table_association", {"subnet_id": "subnet-001", "route_table_id": "rtb-001"},
                     {"subnet_id": "subnet-002", "route_table_id": "rtb-001"}),
            resource("aws_vpc", {"id": "vpc-002"}, mode="data"),
            resource("aws_instance", {"id": "i-001"}),
            {"mode": "managed", "type": "aws_instance",
             "instances": [{"deposed": "previous", "attributes": {"id": "i-002"}}]},
            resource("local_file", {"id": "sensitive-file", "content": "sensitive"}),
        ]}
        topology = topology_from_state("amazon", "revision", state)
        self.assertEqual(topology.source, "terraform-state")
        self.assertEqual(topology.revision, "revision")
        self.assertEqual({item.aws_id for item in topology.resources},
                         {"vpc-001", "subnet-001", "subnet-002", "rtb-001", "i-001"})
        self.assertEqual([(link.from_key, link.to_key, link.kind) for link in topology.links],
                         [("subnet-001", "rtb-001", "subnet_route_table"), ("subnet-002", "rtb-001", "subnet_route_table")])
        self.assertNotIn("sensitive", topology.model_dump_json())

    def test_db_writer_nlb_does_not_hide_the_alb_or_its_target_groups(self):
        prefix = "arn:aws:elasticloadbalancing:ap-northeast-2:111111111111:"
        public_alb = prefix + "loadbalancer/app/web/1234"
        db_writer = prefix + "loadbalancer/net/db-writer/5678"
        web_group = prefix + "targetgroup/web/1234"
        db_group = prefix + "targetgroup/db-writer/5678"
        state = {"resources": [
            resource("aws_vpc", {"id": "vpc-001"}),
            resource("aws_lb", {"id": public_alb}, {"id": db_writer}),
            resource("aws_lb_target_group", {"id": web_group, "protocol": "HTTP"},
                     {"id": db_group, "protocol": "TCP"}),
            resource("aws_instance", {"id": "i-001"}, {"id": "i-002"}),
            resource("aws_lb_target_group_attachment",
                     {"target_group_arn": web_group, "target_id": "i-001"},
                     {"target_group_arn": web_group, "target_id": "i-003"},
                     {"target_group_arn": db_group, "target_id": "i-002"}),
            {"mode": "managed", "type": "aws_lb_target_group_attachment", "instances": [
                {"deposed": "previous", "attributes": {"target_group_arn": web_group, "target_id": "i-002"}},
            ]},
        ]}

        topology = topology_from_state("amazon", "revision", state)

        self.assertEqual({item.aws_id for item in topology.resources},
                         {"vpc-001", public_alb, web_group, "i-001", "i-002"})
        self.assertEqual([(link.kind, link.from_key, link.to_key) for link in topology.links],
                         [("alb_target_registration", web_group, "i-001")])

    def test_malformed_resource_ids_fail_closed(self):
        with self.assertRaises(ValueError):
            topology_from_state("ubuntu", "revision", {"resources": [resource("aws_subnet", {"id": "not-an-id"})]})


class NginxAccessTests(TestCase):
    def setUp(self):
        arn = "arn:aws:elasticloadbalancing:ap-northeast-2:111111111111:"
        self.edge = arn + "loadbalancer/app/shared/1111"
        self.web = arn + "targetgroup/frontend/2222"
        self.api = arn + "targetgroup/backend/3333"
        self.url = "https://example.test"
        self.nodes = resource("aws_instance", {"id": "i-11111111"}, {"id": "i-22222222"})
        self.alias = {"type": "A", "fqdn": "example.test.", "alias": [{"name": "entry.elb.amazonaws.com."}]}
        self.listener = {"load_balancer_arn": self.edge, "protocol": "HTTPS", "port": 443,
                         "certificate_arn": "arn:aws:acm:ap-northeast-2:111111111111:certificate/test",
                         "default_action": [{"type": "forward", "target_group_arn": self.web}]}
        self.state = {
            "outputs": {"public_url": {"value": self.url}, "alb": {"value": {"target_groups": {"web": self.web}}}},
            "resources": [
                self.nodes, resource("aws_route53_record", self.alias),
                resource("aws_lb", {"id": self.edge, "vpc_id": "vpc-01234567", "internal": False,
                                    "load_balancer_type": "application", "dns_name": "entry.elb.amazonaws.com"}),
                resource("aws_lb_listener", self.listener),
                resource("aws_lb_target_group", {"id": self.web}, {"id": self.api}),
                resource("aws_lb_target_group_attachment",
                         {"target_group_arn": self.web, "target_id": "i-11111111"},
                         {"target_group_arn": self.api, "target_id": "i-22222222"}),
            ],
        }

    def test_only_the_registered_web_target_gets_the_public_tls_origin(self):
        access = topology_from_state("example", "rev", self.state).nginx_access
        self.assertEqual(set(access), {"i-11111111"})
        self.assertEqual(access["i-11111111"].model_dump(), {
            "url": self.url, "edge_arn": self.edge, "group_arn": self.web, "vpc_id": "vpc-01234567",
        })

    def test_registered_target_must_still_belong_to_a_managed_http_group(self):
        group = next(r for r in self.state["resources"] if r["type"] == "aws_lb_target_group")
        group["instances"][0]["attributes"]["protocol"] = "TCP"
        self.assertFalse(topology_from_state("example", "rev", self.state).nginx_access)

    def test_missing_tls_or_mismatched_target_and_dns_do_not_affect_progress(self):
        for item, key, value in [
            (self.listener, "port", 80), (self.listener, "certificate_arn", None),
            (self.listener, "default_action", [{"type": "forward", "target_group_arn": self.api}]),
            (self.alias, "fqdn", "unrelated.test"), (self.alias, "alias", [None]),
            (self.state["outputs"]["public_url"], "sensitive", True),
        ]:
            with self.subTest(key=key), patch.dict(item, {key: value}):
                topology = topology_from_state("example", "rev", self.state)
                self.assertFalse(topology.nginx_access)
                self.assertEqual(len(topology.resources), 5)

    def test_folder_links_are_explicit_per_live_state_instance_and_never_include_secrets(self):
        self.nodes["instances"].append({"deposed": "previous", "attributes": {"id": "i-44444444"}})
        addresses = {"i-11111111": self.url, "i-22222222": "https://second.example.test/",
                     "i-33333333": "https://other.test", "i-44444444": "https://old.test"}
        state = {"resources": [self.nodes], "outputs": {"nginx_https_urls": {"value": addresses},
                                                        "unrelated": {"value": "do-not-expose"}}}
        topology = topology_from_state("folder", "r", state, terraform_only=True)
        self.assertEqual({i: v.url for i, v in topology.nginx_access.items()},
                         {"i-11111111": self.url, "i-22222222": "https://second.example.test"})
        self.assertNotIn("do-not-expose", topology.model_dump_json())
        self.assertFalse(topology_from_state("normal", "r", state).nginx_access)
        state["outputs"]["nginx_https_urls"]["sensitive"] = True
        self.assertFalse(topology_from_state("folder", "r", state, terraform_only=True).nginx_access)

    def test_single_server_url_never_fans_out_to_another_instance(self):
        output = {"value": self.url}
        state = {"resources": [self.nodes], "outputs": {"public_url": output}}

        def links():
            return topology_from_state("folder", "r", state, terraform_only=True).nginx_access

        self.assertFalse(links())
        self.nodes["instances"].pop()
        self.assertEqual(links()["i-11111111"].url, self.url)
        for url in ("https://xn--0.example.test", "http://example.test", "https://127.0.0.1", "https://albatross.lab", "https://a.localhost",
                    "https://example.test:9443", "https://user@example.test", "https://example.test/?secret=1",
                    "https://example.test/path", "https://example.test\\@other.test", "javascript:alert(1)", None):
            with self.subTest(url=url):
                output["value"] = url
                self.assertFalse(links())
