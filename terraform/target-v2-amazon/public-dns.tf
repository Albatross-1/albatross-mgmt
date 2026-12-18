# ============================================================
# [읽는 순서 14/19] public-dns.tf
# 이전 파일: target-monitoring.tf  →  다음 파일: telegram-path.tf
# 이 파일이 AWS에 만드는 것: 기본값(dns_zone_id·public_hostname 비어 있음)에서는 아무것도 만들지 않습니다.
#   두 값을 함께 적었을 때만:
#   - ACM 공개 인증서 1개(DNS 검증)와 검증용 DNS 레코드, 발급 완료 대기
#   - public_hostname → ALB 연결 레코드(A, alias) 1개
# 알아야 할 것:
#   - Route 53·호스팅 영역·ACM ← 2 variables.tf,  alias 레코드 ← 11 target-database.tf
#   - create_before_destroy ← 5 network.tf,  precondition ← 7 services.tf
#   - local.public_certificate_requested 는 5 network.tf(자체 서명 인증서를 만들지 말지)에서도 씁니다.
# ============================================================

# 공개 도메인 자동화. dns_zone_id와 public_hostname을 함께 적으면 다음을 Terraform이 처리합니다.
#  1) ACM 공개 인증서 요청(DNS 검증)과 검증 레코드 생성, 발급 완료까지 대기
#  2) ALB 리스너가 이 인증서를 쓰도록 연결(services.tf)
#  3) public_hostname -> ALB 별칭(A) 레코드 생성. 인프라를 다시 만들어도 새 ALB를 자동으로 가리킵니다.
# alb_certificate_arn을 직접 넣으면 인증서는 그 값을 쓰고, 이 파일은 ALB 연결 레코드만 만듭니다.
# 호스팅 영역은 스택 밖에서 한 번만 만들고 ID만 넘깁니다(스택과 함께 지우면 네임서버가 바뀌어 위임이 깨집니다).
locals {
  # 공개 도메인을 쓰나? = 도메인 이름과 영역 ID를 둘 다 적었나. 기본값: false && false → false
  public_dns_enabled = var.public_hostname != null && var.dns_zone_id != null
  # 공개 인증서를 새로 발급받나? = 공개 도메인을 쓰고 && 인증서 ARN을 직접 주지 않았나. 기본값 → false
  public_certificate_requested = local.public_dns_enabled && var.alb_certificate_arn == null
}

# AWS에 생기는 것: 없음. terraform_data = Terraform 안에만 있는 빈 물건. 여기서는 아래 precondition 검사를 담는 그릇으로만 씁니다.
resource "terraform_data" "public_dns_inputs" {
  # 둘 중 하나만 적은 실수를 계획 단계에서 알려 줍니다.
  lifecycle {
    # 조건: (도메인이 비었나) == (영역 ID가 비었나) → 둘 다 비었거나 둘 다 적었으면 true
    #   기본값: (true) == (true) → true → 통과,  도메인만 적음: (false) == (true) → false → 메시지 출력
    precondition {
      condition     = (var.public_hostname == null) == (var.dns_zone_id == null)
      error_message = "public_hostname과 dns_zone_id는 함께 적거나 둘 다 비워야 합니다."
    }
  }
}

# AWS에 생기는 것: (공개 인증서를 요청할 때만) ACM 공개 인증서 1개. 기본값 0개
resource "aws_acm_certificate" "public" {
  count = local.public_certificate_requested ? 1 : 0

  domain_name       = var.public_hostname # 인증서에 적을 도메인. 예) amazon.example.com
  validation_method = "DNS"               # 도메인 주인 확인 방법: AWS가 알려 준 DNS 레코드를 만들어 증명

  tags = { Name = "${var.project}-public-certificate" }

  lifecycle {
    create_before_destroy = true # 교체할 때 새 인증서 먼저(← 5 network.tf)
  }
}

# AWS에 생기는 것: (공개 인증서를 요청할 때만) 도메인 확인용 DNS 레코드. 보통 1개(CNAME). 기본값 0개
#   ACM이 "이 이름으로 이 값을 적어 두면 주인으로 인정하겠다"고 알려 준 정보(domain_validation_options)를
#   { 도메인 → { name, type, record } } 사전으로 바꿔 for_each에 넣습니다.
#   예) { "amazon.example.com" = { name = "_abc.amazon.example.com.", type = "CNAME", record = "_xyz.acm-validations.aws." } }
resource "aws_route53_record" "public_validation" {
  for_each = local.public_certificate_requested ? {
    for option in aws_acm_certificate.public[0].domain_validation_options : option.domain_name => {
      name   = option.resource_record_name
      type   = option.resource_record_type
      record = option.resource_record_value
    }
  } : {}

  zone_id         = var.dns_zone_id     # 공개 호스팅 영역에 적음
  name            = each.value.name     # 레코드 이름
  type            = each.value.type     # 레코드 종류(보통 CNAME)
  records         = [each.value.record] # 레코드 값
  ttl             = 60                  # 60초 기억
  allow_overwrite = true                # 같은 이름의 레코드가 이미 있어도 덮어씀(다시 만들 때 충돌 방지)
}

# AWS에 생기는 것: 없음(발급 완료를 기다리는 단계). 인증서가 "발급됨"이 될 때까지 다음 단계로 넘어가지 않습니다.
#   7 services.tf 의 edge_certificate_arn 이 이 블록의 certificate_arn 을 1순위 후보로 씁니다.
resource "aws_acm_certificate_validation" "public" {
  count = local.public_certificate_requested ? 1 : 0

  certificate_arn = aws_acm_certificate.public[0].arn
  # 위에서 만든 검증 레코드들의 전체 이름 목록
  validation_record_fqdns = [for record in aws_route53_record.public_validation : record.fqdn]
}

# AWS에 생기는 것: (공개 도메인을 쓸 때만) public_hostname → 공개 ALB 연결 레코드 1개. 기본값 0개
resource "aws_route53_record" "public_edge" {
  count = local.public_dns_enabled ? 1 : 0

  zone_id         = var.dns_zone_id
  name            = var.public_hostname # 예) amazon.example.com
  type            = "A"
  allow_overwrite = true # 손으로 먼저 만든 같은 이름의 레코드가 있어도 이어받습니다.

  # 가리킬 곳: 7 services.tf 의 공개 ALB
  alias {
    name                   = aws_lb.edge.dns_name
    zone_id                = aws_lb.edge.zone_id
    evaluate_target_health = false
  }
}
