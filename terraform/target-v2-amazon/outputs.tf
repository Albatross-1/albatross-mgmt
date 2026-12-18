# ============================================================
# [읽는 순서 17/19] outputs.tf
# 이전 파일: failover-demo.tf  →  다음 파일: target-outputs.tf
# 이 파일이 AWS에 만드는 것: AWS에 만드는 물건은 없습니다.
#   output 블록 = 적용이 끝난 뒤 "결과"로 내보내는 값. 관리 화면(API)·Ansible 배포·DB 복구 절차가 이 값을 읽습니다.
#   (명령으로는 terraform output 으로 볼 수 있습니다.)
# 알아야 할 것:
#   - aws_instance.node ← 7 services.tf,  local.db_backup_bucket_name·primary_db_name·db_app_networks ← 12 database-backup.tf
#   - local.target_audit_nodes ← 18 target-outputs.tf,  local.monitoring_ips ← 3 target-variables.tf
#   - merge·for·조건식 ← 2·5번에서 설명
#   - 아래 예시의 i-...(EC2 ID), 10.40.10.x(IP)는 AWS가 만들 때 정해지는 값이라 모양만 보여 줍니다.
# ============================================================

# 관리 화면·Ansible·복구 절차가 읽는 출력. 수업의 인벤토리 생성 패턴은
# terraform_test/test02_basic/example/main.tf 참고. 여기서는 파일 대신 구조화된 출력을 제공한다.
locals {
  # DB 백업 위치 묶음(백업을 켰을 때만). 아래 deployment_inventory 와 database_recovery 에 함께 들어갑니다.
  #   기본값 → { backup_bucket = "albatross-db-...-albatross-xxxx", backup_region = "ap-northeast-2", backup_project = "albatross-amazon" }
  db_backup_destination = var.enable_db_backups ? {
    backup_bucket  = local.db_backup_bucket_name # 백업 버킷 이름
    backup_region  = var.aws_region              # 버킷이 있는 리전
    backup_project = var.project                 # 프로젝트 이름
  } : {}
}

# 결과: 관리 화면이 이 스택의 AWS 물건을 찾을 때 쓰는 값 2개
#   기본값 → { AWS_REGION = "ap-northeast-2", MGMT_AWS_PROJECT = "albatross-amazon" }
output "management_env" {
  description = "관리 화면이 해당 스택의 AWS 리소스를 찾는 데 사용하는 리전과 Project 태그 값입니다."
  value = {
    AWS_REGION       = var.aws_region # 리전
    MGMT_AWS_PROJECT = var.project    # Project 태그 값(← 2 variables.tf 의 default_tags)
  }
}

# 결과: VPC ID. 예) "vpc-0abc..."
output "vpc_id" {
  description = "관리 화면과 배포 기록이 스택을 식별하는 데 사용하는 VPC ID입니다."
  value       = aws_vpc.project.id
}

# 결과: 서버 6대의 기본 정보. 서버 이름 → { id, private_ip, availability_zone, role }
#   예) web-a = { id = "i-...", private_ip = "10.40.10.x", availability_zone = "ap-northeast-2a", role = "web" }
output "instances" {
  description = "인스턴스 이름별 EC2 ID, 사설 IP, 가용 영역과 서비스 역할입니다."
  value = {
    for name, node in aws_instance.node : name => {
      id                = node.id                  # EC2 ID
      private_ip        = node.private_ip          # 사설 IP
      availability_zone = node.availability_zone   # AZ
      role              = var.instances[name].role # 역할(입력값에서 가져옴)
    }
  }
}

# 결과: CCE 보안 점검 대상 목록. EC2 ID → 접속 정보
#   = 새 구성 서버(etcd·모니터링, 18 target-outputs.tf) + ssh_user가 있는 서비스 서버(기본 6대 모두)
#   기본값 → 서버 8대: { "i-...(web-a)" = { name = "web-a", address = "10.40.10.x", ssh_user = "ec2-user", ssh_port = 22,
#                                          allow_auditd_repair = false, scap = null }, ... }
output "audit_nodes" {
  description = "CCE 보안 점검에 등록할 SSH 접속 정보입니다. SSH 사용자가 설정된 노드를 EC2 ID로 구분합니다."
  value = merge(local.target_audit_nodes, {
    for name, node in aws_instance.node : node.id => {
      name                = name                                    # 서버 이름
      address             = node.private_ip                         # 접속 주소(사설 IP)
      ssh_user            = var.instances[name].ssh_user            # SSH 사용자. 기본 ec2-user
      ssh_port            = 22                                      # SSH 포트
      allow_auditd_repair = var.instances[name].allow_auditd_repair # auditd 설정을 고쳐도 되는지
      scap                = var.instances[name].scap                # SCAP 점검 설정(없으면 null)
    } if var.instances[name].ssh_user != null
  })
}

# 결과: 공개 ALB 정보
#   기본값 → { name = "albatross-amazon-alb", dns_name = "albatross-amazon-alb-xxxx.ap-northeast-2.elb.amazonaws.com",
#             protocol = "HTTPS", target_groups = { api = "arn...", web = "arn..." },
#             probe_paths = ["/healthz", "/api/v1/utils/db-readiness/"] }
output "alb" {
  description = "공개 ALB의 DNS 주소, 접속 프로토콜, 대상 그룹과 상태 확인 경로입니다."
  value = {
    name          = aws_lb.edge.name                                                    # ALB 이름
    dns_name      = aws_lb.edge.dns_name                                                # AWS가 정해 주는 접속 주소
    protocol      = local.edge_protocol                                                 # "HTTPS"
    target_groups = local.edge_target_arns                                              # 대상 그룹 ARN 사전
    probe_paths   = [for role in ["web", "api"] : local.app_services[role].health_path] # 헬스 체크 경로 목록
  }
}

# 결과: Ansible 배포에 쓸 인벤토리(어느 서버에 무엇을 설치할지 적은 명단)
#   모양: { all = { vars = {공통 변수}, children = { 역할 → { hosts = { EC2 ID → 접속 정보 } } } } }
# all.vars(모든 서버 공통 변수) = merge(아래 3개):
#   ① { db_hostname      = 새 구성이면 "db-writer.amazon.albatross.test"(11번 NLB), 아니면 "db.amazon.albatross.test"(12번)
#       db_app_networks  = ["10.40.10.0/24", "10.40.11.0/24"]
#       api_project_name = "albatross-amazon" }
#   ② local.db_backup_destination(백업 위치, 위 locals)
#   ③ { for k, v in { loki_push_urls = [...] } : k => v if local.target_enabled }
#      = 새 구성이 켜졌을 때만 loki_push_urls 칸을 넣는 방법(꺼지면 빈 사전이 되어 칸 자체가 없음)
#      sort(목록) = 정렬(파이썬 sorted()). sort(keys(local.monitoring_ips)) → ["b"]
#      → loki_push_urls = ["http://10.40.32.10:3100/loki/api/v1/push"]
# all.children(역할별 묶음):
#   역할 목록 = toset(concat(["web", "api", "db", "db_restore"], 새 구성이면 ["db_standby"]))
#   역할마다 hosts = 그 역할이고 ssh_user가 있는 서버들, EC2 ID → {
#     ansible_host            = 사설 IP(Ansible이 접속할 주소)
#     ansible_user            = SSH 사용자(ec2-user)
#     ansible_ssh_common_args = "-o StrictHostKeyChecking=yes -o HostKeyAlias=<EC2 ID>"
#                               (서버 지문을 반드시 확인하고, 지문 기록은 IP가 아니라 EC2 ID로 구분 → IP가 재사용돼도 혼동 없음)
#     albatross_node_id       = EC2 ID
#     albatross_scap          = SCAP 설정 }
#   기본값 → web: web-a·web-c, api: api-a·api-c, db: db-a, db_standby: db-c, db_restore: (비어 있음)
output "deployment_inventory" {
  description = "Ansible 배포에 사용할 인벤토리입니다. SSH 사용자가 지정된 EC2를 Web·API·DB·복구 DB로 묶습니다."
  value = {
    all = {
      vars = merge({
        db_hostname      = local.target_enabled ? aws_route53_record.db_writer[0].fqdn : aws_route53_record.db.fqdn
        db_app_networks  = local.db_app_networks
        api_project_name = var.project
        }, local.db_backup_destination,
      { for k, v in { loki_push_urls = [for zone in sort(keys(local.monitoring_ips)) : "http://${local.monitoring_ips[zone]}:3100/loki/api/v1/push"] } : k => v if local.target_enabled })
      children = {
        for role in toset(concat(["web", "api", "db", "db_restore"], local.target_enabled ? ["db_standby"] : [])) : role => {
          hosts = {
            for name, node in aws_instance.node : node.id => {
              ansible_host            = node.private_ip
              ansible_user            = var.instances[name].ssh_user
              ansible_ssh_common_args = "-o StrictHostKeyChecking=yes -o HostKeyAlias=${node.id}"
              albatross_node_id       = node.id
              albatross_scap          = var.instances[name].scap
            } if var.instances[name].role == role && var.instances[name].ssh_user != null
          }
        }
      }
    }
  }
}

# 결과: 운영 DB의 사설 DNS 이름 → "db.amazon.albatross.test" (새 구성이어도 이 출력은 12번의 db 레코드)
output "db_hostname" {
  description = "FastAPI가 PostgreSQL에 접속할 때 사용하는 Route 53 사설 DNS 이름입니다."
  value       = aws_route53_record.db.fqdn
}

# 결과: DB 복구 절차에 필요한 정보(백업을 켰을 때만, 끄면 null)
#   = 백업 위치(db_backup_destination) + 아래 7개
#   기본값 예) primary_availability_zone = var.zones[var.instances["db-a"].zone].availability_zone
#              → var.zones["a"].availability_zone → "ap-northeast-2a"
#              restore_ids = [] (db_restore 서버가 없음)
output "database_recovery" {
  description = "DB 백업이 켜져 있을 때 S3 버킷, 사설 DNS 영역, 운영·복구 DB의 식별 정보를 제공합니다."
  value = var.enable_db_backups ? merge(local.db_backup_destination, {
    db_app_networks           = local.db_app_networks                                                                       # app 서브넷 범위
    hosted_zone_id            = aws_route53_zone.private.zone_id                                                            # 사설 DNS 영역 ID
    vpc_id                    = aws_vpc.project.id                                                                          # VPC ID
    primary_id                = aws_instance.node[local.primary_db_name].id                                                 # 운영 DB EC2 ID
    primary_private_ip        = aws_instance.node[local.primary_db_name].private_ip                                         # 운영 DB 사설 IP
    primary_availability_zone = var.zones[var.instances[local.primary_db_name].zone].availability_zone                      # 운영 DB의 AZ
    restore_ids               = [for name, item in var.instances : aws_instance.node[name].id if item.role == "db_restore"] # 복구 DB EC2 ID 목록
  }) : null
}

# 결과: 보존 버킷 이름(보존 버킷을 쓸 때만). 기본값 → null
output "retained_database_backup_bucket" {
  description = "현재 VPC가 기존 백업 버킷을 참조할 때만 그 버킷 이름을 내보냅니다."
  value       = var.enable_db_backups ? var.albatross_retained_db_backup_bucket : null
}

# 결과: Client VPN ID. VPN이 없으면 [0]이 오류 → try가 null로 바꿈. 기본값 → null
output "client_vpn_id" {
  description = "관리 VM이 VPN 연결을 준비할 때 사용하는 AWS Client VPN 엔드포인트 ID입니다."
  value       = try(aws_ec2_client_vpn_endpoint.project[0].id, null)
}

# 결과: 공개 접속 주소. 예) "https://amazon.example.com". 공개 도메인을 안 쓰면(기본값) null
output "public_url" {
  description = "public_hostname을 설정했을 때 사용자가 접속하는 HTTPS 주소입니다. 설정하지 않으면 null입니다."
  value       = local.public_dns_enabled ? "https://${var.public_hostname}" : null
}
