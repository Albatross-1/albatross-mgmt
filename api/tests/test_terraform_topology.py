from unittest import TestCase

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
