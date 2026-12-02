# [새 구성안] target_architecture 값을 넣으면 아래 target-*.tf 자원이 켜집니다.
# 값을 넣지 않으면(null) 기존 팀 구성은 그대로입니다.
variable "target_architecture" {
  description = "공개 ALB가 Web·API로 직접 전달, PostgreSQL 이중화(Patroni+etcd), 모니터링(Prometheus·Grafana·Loki) 서버 구성을 켜는 입력입니다."
  type = object({
    witness_availability_zone = string # etcd 3번이 들어갈 제3 가용 영역
    witness_db_cidr           = string # 제3 AZ 프라이빗 DB 서브넷
    monitoring_cidrs          = map(string) # zones의 키별 프라이빗 모니터링 서브넷 { a = "...", c = "..." }
    monitoring_witness_cidr   = optional(string, null) # 제3 AZ(B)의 모니터링 서브넷. 넣으면 모니터링 서버가 3대(a, b, c)가 됩니다.
    ami_id                    = string # etcd·모니터링 EC2용 AL2023 AMI
    ssh_user                  = optional(string, "ec2-user")
    witness_instance_type     = optional(string, "t3.micro")
    monitoring_instance_type  = optional(string, "t3.small")
    monitoring_volume_gib     = optional(number, 20)
  })
  default = null

  validation {
    condition = var.target_architecture == null ? true : (
      var.enable_nat && var.nat_availability_mode == "regional" && var.enable_ssm_management &&
      !var.enable_az_priority && !var.enable_dedicated_ingress
    )
    error_message = "target_architecture requires enable_nat=true, regional NAT, SSM management, and the legacy enable_az_priority / enable_dedicated_ingress turned off."
  }

  validation {
    condition = var.target_architecture == null ? true : (
      startswith(var.target_architecture.witness_availability_zone, var.aws_region) &&
      !contains([for z in values(var.zones) : z.availability_zone], var.target_architecture.witness_availability_zone) &&
      length(var.target_architecture.monitoring_cidrs) == 2 &&
      length(setsubtract(keys(var.target_architecture.monitoring_cidrs), keys(var.zones))) == 0
    )
    error_message = "Use a third availability zone for the etcd witness and give one monitoring CIDR for each of the two zone keys."
  }

  validation {
    condition = var.target_architecture == null ? true : (
      var.target_architecture.monitoring_witness_cidr == null ? true : (
        can(cidrnetmask(var.target_architecture.monitoring_witness_cidr)) &&
        !contains(keys(var.zones), "b") &&
        var.target_architecture.monitoring_witness_cidr != var.target_architecture.witness_db_cidr
      )
    )
    error_message = "monitoring_witness_cidr must be a valid CIDR different from witness_db_cidr, and the zones keys must not use the name \"b\" (reserved for the third-AZ monitoring server)."
  }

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

locals {
  target_enabled = var.target_architecture != null
  target_count   = local.target_enabled ? 1 : 0
  # 모니터링 서버: AZ별 1대(a, c) + 제3 AZ(b) 1대. IP는 서로의 설정에 미리 넣을 수 있도록 고정합니다.
  # b는 etcd witness와 같은 가용 영역(witness_availability_zone)에 만들어져 a·c가 모두 죽어도 살아 있습니다.
  monitoring = local.target_enabled ? merge(
    var.target_architecture.monitoring_cidrs,
    { for k, v in { b = var.target_architecture.monitoring_witness_cidr } : k => v if v != null }
  ) : {}
  monitoring_ips = { for zone, cidr in local.monitoring : zone => cidrhost(cidr, 10) }
  monitoring_az = local.target_enabled ? merge(
    { for zone in keys(var.target_architecture.monitoring_cidrs) : zone => var.zones[zone].availability_zone },
    { for k, v in { b = var.target_architecture.witness_availability_zone } : k => v if var.target_architecture.monitoring_witness_cidr != null }
  ) : {}
  # PostgreSQL 데이터 노드(운영 + 대기)
  db_data_nodes = {
    for name, node in var.instances : name => node
    if local.target_enabled && contains(["db", "db_standby"], node.role)
  }
}
