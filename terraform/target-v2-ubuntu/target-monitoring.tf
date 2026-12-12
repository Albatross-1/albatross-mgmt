# [Ubuntu 전용] 두 가지가 target-v2-amazon과 다릅니다.
#  1) setup.sh에 데이터 EBS의 볼륨 ID(volume_serial)를 넘깁니다. Ubuntu에는 /dev/sdf 링크가 없어
#     /dev/disk/by-id/nvme-Amazon_Elastic_Block_Store_<볼륨ID>로 디스크를 찾습니다.
#  2) cloud-init runcmd 맨 앞에서 APT 저장소를 https로 바꿉니다(telegraf.tf의 ubuntu_apt_https_commands).
#  3) user data 16KB 한도 때문에 recovery.py 사본에서 줄 끝 주석과 빈 줄도 뺍니다(아래 python_trailing_comments).
#
# [모니터링] 모니터링 EC2 최대 3대(AZ a, c + 제3 AZ b). 각 서버에 Prometheus + Grafana + Loki + 복구 프로그램, 별도 EBS.
# 서버가 만들어지면 cloud-init(user_data)이 서비스를 자동으로 실행합니다.
# Prometheus가 지표를 모으고, Loki가 로그를 저장하며, Grafana가 장애를 판단해 알림을 보내고,
# albatross-recovery가 알림(webhook)을 받으면 기존 서버를 다시 켭니다.
locals {
  prometheus_image = "docker.io/prom/prometheus:v3.13.4"
  grafana_image    = "docker.io/grafana/grafana:13.3.2"
  loki_image       = "docker.io/grafana/loki:3.7.7"
  loki_retention   = "168h" # 로그 보관 기간(7일). 데이터 디스크(기본 20GiB)를 Prometheus와 나눠 씁니다.

  # 서버에 넣는 설정 파일에서 주석만 있는 줄을 뺍니다. EC2 user data 한도(16KB, 압축 후)가 있어서 주석이 많은 파일의 크기를 줄입니다.
  # 저장소의 원본 파일은 그대로이고, 서버에 들어가는 사본에서만 빠집니다. 줄 중간의 주석은 남습니다.
  comment_lines = "/(?m)^[ \\t]*#[^\\n]*\\n/"
  # [Ubuntu 전용] recovery.py는 줄 끝 주석(공백 뒤 #, 뒤에 따옴표가 없는 경우)과 빈 줄도 뺍니다.
  # Ubuntu는 AWS CLI 설치·APT 설정으로 setup.sh가 커서 user data 16KB 한도에 맞추기 위함입니다.
  # 문자열 안의 #은 지우지 않으며, 바뀌는 것은 모듈 docstring의 빈 줄뿐입니다(실행 동작 동일).
  # 큰따옴표는 웹 콘솔의 HCL 파서 때문에 \x22로 적습니다.
  python_trailing_comments = "/(?m)[ \\t]+#[^\\n'\\x22]*$/"
  blank_lines              = "/(?m)^[ \\t]*\\n/"

  monitoring_files = {
    for zone, ip in local.monitoring_ips : zone => {
      "/opt/albatross/setup.sh" = replace(templatefile("${path.module}/monitoring/setup.sh.tftpl", {
        prometheus_image = local.prometheus_image, grafana_image = local.grafana_image, loki_image = local.loki_image
        project          = var.project, region = var.aws_region, telegram_prefix = var.telegram_ssm_prefix
        volume_serial    = replace(aws_ebs_volume.monitoring[zone].id, "-", "")
      }), local.comment_lines, "")
      "/opt/albatross/recovery.py" = replace(replace(replace(file("${path.module}/monitoring/recovery.py"), local.comment_lines, ""), local.python_trailing_comments, ""), local.blank_lines, "")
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
      "/etc/albatross-mon/grafana/provisioning/datasources/datasources.yml" = file("${path.module}/monitoring/grafana/datasource.yml")
      "/etc/albatross-mon/grafana/provisioning/alerting/alert-rules.yml"    = replace(file("${path.module}/monitoring/grafana/alert-rules.yml"), local.comment_lines, "")
      "/etc/albatross-mon/grafana/provisioning/alerting/contact-points.yml" = replace(file("${path.module}/monitoring/grafana/contact-points.yml"), local.comment_lines, "")
      "/etc/albatross-mon/grafana/provisioning/alerting/policies.yml"       = replace(file("${path.module}/monitoring/grafana/policies.yml"), local.comment_lines, "")
      # Telegram 설정이 있을 때만 setup.sh 가 provisioning/alerting 으로 복사해 켭니다.
      "/opt/albatross/telegram.yml"                                            = replace(file("${path.module}/monitoring/grafana/telegram.yml"), local.comment_lines, "")
      "/etc/albatross-mon/grafana/provisioning/dashboards/dashboards.yml"      = file("${path.module}/monitoring/grafana/dashboards.yml")
      "/etc/albatross-mon/grafana/provisioning/dashboard-files/albatross.json" = jsonencode(jsondecode(replace(file("${path.module}/monitoring/grafana/albatross-dashboard.json"), "__MONITOR__", upper(zone))))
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

  # cloud-init 설정(서버 첫 부팅 때 파일을 쓰고 setup.sh 를 실행). 서버마다 파일이 조금씩 달라 서버별로 만듭니다.
  monitoring_cloud_config = {
    for zone, files in local.monitoring_files : zone => join("\n", ["#cloud-config", yamlencode({
      timezone    = "Asia/Seoul"
      write_files = [for path, content in files : { path = path, content = content, permissions = "0644" }]
      runcmd      = concat(local.ubuntu_apt_https_commands, [["bash", "/opt/albatross/setup.sh"]])
    })])
  }
  monitoring_user_data = { for zone, config in local.monitoring_cloud_config : zone => base64gzip(config) }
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
# 모니터링 서버는 첫 부팅 때 지정한 경로에서 Telegram 설정을 읽습니다.
# 관리 API가 적용 전에 SSM에 등록하므로 이 서버에는 쓰기 권한이 필요 없습니다.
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
      },
      {
        Effect   = "Allow"
        Action   = ["ssm:GetParameter"]
        Resource = "arn:aws:ssm:${var.aws_region}:*:parameter${var.telegram_ssm_prefix}/*"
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
    aws_vpc_security_group_egress_rule.target_https,
    aws_vpc_security_group_egress_rule.flow, aws_vpc_security_group_ingress_rule.flow,
  ]

  # 최신 AMI가 새로 나와도 이미 만든 서버를 교체하지 않습니다.
  lifecycle {
    ignore_changes = [ami]

    # EC2 user data는 압축 후 16KB(16384바이트)까지입니다. 넘으면 서버를 만드는 단계에서 실패하므로 계획 단계에서 먼저 막습니다.
    # 21800자(base64) = 약 16125바이트(AWS 한도 16384바이트 = 약 21848자). 설정 파일을 늘렸다면 주석·불필요한 파일을 줄이세요.
    precondition {
      condition     = length(local.monitoring_user_data[each.key]) <= 21800
      error_message = "monitoring user data too large (limit 16KB). Reduce files in monitoring/."
    }
  }

  tags = { Name = "monitoring-${each.key}", Role = "monitoring" }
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
