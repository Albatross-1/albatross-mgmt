# [모니터링] HA 기본 구성은 witness AZ에 Prometheus, Grafana, Loki, Alertmanager를 실행하는 EC2 1대와 별도 EBS.
# 서버가 만들어지면 cloud-init(user_data)이 서비스를 자동으로 실행합니다.
# albatross-recovery: EC2 상태를 지표로 만들고, Alertmanager 알림을 받으면 기존 서버를 다시 켭니다.
locals {
  # 기존 A·C 입력은 서비스 서브넷과 분리된 새 대역으로 전환합니다.
  monitoring_zone         = trimprefix(coalesce(local.witness_zone, "${var.aws_region}b"), var.aws_region)
  monitoring_default_cidr = cidrsubnet(local.vpc_cidr, local.subnet_newbits, local.subnet_newbits > 5 ? 32 : 30)
  central_monitoring = tomap({
    (local.monitoring_zone) = try(var.monitoring_cidrs[local.monitoring_zone], local.monitoring_default_cidr)
  })
  legacy_monitoring = var.monitoring_cidrs == null ? {
    for index, zone in sort(keys(local.zones)) : zone => cidrsubnet(local.vpc_cidr, local.subnet_newbits, 30 + index)
  } : var.monitoring_cidrs
  monitoring = !local.enable_nat || try(length(var.monitoring_cidrs) == 0, false) ? {} : (
    local.target_enabled ? local.central_monitoring : local.legacy_monitoring
  )
  monitoring_ips     = { for zone, cidr in local.monitoring : zone => cidrhost(cidr, 10) }
  prometheus_image   = "docker.io/prom/prometheus:v3.13.4"
  alertmanager_image = "docker.io/prom/alertmanager:v0.35.1"
  grafana_image      = "docker.io/grafana/grafana:13.3.2"
  loki_image         = "docker.io/grafana/loki:3.7.7"

  monitoring_files = {
    for zone, ip in local.monitoring_ips : zone => {
      "/opt/albatross/setup.sh" = templatefile("${path.module}/monitoring/setup.sh.tftpl", {
        prometheus_image   = local.prometheus_image
        alertmanager_image = local.alertmanager_image
        grafana_image      = local.grafana_image
        loki_image         = local.loki_image
        telegram_prefix    = var.telegram_ssm_prefix
        region             = var.aws_region
        volume_serial      = replace(aws_ebs_volume.monitoring[zone].id, "-", "")
      })
      "/opt/albatross/recovery.py"          = file("${path.module}/monitoring/recovery.py")
      "/opt/albatross/status.py"            = file("${path.module}/monitoring/status.py")
      "/etc/albatross-mon/rules.yml"        = file("${path.module}/monitoring/rules.yml")
      "/etc/albatross-mon/alertmanager.yml" = file("${path.module}/monitoring/alertmanager.yml")
      "/etc/albatross-mon/prometheus.yml" = templatefile("${path.module}/monitoring/prometheus.yml.tftpl", {
        prometheus_targets   = jsonencode([for i in values(local.monitoring_ips) : "${i}:9090"])
        monitoring_ip        = ip
        alertmanager_targets = jsonencode([for i in values(local.monitoring_ips) : "${i}:9093"])
      })
      "/etc/systemd/system/albatross-recovery.service" = templatefile("${path.module}/monitoring/albatross-recovery.service.tftpl", {
        project = var.project, region = var.aws_region
      })
      "/etc/systemd/system/prometheus.service" = templatefile("${path.module}/monitoring/prometheus.service.tftpl", {
        image = local.prometheus_image
      })
      "/etc/albatross-mon/grafana/provisioning/datasources/datasources.yml" = file("${path.module}/monitoring/grafana/datasource.yml")
      "/etc/albatross-mon/loki.yml" = templatefile("${path.module}/monitoring/loki.yml.tftpl", {
        retention = "168h"
      })
      "/etc/systemd/system/grafana.service" = templatefile("${path.module}/monitoring/grafana.service.tftpl", {
        image = local.grafana_image
      })
      "/etc/systemd/system/loki.service" = templatefile("${path.module}/monitoring/loki.service.tftpl", {
        image = local.loki_image
      })
      "/etc/systemd/system/alertmanager.service" = templatefile("${path.module}/monitoring/alertmanager.service.tftpl", {
        image   = local.alertmanager_image
        self_ip = ip
        peer_ip = one([for z, i in local.monitoring_ips : i if z != zone])
      })
    }
  }
  monitoring_user_data = {
    for zone, files in local.monitoring_files : zone => base64gzip(join("\n", ["#cloud-config", yamlencode({
      write_files = concat(
        [for path, content in files : { path = path, content = content, permissions = "0644" }],
        local.telegraf_boot_files,
      )
      runcmd = concat(local.ubuntu_apt_https_commands, [["bash", "/opt/albatross/setup.sh"]], local.telegraf_start)
    })]))
  }
}

resource "aws_iam_role" "monitoring" {
  count       = length(local.monitoring) == 0 ? 0 : 1
  name_prefix = "${var.project}-mon-"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "ec2.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy_attachment" "monitoring_ssm" {
  count      = length(local.monitoring) == 0 ? 0 : 1
  role       = aws_iam_role.monitoring[0].name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

# 조회는 전체, 시작·재부팅은 이 프로젝트 태그가 붙은 EC2만 허용합니다. (삭제·생성 권한 없음)
resource "aws_iam_role_policy" "monitoring_recovery" {
  count = length(local.monitoring) == 0 ? 0 : 1
  name  = "ec2-recovery"
  role  = aws_iam_role.monitoring[0].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["ec2:DescribeInstances", "ec2:DescribeInstanceStatus"]
        Resource = "*"
      },
      {
        Effect    = "Allow"
        Action    = ["ec2:StartInstances", "ec2:RebootInstances"]
        Resource  = "arn:aws:ec2:${var.aws_region}:*:instance/*"
        Condition = { StringEquals = { "aws:ResourceTag/Project" = var.project } }
      }
    ]
  })
}

resource "aws_iam_instance_profile" "monitoring" {
  count       = length(local.monitoring) == 0 ? 0 : 1
  name_prefix = "${var.project}-mon-"
  role        = aws_iam_role.monitoring[0].name
  depends_on  = [aws_iam_role_policy_attachment.monitoring_ssm, aws_iam_role_policy.monitoring_recovery]
}

resource "aws_instance" "monitoring" {
  for_each                    = local.monitoring
  ami                         = local.primary_db.ami_id
  instance_type               = var.team_defaults.instance_type
  subnet_id                   = aws_subnet.monitoring[each.key].id
  private_ip                  = local.monitoring_ips[each.key]
  vpc_security_group_ids      = [aws_security_group.monitoring[0].id]
  key_name                    = aws_key_pair.management.key_name
  iam_instance_profile        = aws_iam_instance_profile.monitoring[0].name
  associate_public_ip_address = false
  user_data_base64            = local.monitoring_user_data[each.key]

  metadata_options {
    http_tokens = "required"
  }

  root_block_device {
    encrypted   = true
    volume_type = "gp3"
  }

  # 부팅 직후 패키지·이미지를 받으므로 외부 경로와 보안 그룹 규칙이 먼저 있어야 합니다.
  depends_on = [
    aws_route.private_egress, aws_route.witness_egress, aws_route_table_association.monitoring,
    aws_vpc_security_group_egress_rule.monitoring_https,
    aws_vpc_security_group_egress_rule.monitoring_flow, aws_vpc_security_group_ingress_rule.monitoring_flow,
  ]

  lifecycle {
    # Existing nodes keep their first-boot configuration and attached data volumes.
    ignore_changes = [ami, user_data, user_data_base64]

    precondition {
      condition     = length(local.monitoring_user_data[each.key]) <= 21800
      error_message = "Monitoring cloud-init exceeds the EC2 user data limit."
    }
  }

  tags = { Name = "${var.project}-monitoring-${each.key}", Role = "monitoring" }
}

resource "aws_ebs_volume" "monitoring" {
  for_each          = local.monitoring
  availability_zone = aws_subnet.monitoring[each.key].availability_zone
  size              = 20
  type              = "gp3"
  encrypted         = true
  tags              = { Name = "${var.project}-monitoring-data-${each.key}" }
}

resource "aws_volume_attachment" "monitoring" {
  for_each    = local.monitoring
  device_name = "/dev/sdf"
  volume_id   = aws_ebs_volume.monitoring[each.key].id
  instance_id = aws_instance.monitoring[each.key].id
}

variable "telegram_ssm_prefix" {
  description = "선택 사항. Telegram bot-token과 chat-id를 읽을 SSM 경로입니다."
  type        = string
  default     = "/albatross-amazon/telegram"
  nullable    = false
  validation {
    condition     = var.telegram_ssm_prefix == "" || can(regex("^(/[A-Za-z0-9_.-]+)+$", var.telegram_ssm_prefix))
    error_message = "Use an absolute SSM path without a trailing slash or an empty string."
  }
}
