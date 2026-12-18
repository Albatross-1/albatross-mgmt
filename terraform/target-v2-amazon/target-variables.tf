# ============================================================
# [읽는 순서 3/19] target-variables.tf
# 이전 파일: variables.tf  →  다음 파일: auto-defaults.tf
# 이 파일이 만드는 것: AWS에 만드는 물건은 없습니다.
#   - variable "target_architecture": "새 구성"(DB 이중화 + etcd 투표 서버 + 모니터링 서버)을 켜는 입력 빈칸
#   - locals: 새 구성이 켜졌는지, 모니터링 서브넷·IP 같은 계산값
# 알아야 할 것:
#   - 이름이 target- 으로 시작하는 파일(6, 8, 11, 13, 18번)은 이 빈칸이 null이 아닐 때만 물건을 만듭니다.
#   - 기본값이 들어 있으므로 아무것도 안 적으면 새 구성이 켜집니다.
#   - validation, can, regex, length, alltrue, contains, flatten 등 ← 2 variables.tf 에서 설명
#   - AZ·서브넷·NAT·etcd ← 1 team.auto.tfvars 그림
# ============================================================

# [새 구성안] target_architecture 기본값으로 아래 target-*.tf 자원이 켜집니다.
# null로 바꾸면 이 자원들은 만들지 않습니다.
# 쉽게 말해: 이 빈칸이 새 구성 전체의 "전원 스위치"입니다. terraform.tfvars 에 target_architecture = null 이라고 적으면 꺼집니다.
variable "target_architecture" {
  description = "공개 ALB가 Web·API로 직접 전달, PostgreSQL 이중화(Patroni+etcd), 모니터링(Prometheus·Grafana·Loki) 서버 구성을 켜는 입력입니다."
  type = object({
    witness_availability_zone = string                       # etcd 3번이 들어갈 제3 가용 영역
    witness_db_cidr           = string                       # 제3 AZ 프라이빗 DB 서브넷
    monitoring_cidr           = optional(string, null)       # 제3 AZ(B) 모니터링 서브넷. 비우면 VPC 대역의 x.x.32.0/24(예: 10.40.32.0/24)
    ami_id                    = optional(string, null)       # etcd·모니터링 EC2용 AMI. 비우면 최신 Amazon Linux 2023
    ssh_user                  = optional(string, "ec2-user") # etcd·모니터링 서버 SSH 사용자. 기본 ec2-user
    witness_instance_type     = optional(string, "t3.micro") # etcd 투표 서버 크기. 투표만 해서 가장 작은 급
    monitoring_instance_type  = optional(string, "t3.small") # 모니터링 서버 크기
    monitoring_volume_gib     = optional(number, 20)         # 모니터링 데이터 디스크 크기(GiB). 기본 20
  })
  # 기본값: 꼭 적어야 하는 두 칸만 채움. 나머지 칸은 위 optional 기본값으로 채워집니다.
  default = {
    witness_availability_zone = "ap-northeast-2b" # 제3 AZ = 2b (web·api·db는 2a·2c)
    witness_db_cidr           = "10.40.22.0/24"   # 10.40.22.0 ~ 10.40.22.255
  }

  # 검사 1: 새 구성을 켰다면 NAT 켜짐 + regional NAT + SSM 관리 켜짐이어야 함
  #   흐름: target_architecture가 null이면 → true(검사 안 함), 아니면 세 조건을 && 로 확인
  #   왜: 6 target-network.tf 가 regional NAT(aws_nat_gateway.regional[0])로 길을 내고,
  #       11·13번의 새 서버들은 SSM 권한(9 ssm.tf)을 전제로 만들기 때문입니다.
  # 기본값으로 계산: enable_nat = true && "regional" == "regional" && enable_ssm_management = true → true → 통과
  validation {
    condition = var.target_architecture == null ? true : (
      var.enable_nat && var.nat_availability_mode == "regional" && var.enable_ssm_management
    )
    error_message = "target_architecture requires enable_nat=true, regional NAT, and SSM management."
  }

  # 검사 2: 제3 AZ가 같은 리전 안에 있고, web·api·db가 쓰는 두 AZ와 다른가
  #   1) startswith("ap-northeast-2b", "ap-northeast-2") → true
  #   2) [for z in values(var.zones) : z.availability_zone] → ["ap-northeast-2a", "ap-northeast-2c"]
  #      contains(그 목록, "ap-northeast-2b") → false →  ! (부정, 파이썬 not) → true
  #   1·2 모두 true → 통과
  validation {
    condition = var.target_architecture == null ? true : (
      startswith(var.target_architecture.witness_availability_zone, var.aws_region) &&
      !contains([for z in values(var.zones) : z.availability_zone], var.target_architecture.witness_availability_zone)
    )
    error_message = "Use a third availability zone for the etcd witness and the monitoring server."
  }

  # 검사 3: monitoring_cidr를 적었다면 올바른 CIDR이고 witness_db_cidr와 달라야 함
  #   null 검사가 두 겹: 새 구성이 꺼져 있으면 true, monitoring_cidr를 안 적었으면 true
  #   적었다면: can(cidrnetmask(...)) (올바른 CIDR인가) && 값 != witness_db_cidr (서로 다른가)
  # 기본값으로 계산: monitoring_cidr = null → true → 통과
  validation {
    condition = var.target_architecture == null ? true : (
      var.target_architecture.monitoring_cidr == null ? true : (
        can(cidrnetmask(var.target_architecture.monitoring_cidr)) &&
        var.target_architecture.monitoring_cidr != var.target_architecture.witness_db_cidr
      )
    )
    error_message = "monitoring_cidr must be a valid CIDR different from witness_db_cidr."
  }

  # 검사 4: 대기 DB(db_standby)가 정확히 1대이고, 운영 DB(db)와 다른 AZ에 있는가
  #   1) [for n in values(var.instances) : n if n.role == "db_standby"] → [db-c] → length 1 → true
  #   2) 대기 DB s마다, 운영 DB d마다 s.zone != d.zone
  #        s = db-c(zone "c"), d = db-a(zone "a") → "c" != "a" → true
  #        → [[true]] → flatten → [true] → alltrue → true
  #   1·2 모두 true → 통과. 같은 AZ에 두면 그 AZ가 멈출 때 DB 두 대가 함께 멈추므로 막습니다.
  validation {
    condition = var.target_architecture == null ? true : (
      length([for n in values(var.instances) : n if n.role == "db_standby"]) == 1 &&
      alltrue(flatten([
        for s in values(var.instances) : [
          for d in values(var.instances) : s.zone != d.zone if d.role == "db"
        ] if s.role == "db_standby"
      ]))
    )
    error_message = "Add exactly one db_standby instance in the zone other than the db instance."
  }
}

# locals 블록 = 계산해 둔 값. 다른 파일에서 local.이름 으로 꺼내 씁니다(파이썬의 변수 대입과 비슷).
locals {
  target_enabled = var.target_architecture != null # 새 구성이 켜졌나? 기본값 → true
  # count에 넣을 숫자: 켜졌으면 1(한 개 만듦), 꺼졌으면 0(안 만듦). 기본값 → 1
  # count는 5 network.tf 에서 설명합니다.
  target_count = local.target_enabled ? 1 : 0
  # 모니터링 서버: 제3 AZ(B)에 1대. etcd witness와 같은 가용 영역(witness_availability_zone)에 두고,
  # AZ A·C의 모든 서버가 이 한 대로 지표·로그를 보냅니다. 키 "b"는 리소스 주소·이름(monitoring-b)에 씁니다.
  # 처음 나오는 함수:
  #   coalesce(a, b, ...) = 앞에서부터 보고 비어 있지 않은(null·"" 아닌) 첫 값
  #                         (파이썬: next(x for x in (a, b) if x not in (None, "")))
  #   cidrsubnet(범위, 늘릴 비트, 번호) = 큰 범위를 잘게 나눈 조각 중 몇 번째
  #       cidrsubnet("10.40.0.0/16", 8, 32) → /16에 8을 더해 /24 조각들로 나누고, 그중 32번째 → "10.40.32.0/24"
  # 기본값으로 계산: coalesce(null, "10.40.32.0/24") → "10.40.32.0/24"
  #   → monitoring = { b = "10.40.32.0/24" }   (꺼져 있으면 {} 빈 사전)
  monitoring = local.target_enabled ? {
    b = coalesce(var.target_architecture.monitoring_cidr, cidrsubnet(local.vpc_cidr, 8, 32))
  } : {}
  # 모니터링 서버의 고정 IP: 서브넷의 10번째 주소
  #   { for zone, cidr in 사전 : zone => 식 } = 파이썬 {zone: 식 for zone, cidr in 사전.items()} (사전 컴프리헨션)
  #   기본값: { b = cidrhost("10.40.32.0/24", 10) } → { b = "10.40.32.10" }
  monitoring_ips = { for zone, cidr in local.monitoring : zone => cidrhost(cidr, 10) }
  # 모니터링 서버가 들어갈 AZ. 기본값: keys(local.monitoring) → ["b"] → { b = "ap-northeast-2b" }
  monitoring_az = { for zone in keys(local.monitoring) : zone => var.target_architecture.witness_availability_zone }
  # PostgreSQL 데이터 노드(운영 + 대기)
  # 쉽게 말해: instances 중 새 구성이 켜져 있고 역할이 db 또는 db_standby인 서버만 골라 둡니다.
  #   기본값: { db-a = {...}, db-c = {...} }
  #   쓰는 곳: 11 target-database.tf(NLB 대상), 18 target-outputs.tf(etcd 멤버 목록)
  db_data_nodes = {
    for name, node in var.instances : name => node
    if local.target_enabled && contains(["db", "db_standby"], node.role)
  }
}
