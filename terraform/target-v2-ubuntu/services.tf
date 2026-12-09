# 서비스 EC2와 공개 ALB. 수업 EC2 예제는 terraform_test/test01/main.tf,
# test01_ubuntu/main.tf, 보안 그룹과 SSH 키는 test02_basic/example/main.tf 참고.
locals {
  app_services = {
    web = { port = 80, health_path = "/healthz" }
    api = { port = 8000, health_path = "/api/v1/utils/db-readiness/" }
  }
  api_paths = ["/api", "/api/*"]
  app_origins = {
    for zone in keys(local.zones) : zone => {
      for role in keys(local.app_services) : role => [
        for name, node in local.instances : aws_instance.node[name].private_ip
        if node.zone == zone && node.role == role
      ]
    }
  }
  roles                       = toset(concat(keys(local.app_services), ["db"]))
  edge_certificate_configured = var.alb_certificate_arn != null || var.lab_certificate_directory != null || local.public_certificate_requested
  edge_certificate_arn        = var.alb_certificate_arn != null ? var.alb_certificate_arn : try(aws_acm_certificate_validation.public[0].certificate_arn, aws_acm_certificate.lab["alb"].arn, null)
  edge_protocol               = local.edge_certificate_configured ? "HTTPS" : "HTTP"
  edge_port                   = local.edge_certificate_configured ? 443 : 80
  # 집 밖에서는 VPN TCP 443, 터널 안에서는 SSH 22와 Telegraf 9273을 사용한다.
  vpn_rules = var.client_vpn == null ? {} : merge([
    for role in local.roles : {
      "${role}-ssh"     = { role = role, port = 22 }
      "${role}-metrics" = { role = role, port = 9273 }
    }
  ]...)
}

resource "aws_security_group" "edge" {
  # 허용된 클라이언트의 공개 ALB 접속과 ALB의 서비스 연결을 제어한다.
  name_prefix = "${var.project}-alb-"
  description = "Application Load Balancer frontend"
  vpc_id      = aws_vpc.project.id
  tags        = { Name = "${var.project}-alb" }
}

resource "aws_security_group" "service" {
  # 프라이빗 EC2의 Web·API·DB 역할마다 필요한 접속만 허용한다.
  for_each = local.roles

  name_prefix = "${var.project}-${each.key}-"
  description = "Private ${each.key} nodes"
  vpc_id      = aws_vpc.project.id
  tags        = { Name = "${var.project}-${each.key}" }
}

resource "aws_vpc_security_group_ingress_rule" "listener" {
  for_each = local.edge_ipv4_cidrs

  security_group_id = aws_security_group.edge.id
  cidr_ipv4         = each.value
  ip_protocol       = "tcp"
  from_port         = local.edge_port
  to_port           = local.edge_port
}

resource "aws_vpc_security_group_egress_rule" "edge_to_app" {
  for_each = local.direct_services

  security_group_id            = aws_security_group.edge.id
  referenced_security_group_id = aws_security_group.service[each.key].id
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.port
}

resource "aws_vpc_security_group_ingress_rule" "app_from_edge" {
  for_each = local.direct_services

  security_group_id            = aws_security_group.service[each.key].id
  referenced_security_group_id = aws_security_group.edge.id
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.port
}

# PostgreSQL 포트는 API 보안 그룹에서만 접근한다.
resource "aws_vpc_security_group_egress_rule" "api_to_db" {
  security_group_id            = aws_security_group.service["api"].id
  referenced_security_group_id = aws_security_group.service["db"].id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}

resource "aws_vpc_security_group_ingress_rule" "db_from_api" {
  security_group_id            = aws_security_group.service["db"].id
  referenced_security_group_id = aws_security_group.service["api"].id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}

resource "aws_vpc_security_group_egress_rule" "packages" {
  for_each = local.enable_nat ? local.roles : toset([])

  security_group_id = aws_security_group.service[each.key].id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

resource "aws_vpc_security_group_egress_rule" "vpn_to_node" {
  for_each = local.vpn_rules

  security_group_id            = aws_security_group.vpn[0].id
  referenced_security_group_id = aws_security_group.service[each.value.role].id
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.port
}

resource "aws_vpc_security_group_ingress_rule" "node_from_vpn" {
  for_each = local.vpn_rules

  security_group_id            = aws_security_group.service[each.value.role].id
  referenced_security_group_id = aws_security_group.vpn[0].id
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.port
}

resource "aws_key_pair" "management" {
  key_name_prefix = "${var.project}-mgmt-"
  public_key      = local.ssh_public_key
  tags            = { Name = "${var.project}-mgmt" }

  lifecycle {
    precondition {
      condition     = try(length(trimspace(local.ssh_public_key)) > 0, false)
      error_message = "Set ssh_public_key or install the management VM's team-terraform.pub public key."
    }
  }
}

# AMI와 계정은 스택별 입력으로 받고 서비스 EC2에는 공인 IP를 할당하지 않는다.
resource "aws_instance" "node" {
  for_each = local.instances

  ami                         = each.value.ami_id
  user_data_base64            = local.workload_user_data[each.key]
  instance_type               = each.value.instance_type
  key_name                    = aws_key_pair.management.key_name
  associate_public_ip_address = false
  private_ip                  = each.value.role == "db" ? var.db_primary_private_ip : null
  iam_instance_profile        = try(aws_iam_instance_profile.database[each.value.role == "db_standby" ? "db" : each.value.role].name, aws_iam_instance_profile.ssm_workload[0].name, null)

  subnet_id              = aws_subnet.tier["${each.value.zone}-${contains(keys(local.app_services), each.value.role) ? "app" : "db"}"].id
  vpc_security_group_ids = [aws_security_group.service[contains(["db_restore", "db_standby"], each.value.role) ? "db" : each.value.role].id]

  metadata_options {
    http_tokens = "required"
  }

  depends_on = [
    aws_iam_role_policy_attachment.ssm_database,
    aws_route.private_egress, aws_route_table_association.tier,
    aws_vpc_security_group_egress_rule.packages,
    aws_vpc_security_group_egress_rule.flow, aws_vpc_security_group_ingress_rule.flow,
  ]

  lifecycle {
    # cloud-init is first-boot only. Keep existing service hosts running on upgrades.
    ignore_changes = [user_data, user_data_base64]

    precondition {
      condition     = length(local.workload_user_data[each.key]) <= 21800
      error_message = "Telegraf cloud-init exceeds the EC2 user data limit."
    }
  }

  root_block_device {
    encrypted   = true
    volume_type = "gp3"
  }

  tags = {
    Name = each.key
    Role = each.value.role
  }
}

# 퍼블릭 서브넷의 ALB만 외부 요청을 받고 Web/API 대상 그룹으로 나눈다.
resource "aws_lb" "edge" {
  name               = "${var.project}-alb"
  internal           = false
  load_balancer_type = "application"
  subnets            = [for zone in keys(local.zones) : aws_subnet.tier["${zone}-public"].id]
  security_groups    = [aws_security_group.edge.id]
  depends_on         = [aws_route.internet, aws_route_table_association.tier]
}

resource "aws_lb_target_group" "app" {
  for_each = local.direct_services

  name                 = "${var.project}-${each.key}"
  vpc_id               = aws_vpc.project.id
  protocol             = "HTTP"
  port                 = each.value.port
  target_type          = "instance"
  deregistration_delay = 15

  health_check {
    path                = each.value.health_path
    matcher             = "200"
    interval            = local.use_az_priority ? 5 : 10
    timeout             = local.use_az_priority ? 4 : 5
    healthy_threshold   = 2
    unhealthy_threshold = 2
  }
}

resource "aws_lb_target_group_attachment" "node" {
  for_each = {
    for name, node in local.instances : name => node
    if contains(keys(local.direct_services), node.role) && (
      !local.use_az_priority || var.az_priority_migration || node.zone == local.az_primary
    ) && (!contains(keys(local.priority_proxies), name) || var.priority_proxy_migration)
  }

  target_group_arn = aws_lb_target_group.app[each.value.role].arn
  target_id        = aws_instance.node[each.key].id
  port             = local.app_services[each.value.role].port
}

resource "aws_lb_listener" "edge" {
  load_balancer_arn = aws_lb.edge.arn
  protocol          = local.edge_protocol
  port              = local.edge_port
  certificate_arn   = local.edge_certificate_arn
  ssl_policy        = local.edge_certificate_configured ? "ELBSecurityPolicy-TLS13-1-2-2021-06" : null

  default_action {
    type             = "forward"
    target_group_arn = local.edge_target_arns["web"]
  }
}

resource "aws_lb_listener_rule" "api" {
  # 기존 스택의 aws_lb_listener_rule.api[0] 주소를 유지한다.
  count = 1

  listener_arn = aws_lb_listener.edge.arn
  priority     = 10

  condition {
    path_pattern {
      values = local.api_paths
    }
  }

  action {
    type             = "forward"
    target_group_arn = local.edge_target_arns["api"]
  }
}
