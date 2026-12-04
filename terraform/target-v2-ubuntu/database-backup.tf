# PostgreSQL의 사설 이름과 S3 백업. 수업 DB 배치는 terraform_test/test03_postgre/main.tf,
# 서비스 설치는 ansible_test/test07_postgre_role/postgre_setup.yml 참고. Route 53·S3는 추가 구성.
locals {
  primary_db_name = one([for name, node in local.instances : name if node.role == "db"])
  db_app_networks = [for zone in local.zones : zone.app_cidr]
}

resource "aws_route53_zone" "private" {
  name = local.internal_domain
  vpc { vpc_id = aws_vpc.project.id }
  tags = { Name = "${var.project}-private-dns" }
}

resource "aws_route53_record" "db" {
  zone_id = aws_route53_zone.private.zone_id
  name    = "db.${trimsuffix(local.internal_domain, ".")}"
  type    = "A"
  ttl     = 30
  records = [aws_instance.node[local.primary_db_name].private_ip]

  lifecycle {
    # 복구 절차가 변경한 운영 DB 주소는 이후 Terraform 적용에서도 보존한다.
    ignore_changes = [records]
  }
}

variable "enable_db_backups" {
  description = "켜면 PostgreSQL 백업·복구에 사용할 비공개 S3 버킷과 DB 인스턴스의 접근 권한을 만듭니다."
  type        = bool
  default     = null
}

variable "force_destroy_db_backup_bucket" {
  description = "켜면 실습 인프라 삭제 시 DB 백업 버킷과 안의 모든 백업 버전을 영구 삭제합니다."
  type        = bool
  default     = false
  nullable    = false
}

resource "aws_s3_bucket" "database" {
  # 실습용 true를 apply로 상태에 먼저 기록해야 삭제 때 객체 버전까지 비워진다.
  count         = local.enable_db_backups ? 1 : 0
  bucket_prefix = "${var.project}-db-"
  force_destroy = var.force_destroy_db_backup_bucket
  tags          = { Name = "${var.project}-database-backups" }
}

resource "aws_s3_bucket_public_access_block" "database" {
  count                   = local.enable_db_backups ? 1 : 0
  bucket                  = aws_s3_bucket.database[0].id
  block_public_acls       = true
  ignore_public_acls      = true
  block_public_policy     = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "database" {
  count  = local.enable_db_backups ? 1 : 0
  bucket = aws_s3_bucket.database[0].id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "database" {
  count  = local.enable_db_backups ? 1 : 0
  bucket = aws_s3_bucket.database[0].id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_policy" "database" {
  count  = local.enable_db_backups ? 1 : 0
  bucket = aws_s3_bucket.database[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "SecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.database[0].arn, "${aws_s3_bucket.database[0].arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
}

# 백업은 S3 게이트웨이 엔드포인트를 통과한다.
resource "aws_vpc_endpoint" "database_s3" {
  count             = local.enable_db_backups ? 1 : 0
  vpc_id            = aws_vpc.project.id
  service_name      = "com.amazonaws.${var.aws_region}.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = [for table in aws_route_table.private : table.id]
  tags              = { Name = "${var.project}-database-s3" }
}

resource "aws_vpc_security_group_egress_rule" "database_s3" {
  count             = local.enable_db_backups ? 1 : 0
  security_group_id = aws_security_group.service["db"].id
  prefix_list_id    = aws_vpc_endpoint.database_s3[0].prefix_list_id
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

resource "aws_iam_role" "database" {
  for_each    = local.enable_db_backups ? toset(["db", "db_restore"]) : toset([])
  name_prefix = "${var.project}-${each.key}-"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ec2.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "database" {
  for_each = aws_iam_role.database
  role     = each.value.name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = each.key == "db" ? [
      {
        Effect   = "Allow"
        Action   = ["s3:PutObject", "s3:AbortMultipartUpload"]
        Resource = "${aws_s3_bucket.database[0].arn}/backups/*"
      }
      ] : [
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = "${aws_s3_bucket.database[0].arn}/backups/*"
      },
      {
        Effect   = "Allow"
        Action   = ["s3:PutObject"]
        Resource = "${aws_s3_bucket.database[0].arn}/receipts/*"
      }
    ]
  })
}

resource "aws_iam_instance_profile" "database" {
  for_each    = aws_iam_role.database
  name_prefix = "${var.project}-${each.key}-"
  role        = each.value.name

  # 생성 시 백업 권한을 먼저 준비한다. 삭제 시 반대로 DB 종료 후 버킷을 비운다.
  depends_on = [aws_iam_role_policy.database]
}
