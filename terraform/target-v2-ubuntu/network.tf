# VPC·서브넷·라우팅의 수업 예제는 terraform_test/test01/main.tf,
# 반복 배치 패턴은 test02_basic/foreach/main.tf 참고. NAT·Client VPN은 추가 구성.
resource "aws_vpc" "project" {
  cidr_block           = local.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = { Name = "${var.project}-vpc" }

  lifecycle {
    precondition {
      condition     = var.zones != null || length(local.app_zones) == 2
      error_message = "Team defaults require two available standard availability zones in aws_region."
    }

    precondition {
      condition     = !local.use_team_architecture || length(local.witness_zones) > 0
      error_message = "Team V2 defaults require a third available standard availability zone for the etcd witness."
    }

    precondition {
      condition = !local.use_team_architecture || (
        local.enable_nat && local.nat_availability_mode == "regional" && var.enable_ssm_management &&
        !var.enable_az_priority && !var.enable_dedicated_ingress
      )
      error_message = "Team V2 defaults require regional NAT and SSM management with the legacy AZ priority and dedicated ingress turned off."
    }

    precondition {
      condition = !local.use_team_architecture || (
        length([for node in values(local.instances) : node if node.role == "db_standby"]) == 1 &&
        alltrue(flatten([
          for standby in values(local.instances) : [
            for primary in values(local.instances) : standby.zone != primary.zone if primary.role == "db"
          ] if standby.role == "db_standby"
        ]))
      )
      error_message = "Team V2 defaults require a db_standby instance in the zone other than the db instance."
    }
  }
}

resource "aws_internet_gateway" "project" {
  vpc_id = aws_vpc.project.id
  tags   = { Name = "${var.project}-igw" }
}

locals {
  # AZ마다 ALB용 public, 서비스용 app, DB용 db를 같은 키 규칙으로 만든다.
  subnets = merge([
    for name, zone in local.zones : {
      "${name}-public" = { zone = zone.availability_zone, zone_key = name, cidr = zone.public_cidr, public = true }
      "${name}-app"    = { zone = zone.availability_zone, zone_key = name, cidr = zone.app_cidr, public = false }
      "${name}-db"     = { zone = zone.availability_zone, zone_key = name, cidr = zone.db_cidr, public = false }
    }
  ]...)
}

resource "aws_subnet" "tier" {
  for_each = local.subnets

  vpc_id                  = aws_vpc.project.id
  availability_zone       = each.value.zone
  cidr_block              = each.value.cidr
  map_public_ip_on_launch = false

  tags = { Name = "${var.project}-${each.key}" }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.project.id
  tags   = { Name = "${var.project}-public" }
}

resource "aws_route" "internet" {
  route_table_id         = aws_route_table.public.id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.project.id
}

resource "aws_route_table" "private" {
  for_each = local.zones
  vpc_id   = aws_vpc.project.id
  tags     = { Name = "${var.project}-${each.key}-private" }
}

resource "aws_route_table_association" "tier" {
  for_each = local.subnets

  subnet_id      = aws_subnet.tier[each.key].id
  route_table_id = each.value.public ? aws_route_table.public.id : aws_route_table.private[each.value.zone_key].id
}

resource "aws_eip" "nat" {
  for_each = local.enable_nat && local.nat_availability_mode == "zonal" ? local.zones : {}
  domain   = "vpc"
  tags     = { Name = "${var.project}-${each.key}-nat" }
}

resource "aws_nat_gateway" "zone" {
  for_each = aws_eip.nat

  subnet_id     = aws_subnet.tier["${each.key}-public"].id
  allocation_id = each.value.id
  tags          = { Name = "${var.project}-${each.key}-nat" }
  depends_on    = [aws_internet_gateway.project]
}

# Regional NAT는 VPC 단위이며 ALB용 서브넷을 차지하지 않는다.
resource "aws_nat_gateway" "regional" {
  count             = local.enable_nat && local.nat_availability_mode == "regional" ? 1 : 0
  vpc_id            = aws_vpc.project.id
  availability_mode = "regional"
  connectivity_type = "public"
  tags              = { Name = "${var.project}-regional-nat" }
  depends_on        = [aws_internet_gateway.project]
}

resource "aws_route" "private_egress" {
  for_each = local.enable_nat ? local.zones : {}

  route_table_id         = aws_route_table.private[each.key].id
  destination_cidr_block = "0.0.0.0/0"
  nat_gateway_id         = local.nat_availability_mode == "regional" ? aws_nat_gateway.regional[0].id : aws_nat_gateway.zone[each.key].id
}

resource "aws_security_group" "vpn" {
  # 관리 VM에서 Client VPN 터널을 통해 프라이빗 EC2에 접속할 때 쓰는 보안 그룹이다.
  count = var.client_vpn == null ? 0 : 1

  name_prefix = "${var.project}-vpn-"
  description = "Management access through the project Client VPN"
  vpc_id      = aws_vpc.project.id
  tags        = { Name = "${var.project}-vpn" }
}

# 외부 관리 접속은 TCP 443. AWS의 서브넷 연결·해제 완료까지 몇 분 걸린다.
resource "aws_ec2_client_vpn_endpoint" "project" {
  count = var.client_vpn == null ? 0 : 1

  client_cidr_block      = var.client_vpn.client_cidr_block
  server_certificate_arn = coalesce(var.client_vpn.server_certificate_arn, try(aws_acm_certificate.lab["vpn"].arn, null))
  vpc_id                 = aws_vpc.project.id
  security_group_ids     = [aws_security_group.vpn[0].id]
  split_tunnel           = true
  transport_protocol     = "tcp"
  vpn_port               = 443
  self_service_portal    = "disabled"

  authentication_options {
    type                       = "certificate-authentication"
    root_certificate_chain_arn = coalesce(var.client_vpn.root_certificate_chain_arn, try(aws_acm_certificate.lab["vpn"].arn, null))
  }

  connection_log_options {
    enabled = false
  }

  tags = { Name = "${var.project}-vpn" }
}

resource "aws_ec2_client_vpn_network_association" "zone" {
  for_each = var.client_vpn == null ? {} : local.zones

  client_vpn_endpoint_id = aws_ec2_client_vpn_endpoint.project[0].id
  subnet_id              = aws_subnet.tier["${each.key}-app"].id
}

resource "aws_ec2_client_vpn_authorization_rule" "project" {
  count = var.client_vpn == null ? 0 : 1

  client_vpn_endpoint_id = aws_ec2_client_vpn_endpoint.project[0].id
  target_network_cidr    = local.vpc_cidr
  authorize_all_groups   = true
  depends_on             = [aws_ec2_client_vpn_network_association.zone] # 서브넷 연결 후 VPC 접근을 허용한다.
}

# 실습 CA 인증서는 ACM에 올린다. 개인키는 상태 파일에 저장하지 않는다.
resource "aws_acm_certificate" "lab" {
  for_each = var.lab_certificate_directory == null ? toset([]) : toset(var.client_vpn == null ? ["alb"] : ["alb", "vpn"])

  certificate_body       = file("${path.root}/${var.lab_certificate_directory}/${each.key}.crt")
  certificate_chain      = file("${path.root}/${var.lab_certificate_directory}/${each.key}-ca.crt")
  private_key_wo         = file("${path.root}/${var.lab_certificate_directory}/${each.key}.key")
  private_key_wo_version = 1

  tags = { Name = "${var.project}-${each.key}-lab-certificate" }
}
