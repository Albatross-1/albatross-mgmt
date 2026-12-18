# ============================================================
# [읽는 순서 7/19] services.tf
# 이전 파일: target-network.tf  →  다음 파일: target-security.tf
# 이 파일이 AWS에 만드는 것(기본값 기준):
#   - EC2(가상 서버) 6대: web-a, web-c, api-a, api-c, db-a, db-c
#   - 공개 ALB 1개와 대상 그룹 2개(web, api), HTTPS 443 리스너와 /api 경로 규칙
#   - 보안 그룹 4개(ALB용 edge 1 + 역할별 api·db·web 3)와 그 허용 규칙들
#   - SSH 키 페어 1개(관리 VM의 공개 키 등록)
# 알아야 할 것:
#   - var.instances(서버 목록) ← 2 variables.tf,  local.ssh_public_key·local.default_ami_id ← 4 auto-defaults.tf
#   - 서브넷 이름 규칙(a-app, c-db 등)·보안 그룹·count·for_each·try·coalesce ← 5 network.tf, 2·3번에서 설명
#   - local.workload_user_data(서버 첫 부팅 설정 내용) ← 10 telegraf.tf
#   - aws_iam_instance_profile.* ← 9 ssm.tf, 12 database-backup.tf
#   - ALB ← 1 team.auto.tfvars 그림
# ============================================================

# 서비스 EC2와 공개 ALB. 수업 EC2 예제는 terraform_test/test01/main.tf,
# test01_ubuntu/main.tf, 보안 그룹과 SSH 키는 test02_basic/example/main.tf 참고.
locals {
  # 웹으로 노출하는 서비스 2개: 서버가 듣는 포트와 "살아 있나" 확인 주소(헬스 체크 경로)
  app_services = {
    web = { port = 80, health_path = "/healthz" }                      # 웹 서버: 80번 포트, /healthz 로 확인
    api = { port = 8000, health_path = "/api/v1/utils/db-readiness/" } # API 서버: 8000번, DB 준비 상태까지 확인
  }
  api_paths = ["/api", "/api/*"] # 이 주소로 오는 요청은 API로 보냄(아래 aws_lb_listener_rule.api)
  # 역할 목록. keys(local.app_services) → ["api", "web"], 여기에 ["db"]를 붙여 toset
  #   → {"api", "db", "web"} (보안 그룹을 역할마다 하나씩 만들 때 씀)
  roles = toset(concat(keys(local.app_services), ["db"]))
  # 인증서 우선순위: 직접 넣은 ARN > public-dns.tf가 발급한 도메인 인증서 > network.tf의 자체 서명 인증서.
  # 쉽게 말해: try(a, b, c)는 a부터 해 보고 오류가 나면 b, 또 오류면 c를 씁니다.
  #   기본값: alb_certificate_arn = null → try(공개 인증서(없음 → 오류), 자체 서명 lab["alb"](있음), null)
  #           → 자체 서명 인증서 ARN
  edge_certificate_arn = var.alb_certificate_arn != null ? var.alb_certificate_arn : try(aws_acm_certificate_validation.public[0].certificate_arn, aws_acm_certificate.lab["alb"].arn, null)
  edge_protocol        = "HTTPS" # ALB는 HTTPS만 받음
  edge_port            = 443     # HTTPS 기본 포트
  # 대상 그룹 ARN 사전. 기본값 → { api = "arn:...:targetgroup/albatross-amazon-api/...", web = "arn:...web..." }
  edge_target_arns = { for role, group in aws_lb_target_group.app : role => group.arn }
  # 집 밖에서는 VPN TCP 443, 터널 안에서는 SSH 22와 Telegraf 9273을 사용한다.
  # 쉽게 말해: VPN을 켰을 때만 역할마다 "SSH(22)"와 "지표(9273)" 규칙 2개씩, 모두 6개를 만듭니다.
  #   예) { "api-ssh" = {role="api", port=22}, "api-metrics" = {role="api", port=9273}, "db-ssh" = ..., ... }
  #   기본값: client_vpn = null → {} (0개)
  vpn_rules = var.client_vpn == null ? {} : merge([
    for role in local.roles : {
      "${role}-ssh"     = { role = role, port = 22 }
      "${role}-metrics" = { role = role, port = 9273 }
    }
  ]...)
}

# AWS에 생기는 것: 보안 그룹 1개(ALB용 "edge"). 보안 그룹 ← 5 network.tf 에서 설명
resource "aws_security_group" "edge" {
  # 허용된 클라이언트의 공개 ALB 접속과 ALB의 서비스 연결을 제어한다.
  name_prefix = "${var.project}-alb-" # 이름 앞부분(뒤는 AWS가 무작위로)
  description = "Application Load Balancer frontend"
  vpc_id      = aws_vpc.project.id
  tags        = { Name = "${var.project}-alb" }
}

# AWS에 생기는 것: 보안 그룹 3개(api, db, web). 서버 역할마다 하나
resource "aws_security_group" "service" {
  # 프라이빗 EC2의 Web·API·DB 역할마다 필요한 접속만 허용한다.
  for_each = local.roles # {"api", "db", "web"}. 모음(set)에서는 each.key와 each.value가 같은 값

  name_prefix = "${var.project}-${each.key}-" # 예) albatross-amazon-web-
  description = "Private ${each.key} nodes"   # 예) Private web nodes
  vpc_id      = aws_vpc.project.id
  tags        = { Name = "${var.project}-${each.key}" }
}

# 아래부터는 보안 그룹에 붙이는 규칙들입니다.
#   ingress_rule = 들어오는 것 허용,  egress_rule = 나가는 것 허용
#   AWS 보안 그룹은 보내는 쪽(egress)과 받는 쪽(ingress) 양쪽 다 허용해야 통신이 됩니다. 그래서 규칙이 쌍으로 나옵니다.
#   referenced_security_group_id = "IP 대신 그 보안 그룹이 붙은 서버들"을 상대로 지정

# AWS에 생기는 것: ALB 보안 그룹의 "들어오기" 규칙. 허용 IP마다 1개(443). 기본값 [] → 0개(아무도 못 들어옴)
resource "aws_vpc_security_group_ingress_rule" "listener" {
  for_each = local.edge_ipv4_cidrs # 허용 IP 목록(4 auto-defaults.tf). 예) "203.0.113.10/32"

  security_group_id = aws_security_group.edge.id # 이 규칙을 붙일 보안 그룹: ALB
  cidr_ipv4         = each.value                 # 들어와도 되는 IP 범위
  ip_protocol       = "tcp"                      # TCP 통신
  from_port         = local.edge_port            # 포트 범위 시작: 443
  to_port           = local.edge_port            # 포트 범위 끝: 443 (= 443 한 개)
}

# AWS에 생기는 것: ALB → web(80), ALB → api(8000) "나가기" 규칙 2개
resource "aws_vpc_security_group_egress_rule" "edge_to_app" {
  for_each = local.app_services # web, api

  security_group_id            = aws_security_group.edge.id              # ALB 보안 그룹에서
  referenced_security_group_id = aws_security_group.service[each.key].id # web(또는 api) 서버들로
  ip_protocol                  = "tcp"
  from_port                    = each.value.port # web=80, api=8000
  to_port                      = each.value.port
}

# AWS에 생기는 것: web·api 서버가 ALB에서 오는 요청을 받는 "들어오기" 규칙 2개(위 규칙의 짝)
resource "aws_vpc_security_group_ingress_rule" "app_from_edge" {
  for_each = local.app_services

  security_group_id            = aws_security_group.service[each.key].id # web(또는 api) 서버가
  referenced_security_group_id = aws_security_group.edge.id              # ALB에서 오는 것만 받음
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.port
}

# PostgreSQL 포트는 API 보안 그룹에서만 접근한다.
# AWS에 생기는 것: api → db(5432) "나가기" 규칙 1개. 5432 = PostgreSQL 기본 포트
resource "aws_vpc_security_group_egress_rule" "api_to_db" {
  security_group_id            = aws_security_group.service["api"].id
  referenced_security_group_id = aws_security_group.service["db"].id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}

# AWS에 생기는 것: db가 api에서 오는 5432를 받는 "들어오기" 규칙 1개(위 규칙의 짝)
resource "aws_vpc_security_group_ingress_rule" "db_from_api" {
  security_group_id            = aws_security_group.service["db"].id
  referenced_security_group_id = aws_security_group.service["api"].id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}

# AWS에 생기는 것: api·db·web 서버가 인터넷(443)으로 나가는 규칙 3개. 패키지 설치·SSM 연결용
#   toset([]) = 빈 모음 → NAT를 끄면 0개
resource "aws_vpc_security_group_egress_rule" "packages" {
  for_each = var.enable_nat ? local.roles : toset([])

  security_group_id = aws_security_group.service[each.key].id
  cidr_ipv4         = "0.0.0.0/0" # 모든 바깥 주소
  ip_protocol       = "tcp"
  from_port         = 443 # HTTPS만
  to_port           = 443
}

# AWS에 생기는 것: (VPN을 켰을 때만) VPN → 각 역할 서버(22, 9273) "나가기" 규칙. 기본값 0개
resource "aws_vpc_security_group_egress_rule" "vpn_to_node" {
  for_each = local.vpn_rules

  security_group_id            = aws_security_group.vpn[0].id                   # 5 network.tf 의 VPN 보안 그룹
  referenced_security_group_id = aws_security_group.service[each.value.role].id # 예) web 서버들로
  ip_protocol                  = "tcp"
  from_port                    = each.value.port # 22 또는 9273
  to_port                      = each.value.port
}

# AWS에 생기는 것: (VPN을 켰을 때만) 각 역할 서버가 VPN에서 오는 22·9273을 받는 규칙. 기본값 0개
resource "aws_vpc_security_group_ingress_rule" "node_from_vpn" {
  for_each = local.vpn_rules

  security_group_id            = aws_security_group.service[each.value.role].id
  referenced_security_group_id = aws_security_group.vpn[0].id
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.port
}

# AWS에 생기는 것: SSH 키 페어 1개. 관리 VM의 공개 키(자물쇠)를 AWS에 등록해 두고 EC2를 만들 때 달아 줍니다.
resource "aws_key_pair" "management" {
  key_name_prefix = "${var.project}-mgmt-" # 이름 앞부분
  public_key      = local.ssh_public_key   # 등록할 공개 키 내용(4 auto-defaults.tf)
  tags            = { Name = "${var.project}-mgmt", Component = "ssh-access" }

  lifecycle {
    # precondition = 만들기 전에 확인할 조건. false면 error_message를 보여 주고 멈춤
    # 조건: 공개 키가 있고(null 아님) && "ssh-"로 시작하는가(예: ssh-ed25519 AAAA...)
    #   coalesce(키, "x"): 키가 null이면 startswith가 오류를 내므로 대신 "x"를 넣어 false가 나오게 합니다.
    precondition {
      condition     = local.ssh_public_key != null && startswith(coalesce(local.ssh_public_key, "x"), "ssh-")
      error_message = "SSH 공개 키가 없거나 공개 키 형식(ssh-ed25519 AAAA...)이 아닙니다. 팀 설치 프로그램이 만든 deploy/ops/ssh/team-terraform.pub 파일이 있는지 확인하세요. 직접 정하려면 terraform.tfvars에 ssh_public_key를 적습니다."
    }
  }
}

# AMI와 계정은 스택별 입력으로 받고 서비스 EC2에는 공인 IP를 할당하지 않는다.
# AWS에 생기는 것: EC2 6대(web-a, web-c, api-a, api-c, db-a, db-c)
resource "aws_instance" "node" {
  for_each = var.instances # 서버 이름 → 설정. each.key = "web-a", each.value = { role = "web", zone = "a", ... }

  ami = coalesce(each.value.ami_id, local.default_ami_id) # OS 이미지. ami_id를 비웠으므로 최신 Amazon Linux 2023
  # user_data = 서버가 처음 켜질 때 자동으로 읽고 실행하는 설정(cloud-init 형식). 내용은 10 telegraf.tf 에서 만듭니다.
  #   base64gzip(문자열) = gzip으로 압축한 뒤 base64 글자로 바꿈. 파이썬 base64.b64encode(gzip.compress(문자열))
  #   AWS user_data 크기 한도(16KB)에 넉넉히 들어가도록 압축합니다.
  user_data_base64            = base64gzip(local.workload_user_data[each.key])
  instance_type               = each.value.instance_type                                   # 서버 크기. 기본 t3.small
  key_name                    = aws_key_pair.management.key_name                           # 위 SSH 키 페어를 달아 줌
  associate_public_ip_address = false                                                      # 공개 IP 없음(사설 IP만)
  private_ip                  = each.value.role == "db" ? var.db_primary_private_ip : null # 운영 DB만 IP 고정 가능. null이면 AWS가 자동 배정
  # IAM = AWS 안의 "권한 관리". IAM 역할 = 권한 묶음, 인스턴스 프로파일 = 그 역할을 EC2에 끼우는 "사원증 케이스".
  # 어느 사원증을 줄지(try는 앞에서부터 되는 것을 고름):
  #   1) DB 백업 사원증 aws_iam_instance_profile.database[...] (12 database-backup.tf, 키 "db"·"db_restore"만 있음)
  #      role이 db_standby면 "db" 것을 같이 씀
  #   2) 1)이 없으면(web·api 등) SSM 사원증 aws_iam_instance_profile.ssm_workload[0] (9 ssm.tf)
  #   3) 둘 다 없으면 null(사원증 없음)
  # 기본값: web-a·web-c·api-a·api-c → 2) SSM,  db-a·db-c → 1) database["db"]
  iam_instance_profile = try(aws_iam_instance_profile.database[each.value.role == "db_standby" ? "db" : each.value.role].name, aws_iam_instance_profile.ssm_workload[0].name, null)

  # 들어갈 서브넷: "<zone>-<app 또는 db>"
  #   role이 web·api면 "app", 아니면 "db".  예) web-a → "a-app",  db-c → "c-db"
  subnet_id = aws_subnet.tier["${each.value.zone}-${contains(keys(local.app_services), each.value.role) ? "app" : "db"}"].id
  # 붙일 보안 그룹: db_restore·db_standby는 "db" 보안 그룹을 같이 씀, 나머지는 자기 역할 이름
  #   예) web-a → service["web"],  db-c(db_standby) → service["db"]
  vpc_security_group_ids = [aws_security_group.service[contains(["db_restore", "db_standby"], each.value.role) ? "db" : each.value.role].id]

  # 메타데이터 = 서버가 자기 정보(IP, 임시 권한 등)를 묻는 내부 창구(169.254.169.254)
  metadata_options {
    http_tokens = "required" # 토큰을 받아야만 물을 수 있는 방식(IMDSv2)만 허용. 보안 점검 권장 설정
  }

  depends_on = [aws_iam_role_policy_attachment.ssm_database] # DB 역할에 SSM 권한을 붙인 다음에 서버를 만듦(9 ssm.tf)

  # AMI와 최초 부팅 설정을 바꿔도 기존 서비스 EC2를 재시작하지 않습니다.
  # 쉽게 말해: ignore_changes = 이 칸들은 코드가 바뀌어도 "모른 척"합니다. 새 AMI가 나올 때마다 서버를 다시 만들지 않으려는 것입니다.
  lifecycle {
    ignore_changes = [ami, user_data, user_data_base64]
  }

  # 서버의 기본 디스크(EBS: AWS의 가상 하드디스크)
  root_block_device {
    encrypted   = true  # 디스크 암호화
    volume_type = "gp3" # 일반용 SSD 종류
  }

  tags = {
    Name = each.key        # 콘솔에 보이는 이름. 예) web-a
    Role = each.value.role # 역할 태그. 예) web
  }
}

# 퍼블릭 서브넷의 ALB만 외부 요청을 받고 Web/API 대상 그룹으로 나눈다.
# AWS에 생기는 것: 공개 ALB 1개(albatross-amazon-alb). a-public·c-public 두 서브넷에 걸쳐 있음
resource "aws_lb" "edge" {
  name               = "${var.project}-alb" # ALB 이름(32자 제한 → project를 23자로 제한한 이유, 2 variables.tf)
  internal           = false                # false = 인터넷에서 접근 가능한 공개 ALB
  load_balancer_type = "application"        # application = ALB(HTTP/HTTPS 주소를 보고 나눔)
  # 놓일 서브넷: keys(var.zones) → ["a", "c"] → [aws_subnet.tier["a-public"].id, aws_subnet.tier["c-public"].id]
  subnets         = [for zone in keys(var.zones) : aws_subnet.tier["${zone}-public"].id]
  security_groups = [aws_security_group.edge.id]                           # 위 edge 보안 그룹
  depends_on      = [aws_route.internet, aws_route_table_association.tier] # 인터넷 길이 생긴 다음에 만듦
}

# AWS에 생기는 것: 대상 그룹 2개(albatross-amazon-web, albatross-amazon-api)
# 대상 그룹 = ALB가 요청을 넘겨줄 서버 묶음. 묶음 안 서버가 살아 있는지 계속 확인(헬스 체크)합니다.
resource "aws_lb_target_group" "app" {
  for_each = local.app_services # web, api

  name                 = "${var.project}-${each.key}" # 예) albatross-amazon-web (이것도 32자 제한)
  vpc_id               = aws_vpc.project.id
  protocol             = "HTTP"          # ALB → 서버 구간은 VPC 안이라 HTTP
  port                 = each.value.port # web=80, api=8000
  target_type          = "instance"      # 대상은 EC2 인스턴스
  deregistration_delay = 15              # 서버를 빼기 전 기존 요청을 기다리는 시간(초). AWS 기본 300초보다 짧게

  # 헬스 체크: 10초마다 확인 주소로 요청해서 200(정상) 응답이 오는지 봄
  health_check {
    path                = each.value.health_path # web="/healthz", api="/api/v1/utils/db-readiness/"
    matcher             = "200"                  # 정상으로 볼 응답 코드
    interval            = 10                     # 확인 간격(초)
    timeout             = 5                      # 응답 기다리는 시간(초)
    healthy_threshold   = 2                      # 연속 2번 성공 → 정상
    unhealthy_threshold = 2                      # 연속 2번 실패 → 비정상(약 20초 안에 빼냄)
  }
}

# AWS에 생기는 것: web·api 서버를 대상 그룹에 등록(4개: web-a, web-c → web / api-a, api-c → api)
resource "aws_lb_target_group_attachment" "node" {
  # instances 중 role이 web 또는 api인 서버만 골라낸 사전
  #   기본값 → { api-a = {...}, api-c = {...}, web-a = {...}, web-c = {...} }
  for_each = {
    for name, node in var.instances : name => node
    if contains(keys(local.app_services), node.role)
  }

  target_group_arn = aws_lb_target_group.app[each.value.role].arn # 그 역할의 대상 그룹
  target_id        = aws_instance.node[each.key].id               # 등록할 EC2
  port             = local.app_services[each.value.role].port     # web=80, api=8000
}

# AWS에 생기는 것: ALB 리스너 1개 = "HTTPS 443으로 들어온 요청을 받는 귀"
resource "aws_lb_listener" "edge" {
  load_balancer_arn = aws_lb.edge.arn
  protocol          = local.edge_protocol                   # HTTPS
  port              = local.edge_port                       # 443
  certificate_arn   = local.edge_certificate_arn            # HTTPS 인증서(위 locals에서 고른 것)
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06" # 허용할 암호화 방식: TLS 1.3과 1.2

  # 기본 동작: 아래 규칙에 안 걸린 요청은 모두 web 대상 그룹으로
  default_action {
    type             = "forward"
    target_group_arn = local.edge_target_arns["web"]
  }
}

# AWS에 생기는 것: 리스너 규칙 1개 = "/api 또는 /api/* 주소는 api 대상 그룹으로"
resource "aws_lb_listener_rule" "api" {
  # 공개 ALB가 경로로 나눕니다. /api/* 는 API EC2로, 그 외(/)는 Web EC2로 직접 보냅니다.
  count = 1 # 항상 1개

  listener_arn = aws_lb_listener.edge.arn
  priority     = 10 # 규칙 우선순위(숫자가 작을수록 먼저 검사)

  # 조건: 요청 주소(경로)가 ["/api", "/api/*"] 중 하나와 맞으면
  condition {
    path_pattern {
      values = local.api_paths
    }
  }

  # 동작: api 대상 그룹으로 넘김
  action {
    type             = "forward"
    target_group_arn = local.edge_target_arns["api"]
  }
}
