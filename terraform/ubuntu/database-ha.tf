variable "enable_database_ha" {
  description = "Regional NAT와 SSM을 쓰는 Ubuntu에서 PostgreSQL 이중화를 켭니다. 기존 단일 DB를 계속 사용하려면 false를 지정하세요."
  type        = bool
  default     = null
}

data "aws_availability_zones" "witness" {
  count = local.target_enabled && var.zones != null ? 1 : 0
  state = "available"

  filter {
    name   = "zone-type"
    values = ["availability-zone"]
  }
}

locals {
  target_enabled = coalesce(var.enable_database_ha, local.enable_nat && local.nat_availability_mode == "regional" && var.enable_ssm_management)
  target_count   = local.target_enabled ? 1 : 0
  witness_zone = try(sort(tolist(setsubtract(
    toset(var.zones == null ? local.available_zones : try(data.aws_availability_zones.witness[0].names, [])),
    toset([for zone in values(local.zones) : zone.availability_zone]),
  )))[0], null)

  db_data_nodes = {
    for name, node in local.instances : name => node
    if local.target_enabled && contains(["db", "db_standby"], node.role)
  }

  database_group_ids = !local.target_enabled ? {} : {
    api    = aws_security_group.service["api"].id
    db     = aws_security_group.service["db"].id
    db-nlb = aws_security_group.target["db-nlb"].id
    etcd   = aws_security_group.target["etcd"].id
  }

  database_flows = !local.target_enabled ? {} : {
    api-to-writer      = { from = "api", to = "db-nlb", port = 5432, end = 5432 }
    writer-to-postgres = { from = "db-nlb", to = "db", port = 5432, end = 5432 }
    writer-to-patroni  = { from = "db-nlb", to = "db", port = 8008, end = 8008 }
    db-replication     = { from = "db", to = "db", port = 5432, end = 5432 }
    db-patroni         = { from = "db", to = "db", port = 8008, end = 8008 }
    db-to-db-etcd      = { from = "db", to = "db", port = 2379, end = 2380 }
    db-to-witness-etcd = { from = "db", to = "etcd", port = 2379, end = 2380 }
    witness-to-db-etcd = { from = "etcd", to = "db", port = 2379, end = 2380 }
  }
}

resource "aws_security_group" "target" {
  for_each = local.target_enabled ? toset(["db-nlb", "etcd"]) : toset([])

  name_prefix = "${var.project}-${each.key}-"
  description = "PostgreSQL HA ${each.key}"
  vpc_id      = aws_vpc.project.id
  tags        = { Name = "${var.project}-${each.key}" }
}

resource "aws_vpc_security_group_egress_rule" "database_flow" {
  for_each                     = local.database_flows
  security_group_id            = local.database_group_ids[each.value.from]
  referenced_security_group_id = local.database_group_ids[each.value.to]
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.end
}

resource "aws_vpc_security_group_ingress_rule" "database_flow" {
  for_each                     = local.database_flows
  security_group_id            = local.database_group_ids[each.value.to]
  referenced_security_group_id = local.database_group_ids[each.value.from]
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.end
}

resource "aws_vpc_security_group_egress_rule" "witness_https" {
  count             = local.target_count
  security_group_id = aws_security_group.target["etcd"].id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}
