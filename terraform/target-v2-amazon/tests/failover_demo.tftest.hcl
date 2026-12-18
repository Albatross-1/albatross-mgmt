# ============================================================
# [읽는 순서 19/19] tests/failover_demo.tftest.hcl  (19번 안에서 4/7)
# 이전 파일: tests/ec2_timezone.tftest.hcl  →  다음 파일: tests/monitoring_az_b.tftest.hcl
# 이 파일이 AWS에 만드는 것: 없습니다(자동 검사 파일).
#   확인하는 것: 장애 시연 준비물(FIS 역할·정책·템플릿)이 서비스 서버마다 "한 대만 중지"로 만들어지는지,
#               시연을 끄면 아무것도 만들지 않는지
# 알아야 할 것:
#   - run·assert·mock_provider ← tests/database_backup.tftest.hcl,  override_resource ← tests/database_restore.tftest.hcl
#   - 검사 대상: 16 failover-demo.tf
# ============================================================

# 가짜 공급자 설정(← tests/database_backup.tftest.hcl). aws_ami 항목은 코드가 쓰지 않음(← tests/ec2_timezone.tftest.hcl)
mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_data "aws_partition" {
    defaults = { partition = "aws" }
  }
  mock_data "aws_ssm_parameter" {
    defaults = { value = "ami-0123456789abcdef0" }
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
  ssh_public_key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFixtureFixtureFixtureFixtureFixtureFixtu fixture" # 가짜 공개 키
}

# 검사 1: 기본값(시연 켜짐)일 때
#   1) FIS 역할 1개, 정책 1개, 템플릿 6개(web-a, web-c, api-a, api-c, db-a, db-c)
#   2) 템플릿마다(for key, t in ...):
#      - 그 서버 역할이 web·api·db·db_standby 중 하나
#      - target 블록 1개, 종류 "aws:ec2:instance", 대상 ARN 1개(= 한 대만)
#      - action 블록 1개, 동작 "aws:ec2:stop-instances"
#      - parameter 1개, skipOsShutdown = "false"(OS 정상 종료 후 중지)
#   one(목록) ← 10 telegraf.tf. 블록(target, action, parameter)은 목록으로 보여서 one()으로 하나를 꺼냄
run "demo_targets_only_workload_nodes" {
  command = plan
  assert {
    condition = (
      length(aws_iam_role.demo) == 1 &&
      length(aws_iam_role_policy.demo) == 1 &&
      length(aws_fis_experiment_template.demo) == 6 &&
      alltrue([for key, t in aws_fis_experiment_template.demo :
        contains(["web", "api", "db", "db_standby"], var.instances[key].role) &&
        length(t.target) == 1 && one(t.target).resource_type == "aws:ec2:instance" &&
        length(one(t.target).resource_arns) == 1 &&
        length(t.action) == 1 && one(t.action).action_id == "aws:ec2:stop-instances" &&
        length(one(t.action).parameter) == 1 &&
        one(one(t.action).parameter).key == "skipOsShutdown" && one(one(t.action).parameter).value == "false"
      ])
    )
    error_message = "서비스 EC2마다 한 대만 중지하는 템플릿이 필요합니다."
  }
}

# 검사 2: 시연을 끄면 역할·템플릿이 0개인가
run "no_recovery_resources_when_disabled" {
  command = plan
  variables {
    enable_failover_demo = false # 시연 끔
  }
  assert {
    condition     = length(aws_iam_role.demo) == 0 && length(aws_fis_experiment_template.demo) == 0
    error_message = "시연을 끄면 복구 역할과 템플릿을 만들지 않습니다."
  }
}
