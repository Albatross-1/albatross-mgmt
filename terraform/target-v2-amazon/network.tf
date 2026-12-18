# ============================================================
# [읽는 순서 5/19] network.tf
# 이전 파일: auto-defaults.tf  →  다음 파일: target-network.tf
# 이 파일이 AWS에 만드는 것(기본값 기준):
#   - VPC 1개, 인터넷 게이트웨이(IGW) 1개
#   - AZ a·c마다 서브넷 3개(public·app·db) = 6개
#   - 라우트 테이블(길 안내표) 3개(public 1 + private a·c 2)와 길 안내 규칙
#   - NAT 게이트웨이 1개(regional)
#   - 자체 서명 HTTPS 인증서 1개(ACM에 등록) ← 인증서를 직접 주지 않았을 때
#   - (client_vpn을 적었을 때만) Client VPN과 그 보안 그룹
# 알아야 할 것:
#   - local.vpc_cidr(10.40.0.0/16) ← 4 auto-defaults.tf,  var.zones ← 2 variables.tf
#   - local.public_certificate_requested 는 14 public-dns.tf 에 있습니다(Terraform은 파일 순서와 상관없이 찾아 씀).
#   - VPC·IGW·NAT·서브넷·AZ ← 1 team.auto.tfvars 그림
# ============================================================

# VPC·서브넷·라우팅의 수업 예제는 terraform_test/test01/main.tf,
# 반복 배치 패턴은 test02_basic/foreach/main.tf 참고. NAT·Client VPN은 추가 구성.

# resource 블록 = AWS에 만들 것. resource "종류" "코드 안 이름"
#   "aws_vpc"는 AWS 물건 종류, "project"는 이 코드 안에서 부르는 이름입니다.
#   다른 곳에서는 aws_vpc.project 로 부르고, 만든 뒤 생기는 값은 aws_vpc.project.id 처럼 꺼냅니다.
# AWS에 생기는 것: VPC 1개(이름 albatross-amazon-vpc, 범위 10.40.0.0/16)
resource "aws_vpc" "project" {
  cidr_block           = local.vpc_cidr # VPC 주소 범위. 기본 10.40.0.0/16
  enable_dns_support   = true           # VPC 안에서 AWS DNS(이름 → IP 변환)를 켬
  enable_dns_hostnames = true           # 서버에 DNS 이름을 붙임. 사설 도메인(12번)이 동작하려면 둘 다 필요

  # 태그 Name = AWS 콘솔 목록에 보이는 이름. "${var.project}-vpc" → "albatross-amazon-vpc"
  # (웹 콘솔에서는 project가 스택 ID라서 stack-xxxx-vpc). 이후 파일의 Name 태그도 같은 방식입니다.
  tags = { Name = "${var.project}-vpc" }
}

# AWS에 생기는 것: 인터넷 게이트웨이(IGW) 1개 = VPC의 인터넷 대문
resource "aws_internet_gateway" "project" {
  vpc_id = aws_vpc.project.id              # 어느 VPC에 달지. 위에서 만든 VPC의 ID
  tags   = { Name = "${var.project}-igw" } # 이름: albatross-amazon-igw
}

locals {
  # AZ마다 ALB용 public, 서비스용 app, DB용 db를 같은 키 규칙으로 만든다.
  # 쉽게 말해: 서브넷 6개의 "설계도 사전"을 만듭니다. 아래 aws_subnet.tier 가 이 사전을 보고 하나씩 만듭니다.
  # 처음 나오는 함수:
  #   merge(사전1, 사전2, ...) = 사전 합치기. 파이썬 {**사전1, **사전2}
  #   목록...                   = 목록을 풀어서 인자로 넘김. 파이썬 merge(*목록)
  # 안쪽부터 계산(기본 zones = a, c):
  #   for name="a" → { "a-public" = {zone="ap-northeast-2a", zone_key="a", cidr="10.40.0.0/24",  public=true},
  #                    "a-app"    = {zone="ap-northeast-2a", zone_key="a", cidr="10.40.10.0/24", public=false},
  #                    "a-db"     = {zone="ap-northeast-2a", zone_key="a", cidr="10.40.20.0/24", public=false} }
  #   for name="c" → { "c-public" = {... "10.40.1.0/24" ...}, "c-app" = {... "10.40.11.0/24" ...}, "c-db" = {... "10.40.21.0/24" ...} }
  #   [사전a, 사전c]... → merge(사전a, 사전c) → 키 6개짜리 사전 하나
  subnets = merge([
    for name, zone in var.zones : {
      "${name}-public" = { zone = zone.availability_zone, zone_key = name, cidr = zone.public_cidr, public = true }
      "${name}-app"    = { zone = zone.availability_zone, zone_key = name, cidr = zone.app_cidr, public = false }
      "${name}-db"     = { zone = zone.availability_zone, zone_key = name, cidr = zone.db_cidr, public = false }
    }
  ]...)
}

# AWS에 생기는 것: 서브넷 6개(a-public, a-app, a-db, c-public, c-app, c-db)
resource "aws_subnet" "tier" {
  # for_each = 사전의 항목마다 하나씩 만들기. 파이썬 for key, value in 사전.items(): 만들기(...)
  #   each.key   = 지금 차례의 키.  예) "a-public"
  #   each.value = 지금 차례의 값.  예) { zone = "ap-northeast-2a", cidr = "10.40.0.0/24", ... }
  #   만든 것은 aws_subnet.tier["a-public"] 처럼 키로 부릅니다.
  for_each = local.subnets

  vpc_id                  = aws_vpc.project.id # 위 VPC 안에 만듦
  availability_zone       = each.value.zone    # 어느 AZ에. 예) ap-northeast-2a
  cidr_block              = each.value.cidr    # 주소 범위. 예) 10.40.0.0/24
  map_public_ip_on_launch = false              # 여기 만든 서버에 공개 IP 자동 부여 안 함(public 서브넷 포함)

  tags = { Name = "${var.project}-${each.key}" } # 이름 예) albatross-amazon-a-public
}

# AWS에 생기는 것: 라우트 테이블 1개(public용). 라우트 테이블 = "이 주소로 가려면 어느 문으로" 적힌 길 안내표
resource "aws_route_table" "public" {
  vpc_id = aws_vpc.project.id
  tags   = { Name = "${var.project}-public" }
}

# AWS에 생기는 것: public 안내표의 규칙 1줄 = "VPC 밖 모든 주소는 IGW로"
resource "aws_route" "internet" {
  route_table_id         = aws_route_table.public.id       # 위 public 안내표에 적음
  destination_cidr_block = "0.0.0.0/0"                     # 0.0.0.0/0 = 모든 주소(VPC 안 주소는 AWS가 자동 처리)
  gateway_id             = aws_internet_gateway.project.id # 보낼 곳: 인터넷 대문(IGW)
}

# AWS에 생기는 것: private 안내표 2개(a, c). AZ마다 따로 두는 이유는 zonal NAT일 때 AZ별 NAT로 보내기 위해서입니다.
resource "aws_route_table" "private" {
  for_each = var.zones # zones의 키 a, c마다 하나씩
  vpc_id   = aws_vpc.project.id
  tags     = { Name = "${var.project}-${each.key}-private" } # 예) albatross-amazon-a-private
}

# AWS에 생기는 것: 서브넷 6개를 각각 안내표에 연결(6개)
resource "aws_route_table_association" "tier" {
  for_each = local.subnets # 서브넷 6개마다

  subnet_id = aws_subnet.tier[each.key].id # 연결할 서브넷. 예) aws_subnet.tier["a-app"]
  # public 서브넷이면 public 안내표, 아니면 자기 AZ의 private 안내표
  #   예) "a-public" → public,  "a-app" → private["a"],  "c-db" → private["c"]
  route_table_id = each.value.public ? aws_route_table.public.id : aws_route_table.private[each.value.zone_key].id
}

# AWS에 생기는 것: (zonal NAT일 때만) AZ마다 고정 공개 IP(EIP) 1개. 기본값 regional이라 0개
# EIP(탄력적 IP) = 바뀌지 않는 공개 IP 주소. zonal NAT는 밖으로 나갈 때 이 주소를 씁니다.
#   조건식 결과가 {}(빈 사전)이면 for_each가 아무것도 만들지 않습니다.
#   기본값: enable_nat(true) && "regional" == "zonal"(false) → false → {} → 0개
resource "aws_eip" "nat" {
  for_each = var.enable_nat && var.nat_availability_mode == "zonal" ? var.zones : {}
  domain   = "vpc" # VPC에서 쓰는 EIP
  tags     = { Name = "${var.project}-${each.key}-nat" }
}

# AWS에 생기는 것: (zonal NAT일 때만) AZ마다 NAT 게이트웨이. 기본값에서는 위 EIP가 0개라 이것도 0개
resource "aws_nat_gateway" "zone" {
  for_each = aws_eip.nat # 만든 EIP마다 하나씩(키 a, c)

  subnet_id     = aws_subnet.tier["${each.key}-public"].id # 그 AZ의 public 서브넷에 둠
  allocation_id = each.value.id                            # 그 AZ의 EIP를 씀
  tags          = { Name = "${var.project}-${each.key}-nat" }
  # depends_on = "이것부터 먼저 만들어라"는 순서 지정. NAT는 IGW가 있어야 동작하므로 IGW 다음에 만듭니다.
  depends_on = [aws_internet_gateway.project]
}

# Regional NAT는 VPC 단위이며 ALB용 서브넷을 차지하지 않는다.
# 쉽게 말해: VPC 전체가 같이 쓰는 NAT 1개. 사설 서버가 패키지를 받을 때 이 출구로 나갑니다.
# AWS에 생기는 것(기본값): NAT 게이트웨이 1개(albatross-amazon-regional-nat)
#   count = 숫자만큼 만들기. 0이면 안 만듦. 만든 것은 aws_nat_gateway.regional[0] 처럼 번호로 부릅니다.
#   기본값: true && "regional" == "regional" → 1
resource "aws_nat_gateway" "regional" {
  count             = var.enable_nat && var.nat_availability_mode == "regional" ? 1 : 0
  vpc_id            = aws_vpc.project.id # 서브넷이 아니라 VPC에 붙음
  availability_mode = "regional"         # 리전 NAT 방식
  connectivity_type = "public"           # 인터넷으로 나가는 NAT
  tags              = { Name = "${var.project}-regional-nat" }
  depends_on        = [aws_internet_gateway.project] # IGW 다음에 만듦
}

# AWS에 생기는 것: private 안내표(a, c)에 규칙 1줄씩 = "VPC 밖 모든 주소는 NAT로"
resource "aws_route" "private_egress" {
  for_each = var.enable_nat ? var.zones : {} # NAT를 켰으면 a, c 두 개

  route_table_id         = aws_route_table.private[each.key].id # 그 AZ의 private 안내표
  destination_cidr_block = "0.0.0.0/0"                          # 모든 바깥 주소
  # 보낼 NAT: regional이면 공용 NAT 1개([0]), zonal이면 그 AZ의 NAT. 기본값 → aws_nat_gateway.regional[0]
  nat_gateway_id = var.nat_availability_mode == "regional" ? aws_nat_gateway.regional[0].id : aws_nat_gateway.zone[each.key].id
}

# AWS에 생기는 것: (client_vpn을 적었을 때만) 보안 그룹 1개. 기본값 null → 0개
# 보안 그룹 = 서버 앞 "출입 명단". 어느 곳에서 어느 포트로 들어오고(ingress) 나가는지(egress) 허용 목록을 적습니다.
#   명단에 없는 통신은 모두 막힙니다. 규칙은 7 services.tf 의 ..._rule 블록에서 따로 붙입니다.
resource "aws_security_group" "vpn" {
  # 관리 VM에서 Client VPN 터널을 통해 프라이빗 EC2에 접속할 때 쓰는 보안 그룹이다.
  count = var.client_vpn == null ? 0 : 1 # VPN 설정이 없으면 0개

  name_prefix = "${var.project}-vpn-"                              # 이름 앞부분. 뒤는 AWS가 무작위 글자로 채움(이름 겹침 방지)
  description = "Management access through the project Client VPN" # AWS 콘솔에 보이는 설명
  vpc_id      = aws_vpc.project.id
  tags        = { Name = "${var.project}-vpn" }
}

# 외부 관리 접속은 TCP 443. AWS의 서브넷 연결·해제 완료까지 몇 분 걸린다.
# AWS에 생기는 것: (client_vpn을 적었을 때만) Client VPN 접속 지점 1개. 기본값 0개
resource "aws_ec2_client_vpn_endpoint" "project" {
  count = var.client_vpn == null ? 0 : 1

  client_cidr_block = var.client_vpn.client_cidr_block # VPN에 붙은 내 컴퓨터가 받을 주소 범위
  # VPN 서버 인증서: 직접 준 ARN, 없으면 아래에서 만든 자체 서명 인증서(lab["vpn"])
  #   try(식, null) = 식이 오류(아직 없음 등)면 null (← 2 variables.tf 에서 설명)
  server_certificate_arn = coalesce(var.client_vpn.server_certificate_arn, try(aws_acm_certificate.lab["vpn"].arn, null))
  vpc_id                 = aws_vpc.project.id
  security_group_ids     = [aws_security_group.vpn[0].id] # 위 VPN 보안 그룹([0] = count로 만든 첫 번째)
  split_tunnel           = true                           # VPC로 가는 통신만 VPN으로, 나머지는 원래 인터넷으로
  transport_protocol     = "tcp"                          # TCP 사용
  vpn_port               = 443                            # 443 포트(대부분의 네트워크에서 막히지 않음)
  self_service_portal    = "disabled"                     # 설정 파일 내려받는 웹 포털은 안 씀

  # 접속자 확인 방법: 인증서로 확인
  authentication_options {
    type = "certificate-authentication"
    # 접속자 인증서를 검증할 인증서: 직접 준 ARN, 없으면 자체 서명 인증서
    root_certificate_chain_arn = coalesce(var.client_vpn.root_certificate_chain_arn, try(aws_acm_certificate.lab["vpn"].arn, null))
  }

  connection_log_options {
    enabled = false # 접속 기록(로그)은 남기지 않음
  }

  tags = { Name = "${var.project}-vpn" }
}

# AWS에 생기는 것: (VPN을 켰을 때만) VPN을 각 AZ의 app 서브넷에 연결(a, c 두 개). 기본값 0개
resource "aws_ec2_client_vpn_network_association" "zone" {
  for_each = var.client_vpn == null ? {} : var.zones

  client_vpn_endpoint_id = aws_ec2_client_vpn_endpoint.project[0].id
  subnet_id              = aws_subnet.tier["${each.key}-app"].id # 예) a-app, c-app
}

# AWS에 생기는 것: (VPN을 켰을 때만) "VPN 사용자는 VPC 전체에 갈 수 있다"는 허가 규칙 1개. 기본값 0개
resource "aws_ec2_client_vpn_authorization_rule" "project" {
  count = var.client_vpn == null ? 0 : 1

  client_vpn_endpoint_id = aws_ec2_client_vpn_endpoint.project[0].id
  target_network_cidr    = local.vpc_cidr                                # 갈 수 있는 범위: VPC 전체(10.40.0.0/16)
  authorize_all_groups   = true                                          # 모든 VPN 사용자에게 허용
  depends_on             = [aws_ec2_client_vpn_network_association.zone] # 서브넷 연결 후 VPC 접근을 허용한다.
}

# 자체 서명 인증서를 Terraform이 만들어 ACM에 올립니다. 브라우저는 "신뢰할 수 없음" 경고를 보여 줍니다.
# 개인키는 Terraform 상태 파일(관리 서버 안)에 저장되므로 상태 파일을 Git에 올리지 않습니다.
# 쉽게 말해: HTTPS 인증서 = 사이트 신분증. 공인 기관 대신 우리가 직접 도장을 찍은 신분증이라 경고가 뜹니다.
locals {
  # 만들 인증서 이름 목록
  # 처음 나오는 함수:
  #   concat(목록1, 목록2) = 목록 이어 붙이기. 파이썬 목록1 + 목록2
  #   toset(목록)          = 중복 없는 모음으로 바꾸기. 파이썬 set(목록)
  # 계산(기본값):
  #   "alb": alb_certificate_arn이 null(true) && 공개 인증서를 요청하지 않음(14번, 기본 false → !false = true) → ["alb"]
  #   "vpn": client_vpn이 null → []
  #   concat(["alb"], []) → ["alb"] → toset → 인증서 1개("alb")만 만듦
  lab_certificates = toset(concat(
    var.alb_certificate_arn == null && !local.public_certificate_requested ? ["alb"] : [],
    var.client_vpn == null ? [] : ["vpn"],
  ))
}

# AWS에 생기는 것: 없음(Terraform이 컴퓨터 안에서 개인 키를 만듦). 기본값: "alb" 1개
# 개인 키 = 인증서의 짝이 되는 비밀 열쇠. tls 플러그인(2 variables.tf)이 만듭니다.
resource "tls_private_key" "lab" {
  for_each = local.lab_certificates # 인증서 이름마다 하나(기본 "alb")

  algorithm = "RSA" # 키 방식
  rsa_bits  = 2048  # 키 길이(비트). 2048은 일반적인 웹 인증서 수준
}

# AWS에 생기는 것: 없음(컴퓨터 안에서 자체 서명 인증서를 만듦)
resource "tls_self_signed_cert" "lab" {
  for_each = local.lab_certificates

  private_key_pem       = tls_private_key.lab[each.key].private_key_pem            # 위에서 만든 같은 이름의 개인 키로 도장
  validity_period_hours = 19800                                                    # 825일
  allowed_uses          = ["key_encipherment", "digital_signature", "server_auth"] # 쓸 수 있는 용도: 웹 서버 HTTPS
  # 인증서에 적을 도메인 이름
  #   "alb"이면 ["albatross.lab", "*.ap-northeast-2.elb.amazonaws.com"](ALB 기본 주소 모양), 아니면 ["vpn.albatross.lab"]
  dns_names = each.key == "alb" ? ["albatross.lab", "*.${var.aws_region}.elb.amazonaws.com"] : ["vpn.albatross.lab"]

  # 인증서 주인 정보
  subject {
    common_name  = "${each.key}.albatross.lab" # 대표 이름. 예) alb.albatross.lab
    organization = "Albatross Lab"             # 기관 이름
  }
}

# AWS에 생기는 것: ACM(← 2 variables.tf)에 인증서 1개 등록(기본 "alb"). ALB가 이것을 씁니다(7 services.tf).
resource "aws_acm_certificate" "lab" {
  for_each = local.lab_certificates

  certificate_body = tls_self_signed_cert.lab[each.key].cert_pem   # 인증서 본문
  private_key      = tls_private_key.lab[each.key].private_key_pem # 짝이 되는 개인 키

  tags = { Name = "${var.project}-${each.key}-lab-certificate" } # 예) albatross-amazon-alb-lab-certificate

  # lifecycle = 만들기·바꾸기·지우기 방식 조정
  lifecycle {
    # 교체할 때 "새것 먼저 만들고 옛것 지우기". ALB가 옛 인증서를 쓰는 중이라 먼저 지우면 실패하기 때문입니다.
    create_before_destroy = true
  }
}
