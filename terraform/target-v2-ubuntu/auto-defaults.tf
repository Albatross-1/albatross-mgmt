variable "team_defaults" {
  description = "VM별 입력이 준비되지 않은 새 팀 스택의 기본 인프라 설정입니다."
  type = object({
    vpc_cidr                = optional(string, "10.92.0.0/16")
    internal_domain         = optional(string, "ubuntu-v2.albatross.test")
    instance_type           = optional(string, "t3.small")
    witness_instance_type   = optional(string, "t3.small")
    db_backup_bucket_prefix = optional(string, "albatross-db")
  })
  default = {}

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{0,10}[a-z0-9]$", var.team_defaults.db_backup_bucket_prefix))
    error_message = "Use a 2 to 12 character S3 prefix with lowercase letters, numbers, or hyphens."
  }
}

data "aws_availability_zones" "team_app" {
  count = var.zones == null ? 1 : 0
  state = "available"

  filter {
    name   = "zone-type"
    values = ["availability-zone"]
  }
}

data "aws_availability_zones" "team_witness" {
  count = local.use_team_architecture && var.zones != null ? 1 : 0
  state = "available"

  filter {
    name   = "zone-type"
    values = ["availability-zone"]
  }
}

data "aws_partition" "team" {
  count = var.instances == null ? 1 : 0
}

data "aws_ami" "team" {
  count       = var.instances == null ? 1 : 0
  most_recent = true
  owners      = [local.canonical_ami_owners[data.aws_partition.team[0].partition]]

  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-*"]
  }

  filter {
    name   = "architecture"
    values = ["x86_64"]
  }

  filter {
    name   = "root-device-type"
    values = ["ebs"]
  }
}

locals {
  # 기존 실행 대상을 준비하면서 쓴 전체 VM 입력은 그때의 기본값까지 유지합니다.
  legacy_vm_inputs      = var.zones != null && var.instances != null
  vpc_cidr              = var.vpc_cidr == null ? var.team_defaults.vpc_cidr : var.vpc_cidr
  internal_domain       = var.internal_domain == null ? var.team_defaults.internal_domain : var.internal_domain
  enable_nat            = coalesce(var.enable_nat, !local.legacy_vm_inputs)
  nat_availability_mode = coalesce(var.nat_availability_mode, local.legacy_vm_inputs ? "zonal" : "regional")
  enable_db_backups     = coalesce(var.enable_db_backups, !local.legacy_vm_inputs)

  app_zone_candidates = var.zones == null ? sort(data.aws_availability_zones.team_app[0].names) : []
  preferred_app_zones = ["${var.aws_region}a", "${var.aws_region}c"]
  app_zones = alltrue([for zone in local.preferred_app_zones : contains(local.app_zone_candidates, zone)]) ? (
    local.preferred_app_zones
  ) : slice(local.app_zone_candidates, 0, min(2, length(local.app_zone_candidates)))
  team_zones = {
    for index, key in ["a", "c"] : key => {
      availability_zone = try(local.app_zones[index], null)
      public_cidr       = cidrsubnet(local.vpc_cidr, 8, index)
      app_cidr          = cidrsubnet(local.vpc_cidr, 8, 10 + index)
      db_cidr           = cidrsubnet(local.vpc_cidr, 8, 20 + index)
    }
  }
  zones     = var.zones == null ? local.team_zones : var.zones
  zone_keys = sort(keys(local.zones))

  canonical_ami_owners = {
    aws        = "099720109477"
    aws-cn     = "837727238323"
    aws-us-gov = "513442679011"
  }
  team_ami_id = var.instances == null ? data.aws_ami.team[0].id : null
  team_instances = {
    for node in flatten([
      for index, zone in local.zone_keys : [
        { name = "web-${zone}", role = "web", zone = zone },
        { name = "api-${zone}", role = "api", zone = zone },
        { name = "db-${zone}", role = index == 0 ? "db" : "db_standby", zone = zone },
      ]
      ]) : node.name => {
      role                = node.role
      zone                = node.zone
      ami_id              = local.team_ami_id
      instance_type       = var.team_defaults.instance_type
      ssh_user            = "ubuntu"
      allow_auditd_repair = false
      scap                = null
    }
  }
  instances = var.instances == null ? local.team_instances : var.instances

  use_team_architecture = var.target_architecture == null ? false : (
    var.target_architecture.witness_availability_zone == "__team_default__" && !local.legacy_vm_inputs
  )
  witness_zone_candidates = !local.use_team_architecture ? [] : (
    var.zones == null ? local.app_zone_candidates : data.aws_availability_zones.team_witness[0].names
  )
  witness_zones = sort(tolist(setsubtract(
    toset(local.witness_zone_candidates),
    toset(compact([for zone in values(local.zones) : zone.availability_zone])),
  )))
  team_architecture = {
    witness_availability_zone = try(local.witness_zones[0], null)
    witness_db_cidr           = cidrsubnet(local.vpc_cidr, 8, 22)
    monitoring_cidrs          = { for index, zone in local.zone_keys : zone => cidrsubnet(local.vpc_cidr, 8, 30 + index) }
    ami_id                    = one([for node in values(local.instances) : node.ami_id if node.role == "db"])
    ssh_user                  = "ubuntu"
    witness_instance_type     = var.team_defaults.witness_instance_type
    monitoring_instance_type  = "t3.small"
    monitoring_volume_gib     = 20
    proxy_count               = 2
  }
  target_architecture = var.target_architecture == null ? null : (
    var.target_architecture.witness_availability_zone == "__team_default__" ? (
      local.use_team_architecture ? local.team_architecture : null
    ) : var.target_architecture
  )

  ssh_public_key = var.ssh_public_key == null ? try(
    trimspace(file("/opt/albatross/team-terraform.pub")),
    trimspace(file("${path.module}/../../deploy/ops/ssh/team-terraform.pub")),
    null,
  ) : var.ssh_public_key
  edge_ipv4_cidrs = coalesce(var.edge_ipv4_cidrs, toset([]))
}
