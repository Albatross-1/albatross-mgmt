# Albatross 추가 구성. EC2 대상 그룹을 직접 연결하는 모드의 구형 AZ 전환.
# Fargate가 공개 트래픽을 담당하면 Lambda·대기 그룹·EC2 보조 프록시는 만들지 않는다.
variable "enable_az_priority" {
  description = "Web과 API는 각각 AZ A를 우선 사용하고, 해당 서비스에 장애가 나면 AZ C로 전환합니다."
  type        = bool
  default     = false

  validation {
    condition = !var.enable_az_priority || (
      length([for zone in values(local.zones) : zone if endswith(zone.availability_zone, "a")]) == 1 &&
      length([for zone in values(local.zones) : zone if endswith(zone.availability_zone, "c")]) == 1
    )
    error_message = "AZ priority requires the region's A and C availability zones."
  }
}

variable "az_priority_migration" {
  description = "AZ 우선 라우팅으로 전환하는 동안 새 대기 대상의 상태를 확인할 수 있도록 기존 ALB 대상 등록을 유지합니다."
  type        = bool
  default     = false
}

locals {
  az_primary         = one([for key, zone in local.zones : key if endswith(zone.availability_zone, "a")])
  az_standby         = one([for key, zone in local.zones : key if endswith(zone.availability_zone, "c")])
  use_az_priority    = var.enable_az_priority && local.use_direct_targets
  az_priority_routes = local.use_az_priority ? local.app_services : {}
  az_controller_name = "${var.project}-az-priority"
}

resource "aws_lb_target_group" "standby" {
  for_each = local.az_priority_routes

  name                 = "${var.project}-${each.key}-c"
  vpc_id               = aws_vpc.project.id
  protocol             = "HTTP"
  port                 = each.value.port
  target_type          = "instance"
  deregistration_delay = 15

  health_check {
    path                = each.value.health_path
    matcher             = "200"
    interval            = 5
    timeout             = 4
    healthy_threshold   = 2
    unhealthy_threshold = 2
  }
}

resource "aws_lb_target_group_attachment" "standby" {
  for_each = {
    for name, node in local.instances : name => node
    if local.use_az_priority && node.zone == local.az_standby && contains(keys(local.app_services), node.role)
  }

  target_group_arn = aws_lb_target_group.standby[each.value.role].arn
  target_id        = aws_instance.node[each.key].id
  port             = local.app_services[each.value.role].port
}

resource "aws_lb_listener_rule" "az_priority" {
  for_each = local.az_priority_routes

  listener_arn = aws_lb_listener.edge.arn
  priority     = each.key == "api" ? 5 : 20

  condition {
    path_pattern {
      values = each.key == "api" ? local.api_paths : ["/*"]
    }
  }

  action {
    type = "forward"
    forward {
      target_group {
        arn    = aws_lb_target_group.app[each.key].arn
        weight = 100
      }
      target_group {
        arn    = aws_lb_target_group.standby[each.key].arn
        weight = 0
      }
    }
  }

  lifecycle {
    # 이후 가중치는 헬스체크 Lambda가 관리한다.
    ignore_changes = [action]
  }
}

data "archive_file" "az_priority" {
  count = local.use_az_priority ? 1 : 0

  type        = "zip"
  output_path = "${path.root}/.terraform/az-priority.zip"
  source {
    content  = file("${path.module}/az_priority.py")
    filename = "az_priority.py"
  }
}

resource "aws_cloudwatch_log_group" "az_priority" {
  count = local.use_az_priority ? 1 : 0

  name              = "/aws/lambda/${local.az_controller_name}"
  retention_in_days = 14
}

resource "aws_iam_role" "az_priority" {
  count = local.use_az_priority ? 1 : 0

  name = local.az_controller_name
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "az_priority" {
  count = local.use_az_priority ? 1 : 0

  name = "observe-health-and-update-project-rules"
  role = aws_iam_role.az_priority[0].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["elasticloadbalancing:DescribeTargetHealth", "elasticloadbalancing:DescribeRules"]
        Resource = "*"
      },
      {
        Effect   = "Allow"
        Action   = "elasticloadbalancing:ModifyRule"
        Resource = [for rule in aws_lb_listener_rule.az_priority : rule.arn]
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.az_priority[0].arn}:log-stream:*"
      }
    ]
  })
}

resource "aws_lambda_function" "az_priority" {
  count = local.use_az_priority ? 1 : 0

  function_name                  = local.az_controller_name
  role                           = aws_iam_role.az_priority[0].arn
  runtime                        = "python3.12"
  handler                        = "az_priority.handler"
  filename                       = data.archive_file.az_priority[0].output_path
  source_code_hash               = data.archive_file.az_priority[0].output_base64sha256
  timeout                        = 70
  reserved_concurrent_executions = 1

  environment {
    variables = {
      ROUTES = jsonencode({
        for role, rule in aws_lb_listener_rule.az_priority : role => {
          rule    = rule.arn
          primary = aws_lb_target_group.app[role].arn
          standby = aws_lb_target_group.standby[role].arn
        }
      })
    }
  }

  depends_on = [aws_iam_role_policy.az_priority]
}

resource "aws_lambda_function_event_invoke_config" "az_priority" {
  count = local.use_az_priority ? 1 : 0

  function_name                = aws_lambda_function.az_priority[0].function_name
  maximum_event_age_in_seconds = 60
  maximum_retry_attempts       = 0
}

resource "aws_cloudwatch_event_rule" "az_priority" {
  count = local.use_az_priority ? 1 : 0

  name                = local.az_controller_name
  schedule_expression = "rate(1 minute)"
  state               = "ENABLED"
}

resource "aws_lambda_permission" "az_priority" {
  count = local.use_az_priority ? 1 : 0

  statement_id  = "AllowProjectHealthSchedule"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.az_priority[0].function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.az_priority[0].arn
}

resource "aws_cloudwatch_event_target" "az_priority" {
  count = local.use_az_priority ? 1 : 0

  rule = aws_cloudwatch_event_rule.az_priority[0].name
  arn  = aws_lambda_function.az_priority[0].arn

  retry_policy {
    maximum_event_age_in_seconds = 60
    maximum_retry_attempts       = 0
  }

  depends_on = [aws_lambda_permission.az_priority]
}

# AZ A EC2 위의 보조 HAProxy. 기존 직접 경로를 보존하는 단계에서만 사용한다.
variable "enable_priority_proxy" {
  description = "ALB 전환 규칙이 반영되기 전까지 AZ A의 프라이빗 HAProxy가 새 연결을 AZ C로 다시 시도합니다."
  type        = bool
  default     = false

  validation {
    condition     = !var.enable_priority_proxy || var.enable_az_priority
    error_message = "The priority proxy requires AZ priority routing."
  }
}

variable "priority_proxy_migration" {
  description = "보조 HAProxy의 상태를 확인할 수 있도록 전환 중에는 AZ A EC2의 기존 ALB 대상 등록을 유지합니다."
  type        = bool
  default     = false
}

locals {
  use_priority_proxy  = var.enable_priority_proxy && local.use_az_priority
  priority_proxy_port = 8180
  priority_proxies = {
    for name, node in local.instances : name => node
    if local.use_priority_proxy && node.zone == local.az_primary && contains(keys(local.app_services), node.role)
  }
  priority_proxy_roles = local.use_priority_proxy ? local.app_services : {}
}

resource "aws_vpc_security_group_egress_rule" "edge_to_priority_proxy" {
  for_each = local.priority_proxy_roles

  security_group_id            = aws_security_group.edge.id
  referenced_security_group_id = aws_security_group.service[each.key].id
  ip_protocol                  = "tcp"
  from_port                    = local.priority_proxy_port
  to_port                      = local.priority_proxy_port
}

resource "aws_vpc_security_group_ingress_rule" "priority_proxy_from_edge" {
  for_each = local.priority_proxy_roles

  security_group_id            = aws_security_group.service[each.key].id
  referenced_security_group_id = aws_security_group.edge.id
  ip_protocol                  = "tcp"
  from_port                    = local.priority_proxy_port
  to_port                      = local.priority_proxy_port
}

resource "aws_vpc_security_group_egress_rule" "priority_proxy_to_origin" {
  for_each = local.priority_proxy_roles

  security_group_id            = aws_security_group.service[each.key].id
  referenced_security_group_id = aws_security_group.service[each.key].id
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.port
}

resource "aws_vpc_security_group_ingress_rule" "origin_from_priority_proxy" {
  for_each = local.priority_proxy_roles

  security_group_id            = aws_security_group.service[each.key].id
  referenced_security_group_id = aws_security_group.service[each.key].id
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.port
}

resource "aws_lb_target_group_attachment" "priority_proxy" {
  for_each = local.priority_proxies

  target_group_arn = aws_lb_target_group.app[each.value.role].arn
  target_id        = aws_instance.node[each.key].id
  port             = local.priority_proxy_port

  depends_on = [
    aws_vpc_security_group_egress_rule.edge_to_priority_proxy,
    aws_vpc_security_group_ingress_rule.priority_proxy_from_edge,
  ]
}
