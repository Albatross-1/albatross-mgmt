# ============================================================
# [읽는 순서 19/19] tests/ssm_ready.tftest.hcl  (19번 안에서 6/7)
# 이전 파일: tests/monitoring_az_b.tftest.hcl  →  다음 파일: tests/telegram_resource.tftest.hcl
# 이 파일이 AWS에 만드는 것: 없습니다(자동 검사 파일).
#   확인하는 것: 서버가 새로 만들어진 직후 SSM에 등록되지 않는 문제를 막는 boot/ssm-ready.sh 가
#               서비스·etcd 서버의 부팅 설정에 올바르게 들어가는지(모니터링 서버에는 넣지 않는지)
# 알아야 할 것:
#   - run·assert·mock_provider ← tests/database_backup.tftest.hcl,  override_resource ← tests/database_restore.tftest.hcl
#   - yamldecode ← tests/ec2_timezone.tftest.hcl,  ssm-ready 설명 ← 10 telegraf.tf
#   - 검사 대상: 10 telegraf.tf, boot/ssm-ready.sh(읽기만)
# ============================================================

# 재구성 직후 SSM 미등록을 막는 부팅 설정을 확인합니다.
#  - 서비스(web·api·db)와 etcd 감시 노드의 user data에 boot/ssm-ready.sh가 실행 권한으로 들어가는지
#  - runcmd 맨 앞에서 systemd-run으로 따로 띄우고, 그다음 기존 Telegraf 설치가 그대로 이어지는지
#  - 스크립트가 자격 증명 값을 기록하지 않고 Code만 확인하는지
#  - 모니터링 서버 user data는 바꾸지 않는지(바꾸면 기존 모니터링 서버가 교체됨)
# 가짜 공급자 설정(← tests/database_backup.tftest.hcl). aws_ami 항목은 코드가 쓰지 않음(← tests/ec2_timezone.tftest.hcl)
mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }

  mock_data "aws_partition" {
    defaults = { partition = "aws" }
  }

  mock_data "aws_ami" {
    defaults = { id = "ami-0123456789abcdef0" }
  }
}

mock_provider "http" {}
mock_provider "tls" {}

override_resource {
  target          = aws_ebs_volume.monitoring
  override_during = plan
  values          = { id = "vol-0123456789abcdef0" }
}

variables {
  # 테스트용 공개 키입니다.
  ssh_public_key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFixtureFixtureFixtureFixtureFixtureFixtu fixture"
}

run "ssm_agent_restarts_after_instance_profile_credentials" {
  command = plan

  # 검사 1: 부팅 설정 7개(서비스 6 + etcd 1)마다 write_files 중
  #   path = "/opt/albatross/ssm-ready.sh", permissions = "0755", content = boot/ssm-ready.sh 파일 내용
  #   인 항목이 정확히 1개인가(빠지거나 두 번 들어가면 실패)
  assert {
    condition = alltrue([
      for data in concat(values(local.workload_user_data), [local.node_user_data]) :
      length([
        for f in yamldecode(data).write_files : f
        if f.path == "/opt/albatross/ssm-ready.sh" && f.permissions == "0755" && f.content == file("${path.module}/boot/ssm-ready.sh")
      ]) == 1
    ])
    error_message = "서비스와 etcd EC2의 user data에 /opt/albatross/ssm-ready.sh(0755)가 한 번 들어가야 합니다."
  }

  # 검사 2: runcmd가 정확히 [ssm-ready를 systemd-run으로 띄우기, Telegraf 설치] 순서인가
  #   목록끼리 정확히 같은지 보려고 양쪽을 jsonencode로 글자로 바꿔 비교합니다(아래 jsonencode 안에는 주석 없음).
  assert {
    condition = alltrue([
      for data in concat(values(local.workload_user_data), [local.node_user_data]) :
      jsonencode(yamldecode(data).runcmd) == jsonencode([
        ["systemd-run", "--unit=albatross-ssm-ready", "--collect", "/bin/bash", "/opt/albatross/ssm-ready.sh"],
        ["bash", "/opt/albatross/telegraf-setup.sh"],
      ])
    ])
    error_message = "runcmd는 ssm-ready를 systemd-run으로 먼저 띄우고 Telegraf 설치를 이어서 실행해야 합니다."
  }

  # 검사 3: boot/ssm-ready.sh 스크립트 내용에 다음 글자가 있는가 / 없는가
  #   있어야 함: "X-aws-ec2-metadata-token"(IMDSv2 토큰 사용), "\"Code\""(자격 증명 응답의 Code 칸만 확인),
  #             "INTERVAL=10"(10초 간격), "LIMIT=600"(최대 600초),
  #             "snap.amazon-ssm-agent.amazon-ssm-agent.service"(snap으로 설치된 SSM Agent 이름),
  #             "unit=amazon-ssm-agent.service"(일반 SSM Agent 이름), "/var/log/albatross-ssm-ready.log"(기록 파일)
  #   없어야 함: "AccessKeyId", "SecretAccessKey"(자격 증명 값 자체를 다루지 않음)
  assert {
    condition = (
      strcontains(file("${path.module}/boot/ssm-ready.sh"), "X-aws-ec2-metadata-token") &&
      strcontains(file("${path.module}/boot/ssm-ready.sh"), "\"Code\"") &&
      strcontains(file("${path.module}/boot/ssm-ready.sh"), "INTERVAL=10") &&
      strcontains(file("${path.module}/boot/ssm-ready.sh"), "LIMIT=600") &&
      strcontains(file("${path.module}/boot/ssm-ready.sh"), "snap.amazon-ssm-agent.amazon-ssm-agent.service") &&
      strcontains(file("${path.module}/boot/ssm-ready.sh"), "unit=amazon-ssm-agent.service") &&
      strcontains(file("${path.module}/boot/ssm-ready.sh"), "/var/log/albatross-ssm-ready.log") &&
      !strcontains(file("${path.module}/boot/ssm-ready.sh"), "AccessKeyId") &&
      !strcontains(file("${path.module}/boot/ssm-ready.sh"), "SecretAccessKey")
    )
    error_message = "ssm-ready.sh는 IMDSv2로 Code만 확인하고 10초 간격·최대 600초 대기 후 SSM Agent를 재시작해야 하며, 자격 증명 값을 다루지 않아야 합니다."
  }

  # 검사 4: 크기와 모니터링 제외
  #   1) 서비스·etcd 부팅 설정을 압축(base64gzip)한 글자 수가 모두 21800 이하
  #   2) 모니터링 부팅 설정에는 "ssm-ready" 글자가 없음(넣으면 user_data가 바뀌어 모니터링 서버가 교체되므로)
  assert {
    condition = (
      alltrue([for data in concat(values(local.workload_user_data), [local.node_user_data]) : length(base64gzip(data)) <= 21800]) &&
      alltrue([for config in values(local.monitoring_cloud_config) : !strcontains(config, "ssm-ready")])
    )
    error_message = "서비스·etcd user data는 EC2 한도 안이어야 하고, 모니터링 user data에는 ssm-ready를 넣지 않아야 합니다."
  }
}
