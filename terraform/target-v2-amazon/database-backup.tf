# ============================================================
# [읽는 순서 12/19] database-backup.tf
# 이전 파일: target-database.tf  →  다음 파일: target-monitoring.tf
# 이 파일이 AWS에 만드는 것(기본값 기준):
#   - Route 53 사설 DNS 영역 1개(amazon.albatross.test)와 레코드 db.amazon.albatross.test → 운영 DB IP
#   - DB 백업용 S3 버킷 1개와 그 설정 4개(공개 차단, 버전 보관, 암호화, HTTPS 강제 정책)
#   - S3 게이트웨이 엔드포인트 1개(DB가 NAT를 거치지 않고 S3로 가는 전용 길)와 DB의 S3(443) 나가기 규칙
#   - DB용 IAM 역할 2개(db, db_restore), 권한 정책 2개(+새 구성이면 복원 권한 1개), 인스턴스 프로파일 2개
#   - 입력 빈칸 3개(enable_db_backups, force_destroy_db_backup_bucket, albatross_retained_db_backup_bucket)
# 알아야 할 것:
#   - Route 53·호스팅 영역 ← 2 variables.tf,  S3 버킷 ← 1 team.auto.tfvars,  IAM 역할·인스턴스 프로파일 ← 7 services.tf
#   - jsonencode·assume_role_policy ← 9 ssm.tf,  one() ← 10 telegraf.tf,  trimsuffix·alias ← 11 target-database.tf
#   - "보존 버킷": 스택을 지우고 다시 만들어도 백업이 남아 있도록, 웹 실행기가 이전 버킷 이름을 넘겨줄 수 있습니다.
#     그때는 이 폴더가 버킷을 새로 만들지 않고 그 버킷을 가리키기만 합니다.
# ============================================================

# PostgreSQL의 사설 이름과 S3 백업. 수업 DB 배치는 terraform_test/test03_postgre/main.tf,
# 서비스 설치는 ansible_test/test07_postgre_role/postgre_setup.yml 참고. Route 53·S3는 추가 구성.
locals {
  # 운영 DB 서버 이름. role이 "db"인 서버 이름만 골라 one()으로 하나를 꺼냄
  #   기본값: one(["db-a"]) → "db-a"
  primary_db_name = one([for name, node in var.instances : name if node.role == "db"])
  # app 서브넷 주소 목록(DB가 접속을 허락할 범위로 Ansible에 넘김)
  #   사전에 for를 돌리면 값이 하나씩 나옵니다 → ["10.40.10.0/24", "10.40.11.0/24"]
  db_app_networks = [for zone in var.zones : zone.app_cidr]
  # 버킷을 이 폴더가 새로 만들까? = 백업을 켰고(true) && 보존 버킷 이름이 없음(null)
  #   기본값: true && true → true
  create_db_backup_bucket = var.enable_db_backups && var.albatross_retained_db_backup_bucket == null
  # 최종 버킷 이름: 새로 만들면 그 버킷 이름, 아니면 보존 버킷 이름
  db_backup_bucket_name = local.create_db_backup_bucket ? aws_s3_bucket.database[0].id : var.albatross_retained_db_backup_bucket
  # 최종 버킷 ARN(← 2 variables.tf):
  #   새로 만들면 → 그 버킷의 ARN
  #   보존 버킷이면 → "arn:<파티션>:s3:::<버킷 이름>" 을 직접 조립. 파티션은 보통 "aws"
  #       예) "arn:aws:s3:::fixture-db-from-a-previous-vpc"
  #   백업을 껐으면 → null
  db_backup_bucket_arn = local.create_db_backup_bucket ? aws_s3_bucket.database[0].arn : (
    var.enable_db_backups ? "arn:${data.aws_partition.database_backup[0].partition}:s3:::${local.db_backup_bucket_name}" : null
  )
}

# AWS에 생기는 것: Route 53 사설 호스팅 영역 1개(amazon.albatross.test). 이 VPC 안에서만 이 도메인이 보입니다.
resource "aws_route53_zone" "private" {
  name = local.internal_domain        # "amazon.albatross.test"(4 auto-defaults.tf)
  vpc { vpc_id = aws_vpc.project.id } # 이 VPC에 연결 = 사설 영역(인터넷에서는 안 보임)
  tags = { Name = "${var.project}-private-dns" }
}

# AWS에 생기는 것: 사설 DNS 레코드 1개 db.amazon.albatross.test → 운영 DB(db-a)의 사설 IP
resource "aws_route53_record" "db" {
  zone_id = aws_route53_zone.private.zone_id                      # 위 사설 영역에 적음
  name    = "db.${trimsuffix(local.internal_domain, ".")}"        # → "db.amazon.albatross.test"
  type    = "A"                                                   # 이름 → IPv4 주소
  ttl     = 30                                                    # 다른 서버가 이 답을 30초만 기억(바뀌면 빨리 반영)
  records = [aws_instance.node[local.primary_db_name].private_ip] # aws_instance.node["db-a"]의 사설 IP

  lifecycle {
    # 복구 절차가 변경한 운영 DB 주소는 이후 Terraform 적용에서도 보존한다.
    # 쉽게 말해: 복구로 이 레코드가 다른 서버 IP로 바뀌어도, 다음 적용 때 원래 IP로 되돌리지 않습니다.
    ignore_changes = [records]
  }
}

# 입력 빈칸 enable_db_backups. 기본값 true(백업 버킷과 권한을 만듦)
variable "enable_db_backups" {
  description = "켜면 PostgreSQL 백업·복구에 사용할 비공개 S3 버킷과 DB 인스턴스의 접근 권한을 만듭니다."
  type        = bool
  default     = true
}

# 입력 빈칸 force_destroy_db_backup_bucket. 기본값 false
# true면 인프라를 지울 때 버킷 안에 백업이 있어도 통째로 지웁니다. false면 백업이 남아 있으면 버킷 삭제가 거부됩니다.
variable "force_destroy_db_backup_bucket" {
  description = "이 루트가 직접 생성한 버킷의 삭제 옵션입니다. 웹의 별도 백업 state에는 적용되지 않습니다."
  type        = bool
  default     = false
  nullable    = false # null은 받지 않음 → null이 오면 false
}

# 입력 빈칸 albatross_retained_db_backup_bucket. 보존 버킷 이름. 기본값 null(보존 버킷 없음 → 새로 만듦)
# 사람이 적는 값이 아니라 웹 실행기가 넣어 주는 값입니다.
variable "albatross_retained_db_backup_bucket" {
  description = "웹 실행기가 별도 Terraform 계획이나 이전 보존 기록에서 확인한 DB 백업 버킷 이름입니다."
  type        = string
  default     = null

  # 검사: 비어 있거나, S3 버킷 이름 규칙에 맞는가
  #   ^[a-z0-9]        첫 글자 소문자·숫자
  #   [a-z0-9.-]{1,61} 가운데 소문자·숫자·점·하이픈 1~61개
  #   [a-z0-9]$        마지막 글자 소문자·숫자  → 전체 3~63자(S3 규칙)
  # 계산 예: "fixture-db-from-a-previous-vpc" → 통과,  "My_Bucket" → 대문자·밑줄 → 메시지 출력
  validation {
    condition     = var.albatross_retained_db_backup_bucket == null || can(regex("^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$", var.albatross_retained_db_backup_bucket))
    error_message = "Use a valid S3 bucket name."
  }
}

# 조회: 지금 로그인한 AWS 계정 정보(계정 번호 12자리). 버킷을 새로 만들 때만 1번 조회
data "aws_caller_identity" "database_backup" {
  count = local.create_db_backup_bucket ? 1 : 0
}

# 조회: AWS 파티션 이름(일반 리전은 "aws"). 보존 버킷의 ARN을 조립할 때만 1번 조회. 기본값에서는 0번
data "aws_partition" "database_backup" {
  count = var.enable_db_backups && !local.create_db_backup_bucket ? 1 : 0
}

# AWS에 생기는 것: S3 버킷 1개. 이름 = 앞부분 + Terraform이 붙이는 고유 글자
#   bucket_prefix 조립: "<팀 앞부분>-<계정 번호>-<project 앞 10자에서 양끝 - 뺀 것>-"
#   처음 나오는 함수:
#     substr(문자열, 시작, 길이) = 파이썬 문자열[시작:시작+길이].  substr("albatross-amazon", 0, 10) → "albatross-"
#     trim(문자열, 글자)          = 양끝의 그 글자 빼기. 파이썬 str.strip("-").  trim("albatross-", "-") → "albatross"
#   기본값: "albatross-db" + "-" + "123456789012"(예시 계정) + "-" + "albatross" + "-"
#     → "albatross-db-123456789012-albatross-"
#   테스트 값(project = "stack-new-fixture"): substr → "stack-new-" → trim → "stack-new"
#     → "albatross-db-123456789012-stack-new-"   (tests/database_backup.tftest.hcl 이 이 값을 확인)
#   AWS 규칙상 bucket_prefix는 37자까지라 앞부분 12자, project 10자로 잘라 둡니다(← 2 variables.tf).
resource "aws_s3_bucket" "database" {
  count         = local.create_db_backup_bucket ? 1 : 0
  bucket_prefix = "${var.team_defaults.db_backup_bucket_prefix}-${data.aws_caller_identity.database_backup[0].account_id}-${trim(substr(var.project, 0, 10), "-")}-"
  force_destroy = var.force_destroy_db_backup_bucket # 지울 때 안의 백업까지 지울지(기본 false)
  # 태그: Name = albatross-amazon-database-backups, AlbatrossDatabaseBackup = "true"(백업 버킷 표시)
  tags = { Name = "${var.project}-database-backups", AlbatrossDatabaseBackup = "true" }

  lifecycle {
    # 새 이름 규칙은 새 버킷에만 적용한다.
    # 쉽게 말해: 이름 규칙이 바뀌어도 이미 있는 버킷을 지우고 새로 만들지 않습니다(백업 보호).
    ignore_changes = [bucket_prefix]
  }
}

# AWS에 생기는 것: 버킷 공개 차단 설정. 4가지 모두 true = 어떤 방법으로도 인터넷에 공개되지 않게 막음
resource "aws_s3_bucket_public_access_block" "database" {
  count                   = local.create_db_backup_bucket ? 1 : 0
  bucket                  = aws_s3_bucket.database[0].id
  block_public_acls       = true # 공개 권한(ACL)을 새로 거는 것 차단
  ignore_public_acls      = true # 이미 걸린 공개 권한도 무시
  block_public_policy     = true # 공개 정책을 거는 것 차단
  restrict_public_buckets = true # 공개 정책이 있어도 외부 접근 제한
}

# AWS에 생기는 것: 버전 보관 켜기. 파일을 덮어쓰거나 지워도 이전 버전이 남아 되살릴 수 있습니다.
resource "aws_s3_bucket_versioning" "database" {
  count  = local.create_db_backup_bucket ? 1 : 0
  bucket = aws_s3_bucket.database[0].id

  versioning_configuration {
    status = "Enabled" # 켬
  }
}

# AWS에 생기는 것: 저장 암호화 설정. 버킷에 들어가는 파일을 AES256 방식으로 자동 암호화
resource "aws_s3_bucket_server_side_encryption_configuration" "database" {
  count  = local.create_db_backup_bucket ? 1 : 0
  bucket = aws_s3_bucket.database[0].id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256" # S3가 관리하는 키로 암호화
    }
  }
}

# AWS에 생기는 것: 버킷 정책 1개 = "암호화되지 않은 통신(HTTP)으로 오는 요청은 누구든 거부"
#   아래 jsonencode 안에는 주석을 달지 않으므로 여기서 풀어 둡니다.
#   Sid       = "SecureTransport"           규칙 이름
#   Effect    = "Deny"                      거부 규칙
#   Principal = "*"                         누구든
#   Action    = "s3:*"                      모든 S3 동작
#   Resource  = [버킷 자체, "버킷/*"(안의 모든 파일)]
#   Condition = aws:SecureTransport 가 "false"일 때(= HTTPS가 아닐 때)
resource "aws_s3_bucket_policy" "database" {
  count  = local.create_db_backup_bucket ? 1 : 0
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
# 쉽게 말해: VPC 안에서 S3로 바로 가는 전용 길입니다. NAT를 거치지 않으니 인터넷으로 나가지 않고 NAT 요금도 들지 않습니다.
# AWS에 생기는 것: VPC 엔드포인트 1개(albatross-amazon-database-s3). 보존 버킷을 쓸 때도 만듦
resource "aws_vpc_endpoint" "database_s3" {
  count             = var.enable_db_backups ? 1 : 0
  vpc_id            = aws_vpc.project.id
  service_name      = "com.amazonaws.${var.aws_region}.s3" # 연결할 서비스: 서울 리전 S3 → com.amazonaws.ap-northeast-2.s3
  vpc_endpoint_type = "Gateway"                            # 게이트웨이 방식(라우트 테이블에 길을 추가)
  # 길을 추가할 안내표: 5 network.tf 의 private a·c → [private["a"].id, private["c"].id]
  route_table_ids = [for table in aws_route_table.private : table.id]
  tags            = { Name = "${var.project}-database-s3" }
}

# AWS에 생기는 것: db 보안 그룹의 "S3로 443 나가기" 규칙 1개
#   prefix_list_id = AWS가 관리하는 "S3 주소 목록"의 이름표. IP를 직접 적지 않고 S3 주소 전체를 상대로 지정
resource "aws_vpc_security_group_egress_rule" "database_s3" {
  count             = var.enable_db_backups ? 1 : 0
  security_group_id = aws_security_group.service["db"].id # 7 services.tf 의 db 보안 그룹
  prefix_list_id    = aws_vpc_endpoint.database_s3[0].prefix_list_id
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

# AWS에 생기는 것: IAM 역할 2개(db, db_restore). EC2만 빌려 쓸 수 있음(assume_role_policy ← 9 ssm.tf)
#   만들어지는 JSON은 9 ssm.tf 의 역할과 같습니다(EC2 서비스에게 sts:AssumeRole 허용).
resource "aws_iam_role" "database" {
  for_each    = var.enable_db_backups ? toset(["db", "db_restore"]) : toset([])
  name_prefix = "${var.project}-${each.key}-" # 예) albatross-amazon-db-
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ec2.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

# AWS에 생기는 것: 위 역할마다 S3 권한 정책 1개(2개)
#   아래 jsonencode 안의 Statement는 역할에 따라 다릅니다(each.key == "db" ? [db용] : [db_restore용]).
#     db(운영 DB)         → s3:PutObject, s3:AbortMultipartUpload  on  <버킷>/backups/*
#                           = 백업 파일 올리기만(큰 파일 나눠 올리다 취소하는 권한 포함). 읽기·지우기 불가
#     db_restore(복구 DB) → s3:GetObject on <버킷>/backups/*   = 백업 읽기
#                           s3:PutObject on <버킷>/receipts/*  = 복구했다는 확인서 쓰기
#   "${local.db_backup_bucket_arn}/backups/*" → 예) "arn:aws:s3:::albatross-db-...-albatross-xxxx/backups/*"
resource "aws_iam_role_policy" "database" {
  for_each = aws_iam_role.database # db, db_restore
  role     = each.value.name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = each.key == "db" ? [
      {
        Effect   = "Allow"
        Action   = ["s3:PutObject", "s3:AbortMultipartUpload"]
        Resource = "${local.db_backup_bucket_arn}/backups/*"
      }
      ] : [
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = "${local.db_backup_bucket_arn}/backups/*"
      },
      {
        Effect   = "Allow"
        Action   = ["s3:PutObject"]
        Resource = "${local.db_backup_bucket_arn}/receipts/*"
      }
    ]
  })
}

# Patroni 구성을 다시 만들면 DB 서버가 이 버킷의 최신 백업을 직접 찾아 복원한다. 단일 DB 권한은 그대로 둔다.
# AWS에 생기는 것: (백업 켜짐 && 새 구성 켜짐일 때) db 역할에 복원용 권한 정책 1개 추가
#   아래 jsonencode 안의 Statement 3개:
#     1) s3:ListBucket on <버킷>, 조건 s3:prefix = backups/*  → backups/ 아래 파일 목록 보기(최신 백업 찾기)
#     2) s3:GetObject  on <버킷>/backups/*                     → 백업 파일 읽기
#     3) s3:PutObject  on <버킷>/receipts/*                    → 복원 확인서 쓰기
#   새 구성이 꺼진 단일 DB에는 이 정책을 붙이지 않으므로, 단일 DB는 여전히 "올리기만" 할 수 있습니다.
resource "aws_iam_role_policy" "database_restore" {
  count = var.enable_db_backups && local.target_enabled ? 1 : 0
  role  = aws_iam_role.database["db"].name # db 역할(db-a와 db-c가 같이 씀, 7 services.tf)
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Action    = ["s3:ListBucket"]
        Resource  = local.db_backup_bucket_arn
        Condition = { StringLike = { "s3:prefix" = ["backups/*"] } }
      },
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = "${local.db_backup_bucket_arn}/backups/*"
      },
      {
        Effect   = "Allow"
        Action   = ["s3:PutObject"]
        Resource = "${local.db_backup_bucket_arn}/receipts/*"
      },
    ]
  })
}

# AWS에 생기는 것: 인스턴스 프로파일 2개(db, db_restore). 7 services.tf 의 DB 서버가 이 사원증을 씁니다.
resource "aws_iam_instance_profile" "database" {
  for_each    = aws_iam_role.database
  name_prefix = "${var.project}-${each.key}-"
  role        = each.value.name

  # 생성 시 백업 권한을 먼저 준비한다. 삭제 시 반대로 DB 종료 후 버킷을 비운다.
  depends_on = [aws_iam_role_policy.database]
}
