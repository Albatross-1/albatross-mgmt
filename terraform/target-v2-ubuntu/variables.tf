# [Ubuntu 전용] project·team_defaults·zones의 기본값과 instances의 기본 SSH 사용자(ubuntu)만
# target-v2-amazon과 다릅니다. 팀 공통 대역은 기존 Ubuntu V2 값(10.92.0.0/16)을 유지합니다.
#
# AWS 공급자와 스택 입력. 공급자 예제는 terraform_test/test01/main.tf,
# 입력 변수 예제는 terraform_test/test02_basic/variable/main.tf 참고.

terraform {
  required_version = ">= 1.11, < 2.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.47"
    }
    # 인증서 자동 생성(network.tf)
    tls = {
      source  = "hashicorp/tls"
      version = "~> 4.0"
    }
    # 지금은 코드에서 쓰지 않습니다. 예전에 만든 인프라의 상태 기록이 아직 이 플러그인을 가리키고 있어서,
    # 선언을 지우면 웹 콘솔이 "Missing required provider"로 계획을 만들지 못합니다.
    # (새로 만든 인프라에는 해당 기록이 없으므로, 모든 환경이 새로 만들어진 뒤에는 이 블록을 지워도 됩니다.)
    http = {
      source  = "hashicorp/http"
      version = "~> 3.4"
    }
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project   = var.project
      ManagedBy = "Terraform"
    }
  }
}

variable "aws_account_id" {
  type        = string
  description = "기존 입력 파일 호환을 위한 AWS 계정 ID입니다."
  default     = null
}

variable "aws_region" {
  type        = string
  description = "AWS 리소스를 배포하고 관리 화면에서 조회할 리전입니다."
  default     = "ap-northeast-2"
}

variable "project" {
  type        = string
  description = "AWS 리소스의 Project 태그 값으로, 관리 화면이 같은 리전의 스택을 구분할 때 사용합니다. 계정을 공유하면 팀원마다 다른 값을 terraform.tfvars에 적습니다."
  default     = "albatross-ubuntu"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,22}$", var.project))
    error_message = "Use 2 to 23 lowercase letters, digits, or hyphens beginning with a letter."
  }
}

variable "team_defaults" {
  description = "팀 공통 VPC 대역, 사설 DNS, DB 백업 버킷 접두사입니다."
  type = object({
    vpc_cidr                = optional(string, "10.92.0.0/16")
    internal_domain         = optional(string, "ubuntu-v2.albatross.test")
    db_backup_bucket_prefix = optional(string, "albatross-db")
  })
  default  = {}
  nullable = false

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{0,10}[a-z0-9]$", var.team_defaults.db_backup_bucket_prefix))
    error_message = "Use a 2 to 12 character S3 prefix with lowercase letters, numbers, or hyphens."
  }
}

variable "vpc_cidr" {
  type        = string
  description = "VPC 전체의 IPv4 주소 범위입니다. 각 서브넷은 이 범위 안에 배치합니다."
  default     = null
}

variable "zones" {
  description = "서로 다른 가용 영역 두 곳과 각 영역의 공개 ALB용·프라이빗 앱용·프라이빗 DB용 서브넷 주소 범위입니다."
  type = map(object({
    availability_zone = string
    public_cidr       = string
    app_cidr          = string
    db_cidr           = string
  }))
  default = {
    a = {
      availability_zone = "ap-northeast-2a"
      public_cidr       = "10.92.0.0/24"
      app_cidr          = "10.92.10.0/24"
      db_cidr           = "10.92.20.0/24"
    }
    c = {
      availability_zone = "ap-northeast-2c"
      public_cidr       = "10.92.1.0/24"
      app_cidr          = "10.92.11.0/24"
      db_cidr           = "10.92.21.0/24"
    }
  }

  validation {
    condition = (
      length(var.zones) == 2 &&
      length(distinct([for zone in values(var.zones) : zone.availability_zone])) == 2 &&
      alltrue([for zone in values(var.zones) : startswith(zone.availability_zone, var.aws_region)])
    )
    error_message = "Set two distinct availability zones in aws_region."
  }
}

variable "instances" {
  description = "EC2 이름별 역할, 가용 영역, AMI, 인스턴스 유형을 지정합니다. SSH 사용자와 보안 점검 설정도 추가할 수 있습니다."
  type = map(object({
    role                = string
    zone                = string
    ami_id              = optional(string) # 비우면 최신 Ubuntu 24.04 LTS를 자동으로 고릅니다.
    instance_type       = string
    ssh_user            = optional(string)
    allow_auditd_repair = optional(bool, false)
    scap = optional(object({
      datastream = string
      profile    = string
    }))
  }))
  default = {
    web-a = { role = "web", zone = "a", instance_type = "t3.small", ssh_user = "ubuntu" }
    web-c = { role = "web", zone = "c", instance_type = "t3.small", ssh_user = "ubuntu" }
    api-a = { role = "api", zone = "a", instance_type = "t3.small", ssh_user = "ubuntu" }
    api-c = { role = "api", zone = "c", instance_type = "t3.small", ssh_user = "ubuntu" }
    db-a  = { role = "db", zone = "a", instance_type = "t3.small", ssh_user = "ubuntu" }
    db-c  = { role = "db_standby", zone = "c", instance_type = "t3.small", ssh_user = "ubuntu" }
  }

  validation {
    condition = alltrue([
      for node in values(var.instances) :
      contains(["web", "api", "db", "db_standby", "db_restore"], node.role) &&
      contains(keys(var.zones), node.zone)
    ])
    error_message = "Each instance needs a supported role and a zone key from zones."
  }

  validation {
    condition = alltrue([
      for node in values(var.instances) : node.scap == null ? true : (
        node.ssh_user != null &&
        can(regex("^/usr/share/xml/scap/ssg/content/ssg-[a-z0-9_-]+-ds\\.xml$", node.scap.datastream)) &&
        can(regex("^[A-Za-z0-9_.-]+$", node.scap.profile))
      )
    ])
    error_message = "SCAP configuration requires an SSH user and a valid SCAP content path and profile ID."
  }

  validation {
    condition = alltrue(flatten([
      for zone in keys(var.zones) : [
        for role in ["web", "api"] :
        anytrue([for node in values(var.instances) : node.role == role && node.zone == zone])
      ]
    ]))
    error_message = "Create at least one web and one api node in each zone."
  }

  validation {
    condition = (
      length([for node in values(var.instances) : node if node.role == "db"]) == 1 &&
      alltrue([
        for restore in values(var.instances) : alltrue([
          for db in values(var.instances) : restore.zone != db.zone if db.role == "db"
        ]) if restore.role == "db_restore"
      ])
    )
    error_message = "Create one primary DB node and place any restore nodes in the other zone."
  }
}

variable "ssh_public_key" {
  type        = string
  description = "프라이빗 EC2에 접속할 관리 VM의 OpenSSH 공개 키입니다. 비우면 ssh_public_key_file의 파일을 읽습니다."
  default     = null
}

variable "ssh_public_key_file" {
  type        = string
  description = "읽을 공개 키 파일을 직접 정할 때 씁니다. 비워 두면 ~/.ssh/albatross-ubuntu.pub, id_ed25519.pub, id_rsa.pub 순서로 찾습니다. Ansible이 쓰는 개인 키와 한 쌍이어야 합니다."
  default     = null
}

variable "edge_ipv4_cidrs" {
  type        = set(string)
  description = "공개 ALB에 접속할 수 있는 클라이언트의 IPv4 주소 범위 목록입니다. terraform.tfvars에 적습니다(예: 203.0.113.10/32 형식의 목록). 비우면 ALB 접속이 모두 닫힙니다."
  default     = []

  validation {
    condition     = alltrue([for cidr in var.edge_ipv4_cidrs : can(cidrnetmask(cidr))])
    error_message = "Supply valid IPv4 CIDRs or leave the list empty."
  }
}

variable "alb_certificate_arn" {
  type        = string
  description = "공개 ALB가 HTTPS에 사용할 같은 리전의 ACM 인증서 ARN입니다. 비우면 Terraform이 자체 서명 인증서를 만들어 ACM에 등록합니다."
  default     = null
}

variable "dns_zone_id" {
  type        = string
  description = "공개 도메인을 관리하는 Route 53 공개 호스팅 영역 ID입니다(같은 AWS 계정). public_hostname과 함께 적으면 인증서 검증 레코드와 ALB 연결 레코드를 Terraform이 만듭니다. 개인 값이라 Git에 올라가지 않는 *.auto.tfvars에 적습니다."
  default     = null

  validation {
    condition     = var.dns_zone_id == null || can(regex("^Z[A-Z0-9]+$", var.dns_zone_id))
    error_message = "dns_zone_id는 Z로 시작하는 Route 53 호스팅 영역 ID여야 합니다(예: Z0123456789ABCDEFGHIJ)."
  }
}

variable "public_hostname" {
  type        = string
  description = "사용자가 접속할 도메인 이름입니다(예: ubuntu.example.com). dns_zone_id의 영역에 속해야 하며, 둘을 함께 적으면 ACM 공개 인증서 발급과 ALB 연결 레코드까지 자동으로 처리합니다."
  default     = null

  validation {
    condition     = var.public_hostname == null || can(regex("^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$", var.public_hostname))
    error_message = "public_hostname은 소문자 도메인 이름이어야 합니다(예: ubuntu.example.com). 와일드카드(*)와 마지막 점은 쓰지 않습니다."
  }
}

variable "enable_nat" {
  type        = bool
  description = "켜면 프라이빗 인스턴스가 패키지 설치 등에 필요한 외부 연결을 NAT로 보냅니다."
  default     = true
}

variable "nat_availability_mode" {
  type        = string
  description = "regional은 VPC의 여러 가용 영역에서 쓰는 리전 NAT, zonal은 가용 영역마다 별도 NAT를 만듭니다."
  default     = "regional"

  validation {
    condition     = contains(["regional", "zonal"], var.nat_availability_mode)
    error_message = "Use regional or zonal NAT."
  }
}

variable "enable_ssm_management" {
  description = "Attach the AWS Systems Manager managed-instance policy to the private workload instances."
  type        = bool
  default     = true
}

variable "client_vpn" {
  description = "관리 VM의 AWS Client VPN 설정입니다. TCP 443과 ACM 인증서를 사용하며, 클라이언트 주소 범위를 지정합니다."
  type = object({
    client_cidr_block          = string
    server_certificate_arn     = optional(string)
    root_certificate_chain_arn = optional(string)
  })
  default = null
}

variable "internal_domain" {
  type        = string
  description = "FastAPI가 PostgreSQL에 접속할 주소인 db.<도메인>을 등록하는 Route 53 사설 도메인입니다."
  default     = null
}

variable "db_primary_private_ip" {
  type        = string
  description = "운영 DB EC2에 고정할 사설 IPv4 주소입니다. 운영 DB 서브넷에서 할당 가능한 주소를 지정합니다."
  default     = null

  validation {
    condition = var.db_primary_private_ip == null ? true : alltrue([
      for node in values(var.instances) : try(
        cidrnetmask("${var.db_primary_private_ip}/32") != "" &&
        cidrhost("${var.db_primary_private_ip}/${split("/", var.zones[node.zone].db_cidr)[1]}", 0) == cidrhost(var.zones[node.zone].db_cidr, 0) &&
        !contains([for host in [0, 1, 2, 3, -1] : cidrhost(var.zones[node.zone].db_cidr, host)], var.db_primary_private_ip),
        false,
      ) if node.role == "db"
    ])
    error_message = "Set db_primary_private_ip to a usable IPv4 address in the primary database subnet."
  }
}
