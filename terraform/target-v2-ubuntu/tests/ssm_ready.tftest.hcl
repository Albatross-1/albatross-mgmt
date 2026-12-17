# 재구성 직후 SSM 미등록을 막는 부팅 설정을 확인합니다.
#  - 서비스(web·api·db)와 etcd 감시 노드의 user data에 boot/ssm-ready.sh가 실행 권한으로 들어가는지
#  - runcmd 맨 앞에서 systemd-run으로 따로 띄우고, 그다음 기존 Telegraf 설치가 그대로 이어지는지
#  - 스크립트가 자격 증명 값을 기록하지 않고 Code만 확인하는지
#  - 모니터링 서버 user data는 바꾸지 않는지(바꾸면 기존 모니터링 서버가 교체됨)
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

  assert {
    condition = (
      alltrue([for data in concat(values(local.workload_user_data), [local.node_user_data]) : length(base64gzip(data)) <= 21800]) &&
      alltrue([for config in values(local.monitoring_cloud_config) : !strcontains(config, "ssm-ready")])
    )
    error_message = "서비스·etcd user data는 EC2 한도 안이어야 하고, 모니터링 user data에는 ssm-ready를 넣지 않아야 합니다."
  }
}
