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
  ssh_public_key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFixtureFixtureFixtureFixtureFixtureFixtu fixture"
}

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

run "no_recovery_resources_when_disabled" {
  command = plan
  variables {
    enable_failover_demo = false
  }
  assert {
    condition     = length(aws_iam_role.demo) == 0 && length(aws_fis_experiment_template.demo) == 0
    error_message = "시연을 끄면 복구 역할과 템플릿을 만들지 않습니다."
  }
}
