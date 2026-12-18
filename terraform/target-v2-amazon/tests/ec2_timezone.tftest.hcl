# ============================================================
# [읽는 순서 19/19] tests/ec2_timezone.tftest.hcl  (19번 안에서 3/7)
# 이전 파일: tests/database_restore.tftest.hcl  →  다음 파일: tests/failover_demo.tftest.hcl
# 이 파일이 AWS에 만드는 것: 없습니다(자동 검사 파일).
#   확인하는 것: 모든 서버(web·api·db 6대, etcd 1대, 모니터링 1대)의 첫 부팅 시간대가 Asia/Seoul인지,
#               모니터링 user_data가 한도 안인지
# 알아야 할 것:
#   - run·assert·mock_provider ← tests/database_backup.tftest.hcl,  override_resource ← tests/database_restore.tftest.hcl
#   - 검사 대상: 10 telegraf.tf(workload_user_data, node_user_data), 13 target-monitoring.tf(monitoring_cloud_config)
# ============================================================

# 모든 EC2가 첫 부팅부터 한국 시간을 쓰고, 부팅 설정이 EC2 한도 안에 드는지 확인합니다.
mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }

  mock_data "aws_partition" {
    defaults = { partition = "aws" }
  }

  # 참고: 지금 코드에는 data "aws_ami" 가 없어서 이 설정은 쓰이지 않습니다.
  #   AMI는 data "aws_ssm_parameter"(4 auto-defaults.tf)로 조회하고, 그 값은 가짜 공급자가 임의 글자로 채웁니다.
  mock_data "aws_ami" {
    defaults = { id = "ami-0123456789abcdef0" }
  }
}

mock_provider "http" {}
mock_provider "tls" {}

# 모니터링 부팅 설정에 들어가는 EBS 볼륨 ID를 plan 단계에서 채웁니다.
# 쉽게 말해: 지금 코드의 모니터링 부팅 설정(13 target-monitoring.tf)에는 볼륨 ID가 들어가지 않고
#   디스크를 /dev/sdf 라는 이름으로 찾습니다. 이 블록은 plan 중 볼륨 ID를 고정값으로 채워 둘 뿐입니다.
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

  # 검사 1: 부팅 설정 8개 모두 timezone이 "Asia/Seoul"인가
  #   concat(web·api·db 6개, [etcd 1개], 모니터링 1개) → 8개
  #   yamldecode(글자) = YAML 글자를 값으로 읽기(파이썬 yaml.safe_load). 첫 줄 #cloud-config 는 YAML 주석이라 무시됨
  #   try(yamldecode(config).timezone, "") → timezone 칸이 없으면 오류 대신 "" → 비교에서 false
  assert {
    condition = alltrue([
      for config in concat(values(local.workload_user_data), [local.node_user_data], values(local.monitoring_cloud_config)) :
      try(yamldecode(config).timezone, "") == "Asia/Seoul"
    ])
    error_message = "Web·API·DB·etcd·모니터링 서버의 첫 부팅 시간대는 모두 Asia/Seoul이어야 합니다."
  }

  # 검사 2: 부팅 설정 개수와 크기
  #   1) 서비스 서버 부팅 설정 수 == 서버 수 → 6 == 6
  #   2) 모니터링 부팅 설정 1개
  #   3) 모니터링 user_data(base64 글자 수)가 모두 21800 이하(← 13 target-monitoring.tf 의 precondition과 같은 기준)
  assert {
    condition = (
      length(local.workload_user_data) == length(var.instances) &&
      length(local.monitoring_cloud_config) == 1 &&
      alltrue([for data in values(local.monitoring_user_data) : length(data) <= 21800])
    )
    error_message = "모든 서버에 부팅 설정이 있어야 하며 모니터링 user data는 EC2 한도를 넘지 않아야 합니다."
  }
}
