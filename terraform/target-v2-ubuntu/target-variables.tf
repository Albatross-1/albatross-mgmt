# 새 팀 스택은 V2 구성을 사용합니다. 명시적인 null은 기존 구성을 유지합니다.
variable "target_architecture" {
  description = "Web→Internal ALB→HAProxy→API, PostgreSQL 이중화(Patroni+etcd), 모니터링 서버 구성을 켜는 입력입니다."
  type = object({
    witness_availability_zone = string      # etcd 3번이 들어갈 제3 가용 영역
    witness_db_cidr           = string      # 제3 AZ 프라이빗 DB 서브넷
    monitoring_cidrs          = map(string) # zones의 키별 프라이빗 모니터링 서브넷 { a = "...", c = "..." }
    ami_id                    = string      # etcd·모니터링 EC2용 Ubuntu 24.04 LTS AMI
    ssh_user                  = optional(string, "ubuntu")
    witness_instance_type     = optional(string, "t3.micro")
    monitoring_instance_type  = optional(string, "t3.small")
    monitoring_volume_gib     = optional(number, 20)
    proxy_count               = optional(number, 2)
  })
  # 입력 생략과 기존 구성의 명시적인 null을 구분합니다.
  default = {
    witness_availability_zone = "__team_default__"
    witness_db_cidr           = ""
    monitoring_cidrs          = {}
    ami_id                    = ""
  }

  validation {
    condition = var.target_architecture == null ? true : (
      var.target_architecture.witness_availability_zone == "__team_default__" ? true :
      local.enable_nat && local.nat_availability_mode == "regional" && var.enable_ssm_management &&
      !var.enable_az_priority && !var.enable_dedicated_ingress
    )
    error_message = "target_architecture requires enable_nat=true, regional NAT, SSM management, and the legacy enable_az_priority / enable_dedicated_ingress turned off."
  }

  validation {
    condition = var.target_architecture == null ? true : (
      var.target_architecture.witness_availability_zone == "__team_default__" ? true :
      startswith(var.target_architecture.witness_availability_zone, var.aws_region) &&
      !contains([for z in values(local.zones) : z.availability_zone], var.target_architecture.witness_availability_zone) &&
      length(var.target_architecture.monitoring_cidrs) == 2 &&
      length(setsubtract(keys(var.target_architecture.monitoring_cidrs), local.zone_keys)) == 0
    )
    error_message = "Use a third availability zone for the etcd witness and give one monitoring CIDR for each of the two zone keys."
  }

  validation {
    condition = var.target_architecture == null ? true : (
      var.target_architecture.witness_availability_zone == "__team_default__" ? true :
      length([for n in values(local.instances) : n if n.role == "db_standby"]) == 1 &&
      alltrue(flatten([
        for s in values(local.instances) : [
          for d in values(local.instances) : s.zone != d.zone if d.role == "db"
        ] if s.role == "db_standby"
      ]))
    )
    error_message = "Add exactly one db_standby instance in the zone other than the db instance."
  }
}

locals {
  target_enabled = local.target_architecture != null
  target_count   = local.target_enabled ? 1 : 0
  # 모니터링 서버: AZ별 1대. IP는 서로의 설정에 미리 넣을 수 있도록 고정합니다.
  monitoring     = local.target_enabled ? local.target_architecture.monitoring_cidrs : {}
  monitoring_ips = { for zone, cidr in local.monitoring : zone => cidrhost(cidr, 10) }
  # PostgreSQL 데이터 노드(운영 + 대기)
  db_data_nodes = {
    for name, node in local.instances : name => node
    if local.target_enabled && contains(["db", "db_standby"], node.role)
  }
}
