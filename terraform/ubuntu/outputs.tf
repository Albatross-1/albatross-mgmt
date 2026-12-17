# 관리 화면·Ansible·복구 절차가 읽는 출력. 수업의 인벤토리 생성 패턴은
# terraform_test/test02_basic/example/main.tf 참고. 여기서는 파일 대신 구조화된 출력을 제공한다.
locals {
  db_backup_destination = var.enable_db_backups ? {
    backup_bucket  = local.db_backup_bucket_name
    backup_region  = var.aws_region
    backup_project = var.project
  } : {}
}

output "management_env" {
  description = "관리 화면이 해당 스택의 AWS 리소스를 찾는 데 사용하는 리전과 Project 태그 값입니다."
  value = {
    AWS_REGION       = var.aws_region
    MGMT_AWS_PROJECT = var.project
  }
}

output "vpc_id" {
  description = "관리 화면과 배포 기록이 스택을 식별하는 데 사용하는 VPC ID입니다."
  value       = aws_vpc.project.id
}

output "instances" {
  description = "인스턴스 이름별 EC2 ID, 사설 IP, 가용 영역과 서비스 역할입니다."
  value = merge(
    {
      for name, node in aws_instance.node : name => {
        id                = node.id
        private_ip        = node.private_ip
        availability_zone = node.availability_zone
        role              = local.instances[name].role
      }
    },
    {
      for zone, node in aws_instance.monitoring : "${var.project}-monitoring-${zone}" => {
        id                = node.id
        private_ip        = node.private_ip
        availability_zone = node.availability_zone
        role              = "monitoring"
      }
    },
  )
}

output "audit_nodes" {
  description = "CCE 보안 점검에 등록할 SSH 접속 정보입니다. SSH 사용자가 설정된 노드를 EC2 ID로 구분합니다."
  value = merge(local.target_audit_nodes, {
    for name, node in aws_instance.node : node.id => {
      name                = name
      address             = node.private_ip
      ssh_user            = local.instances[name].ssh_user
      ssh_port            = 22
      allow_auditd_repair = local.instances[name].allow_auditd_repair
      scap                = local.instances[name].scap
    } if local.instances[name].ssh_user != null
  })
}

output "alb" {
  description = "공개 ALB의 DNS 주소, 접속 프로토콜, 대상 그룹과 상태 확인 경로입니다."
  value = {
    name          = aws_lb.edge.name
    dns_name      = aws_lb.edge.dns_name
    protocol      = local.edge_protocol
    target_groups = local.edge_target_arns
    probe_paths   = [for role in ["web", "api"] : local.app_services[role].health_path]
  }
}

output "deployment_inventory" {
  description = "Ansible 배포에 사용할 인벤토리입니다. SSH 사용자가 지정된 EC2를 Web·API·DB·복구 DB로 묶습니다."
  value = {
    all = {
      vars = merge({
        db_hostname      = local.target_enabled ? aws_route53_record.db_writer[0].fqdn : aws_route53_record.db.fqdn
        db_app_networks  = local.db_app_networks
        api_project_name = var.project
        loki_push_urls   = [for zone in sort(keys(local.monitoring_ips)) : "http://${local.monitoring_ips[zone]}:3100/loki/api/v1/push"]
      }, local.db_backup_destination)
      children = {
        for role in toset(concat(["web", "api", "db", "db_restore"], local.target_enabled ? ["db_standby"] : [])) : role => {
          hosts = {
            for name, node in aws_instance.node : node.id => merge({
              ansible_host            = node.private_ip
              ansible_user            = local.instances[name].ssh_user
              ansible_ssh_common_args = "-o StrictHostKeyChecking=yes -o HostKeyAlias=${node.id}"
              albatross_node_id       = node.id
              albatross_scap          = local.instances[name].scap
              }, contains(keys(local.priority_proxies), name) ? {
              albatross_priority_proxy = {
                bind_port = local.priority_proxy_port
                port      = local.app_services[role].port
                path      = local.app_services[role].health_path
                primary   = local.app_origins[local.az_primary][role]
                standby   = local.app_origins[local.az_standby][role]
              }
            } : {}) if local.instances[name].role == role && local.instances[name].ssh_user != null
          }
        }
      }
    }
  }
}

output "db_hostname" {
  description = "FastAPI가 PostgreSQL에 접속할 때 사용하는 Route 53 사설 DNS 이름입니다."
  value       = aws_route53_record.db.fqdn
}

output "database_recovery" {
  description = "DB 백업이 켜져 있을 때 S3 버킷, 사설 DNS 영역, 운영·복구 DB의 식별 정보를 제공합니다."
  value = var.enable_db_backups ? merge(local.db_backup_destination, {
    db_app_networks           = local.db_app_networks
    hosted_zone_id            = aws_route53_zone.private.zone_id
    vpc_id                    = aws_vpc.project.id
    primary_id                = aws_instance.node[local.primary_db_name].id
    primary_private_ip        = aws_instance.node[local.primary_db_name].private_ip
    primary_availability_zone = local.zones[local.instances[local.primary_db_name].zone].availability_zone
    restore_ids               = [for name, item in local.instances : aws_instance.node[name].id if item.role == "db_restore"]
  }) : null
}

output "client_vpn_id" {
  description = "관리 VM이 VPN 연결을 준비할 때 사용하는 AWS Client VPN 엔드포인트 ID입니다."
  value       = try(aws_ec2_client_vpn_endpoint.project[0].id, null)
}

output "public_url" {
  description = "public_hostname을 설정했을 때 사용자가 접속하는 HTTPS 주소입니다. 설정하지 않으면 null입니다."
  value       = local.public_dns_enabled ? "https://${var.public_hostname}" : null
}

output "retained_database_backup_bucket" {
  description = "인프라 삭제 후에도 별도 상태에서 관리할 백업 버킷"
  value       = var.enable_db_backups ? var.albatross_retained_db_backup_bucket : null
}
