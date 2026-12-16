resource "aws_subnet" "monitoring" {
  for_each                = local.monitoring
  vpc_id                  = aws_vpc.project.id
  availability_zone       = local.target_enabled ? local.witness_zone : local.zones[each.key].availability_zone
  cidr_block              = each.value
  map_public_ip_on_launch = false
  tags                    = { Name = "${var.project}-monitoring-${each.key}" }
}

resource "aws_route_table_association" "monitoring" {
  for_each       = local.monitoring
  subnet_id      = aws_subnet.monitoring[each.key].id
  route_table_id = local.target_enabled ? aws_route_table.witness[0].id : aws_route_table.private[each.key].id
}

variable "monitoring_cidrs" {
  description = "AZ 키별 모니터링 프라이빗 서브넷 CIDR. HA에서는 witness AZ 키 하나를 사용하며, 빈 맵으로 모니터링 서버 생성을 끕니다."
  type        = map(string)
  default     = null

  validation {
    condition = var.monitoring_cidrs == null ? true : (
      length(var.monitoring_cidrs) == 0 || (
        (toset(keys(var.monitoring_cidrs)) == toset(keys(local.zones)) ||
        (local.target_enabled && keys(var.monitoring_cidrs) == tolist([local.monitoring_zone]))) &&
        alltrue([for cidr in values(var.monitoring_cidrs) : can(cidrhost(cidr, 10))])
      )
    )
    error_message = "Use the witness AZ key for HA, service AZ keys for legacy inputs, or an empty map to disable monitoring."
  }
}

resource "aws_security_group" "monitoring" {
  count       = length(local.monitoring) == 0 ? 0 : 1
  name_prefix = "${var.project}-monitoring-"
  description = "Private monitoring EC2"
  vpc_id      = aws_vpc.project.id
  tags        = { Name = "${var.project}-monitoring" }
}

locals {
  monitoring_group_ids = length(local.monitoring) == 0 ? {} : merge(
    { for role, group in aws_security_group.service : role => group.id },
    { monitoring = aws_security_group.monitoring[0].id },
  )
  monitoring_flows = length(local.monitoring) == 0 ? {} : merge(
    { for role in local.roles : "metrics-${role}" => { from = "monitoring", to = role, port = 9273, protocol = "tcp" } },
    { for role in local.roles : "logs-${role}" => { from = role, to = "monitoring", port = 3100, protocol = "tcp" } },
    {
      prometheus   = { from = "monitoring", to = "monitoring", port = 9090, protocol = "tcp" }
      alertmanager = { from = "monitoring", to = "monitoring", port = 9093, protocol = "tcp" }
      host_metrics = { from = "monitoring", to = "monitoring", port = 9273, protocol = "tcp" }
    },
    local.target_enabled ? {} : {
      cluster_tcp = { from = "monitoring", to = "monitoring", port = 9094, protocol = "tcp" }
      cluster_udp = { from = "monitoring", to = "monitoring", port = 9094, protocol = "udp" }
    },
  )
}

resource "aws_vpc_security_group_ingress_rule" "monitoring_flow" {
  for_each                     = local.monitoring_flows
  security_group_id            = local.monitoring_group_ids[each.value.to]
  referenced_security_group_id = local.monitoring_group_ids[each.value.from]
  from_port                    = each.value.port
  to_port                      = each.value.port
  ip_protocol                  = each.value.protocol
}

resource "aws_vpc_security_group_egress_rule" "monitoring_flow" {
  for_each                     = local.monitoring_flows
  security_group_id            = local.monitoring_group_ids[each.value.from]
  referenced_security_group_id = local.monitoring_group_ids[each.value.to]
  from_port                    = each.value.port
  to_port                      = each.value.port
  ip_protocol                  = each.value.protocol
}

resource "aws_vpc_security_group_egress_rule" "monitoring_https" {
  count             = length(local.monitoring) == 0 ? 0 : 1
  security_group_id = aws_security_group.monitoring[0].id
  cidr_ipv4         = "0.0.0.0/0"
  from_port         = 443
  to_port           = 443
  ip_protocol       = "tcp"
}
