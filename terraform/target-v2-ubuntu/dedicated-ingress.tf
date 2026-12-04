# Albatross 추가 구성. 공개 ALB → 프라이빗 Fargate HAProxy → AZ A/C 서비스 EC2.
# Web·API를 따로 전환하며 AZ A의 EC2 자체가 내려가도 프록시는 계속 동작한다.
variable "enable_dedicated_ingress" {
  description = "켜면 공개 ALB가 두 가용 영역의 프라이빗 Fargate HAProxy를 거쳐 Web·API로 요청을 보냅니다."
  type        = bool
  default     = false
  validation {
    condition     = !var.enable_dedicated_ingress || (var.enable_az_priority && local.enable_nat)
    error_message = "Dedicated ingress requires AZ priority and private NAT egress for container pulls."
  }
}

variable "dedicated_ingress_stage" {
  description = "켜면 검증용 헤더가 있는 요청만 새 HAProxy를 거치고, 일반 요청은 기존 경로를 사용합니다."
  type        = bool
  default     = false
}

variable "ingress_desired_count" {
  description = "두 가용 영역에 배치할 Fargate HAProxy 태스크의 전체 수입니다. 2~4개로 지정합니다."
  type        = number
  default     = 2

  validation {
    condition     = contains([2, 3, 4], var.ingress_desired_count)
    error_message = "Set ingress_desired_count to 2, 3, or 4."
  }
}

locals {
  # 헤더로 검증하는 단계에서만 기존 직접 경로를 함께 유지한다.
  use_direct_targets = !var.enable_dedicated_ingress || var.dedicated_ingress_stage
  direct_services = {
    for role, config in local.app_services : role => config
    if local.use_direct_targets && !(local.target_enabled && role == "api")
  }
  edge_target_arns = {
    for role, group in(local.use_direct_targets ? aws_lb_target_group.app : aws_lb_target_group.ingress) : role => group.arn
  }

  ingress_roles = var.enable_dedicated_ingress ? {
    for role, config in local.app_services : role => merge(config, {
      listener        = role == "web" ? 8180 : 8181
      rule_priority   = role == "web" ? 2 : 1
      listener_paths  = role == "web" ? ["/*"] : local.api_paths
      primary_origins = local.app_origins[local.az_primary][role]
      standby_origins = local.app_origins[local.az_standby][role]
    })
  } : {}
  ingress_name = "${var.project}-ingress"

  # A가 기본 서버이고 C는 backup. HTTP 요청 재시도는 읽기 요청만 허용한다.
  ingress_haproxy = <<-HAPROXY
    global
        log stdout format raw local0

    defaults
        mode http
        log global
        option http-server-close
        timeout http-request 60s
        timeout connect 350ms
        timeout client 65s
        timeout server 65s
        timeout check 2s
        timeout tunnel 1h

    %{for role, route in local.ingress_roles~}
    frontend ${role}_ingress
        bind 0.0.0.0:${route.listener}
        # Check proxy liveness without replacing proxies during an origin outage.
        http-request return status 200 if { path -m str /__albatross_proxy_ready } { hdr(User-Agent) -m str ELB-HealthChecker/2.0 }
        default_backend ${role}_origins

    backend ${role}_origins
        acl safe_read method GET HEAD
        http-request disable-l7-retry unless safe_read
        retry-on conn-failure empty-response
        retries 3
        option redispatch 1
        option httpchk GET ${route.health_path}
        http-check expect status 200
        default-server check inter 500ms fastinter 250ms downinter 500ms rise 2 fall 1
    %{for index, address in route.primary_origins~}
        server primary_${index + 1} ${address}:${route.port} observe layer4 error-limit 1 on-error mark-down
    %{endfor~}
    %{for index, address in route.standby_origins~}
        server standby_${index + 1} ${address}:${route.port} backup
    %{endfor~}

    %{endfor~}
  HAPROXY

}

resource "aws_security_group" "ingress_proxy" {
  # 공개 ALB에서 요청을 받고 프라이빗 Web·API로 전달하는 HAProxy용 보안 그룹이다.
  count       = var.enable_dedicated_ingress ? 1 : 0
  name_prefix = "${local.ingress_name}-"
  description = "Private ALB proxy with scoped application access"
  vpc_id      = aws_vpc.project.id
  tags        = { Name = local.ingress_name }
}

resource "aws_vpc_security_group_egress_rule" "edge_to_ingress_proxy" {
  for_each = local.ingress_roles

  security_group_id            = aws_security_group.edge.id
  referenced_security_group_id = aws_security_group.ingress_proxy[0].id
  ip_protocol                  = "tcp"
  from_port                    = each.value.listener
  to_port                      = each.value.listener
}

resource "aws_vpc_security_group_ingress_rule" "ingress_proxy_from_edge" {
  for_each = local.ingress_roles

  security_group_id            = aws_security_group.ingress_proxy[0].id
  referenced_security_group_id = aws_security_group.edge.id
  ip_protocol                  = "tcp"
  from_port                    = each.value.listener
  to_port                      = each.value.listener
}

resource "aws_vpc_security_group_egress_rule" "ingress_proxy_to_origin" {
  for_each = local.ingress_roles

  security_group_id            = aws_security_group.ingress_proxy[0].id
  referenced_security_group_id = aws_security_group.service[each.key].id
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.port
}

resource "aws_vpc_security_group_ingress_rule" "origin_from_ingress_proxy" {
  for_each = local.ingress_roles

  security_group_id            = aws_security_group.service[each.key].id
  referenced_security_group_id = aws_security_group.ingress_proxy[0].id
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.port
}

resource "aws_vpc_security_group_egress_rule" "ingress_proxy_https" {
  count             = var.enable_dedicated_ingress ? 1 : 0
  security_group_id = aws_security_group.ingress_proxy[0].id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

resource "aws_cloudwatch_log_group" "ingress" {
  count             = var.enable_dedicated_ingress ? 1 : 0
  name              = "/ecs/${local.ingress_name}"
  retention_in_days = 14
}

resource "aws_iam_role" "ingress_execution" {
  count = var.enable_dedicated_ingress ? 1 : 0
  name  = "${local.ingress_name}-execution"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "ingress_logs" {
  count = var.enable_dedicated_ingress ? 1 : 0
  name  = "write-ingress-logs"
  role  = aws_iam_role.ingress_execution[0].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
      Resource = "${aws_cloudwatch_log_group.ingress[0].arn}:log-stream:*"
    }]
  })
}

resource "aws_ecs_cluster" "ingress" {
  count = var.enable_dedicated_ingress ? 1 : 0
  name  = local.ingress_name
}

resource "aws_ecs_task_definition" "ingress" {
  count                    = var.enable_dedicated_ingress ? 1 : 0
  family                   = local.ingress_name
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = 256
  memory                   = 512
  execution_role_arn       = aws_iam_role.ingress_execution[0].arn

  container_definitions = jsonencode([{
    name       = "haproxy"
    image      = "public.ecr.aws/docker/library/haproxy:2.8.31-alpine"
    essential  = true
    entryPoint = ["/bin/sh", "-ec"]
    command = [<<-ENTRY
      printf '%s' "$ALBATROSS_CONFIG" | base64 -d > /tmp/albatross-ingress.cfg
      haproxy -c -f /tmp/albatross-ingress.cfg
      exec haproxy -W -db -f /tmp/albatross-ingress.cfg
    ENTRY
    ]
    environment    = [{ name = "ALBATROSS_CONFIG", value = base64encode(local.ingress_haproxy) }]
    portMappings   = [for route in local.ingress_roles : { containerPort = route.listener, hostPort = route.listener, protocol = "tcp" }]
    mountPoints    = []
    volumesFrom    = []
    systemControls = []
    linuxParameters = {
      initProcessEnabled = true
      capabilities       = { add = [], drop = ["ALL"] }
    }
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.ingress[0].name
        "awslogs-region"        = var.aws_region
        "awslogs-stream-prefix" = "haproxy"
      }
    }
  }])

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_lb_target_group" "ingress" {
  for_each = local.ingress_roles

  name                 = "${var.project}-${each.key}-proxy"
  vpc_id               = aws_vpc.project.id
  protocol             = "HTTP"
  port                 = each.value.listener
  target_type          = "ip"
  deregistration_delay = 20

  health_check {
    path                = "/__albatross_proxy_ready"
    matcher             = "200"
    interval            = 5
    timeout             = 4
    healthy_threshold   = 2
    unhealthy_threshold = 2
  }
}

resource "aws_lb_listener_rule" "ingress" {
  for_each = local.ingress_roles

  listener_arn = aws_lb_listener.edge.arn
  priority     = each.value.rule_priority
  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.ingress[each.key].arn
  }
  condition {
    path_pattern { values = each.value.listener_paths }
  }
  dynamic "condition" {
    for_each = var.dedicated_ingress_stage ? [1] : []
    content {
      http_header {
        http_header_name = "X-Albatross-Ingress-Check"
        values           = ["proxy-stage"]
      }
    }
  }
}

resource "aws_ecs_service" "ingress" {
  count = var.enable_dedicated_ingress ? 1 : 0

  name                               = local.ingress_name
  cluster                            = aws_ecs_cluster.ingress[0].id
  task_definition                    = aws_ecs_task_definition.ingress[0].arn
  launch_type                        = "FARGATE"
  platform_version                   = "1.4.0"
  desired_count                      = var.ingress_desired_count
  availability_zone_rebalancing      = "ENABLED"
  deployment_minimum_healthy_percent = 100
  deployment_maximum_percent         = 200
  health_check_grace_period_seconds  = 60
  wait_for_steady_state              = true

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = [for key in [local.az_primary, local.az_standby] : aws_subnet.tier["${key}-app"].id]
    security_groups  = [aws_security_group.ingress_proxy[0].id]
    assign_public_ip = false
  }

  dynamic "load_balancer" {
    for_each = local.ingress_roles
    content {
      target_group_arn = aws_lb_target_group.ingress[load_balancer.key].arn
      container_name   = "haproxy"
      container_port   = load_balancer.value.listener
    }
  }

  depends_on = [
    # 태스크가 뜨기 전에 이미지 다운로드와 ALB 헬스체크가 모두 가능해야 한다.
    aws_route.private_egress,
    aws_route_table_association.tier,
    aws_lb_listener_rule.ingress,
    aws_iam_role_policy.ingress_logs,
    aws_vpc_security_group_egress_rule.edge_to_ingress_proxy,
    aws_vpc_security_group_ingress_rule.ingress_proxy_from_edge,
    aws_vpc_security_group_egress_rule.ingress_proxy_https,
    aws_vpc_security_group_egress_rule.ingress_proxy_to_origin,
    aws_vpc_security_group_ingress_rule.origin_from_ingress_proxy,
  ]
}
