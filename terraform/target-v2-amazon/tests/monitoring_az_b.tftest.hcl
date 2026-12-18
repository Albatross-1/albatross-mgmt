# ============================================================
# [읽는 순서 19/19] tests/monitoring_az_b.tftest.hcl  (19번 안에서 5/7)
# 이전 파일: tests/failover_demo.tftest.hcl  →  다음 파일: tests/ssm_ready.tftest.hcl
# 이 파일이 AWS에 만드는 것: 없습니다(자동 검사 파일).
#   확인하는 것: 모니터링 서버가 제3 AZ(b)에 1대(10.40.32.10)만 있고, 서브넷이 다른 서브넷과 겹치지 않으며,
#               모든 서버가 그 한 대로 로그를 보내는지. 옛 입력값·직접 지정한 대역에서도 잘 되는지
# 알아야 할 것:
#   - run·assert·mock_provider ← tests/database_backup.tftest.hcl,  override_resource ← tests/database_restore.tftest.hcl
#   - cidrhost·split ← 2 variables.tf,  cidrsubnet ← 3 target-variables.tf
#   - 검사 대상: 3 target-variables.tf, 6 target-network.tf, 8 target-security.tf, 10 telegraf.tf, 13·18번
# ============================================================

# 모니터링 서버는 제3 AZ(B)에 1대만 두고, AZ A·C의 모든 서버가 이 한 대로 로그를 보내는지 확인합니다.
#  - 모니터링 서브넷(10.40.32.0/24)이 VPC 안에 있고 기존 서브넷(tier·witness, 이전 monitoring a·c)과 겹치지 않는지
#  - 이전 tfvars에 남은 monitoring_cidrs(a·c)가 있어도 그대로 plan 되는지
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

# 검사 묶음 1: 기본값일 때
run "single_monitoring_server_in_az_b" {
  command = plan

  # 1-1: 모니터링 관련 물건이 각 1개이고 위치·주소가 맞는가
  #   서버 키 목록 == ["b"], 디스크·디스크 연결·안내표 연결 각 1개,
  #   서브넷 AZ와 디스크 AZ == witness AZ(ap-northeast-2b),
  #   서브넷 = "10.40.32.0/24"(cidrsubnet("10.40.0.0/16", 8, 32)), 서버 IP = "10.40.32.10"(cidrhost(.., 10))
  assert {
    condition = (
      keys(aws_instance.monitoring) == ["b"] &&
      length(aws_ebs_volume.monitoring) == 1 &&
      length(aws_volume_attachment.monitoring) == 1 &&
      length(aws_route_table_association.monitoring) == 1 &&
      aws_subnet.monitoring["b"].availability_zone == var.target_architecture.witness_availability_zone &&
      aws_ebs_volume.monitoring["b"].availability_zone == var.target_architecture.witness_availability_zone &&
      aws_subnet.monitoring["b"].cidr_block == "10.40.32.0/24" &&
      aws_instance.monitoring["b"].private_ip == "10.40.32.10"
    )
    error_message = "모니터링 서버는 witness와 같은 AZ B의 10.40.32.0/24에 1대(10.40.32.10)만 있어야 합니다."
  }

  # 새 대역은 VPC 안에 있고, 지금 있는 서브넷과 이전 모니터링 a·c 서브넷(교체 중 잠시 함께 존재)과 겹치지 않아야 합니다.
  # 두 대역의 짧은 접두사 길이로 네트워크 주소를 맞춰 보아 같으면 겹치는 것입니다.
  # 쉽게 말해(1-2, 아래 줄은 문자열 끼워 넣기가 많아 안쪽에 주석을 달지 않음):
  #   처음 나오는 함수:
  #     min(a, b)       = 파이썬 min(a, b)
  #     tonumber("24")  = 글자를 숫자로. 파이썬 int("24")
  #     목록[*].칸       = 목록의 각 원소에서 그 칸만 모은 목록. 파이썬 [x.칸 for x in 목록]
  #   ① VPC 안에 있나: 모니터링 대역의 시작 주소를 VPC 크기(/16)로 잘라 본 네트워크 주소 == VPC 시작 주소
  #        cidrhost("10.40.32.0/16", 0) → "10.40.0.0" == cidrhost("10.40.0.0/16", 0) → "10.40.0.0" → true
  #   ② 겹치지 않나: 비교 대상 = tier 서브넷 6개 + witness 1개 + 옛 모니터링 "10.40.30.0/24", "10.40.31.0/24"
  #        두 대역 중 짧은 접두사(둘 다 /24 → 24)로 각각 잘라 네트워크 주소를 비교 → 다르면 안 겹침
  #        예) "10.40.22.0/24" vs "10.40.32.0/24" → "10.40.22.0" != "10.40.32.0" → true
  #   ③ tier 서브넷이 여전히 6개
  assert {
    condition = (
      cidrhost("${cidrhost(aws_subnet.monitoring["b"].cidr_block, 0)}/${split("/", aws_vpc.project.cidr_block)[1]}", 0) == cidrhost(aws_vpc.project.cidr_block, 0) &&
      alltrue([
        for other in concat([for s in aws_subnet.tier : s.cidr_block], aws_subnet.witness[*].cidr_block, ["10.40.30.0/24", "10.40.31.0/24"]) :
        cidrhost("${cidrhost(other, 0)}/${min(tonumber(split("/", other)[1]), tonumber(split("/", aws_subnet.monitoring["b"].cidr_block)[1]))}", 0) !=
        cidrhost("${cidrhost(aws_subnet.monitoring["b"].cidr_block, 0)}/${min(tonumber(split("/", other)[1]), tonumber(split("/", aws_subnet.monitoring["b"].cidr_block)[1]))}", 0)
      ]) &&
      length(aws_subnet.tier) == 6
    )
    error_message = "모니터링 서브넷이 VPC 밖에 있거나 기존 서브넷(tier, witness, 이전 monitoring a·c)과 겹칩니다."
  }

  # AZ A·C의 모든 Web·API·DB가 모니터링 b의 Loki 한 곳으로 로그를 보냅니다.
  # 쉽게 말해(1-3):
  #   ① 서비스 서버들의 zone 모음 == {"a", "c"}
  #   ② 서버 6대의 부팅 설정마다 "http://10.40.32.10:3100" 이 들어 있고, 옛 주소 10.40.30.10·10.40.31.10 은 없음
  #   ③ 18 target-outputs.tf 의 loki_push_urls == ["http://10.40.32.10:3100/loki/api/v1/push"]
  assert {
    condition = (
      toset([for node in values(var.instances) : node.zone]) == toset(["a", "c"]) &&
      alltrue([
        for name, data in local.workload_user_data :
        strcontains(data, "http://10.40.32.10:3100") && !strcontains(data, "10.40.30.10") && !strcontains(data, "10.40.31.10")
      ]) &&
      output.target_architecture.loki_push_urls == ["http://10.40.32.10:3100/loki/api/v1/push"]
    )
    error_message = "AZ와 상관없이 모든 서비스 EC2의 로그 주소는 모니터링 b(10.40.32.10:3100)여야 합니다."
  }

  # 모니터링끼리 쓰던 규칙과 Grafana 알림 클러스터(gossip) 설정이 없어야 합니다.
  # 쉽게 말해(1-4):
  #   setintersection(모음1, 모음2) = 두 모음의 공통 원소. 파이썬 set1 & set2
  #   ① 8 target-security.tf 의 규칙 이름 중 옛 이름(mon-prometheus, mon-grafana, mon-cluster, mon-loki)이 0개
  #   ② 모니터링 부팅 설정에 "ha_peers"(여러 대 Grafana를 묶는 설정) 글자가 없음
  #   ③ 수집 규칙 8개(logs-web ~ metrics-etcd)는 모두 있음
  assert {
    condition = (
      length(setintersection(keys(local.flows), ["mon-prometheus", "mon-grafana", "mon-cluster", "mon-loki"])) == 0 &&
      !strcontains(local.monitoring_cloud_config["b"], "ha_peers") &&
      alltrue([for flow in ["logs-web", "logs-api", "logs-db", "logs-etcd", "metrics-web", "metrics-api", "metrics-db", "metrics-etcd"] : contains(keys(local.flows), flow)])
    )
    error_message = "모니터링 1대 구성에는 모니터링끼리의 규칙·gossip이 없고, 수집 규칙(logs-*, metrics-*)은 남아 있어야 합니다."
  }
}

# 검사 2: 옛 입력값(monitoring_cidrs, AZ a·c에 모니터링 2대 두던 시절)이 남아 있어도 plan이 되는가
#   target_architecture 의 type(3 target-variables.tf)에 monitoring_cidrs 칸이 없으므로 이 칸은 버려지고,
#   monitoring_cidr가 비어 있어 기본 대역 10.40.32.0/24에 b 1대가 만들어져야 합니다.
run "old_tfvars_with_monitoring_cidrs_still_plans" {
  command = plan

  variables {
    target_architecture = {
      witness_availability_zone = "ap-northeast-2b"
      witness_db_cidr           = "10.40.22.0/24"
      monitoring_cidrs          = { a = "10.40.30.0/24", c = "10.40.31.0/24" } # 옛 입력 칸(지금은 없는 칸)
    }
  }

  assert {
    condition     = keys(aws_subnet.monitoring) == ["b"] && aws_subnet.monitoring["b"].cidr_block == "10.40.32.0/24"
    error_message = "이전 monitoring_cidrs가 남아 있어도 모니터링은 AZ B의 기본 대역 1대여야 합니다."
  }
}

# 검사 3: monitoring_cidr를 직접 적으면 그 대역을 쓰는가
#   coalesce("10.40.40.0/24", ...) → "10.40.40.0/24",  cidrhost("10.40.40.0/24", 10) → "10.40.40.10"
run "explicit_monitoring_cidr_is_used" {
  command = plan

  variables {
    target_architecture = {
      witness_availability_zone = "ap-northeast-2b"
      witness_db_cidr           = "10.40.22.0/24"
      monitoring_cidr           = "10.40.40.0/24" # 직접 지정한 모니터링 대역
    }
  }

  assert {
    condition     = aws_subnet.monitoring["b"].cidr_block == "10.40.40.0/24" && aws_instance.monitoring["b"].private_ip == "10.40.40.10"
    error_message = "monitoring_cidr를 넣으면 그 대역에 모니터링 서버를 만들어야 합니다."
  }
}
