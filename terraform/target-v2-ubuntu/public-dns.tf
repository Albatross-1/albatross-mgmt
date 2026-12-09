# 공개 도메인 자동화. dns_zone_id와 public_hostname을 함께 적으면 다음을 Terraform이 처리합니다.
#  1) ACM 공개 인증서 요청(DNS 검증)과 검증 레코드 생성, 발급 완료까지 대기
#  2) ALB 리스너가 이 인증서를 쓰도록 연결(services.tf)
#  3) public_hostname -> ALB 별칭(A) 레코드 생성. 인프라를 다시 만들어도 새 ALB를 자동으로 가리킵니다.
# alb_certificate_arn을 직접 넣으면 인증서는 그 값을 쓰고, 이 파일은 ALB 연결 레코드만 만듭니다.
# 호스팅 영역은 스택 밖에서 한 번만 만들고 ID만 넘깁니다(스택과 함께 지우면 네임서버가 바뀌어 위임이 깨집니다).
locals {
  public_dns_enabled           = var.public_hostname != null && var.dns_zone_id != null
  public_certificate_requested = local.public_dns_enabled && var.alb_certificate_arn == null
}

resource "terraform_data" "public_dns_inputs" {
  # 둘 중 하나만 적은 실수를 계획 단계에서 알려 줍니다.
  lifecycle {
    precondition {
      condition     = (var.public_hostname == null) == (var.dns_zone_id == null)
      error_message = "public_hostname과 dns_zone_id는 함께 적거나 둘 다 비워야 합니다."
    }
  }
}

resource "aws_acm_certificate" "public" {
  count = local.public_certificate_requested ? 1 : 0

  domain_name       = var.public_hostname
  validation_method = "DNS"

  tags = { Name = "${var.project}-public-certificate" }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_route53_record" "public_validation" {
  for_each = local.public_certificate_requested ? {
    for option in aws_acm_certificate.public[0].domain_validation_options : option.domain_name => {
      name   = option.resource_record_name
      type   = option.resource_record_type
      record = option.resource_record_value
    }
  } : {}

  zone_id         = var.dns_zone_id
  name            = each.value.name
  type            = each.value.type
  records         = [each.value.record]
  ttl             = 60
  allow_overwrite = true
}

resource "aws_acm_certificate_validation" "public" {
  count = local.public_certificate_requested ? 1 : 0

  certificate_arn         = aws_acm_certificate.public[0].arn
  validation_record_fqdns = [for record in aws_route53_record.public_validation : record.fqdn]
}

resource "aws_route53_record" "public_edge" {
  count = local.public_dns_enabled ? 1 : 0

  zone_id         = var.dns_zone_id
  name            = var.public_hostname
  type            = "A"
  allow_overwrite = true # 손으로 먼저 만든 같은 이름의 레코드가 있어도 이어받습니다.

  alias {
    name                   = aws_lb.edge.dns_name
    zone_id                = aws_lb.edge.zone_id
    evaluate_target_health = false
  }
}
