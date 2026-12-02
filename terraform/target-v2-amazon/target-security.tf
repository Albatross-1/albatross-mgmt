# [보안 그룹] 필요한 흐름만 허용합니다. 관리 접속은 SSM이라 SSH 인바운드를 열지 않습니다.
resource "aws_security_group" "target" {
  for_each = local.target_enabled ? toset(["db-nlb", "etcd", "monitoring"]) : toset([])

  name_prefix = "${var.project}-${each.key}-"
  description = "Target architecture ${each.key}"
  vpc_id      = aws_vpc.project.id
  tags        = { Name = "${var.project}-${each.key}" }
}

locals {
  # 고정 이름 → 보안 그룹 ID
  sg = local.target_enabled ? {
    web          = aws_security_group.service["web"].id
    api          = aws_security_group.service["api"].id
    db           = aws_security_group.service["db"].id
    db-nlb       = aws_security_group.target["db-nlb"].id
    etcd         = aws_security_group.target["etcd"].id
    monitoring   = aws_security_group.target["monitoring"].id
  } : {}

  # "이름" = { from, to, 시작 포트, 끝 포트 }  → egress와 ingress를 한 쌍으로 만듭니다.
  flow_list = {
    api-to-writer         = { from = "api", to = "db-nlb", port = 5432, end = 5432 }
    writer-to-postgres    = { from = "db-nlb", to = "db", port = 5432, end = 5432 }
    writer-to-patroni     = { from = "db-nlb", to = "db", port = 8008, end = 8008 }
    db-replication        = { from = "db", to = "db", port = 5432, end = 5432 }
    db-patroni            = { from = "db", to = "db", port = 8008, end = 8008 }
    db-to-db-etcd         = { from = "db", to = "db", port = 2379, end = 2380 }
    db-to-witness-etcd    = { from = "db", to = "etcd", port = 2379, end = 2380 }
    witness-to-db-etcd    = { from = "etcd", to = "db", port = 2379, end = 2380 }
    # 모니터링 이중화(a·b·c): 서로 수집하고(Prometheus 9090, Grafana 3000), Grafana 알림 상태를 공유합니다(9094).
    mon-prometheus        = { from = "monitoring", to = "monitoring", port = 9090, end = 9090 }
    mon-grafana           = { from = "monitoring", to = "monitoring", port = 3000, end = 3000 }
    mon-cluster           = { from = "monitoring", to = "monitoring", port = 9094, end = 9094 }
    # Loki(3100): 모니터링 서버끼리 Loki 지표를 수집하고, 각 서버가 로그를 모니터링 서버로 보냅니다(로그 수집기는 Ansible로 설치).
    mon-loki              = { from = "monitoring", to = "monitoring", port = 3100, end = 3100 }
    logs-web              = { from = "web", to = "monitoring", port = 3100, end = 3100 }
    logs-api              = { from = "api", to = "monitoring", port = 3100, end = 3100 }
    logs-db               = { from = "db", to = "monitoring", port = 3100, end = 3100 }
    logs-etcd             = { from = "etcd", to = "monitoring", port = 3100, end = 3100 }
    metrics-web           = { from = "monitoring", to = "web", port = 9273, end = 9273 }
    metrics-api           = { from = "monitoring", to = "api", port = 9273, end = 9273 }
    metrics-db            = { from = "monitoring", to = "db", port = 9273, end = 9273 }
    metrics-etcd          = { from = "monitoring", to = "etcd", port = 9273, end = 9273 }
  }
  flows = { for name, f in local.flow_list : name => f if local.target_enabled }

  # 패키지 설치·SSM·이미지 다운로드용 외부 443 (web/api/db는 기존 코드가 이미 허용)
  https_egress = toset([for n in ["etcd", "monitoring"] : n if local.target_enabled])
}

resource "aws_vpc_security_group_egress_rule" "flow" {
  for_each                     = local.flows
  security_group_id            = local.sg[each.value.from]
  referenced_security_group_id = local.sg[each.value.to]
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.end
  tags                         = { Name = each.key }
}

resource "aws_vpc_security_group_ingress_rule" "flow" {
  for_each                     = local.flows
  security_group_id            = local.sg[each.value.to]
  referenced_security_group_id = local.sg[each.value.from]
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.end
  tags                         = { Name = each.key }
}

resource "aws_vpc_security_group_egress_rule" "target_https" {
  for_each          = local.https_egress
  security_group_id = local.sg[each.key]
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

# Grafana 알림 클러스터(gossip)는 TCP와 UDP 9094를 모두 사용합니다.
resource "aws_vpc_security_group_egress_rule" "mon_gossip" {
  count                        = local.target_count
  security_group_id            = local.sg["monitoring"]
  referenced_security_group_id = local.sg["monitoring"]
  ip_protocol                  = "udp"
  from_port                    = 9094
  to_port                      = 9094
}

resource "aws_vpc_security_group_ingress_rule" "mon_gossip" {
  count                        = local.target_count
  security_group_id            = local.sg["monitoring"]
  referenced_security_group_id = local.sg["monitoring"]
  ip_protocol                  = "udp"
  from_port                    = 9094
  to_port                      = 9094
}
