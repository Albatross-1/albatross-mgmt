# 모니터링 서버는 제3 AZ(B)에 1대만 두고, AZ A·C의 모든 서버가 이 한 대로 로그를 보내는지 확인합니다.
#  - 모니터링 서브넷(10.92.32.0/24)이 VPC 안에 있고 기존 서브넷(tier·witness, 이전 monitoring a·c)과 겹치지 않는지
#  - 이전 tfvars에 남은 monitoring_cidrs(a·c)가 있어도 그대로 plan 되는지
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

run "single_monitoring_server_in_az_b" {
  command = plan

  assert {
    condition = (
      keys(aws_instance.monitoring) == ["b"] &&
      length(aws_ebs_volume.monitoring) == 1 &&
      length(aws_volume_attachment.monitoring) == 1 &&
      length(aws_route_table_association.monitoring) == 1 &&
      aws_subnet.monitoring["b"].availability_zone == var.target_architecture.witness_availability_zone &&
      aws_ebs_volume.monitoring["b"].availability_zone == var.target_architecture.witness_availability_zone &&
      aws_subnet.monitoring["b"].cidr_block == "10.92.32.0/24" &&
      aws_instance.monitoring["b"].private_ip == "10.92.32.10"
    )
    error_message = "모니터링 서버는 witness와 같은 AZ B의 10.92.32.0/24에 1대(10.92.32.10)만 있어야 합니다."
  }

  # 새 대역은 VPC 안에 있고, 지금 있는 서브넷과 이전 모니터링 a·c 서브넷(교체 중 잠시 함께 존재)과 겹치지 않아야 합니다.
  # 두 대역의 짧은 접두사 길이로 네트워크 주소를 맞춰 보아 같으면 겹치는 것입니다.
  assert {
    condition = (
      cidrhost("${cidrhost(aws_subnet.monitoring["b"].cidr_block, 0)}/${split("/", aws_vpc.project.cidr_block)[1]}", 0) == cidrhost(aws_vpc.project.cidr_block, 0) &&
      alltrue([
        for other in concat([for s in aws_subnet.tier : s.cidr_block], aws_subnet.witness[*].cidr_block, ["10.92.30.0/24", "10.92.31.0/24"]) :
        cidrhost("${cidrhost(other, 0)}/${min(tonumber(split("/", other)[1]), tonumber(split("/", aws_subnet.monitoring["b"].cidr_block)[1]))}", 0) !=
        cidrhost("${cidrhost(aws_subnet.monitoring["b"].cidr_block, 0)}/${min(tonumber(split("/", other)[1]), tonumber(split("/", aws_subnet.monitoring["b"].cidr_block)[1]))}", 0)
      ]) &&
      length(aws_subnet.tier) == 6
    )
    error_message = "모니터링 서브넷이 VPC 밖에 있거나 기존 서브넷(tier, witness, 이전 monitoring a·c)과 겹칩니다."
  }

  # AZ A·C의 모든 Web·API·DB가 모니터링 b의 Loki 한 곳으로 로그를 보냅니다.
  assert {
    condition = (
      toset([for node in values(var.instances) : node.zone]) == toset(["a", "c"]) &&
      alltrue([
        for name, data in local.workload_user_data :
        strcontains(data, "http://10.92.32.10:3100") && !strcontains(data, "10.92.30.10") && !strcontains(data, "10.92.31.10")
      ]) &&
      output.target_architecture.loki_push_urls == ["http://10.92.32.10:3100/loki/api/v1/push"]
    )
    error_message = "AZ와 상관없이 모든 서비스 EC2의 로그 주소는 모니터링 b(10.92.32.10:3100)여야 합니다."
  }

  # 모니터링끼리 쓰던 규칙과 Grafana 알림 클러스터(gossip) 설정이 없어야 합니다.
  assert {
    condition = (
      length(setintersection(keys(local.flows), ["mon-prometheus", "mon-grafana", "mon-cluster", "mon-loki"])) == 0 &&
      !strcontains(local.monitoring_cloud_config["b"], "ha_peers") &&
      alltrue([for flow in ["logs-web", "logs-api", "logs-db", "logs-etcd", "metrics-web", "metrics-api", "metrics-db", "metrics-etcd"] : contains(keys(local.flows), flow)])
    )
    error_message = "모니터링 1대 구성에는 모니터링끼리의 규칙·gossip이 없고, 수집 규칙(logs-*, metrics-*)은 남아 있어야 합니다."
  }
}

run "old_tfvars_with_monitoring_cidrs_still_plans" {
  command = plan

  variables {
    target_architecture = {
      witness_availability_zone = "ap-northeast-2b"
      witness_db_cidr           = "10.92.22.0/24"
      monitoring_cidrs          = { a = "10.92.30.0/24", c = "10.92.31.0/24" }
    }
  }

  assert {
    condition     = keys(aws_subnet.monitoring) == ["b"] && aws_subnet.monitoring["b"].cidr_block == "10.92.32.0/24"
    error_message = "이전 monitoring_cidrs가 남아 있어도 모니터링은 AZ B의 기본 대역 1대여야 합니다."
  }
}

run "explicit_monitoring_cidr_is_used" {
  command = plan

  variables {
    target_architecture = {
      witness_availability_zone = "ap-northeast-2b"
      witness_db_cidr           = "10.92.22.0/24"
      monitoring_cidr           = "10.92.40.0/24"
    }
  }

  assert {
    condition     = aws_subnet.monitoring["b"].cidr_block == "10.92.40.0/24" && aws_instance.monitoring["b"].private_ip == "10.92.40.10"
    error_message = "monitoring_cidr를 넣으면 그 대역에 모니터링 서버를 만들어야 합니다."
  }
}
