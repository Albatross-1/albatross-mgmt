# [Ubuntu 전용] 기본 구성 전체를 plan해서 Ubuntu에만 있는 부팅 설정을 확인합니다.
#  - 모니터링 서버 user data가 EC2 한도(압축 후 16KB, base64 21800자) 안에 드는지.
#    Ubuntu는 AWS CLI 설치·apt 설정이 더해져 Amazon보다 크고 여유가 50자 안팎이라, 설정 파일을 늘리면 여기서 먼저 막힙니다.
#  - 서비스와 etcd EC2의 첫 부팅에서 Telegraf가 OS를 확인하고 Ubuntu 미러를 HTTPS로 바꾸는지.
#  - SSH 사용자와 Telegram 경로의 Ubuntu 기본값.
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

# 모니터링 설치 스크립트에 들어가는 EBS 볼륨 ID를 plan 단계에서 실제와 같은 길이로 채웁니다.
override_resource {
  target          = aws_ebs_volume.monitoring
  override_during = plan
  values          = { id = "vol-0123456789abcdef0" }
}

variables {
  # 테스트용 공개 키입니다. 실제 키 파일(/opt/albatross/team-terraform.pub)이 없는 곳에서도 돌게 합니다.
  ssh_public_key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFixtureFixtureFixtureFixtureFixtureFixtu fixture"
}

run "default_ubuntu_stack_boots_within_limits" {
  command = plan

  assert {
    condition     = alltrue([for zone, data in local.monitoring_user_data : length(data) <= 21800])
    error_message = "모니터링 user data가 EC2 한도를 넘습니다. monitoring/ 파일을 줄이세요."
  }

  assert {
    condition = (
      length(aws_instance.monitoring) == 1 &&
      length(aws_instance.etcd_witness) == 1 &&
      length(aws_lb_listener_rule.api) == 1 &&
      aws_instance.node["web-a"].ami == "ami-0123456789abcdef0"
    )
    error_message = "기본 구성은 모니터링 1대(AZ B), etcd 감시 노드 1대, /api 경로 규칙, Ubuntu AMI를 사용해야 합니다."
  }

  assert {
    condition = (
      alltrue([
        for data in concat(values(local.workload_user_data), [local.node_user_data]) :
        length(base64gzip(data)) <= 21800 &&
        jsonencode(yamldecode(data).runcmd) == jsonencode(local.telegraf_start) &&
        strcontains(data, "/etc/os-release") &&
        strcontains(data, "/etc/apt/sources.list.d/ubuntu.sources")
      ])
    )
    error_message = "서비스와 etcd EC2는 user data 한도 안에서 OS를 감지하는 Telegraf 설치를 실행해야 합니다."
  }

  assert {
    condition = (
      alltrue([for node in values(var.instances) : node.ssh_user == "ubuntu"]) &&
      var.target_architecture.ssh_user == "ubuntu" &&
      var.telegram_ssm_prefix == "/albatross-amazon/telegram"
    )
    error_message = "SSH 사용자는 ubuntu, Telegram 경로는 Amazon 구성과 같은 /albatross-amazon/telegram 이어야 합니다."
  }
}
