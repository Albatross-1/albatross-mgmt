mock_provider "aws" {
  mock_resource "aws_ebs_volume" {
    override_during = plan
    defaults        = { id = "vol-0123456789abcdef0" }
  }
  mock_data "aws_availability_zones" {
    defaults = { names = ["ap-northeast-2a", "ap-northeast-2b", "ap-northeast-2c"] }
  }
  mock_data "aws_ami" {
    defaults = { id = "ami-0123456789abcdef0" }
  }
}
mock_provider "archive" {}
variables {
  public_hostname = null
  dns_zone_id     = null
  project         = "test1842"
  aws_region      = "ap-northeast-2"
  ssh_public_key  = "ssh-ed25519 mock"
}
run "central_monitoring" {
  command = plan
  assert {
    condition     = length(aws_instance.node) == 6 && length(aws_instance.etcd_witness) == 1 && length(aws_instance.monitoring) == 1 && aws_subnet.monitoring["b"].availability_zone == "ap-northeast-2b" && aws_subnet.witness[0].availability_zone == "ap-northeast-2b"
    error_message = "Expected six workloads and monitoring plus witness in B."
  }
  assert {
    condition     = local.workload_loki_ips == { a = "10.91.32.10", c = "10.91.32.10" } && !strcontains(local.monitoring_files["b"]["/etc/systemd/system/alertmanager.service"], "--cluster.peer")
    error_message = "Both service zones must use Loki B and Alertmanager must run standalone."
  }
}
run "previous_inputs" {
  command = plan
  variables {
    monitoring_cidrs = { a = "10.91.30.0/24", c = "10.91.31.0/24" }
  }
  assert {
    condition     = length(local.monitoring) == 1 && local.monitoring["b"] == "10.91.32.0/24"
    error_message = "Legacy inputs should use the new subnet."
  }
}
run "custom_subnet" {
  command = plan
  variables {
    monitoring_cidrs = { b = "10.91.40.0/24" }
  }
  assert {
    condition     = local.monitoring_ips["b"] == "10.91.40.10"
    error_message = "Respect custom CIDR."
  }
}
run "disabled" {
  command = plan
  variables {
    monitoring_cidrs = {}
  }
  assert {
    condition     = length(aws_instance.monitoring) == 0 && length(local.workload_loki_ips) == 0
    error_message = "Empty map disables monitoring."
  }
}
run "legacy_without_ha" {
  command = plan
  variables {
    enable_database_ha = false
  }
  assert {
    condition     = length(aws_instance.monitoring) == 2 && local.workload_loki_ips["c"] == "10.91.31.10"
    error_message = "Preserve the non-HA deployment."
  }
}
run "demo_targets_only_workload_nodes" {
  command = plan
  assert {
    condition = (
      length(aws_iam_role.demo) == 1 &&
      length(aws_iam_role_policy.demo) == 1 &&
      length(aws_fis_experiment_template.demo) == 6 &&
      alltrue([for key, t in aws_fis_experiment_template.demo :
        contains(["web", "api", "db", "db_standby"], local.instances[key].role) &&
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
