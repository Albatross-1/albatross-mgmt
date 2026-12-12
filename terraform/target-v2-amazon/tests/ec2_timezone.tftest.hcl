# 모든 EC2가 첫 부팅부터 한국 시간을 쓰고, 부팅 설정이 EC2 한도 안에 드는지 확인합니다.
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

# 모니터링 부팅 설정에 들어가는 EBS 볼륨 ID를 plan 단계에서 채웁니다.
override_resource {
  target          = aws_ebs_volume.monitoring
  override_during = plan
  values          = { id = "vol-0123456789abcdef0" }
}

variables {
  # 테스트용 공개 키입니다.
  ssh_public_key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFixtureFixtureFixtureFixtureFixtureFixtu fixture"
}

run "all_servers_boot_in_seoul_time" {
  command = plan

  assert {
    condition = alltrue([
      for config in concat(values(local.workload_user_data), [local.node_user_data], values(local.monitoring_cloud_config)) :
      try(yamldecode(config).timezone, "") == "Asia/Seoul"
    ])
    error_message = "Web·API·DB·etcd·모니터링 서버의 첫 부팅 시간대는 모두 Asia/Seoul이어야 합니다."
  }

  assert {
    condition = (
      length(local.workload_user_data) == length(var.instances) &&
      length(local.monitoring_cloud_config) == 2 &&
      alltrue([for data in values(local.monitoring_user_data) : length(data) <= 21800])
    )
    error_message = "모든 서버에 부팅 설정이 있어야 하며 모니터링 user data는 EC2 한도를 넘지 않아야 합니다."
  }
}
