# [API 경로] Web(Nginx) → Internal ALB → Fargate HAProxy(A·C) → API EC2(A·C 모두 상시 처리)
locals {
  proxy_name = "${var.project}-api-proxy"
  api_nodes  = { for name, node in local.instances : name => node if local.target_enabled && node.role == "api" }

  proxy_config = <<-HAPROXY
    global
        log stdout format raw local0

    defaults
        mode http
        log global
        option http-server-close
        timeout connect 1s
        timeout client 65s
        timeout server 65s
        timeout check 2s

    frontend api_in
        bind 0.0.0.0:8181
        # 프록시 자체의 생존 확인(ALB용). API가 모두 죽어도 프록시는 교체하지 않습니다.
        monitor-uri /__albatross_proxy_ready
        default_backend api_servers

    backend api_servers
        balance roundrobin
        # 중복 저장을 막기 위해 읽기 요청만 재시도합니다.
        acl safe_read method GET HEAD
        http-request disable-l7-retry unless safe_read
        retry-on conn-failure empty-response
        retries 2
        option redispatch 1
        option httpchk GET ${local.app_services.api.health_path}
        http-check expect status 200
        default-server check inter 2s fall 2 rise 2
    %{for name, node in local.api_nodes~}
        server ${name} ${aws_instance.node[name].private_ip}:8000
    %{endfor~}
  HAPROXY
}

resource "aws_lb" "internal_api" {
  count              = local.target_count
  name               = "${var.project}-int"
  internal           = true
  load_balancer_type = "application"
  subnets            = [for key in keys(local.zones) : aws_subnet.tier["${key}-app"].id]
  security_groups    = [aws_security_group.target["internal-alb"].id]
}

resource "aws_lb_target_group" "api_proxy" {
  count                = local.target_count
  name                 = "${var.project}-apiproxy"
  vpc_id               = aws_vpc.project.id
  protocol             = "HTTP"
  port                 = 8181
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

resource "aws_lb_listener" "internal_api" {
  count             = local.target_count
  load_balancer_arn = aws_lb.internal_api[0].arn
  protocol          = "HTTP"
  port              = 80

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.api_proxy[0].arn
  }
}

resource "aws_cloudwatch_log_group" "api_proxy" {
  count             = local.target_count
  name              = "/ecs/${local.proxy_name}"
  retention_in_days = 14
}

resource "aws_iam_role" "api_proxy" {
  count = local.target_count
  name  = "${local.proxy_name}-exec"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "ecs-tasks.amazonaws.com" } }]
  })
}

resource "aws_iam_role_policy" "api_proxy_logs" {
  count = local.target_count
  name  = "write-proxy-logs"
  role  = aws_iam_role.api_proxy[0].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
      Resource = "${aws_cloudwatch_log_group.api_proxy[0].arn}:log-stream:*"
    }]
  })
}

resource "aws_ecs_cluster" "api_proxy" {
  count = local.target_count
  name  = local.proxy_name
}

resource "aws_ecs_task_definition" "api_proxy" {
  count                    = local.target_count
  family                   = local.proxy_name
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = 256
  memory                   = 512
  execution_role_arn       = aws_iam_role.api_proxy[0].arn

  container_definitions = jsonencode([{
    name       = "haproxy"
    image      = "public.ecr.aws/docker/library/haproxy:2.8.31-alpine"
    essential  = true
    entryPoint = ["/bin/sh", "-ec"]
    command = [<<-ENTRY
      printf '%s' "$ALBATROSS_CONFIG" | base64 -d > /tmp/haproxy.cfg
      haproxy -c -f /tmp/haproxy.cfg
      exec haproxy -W -db -f /tmp/haproxy.cfg
    ENTRY
    ]
    environment  = [{ name = "ALBATROSS_CONFIG", value = base64encode(local.proxy_config) }]
    portMappings = [{ containerPort = 8181, hostPort = 8181, protocol = "tcp" }]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.api_proxy[0].name
        "awslogs-region"        = var.aws_region
        "awslogs-stream-prefix" = "haproxy"
      }
    }
  }])

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_ecs_service" "api_proxy" {
  count                              = local.target_count
  name                               = local.proxy_name
  cluster                            = aws_ecs_cluster.api_proxy[0].id
  task_definition                    = aws_ecs_task_definition.api_proxy[0].arn
  launch_type                        = "FARGATE"
  desired_count                      = local.target_architecture.proxy_count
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
    subnets          = [for key in keys(local.zones) : aws_subnet.tier["${key}-app"].id]
    security_groups  = [aws_security_group.target["api-proxy"].id]
    assign_public_ip = false
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.api_proxy[0].arn
    container_name   = "haproxy"
    container_port   = 8181
  }

  depends_on = [
    aws_route.private_egress,
    aws_route_table_association.tier,
    aws_lb_listener.internal_api,
    aws_iam_role_policy.api_proxy_logs,
    aws_vpc_security_group_egress_rule.flow,
    aws_vpc_security_group_ingress_rule.flow,
    aws_vpc_security_group_egress_rule.target_https,
  ]
}
