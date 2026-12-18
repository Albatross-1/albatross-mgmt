# ============================================================
# [읽는 순서 13/19] target-monitoring.tf
# 이전 파일: database-backup.tf  →  다음 파일: public-dns.tf
# 이 파일이 AWS에 만드는 것(새 구성이 켜졌을 때, 기본값 기준):
#   - 모니터링 EC2 1대(monitoring-b, 10.40.32.10, 제3 AZ 2b, t3.small)
#   - 데이터 디스크(EBS) 1개(20GiB)와 서버 연결(/dev/sdf)
#   - 모니터링 서버용 IAM 역할·SSM 정책 붙이기·복구 권한 정책·인스턴스 프로파일 각 1개
# 알아야 할 것:
#   - local.monitoring({ b = "10.40.32.0/24" }), local.monitoring_ips({ b = "10.40.32.10" }) ← 3 target-variables.tf
#   - user_data·base64gzip·precondition ← 7 services.tf,  cloud-init·yamlencode·templatefile ← 10 telegraf.tf
#   - IAM 역할·jsonencode ← 7 services.tf, 9 ssm.tf,  Parameter Store ← 4 auto-defaults.tf
#   - 서버 안에서 도는 프로그램(모두 컨테이너로 실행):
#       Prometheus(9090) = 각 서버의 9273에서 지표를 15초마다 가져와 저장
#       Loki(3100)       = 모든 서버가 보내는 로그를 저장
#       Grafana(3000)    = 지표·로그 화면과 알림 규칙(장애 판단 → Telegram·복구 프로그램에 알림)
#       albatross-recovery = 알림을 받으면 멈춘 서버를 다시 켜고, EC2 상태를 지표로 제공(monitoring/recovery.py)
#   - monitoring/ 폴더의 파일은 수정하지 않고, 아래에서 무엇인지 설명만 합니다.
# ============================================================

# [모니터링] 모니터링 EC2 1대(제3 AZ b, etcd witness와 같은 AZ). Prometheus + Grafana + Loki + 복구 프로그램, 별도 EBS.
# 서버가 만들어지면 cloud-init(user_data)이 서비스를 자동으로 실행합니다.
# Prometheus가 지표를 모으고, Loki가 로그를 저장하며, Grafana가 장애를 판단해 알림을 보내고,
# albatross-recovery가 알림(webhook)을 받으면 기존 서버를 다시 켭니다.
locals {
  prometheus_image = "docker.io/prom/prometheus:v3.13.4" # Prometheus 컨테이너 이미지(버전 고정)
  grafana_image    = "docker.io/grafana/grafana:13.3.2"  # Grafana 컨테이너 이미지
  loki_image       = "docker.io/grafana/loki:3.7.7"      # Loki 컨테이너 이미지
  loki_retention   = "168h"                              # 로그 보관 기간(7일). 데이터 디스크(기본 20GiB)를 Prometheus와 나눠 씁니다.

  # 서버에 넣는 설정 파일에서 주석만 있는 줄을 뺍니다. EC2 user data 한도(16KB, 압축 후)가 있어서 주석이 많은 파일의 크기를 줄입니다.
  # 저장소의 원본 파일은 그대로이고, 서버에 들어가는 사본에서만 빠집니다. 줄 중간의 주석은 남습니다.
  # 쉽게 말해: 아래 replace(글자, local.comment_lines, "")에 쓰는 정규식입니다.
  #   replace(글자, "/정규식/", 바꿀 것) = 슬래시로 감싸면 정규식으로 찾아 바꿈. 파이썬 re.sub(정규식, 바꿀 것, 글자)
  #   HCL 글자 안의 \\t, \\n 은 정규식의 \t(탭), \n(줄바꿈)
  #   (?m)^[ \t]*#[^\n]*\n = 각 줄에서 "앞에 공백·탭만 있고 #로 시작하는 줄 전체(줄바꿈 포함)"
  #   예) "a: 1\n  # 설명\nb: 2\n" → "a: 1\nb: 2\n"
  comment_lines = "/(?m)^[ \\t]*#[^\\n]*\\n/"

  # 모니터링 서버에 쓸 파일 16개(서버 안 경로 → 내용). 서버(키 "b")마다 하나씩 만듭니다.
  # 아래 블록 안(templatefile 인자·jsonencode)에는 주석을 달지 않으므로 여기서 한 줄씩 설명합니다.
  #   for zone, ip in local.monitoring_ips → zone = "b", ip = "10.40.32.10"
  #   [주석 줄 뺌] = 위 comment_lines로 주석만 있는 줄을 지운 사본
  #  서버 안 경로                                     ← 저장소 파일(monitoring/)            내용
  #   1 /opt/albatross/setup.sh                       ← setup.sh.tftpl [주석 줄 뺌]          첫 부팅 설치 스크립트(디스크 연결, 컨테이너 실행 등)
  #       템플릿에 넣는 값: prometheus_image·grafana_image·loki_image(위 이미지), project = var.project,
  #                         region = var.aws_region, telegram_prefix = var.telegram_ssm_prefix(15 telegram-path.tf)
  #   2 /opt/albatross/recovery.py                    ← recovery.py [주석 줄 뺌]             자동 복구 프로그램(멈춘 EC2 start, 상태 검사 실패 시 reboot)
  #   3 /etc/albatross-mon/prometheus.yml             ← prometheus.yml.tftpl                 Prometheus 수집 설정
  #       템플릿에 넣는 값(jsonencode로 JSON 목록 글자):
  #         prometheus_targets = ["10.40.32.10:9090"], grafana_targets = ["10.40.32.10:3000"], loki_targets = ["10.40.32.10:3100"]
  #   4 /etc/albatross-mon/grafana/grafana.ini        ← grafana.ini.tftpl(그대로)            Grafana 기본 설정
  #   5 /etc/albatross-mon/loki.yml                   ← loki.yml.tftpl                       Loki 설정. retention = "168h"(7일)
  #   6 .../provisioning/datasources/datasources.yml  ← grafana/datasource.yml               Grafana가 읽을 데이터 출처(Prometheus·Loki)
  #   7 .../provisioning/alerting/alert-rules.yml     ← grafana/alert-rules.yml [주석 줄 뺌] 알림 규칙(서버 다운, CPU·메모리 65% 초과 등)
  #   8 .../provisioning/alerting/contact-points.yml  ← grafana/contact-points.yml [주석 줄 뺌] 알림 받을 곳(복구 프로그램 webhook)
  #   9 .../provisioning/alerting/policies.yml        ← grafana/policies.yml [주석 줄 뺌]   어떤 알림을 어디로 보낼지
  #  10 /opt/albatross/telegram.yml                   ← grafana/telegram.yml [주석 줄 뺌]   Telegram 알림 설정(아래 원래 주석 참고)
  #  11 .../provisioning/dashboards/dashboards.yml    ← grafana/dashboards.yml               대시보드 파일 위치 안내
  #  12 .../provisioning/dashboard-files/albatross.json ← grafana/albatross-dashboard.json   대시보드 화면
  #       jsonencode(jsondecode(replace(파일, "__MONITOR__", upper(zone))))
  #         upper("b") → "B" (upper = 파이썬 str.upper()). 파일 속 __MONITOR__ 자리를 "B"로 바꿈
  #         jsondecode → jsonencode(= 파이썬 json.dumps(json.loads(...))): 들여쓰기·공백을 없애 크기를 줄임
  #  13 /etc/systemd/system/albatross-recovery.service ← albatross-recovery.service.tftpl   복구 프로그램 자동 실행 등록. project·region을 넣음
  #  14 /etc/systemd/system/prometheus.service        ← prometheus.service.tftpl             Prometheus 컨테이너 자동 실행. image를 넣음
  #  15 /etc/systemd/system/grafana.service           ← grafana.service.tftpl                Grafana 컨테이너 자동 실행
  #  16 /etc/systemd/system/loki.service              ← loki.service.tftpl                   Loki 컨테이너 자동 실행
  #  (".../" = /etc/albatross-mon/grafana/,  systemd = 리눅스에서 프로그램을 자동으로 켜고 관리하는 장치)
  #  monitoring/status.py 는 Terraform이 서버에 넣지 않는 파일입니다(서버 안에서 상태를 볼 때 쓰는 도구).
  monitoring_files = {
    for zone, ip in local.monitoring_ips : zone => {
      "/opt/albatross/setup.sh" = replace(templatefile("${path.module}/monitoring/setup.sh.tftpl", {
        prometheus_image = local.prometheus_image, grafana_image = local.grafana_image, loki_image = local.loki_image
        project          = var.project, region = var.aws_region, telegram_prefix = var.telegram_ssm_prefix
      }), local.comment_lines, "")
      "/opt/albatross/recovery.py" = replace(file("${path.module}/monitoring/recovery.py"), local.comment_lines, "")
      "/etc/albatross-mon/prometheus.yml" = templatefile("${path.module}/monitoring/prometheus.yml.tftpl", {
        prometheus_targets = jsonencode([for i in values(local.monitoring_ips) : "${i}:9090"])
        grafana_targets    = jsonencode([for i in values(local.monitoring_ips) : "${i}:3000"])
        loki_targets       = jsonencode([for i in values(local.monitoring_ips) : "${i}:3100"])
      })
      "/etc/albatross-mon/grafana/grafana.ini" = file("${path.module}/monitoring/grafana.ini.tftpl")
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
  # 쉽게 말해(블록 안에는 주석을 달지 않음):
  #   join(구분자, 목록) = 파이썬 구분자.join(목록) → "#cloud-config" + 줄바꿈 + YAML
  #   timezone    = "Asia/Seoul"
  #   write_files = 위 16개 파일을 { path, content, permissions = "0644" } 목록으로
  #   runcmd      = [["bash", "/opt/albatross/setup.sh"]] → 파일을 다 쓴 뒤 setup.sh 실행
  monitoring_cloud_config = {
    for zone, files in local.monitoring_files : zone => join("\n", ["#cloud-config", yamlencode({
      timezone    = "Asia/Seoul"
      write_files = [for path, content in files : { path = path, content = content, permissions = "0644" }]
      runcmd      = [["bash", "/opt/albatross/setup.sh"]]
    })])
  }
  # 위 설정을 압축(base64gzip)한 최종 user_data. 기본값 → { b = "H4sI...(base64 글자)" }
  monitoring_user_data = { for zone, config in local.monitoring_cloud_config : zone => base64gzip(config) }
}

# AWS에 생기는 것: 모니터링 서버용 IAM 역할 1개. EC2만 빌려 쓸 수 있음(← 9 ssm.tf 와 같은 JSON)
resource "aws_iam_role" "monitoring" {
  count       = local.target_count
  name_prefix = "${var.project}-mon-" # 예) albatross-amazon-mon-
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "ec2.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

# AWS에 생기는 것: 위 역할에 SSM 정책 붙이기(← 9 ssm.tf)
resource "aws_iam_role_policy_attachment" "monitoring_ssm" {
  count      = local.target_count
  role       = aws_iam_role.monitoring[0].name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

# 조회는 전체, 시작·재부팅은 이 프로젝트 태그가 붙은 EC2만 허용합니다. (삭제·생성 권한 없음)
# 모니터링 서버는 첫 부팅 때 지정한 경로에서 Telegram 설정을 읽습니다.
# 관리 API가 적용 전에 SSM에 등록하므로 이 서버에는 쓰기 권한이 필요 없습니다.
# 쉽게 말해(아래 jsonencode 안 Statement 3개):
#   1) ec2:DescribeInstances, ec2:DescribeInstanceStatus on "*"   → 모든 EC2 상태 보기
#   2) ec2:StartInstances, ec2:RebootInstances on "arn:aws:ec2:ap-northeast-2:*:instance/*"
#        조건: 그 EC2의 Project 태그 = var.project(예: albatross-amazon) → 우리 스택 서버만 켜기·재부팅
#   3) ssm:GetParameter on "arn:aws:ssm:ap-northeast-2:*:parameter/albatross-amazon/telegram/*"
#        → Telegram 봇 토큰·채팅 ID 읽기(경로는 15 telegram-path.tf)
# AWS에 생기는 것: 위 역할에 직접 붙는 정책 1개(이름 ec2-recovery)
resource "aws_iam_role_policy" "monitoring_recovery" {
  count = local.target_count
  name  = "ec2-recovery"                  # 정책 이름
  role  = aws_iam_role.monitoring[0].name # 붙일 역할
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

# AWS에 생기는 것: 인스턴스 프로파일 1개(모니터링 서버의 사원증)
resource "aws_iam_instance_profile" "monitoring" {
  count       = local.target_count
  name_prefix = "${var.project}-mon-"
  role        = aws_iam_role.monitoring[0].name
  depends_on  = [aws_iam_role_policy_attachment.monitoring_ssm, aws_iam_role_policy.monitoring_recovery] # 권한을 다 붙인 뒤 만듦
}

# AWS에 생기는 것: 모니터링 EC2 1대(monitoring-b)
resource "aws_instance" "monitoring" {
  for_each                    = local.monitoring                                               # { b = "10.40.32.0/24" } → 1대
  ami                         = coalesce(var.target_architecture.ami_id, local.default_ami_id) # 비우면 최신 Amazon Linux 2023
  instance_type               = var.target_architecture.monitoring_instance_type               # 기본 t3.small
  subnet_id                   = aws_subnet.monitoring[each.key].id                             # 6 target-network.tf 의 monitoring-b
  private_ip                  = local.monitoring_ips[each.key]                                 # 고정 IP 10.40.32.10
  vpc_security_group_ids      = [aws_security_group.target["monitoring"].id]                   # 8 target-security.tf
  key_name                    = aws_key_pair.management.key_name                               # 7 services.tf 의 SSH 키
  iam_instance_profile        = aws_iam_instance_profile.monitoring[0].name                    # 위 사원증
  associate_public_ip_address = false                                                          # 공개 IP 없음
  # 설정 파일이 바뀌면 서버를 새로 만들어야 반영됩니다(cloud-init은 첫 부팅에만 파일을 씁니다). 데이터 디스크(EBS)는 유지됩니다.
  # 쉽게 말해: 다른 서버(7·11번)는 user_data 변경을 무시하지만, 모니터링 서버는 바뀌면 교체합니다.
  #   그래서 monitoring/ 파일을 고치면 다음 적용 때 이 서버가 새로 만들어집니다(데이터 디스크는 아래 별도 EBS라 남음).
  user_data_replace_on_change = true
  user_data_base64            = local.monitoring_user_data[each.key] # 위에서 만든 압축 user_data

  metadata_options {
    http_tokens = "required" # IMDSv2만 허용(← 7 services.tf)
  }

  root_block_device {
    encrypted   = true
    volume_type = "gp3"
  }

  # 부팅 직후 패키지·이미지를 받으므로 외부 경로와 보안 그룹 규칙이 먼저 있어야 합니다.
  # 쉽게 말해: NAT로 나가는 길(5·6번)과 443 나가기·수집 규칙(8번)을 먼저 만든 뒤 서버를 만듭니다.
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
    # 쉽게 말해: length(압축 user_data 글자) <= 21800 이어야 통과. 지금 기본값으로 계산하면 20,816자라 여유는 약 1,000자입니다.
    precondition {
      condition     = length(local.monitoring_user_data[each.key]) <= 21800
      error_message = "monitoring user data too large (limit 16KB). Reduce files in monitoring/."
    }
  }

  tags = { Name = "monitoring-${each.key}", Role = "monitoring" } # 이름 monitoring-b (project가 붙지 않음)
}

# AWS에 생기는 것: 데이터 디스크(EBS) 1개(albatross-amazon-monitoring-data-b, 20GiB)
# 서버와 따로 만들기 때문에 서버가 교체되어도 지표·로그 데이터가 남습니다.
resource "aws_ebs_volume" "monitoring" {
  for_each          = local.monitoring
  availability_zone = aws_subnet.monitoring[each.key].availability_zone # 서버와 같은 AZ(2b)여야 연결 가능
  size              = var.target_architecture.monitoring_volume_gib     # 기본 20(GiB)
  type              = "gp3"                                             # 일반용 SSD
  encrypted         = true                                              # 암호화
  tags              = { Name = "${var.project}-monitoring-data-${each.key}" }
}

# AWS에 생기는 것: 위 디스크를 모니터링 서버에 연결. 서버 안에서는 /dev/sdf 로 보이고 setup.sh 가 포맷·연결함
resource "aws_volume_attachment" "monitoring" {
  for_each    = local.monitoring
  device_name = "/dev/sdf"                             # 서버 안에서 보일 장치 이름
  volume_id   = aws_ebs_volume.monitoring[each.key].id # 붙일 디스크
  instance_id = aws_instance.monitoring[each.key].id   # 붙일 서버
}
