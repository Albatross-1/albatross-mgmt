# 팀 공통값은 관리 VM에서 입력하는 Terraform 변수와 별도로 관리합니다.
variable "team_defaults" {
  description = "기존 관리 VM의 개별 입력을 생략했을 때 사용하는 팀 공통 기본 구성입니다."
  type = object({
    vpc_cidr              = optional(string, "10.91.0.0/16")
    internal_domain       = optional(string, "ubuntu.albatross.test")
    instance_type         = optional(string, "t3.small")
    ssh_user              = optional(string, "ubuntu")
    enable_nat            = optional(bool, true)
    nat_availability_mode = optional(string, "regional")
  })
  default  = {}
  nullable = false
}

data "aws_availability_zones" "team" {
  count = var.zones == null ? 1 : 0
  state = "available"

  filter {
    name   = "zone-type"
    values = ["availability-zone"]
  }
}

data "aws_ami" "team" {
  count       = var.instances == null ? 1 : 0
  most_recent = true
  owners      = ["099720109477"] # Canonical의 AWS 공개 AMI 게시 계정입니다.

  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-*"]
  }
}

locals {
  vpc_cidr        = var.vpc_cidr == null ? var.team_defaults.vpc_cidr : var.vpc_cidr
  internal_domain = var.internal_domain == null ? var.team_defaults.internal_domain : var.internal_domain

  # 이전 로컬 입력은 두 토폴로지 변수를 모두 요구했고 NAT를 생략하면 만들지 않았습니다.
  explicit_topology     = var.zones != null && var.instances != null
  enable_nat            = coalesce(var.enable_nat, local.explicit_topology ? false : var.team_defaults.enable_nat)
  nat_availability_mode = coalesce(var.nat_availability_mode, local.explicit_topology ? "zonal" : var.team_defaults.nat_availability_mode)

  available_zones = var.zones == null ? sort(data.aws_availability_zones.team[0].names) : []
  preferred_zones = ["${var.aws_region}a", "${var.aws_region}c"]
  team_zones = length(setsubtract(local.preferred_zones, local.available_zones)) == 0 ? local.preferred_zones : slice(
    local.available_zones, 0, min(2, length(local.available_zones))
  )
  subnet_newbits = max(5, 24 - tonumber(split("/", local.vpc_cidr)[1]))
  zones = var.zones != null ? var.zones : {
    for index, zone in ["a", "c"] : zone => {
      availability_zone = try(local.team_zones[index], null)
      public_cidr       = cidrsubnet(local.vpc_cidr, local.subnet_newbits, index)
      app_cidr          = cidrsubnet(local.vpc_cidr, local.subnet_newbits, 10 + index)
      db_cidr           = cidrsubnet(local.vpc_cidr, local.subnet_newbits, 20 + index)
    }
  }

  team_nodes = flatten([
    for index, zone in sort(keys(local.zones)) : [
      for role in(index == 0 ? ["web", "api", "db"] : ["web", "api"]) : { role = role, zone = zone }
    ]
  ])
  base_instances = var.instances != null ? var.instances : {
    for node in local.team_nodes : "${node.role}-${node.zone}" => {
      role                = node.role
      zone                = node.zone
      ami_id              = data.aws_ami.team[0].id
      instance_type       = var.team_defaults.instance_type
      ssh_user            = var.team_defaults.ssh_user
      allow_auditd_repair = false
      scap                = null
    }
  }

  primary_db = one([for node in values(local.base_instances) : node if node.role == "db"])
  standby_zone = one([
    for zone in keys(local.zones) : zone if zone != local.primary_db.zone
  ])
  instances = merge(local.base_instances, local.target_enabled ? {
    "db-${local.standby_zone}" = merge(local.primary_db, { role = "db_standby", zone = local.standby_zone })
  } : {})

  ssh_key_paths = ["/opt/albatross/team-terraform.pub", "~/.ssh/albatross-ubuntu.pub", "~/.ssh/id_ed25519.pub", "~/.ssh/id_rsa.pub"]
  ssh_key_files = [for path in local.ssh_key_paths : pathexpand(path) if fileexists(pathexpand(path))]
  ssh_public_key = var.ssh_public_key != null ? var.ssh_public_key : (
    length(local.ssh_key_files) == 0 ? null : trimspace(file(local.ssh_key_files[0]))
  )
}
