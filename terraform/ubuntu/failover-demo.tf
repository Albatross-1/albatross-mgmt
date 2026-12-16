# 장애 시연은 웹에서 선택한 서비스 EC2 한 대만 대상으로 합니다.
# Terraform은 중지 권한과 템플릿만 준비합니다. 여기서 시연을 시작하지 않습니다.
variable "enable_failover_demo" {
  type        = bool
  default     = true
  description = "Ubuntu HA에서 단일 EC2 장애 시연에 쓸 FIS 역할과 중지 전용 템플릿을 준비합니다."
}

locals {
  demo_nodes = {
    for key, node in local.instances : key => aws_instance.node[key]
    if local.target_enabled && var.enable_failover_demo && contains(["web", "api", "db", "db_standby"], node.role)
  }
  demo_tags = {
    AlbatrossFailoverManaged = "true"
    AlbatrossFailoverVpc     = aws_vpc.project.id
  }
}

resource "aws_iam_role" "demo" {
  count       = length(local.demo_nodes) > 0 ? 1 : 0
  name_prefix = "albatross-demo-"
  path        = "/albatross/failover/"
  tags        = local.demo_tags
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "fis.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = {
        StringEquals = { "aws:SourceAccount" = aws_vpc.project.owner_id }
        ArnLike      = { "aws:SourceArn" = "arn:${split(":", aws_vpc.project.arn)[1]}:fis:${var.aws_region}:${aws_vpc.project.owner_id}:experiment/*" }
      }
    }]
  })
}

resource "aws_iam_role_policy" "demo" {
  count = length(aws_iam_role.demo)
  name  = "AlbatrossFailoverRecovery"
  role  = aws_iam_role.demo[0].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["ec2:StopInstances"]
        Resource = [for node in local.demo_nodes : node.arn]
      },
      {
        Effect    = "Allow"
        Action    = "ec2:DescribeInstances"
        Resource  = "*"
        Condition = { StringEquals = { "aws:RequestedRegion" = var.aws_region } }
      }
    ]
  })
}

resource "aws_fis_experiment_template" "demo" {
  for_each    = local.demo_nodes
  description = "Albatross single node stop ${each.value.id}"
  role_arn    = aws_iam_role.demo[0].arn
  depends_on  = [aws_iam_role_policy.demo]
  tags = merge(local.demo_tags, {
    AlbatrossFailoverDemo = "true"
    AlbatrossFailoverNode = each.value.id
  })

  target {
    name           = "SelectedInstance"
    resource_type  = "aws:ec2:instance"
    resource_arns  = [each.value.arn]
    selection_mode = "ALL"
  }
  action {
    name      = "StopOne"
    action_id = "aws:ec2:stop-instances"
    target {
      key   = "Instances"
      value = "SelectedInstance"
    }
    parameter {
      key   = "skipOsShutdown"
      value = "false"
    }
  }
  experiment_options {
    account_targeting            = "single-account"
    empty_target_resolution_mode = "fail"
  }
  stop_condition {
    source = "none"
  }
}
