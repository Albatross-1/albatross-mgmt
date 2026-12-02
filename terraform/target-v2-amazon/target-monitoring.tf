# [모니터링] 모니터링 EC2 최대 3대(AZ a, c + 제3 AZ b). 각 서버에 Prometheus + Grafana + Loki + 복구 프로그램, 별도 EBS.
# 서버가 만들어지면 cloud-init(user_data)이 서비스를 자동으로 실행합니다.
# Prometheus가 지표를 모으고, Loki가 로그를 저장하며, Grafana가 장애를 판단해 알림을 보내고,
# albatross-recovery가 알림(webhook)을 받으면 기존 서버를 다시 켭니다.
locals {
  prometheus_image = "docker.io/prom/prometheus:v3.13.4"
  grafana_image    = "docker.io/grafana/grafana:13.3.2"
  loki_image       = "docker.io/grafana/loki:3.7.7"
  loki_retention   = "168h" # 로그 보관 기간(7일). 데이터 디스크(기본 20GiB)를 Prometheus와 나눠 씁니다.

  monitoring_files = {
    for zone, ip in local.monitoring_ips : zone => {
      "/opt/albatross/setup.sh" = templatefile("${path.module}/monitoring/setup.sh.tftpl", {
        prometheus_image = local.prometheus_image, grafana_image = local.grafana_image, loki_image = local.loki_image
      })
      "/opt/albatross/recovery.py" = file("${path.module}/monitoring/recovery.py")
      "/opt/albatross/status.py"   = file("${path.module}/monitoring/status.py")
      "/etc/albatross-mon/prometheus.yml" = templatefile("${path.module}/monitoring/prometheus.yml.tftpl", {
        prometheus_targets = jsonencode([for i in values(local.monitoring_ips) : "${i}:9090"])
        grafana_targets    = jsonencode([for i in values(local.monitoring_ips) : "${i}:3000"])
        loki_targets       = jsonencode([for i in values(local.monitoring_ips) : "${i}:3100"])
      })
      "/etc/albatross-mon/grafana/grafana.ini" = templatefile("${path.module}/monitoring/grafana.ini.tftpl", {
        self_ip = ip
        peers   = join(",", [for z, i in local.monitoring_ips : "${i}:9094" if z != zone])
      })
      "/etc/albatross-mon/loki.yml" = templatefile("${path.module}/monitoring/loki.yml.tftpl", {
        retention = local.loki_retention
      })
      "/etc/albatross-mon/grafana/provisioning/datasources/datasources.yml"      = file("${path.module}/monitoring/grafana/datasource.yml")
      "/etc/albatross-mon/grafana/provisioning/alerting/alert-rules.yml"         = file("${path.module}/monitoring/grafana/alert-rules.yml")
      "/etc/albatross-mon/grafana/provisioning/alerting/contact-points.yml"      = file("${path.module}/monitoring/grafana/contact-points.yml")
      "/etc/albatross-mon/grafana/provisioning/dashboards/dashboards.yml"        = file("${path.module}/monitoring/grafana/dashboards.yml")
      "/etc/albatross-mon/grafana/provisioning/dashboard-files/albatross.json"   = replace(file("${path.module}/monitoring/grafana/albatross-dashboard.json"), "__MONITOR__", upper(zone))
      "/etc/systemd/system/albatross-recovery.service" = templatefile("${path.module}/monitoring/albatross-recovery.service.tftpl", {
        project = var.project, region = var.aws_region
      })
      "/etc/systemd/system/prometheus.service" = templatefile("${path.module}/monitoring/prometheus.service.tftpl", {
        image = local.prometheus_image
      })
      "/etc/systemd/system/grafana.service" = templatefile("${path.module}/monitoring/grafana.service.tftpl", {
        image = local.grafana_image
      })
      "/etc/systemd/system/loki.service" = templatefile("${path.module}/monitoring/loki.service.tftpl", {
        image = local.loki_image
      })
    }
  }
}

resource "aws_iam_role" "monitoring" {
  count       = local.target_count
  name_prefix = "${var.project}-mon-"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "ec2.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy_attachment" "monitoring_ssm" {
  count      = local.target_count
  role       = aws_iam_role.monitoring[0].name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

# 조회는 전체, 시작·재부팅은 이 프로젝트 태그가 붙은 EC2만 허용합니다. (삭제·생성 권한 없음)
resource "aws_iam_role_policy" "monitoring_recovery" {
  count = local.target_count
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
  count       = local.target_count
  name_prefix = "${var.project}-mon-"
  role        = aws_iam_role.monitoring[0].name
  depends_on  = [aws_iam_role_policy_attachment.monitoring_ssm, aws_iam_role_policy.monitoring_recovery]
}

resource "aws_instance" "monitoring" {
  for_each                    = local.monitoring
  ami                         = coalesce(var.target_architecture.ami_id, local.default_ami_id)
  instance_type               = var.target_architecture.monitoring_instance_type
  subnet_id                   = aws_subnet.monitoring[each.key].id
  private_ip                  = local.monitoring_ips[each.key]
  vpc_security_group_ids      = [aws_security_group.target["monitoring"].id]
  key_name                    = aws_key_pair.management.key_name
  iam_instance_profile        = aws_iam_instance_profile.monitoring[0].name
  associate_public_ip_address = false
  # 설정 파일이 바뀌면 서버를 새로 만들어야 반영됩니다(cloud-init은 첫 부팅에만 파일을 씁니다). 데이터 디스크(EBS)는 유지됩니다.
  user_data_replace_on_change = true
  user_data_base64 = base64gzip(join("\n", ["#cloud-config", yamlencode({
    write_files = [for path, content in local.monitoring_files[each.key] : { path = path, content = content, permissions = "0644" }]
    runcmd      = [["bash", "/opt/albatross/setup.sh"]]
  })]))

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
    aws_vpc_security_group_egress_rule.target_https,
    aws_vpc_security_group_egress_rule.flow, aws_vpc_security_group_ingress_rule.flow,
  ]

  # 최신 AMI가 새로 나와도 이미 만든 서버를 교체하지 않습니다.
  lifecycle {
    ignore_changes = [ami]
  }

  tags = { Name = "${var.project}-monitoring-${each.key}", Role = "monitoring" }
}

resource "aws_ebs_volume" "monitoring" {
  for_each          = local.monitoring
  availability_zone = aws_subnet.monitoring[each.key].availability_zone
  size              = var.target_architecture.monitoring_volume_gib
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
