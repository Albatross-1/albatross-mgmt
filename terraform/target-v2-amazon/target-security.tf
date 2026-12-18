# ============================================================
# [읽는 순서 8/19] target-security.tf
# 이전 파일: services.tf  →  다음 파일: ssm.tf
# 이 파일이 AWS에 만드는 것(새 구성이 켜졌을 때, 기본값 기준):
#   - 보안 그룹 3개: db-nlb(DB 안내원 NLB), etcd(투표 서버), monitoring(모니터링 서버)
#   - 서버끼리 통신 허용 규칙 16쌍 = egress 16개 + ingress 16개
#   - etcd·monitoring 서버가 인터넷(443)으로 나가는 규칙 2개
# 알아야 할 것:
#   - 보안 그룹, ingress/egress 규칙 쌍, referenced_security_group_id ← 5 network.tf, 7 services.tf 에서 설명
#   - aws_security_group.service["web"/"api"/"db"] ← 7 services.tf
#   - local.target_enabled ← 3 target-variables.tf
#   - 포트 번호: 5432 PostgreSQL, 8008 Patroni(DB 이중화 관리 프로그램) 상태 확인,
#     2379·2380 etcd(2379 = 질문 받는 창구, 2380 = etcd끼리 대화), 3100 Loki(로그 저장), 9273 Telegraf(지표 제공)
# ============================================================

# [보안 그룹] 필요한 흐름만 허용합니다. 관리 접속은 SSM이라 SSH 인바운드를 열지 않습니다.
# AWS에 생기는 것: 보안 그룹 3개(albatross-amazon-db-nlb, -etcd, -monitoring). 새 구성이 꺼지면 0개
resource "aws_security_group" "target" {
  for_each = local.target_enabled ? toset(["db-nlb", "etcd", "monitoring"]) : toset([])

  name_prefix = "${var.project}-${each.key}-"     # 예) albatross-amazon-etcd-
  description = "Target architecture ${each.key}" # 예) Target architecture etcd
  vpc_id      = aws_vpc.project.id
  tags        = { Name = "${var.project}-${each.key}" }
}

locals {
  # 고정 이름 → 보안 그룹 ID
  # 쉽게 말해: 아래 규칙에서 "web", "db-nlb" 같은 짧은 이름으로 보안 그룹을 찾으려고 만든 주소록입니다.
  #   web·api·db는 7 services.tf 에서, db-nlb·etcd·monitoring은 위에서 만든 것. 새 구성이 꺼지면 {}
  sg = local.target_enabled ? {
    web        = aws_security_group.service["web"].id
    api        = aws_security_group.service["api"].id
    db         = aws_security_group.service["db"].id
    db-nlb     = aws_security_group.target["db-nlb"].id
    etcd       = aws_security_group.target["etcd"].id
    monitoring = aws_security_group.target["monitoring"].id
  } : {}

  # "이름" = { from, to, 시작 포트, 끝 포트 }  → egress와 ingress를 한 쌍으로 만듭니다.
  # 쉽게 말해: 한 줄 = "from 서버들이 to 서버들의 port~end 포트로 연결해도 된다"
  flow_list = {
    api-to-writer      = { from = "api", to = "db-nlb", port = 5432, end = 5432 } # API → DB 안내원 NLB(DB 접속)
    writer-to-postgres = { from = "db-nlb", to = "db", port = 5432, end = 5432 }  # NLB → DB 서버(전달)
    writer-to-patroni  = { from = "db-nlb", to = "db", port = 8008, end = 8008 }  # NLB → DB의 Patroni(누가 Primary인지 확인)
    db-replication     = { from = "db", to = "db", port = 5432, end = 5432 }      # DB ↔ DB 복제(Primary → Standby 복사)
    db-patroni         = { from = "db", to = "db", port = 8008, end = 8008 }      # DB ↔ DB Patroni끼리 상태 확인
    db-to-db-etcd      = { from = "db", to = "db", port = 2379, end = 2380 }      # DB 서버 안 etcd끼리 대화
    db-to-witness-etcd = { from = "db", to = "etcd", port = 2379, end = 2380 }    # DB → 투표 서버 etcd
    witness-to-db-etcd = { from = "etcd", to = "db", port = 2379, end = 2380 }    # 투표 서버 → DB의 etcd
    # Loki(3100): 모든 서비스 EC2의 Telegraf가 AZ B 모니터링 서버의 Loki로 로그를 보냅니다.
    logs-web  = { from = "web", to = "monitoring", port = 3100, end = 3100 }  # web 로그 → 모니터링
    logs-api  = { from = "api", to = "monitoring", port = 3100, end = 3100 }  # api 로그 → 모니터링
    logs-db   = { from = "db", to = "monitoring", port = 3100, end = 3100 }   # db 로그 → 모니터링
    logs-etcd = { from = "etcd", to = "monitoring", port = 3100, end = 3100 } # etcd 로그 → 모니터링
    # 쉽게 말해: 아래 4줄은 방향이 반대입니다. 모니터링 서버(Prometheus)가 각 서버의 9273에 와서 지표를 가져갑니다.
    metrics-web  = { from = "monitoring", to = "web", port = 9273, end = 9273 }  # 모니터링 → web 지표
    metrics-api  = { from = "monitoring", to = "api", port = 9273, end = 9273 }  # 모니터링 → api 지표
    metrics-db   = { from = "monitoring", to = "db", port = 9273, end = 9273 }   # 모니터링 → db 지표
    metrics-etcd = { from = "monitoring", to = "etcd", port = 9273, end = 9273 } # 모니터링 → etcd 지표
  }
  # 새 구성이 켜졌을 때만 위 16줄을 그대로 씀, 꺼지면 {}
  #   { for 이름, 값 in 사전 : 이름 => 값 if 조건 } = 파이썬 {k: v for k, v in d.items() if 조건}
  flows = { for name, f in local.flow_list : name => f if local.target_enabled }

  # 패키지 설치·SSM·이미지 다운로드용 외부 443 (web/api/db는 기존 코드가 이미 허용)
  # 쉽게 말해: 켜졌으면 toset(["etcd", "monitoring"]), 꺼지면 빈 모음. web·api·db는 7 services.tf 의 packages 규칙
  https_egress = toset([for n in ["etcd", "monitoring"] : n if local.target_enabled])
}

# AWS에 생기는 것: "나가기" 규칙 16개. 각 줄의 from 보안 그룹에 "to 보안 그룹으로 나가도 됨"을 붙임
#   예) api-to-writer → api 보안 그룹에 "db-nlb로 5432 나가기 허용"
resource "aws_vpc_security_group_egress_rule" "flow" {
  for_each                     = local.flows
  security_group_id            = local.sg[each.value.from] # 보내는 쪽. 예) sg["api"]
  referenced_security_group_id = local.sg[each.value.to]   # 받는 쪽.   예) sg["db-nlb"]
  ip_protocol                  = "tcp"
  from_port                    = each.value.port     # 포트 범위 시작. 예) 2379
  to_port                      = each.value.end      # 포트 범위 끝.   예) 2380
  tags                         = { Name = each.key } # 규칙 이름 = 위 줄 이름. 예) api-to-writer
}

# AWS에 생기는 것: "들어오기" 규칙 16개(위 규칙의 짝). to 보안 그룹에 "from에서 들어와도 됨"을 붙임
resource "aws_vpc_security_group_ingress_rule" "flow" {
  for_each                     = local.flows
  security_group_id            = local.sg[each.value.to]   # 받는 쪽
  referenced_security_group_id = local.sg[each.value.from] # 보내는 쪽
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.end
  tags                         = { Name = each.key }
}

# AWS에 생기는 것: etcd·monitoring 보안 그룹의 인터넷(443) "나가기" 규칙 2개
resource "aws_vpc_security_group_egress_rule" "target_https" {
  for_each          = local.https_egress # "etcd", "monitoring"
  security_group_id = local.sg[each.key]
  cidr_ipv4         = "0.0.0.0/0" # 모든 바깥 주소(실제로는 NAT를 거쳐 나감)
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}
