# ============================================================
# [읽는 순서 19/19] tests/database_restore.tftest.hcl  (19번 안에서 2/7)
# 이전 파일: tests/database_backup.tftest.hcl  →  다음 파일: tests/ec2_timezone.tftest.hcl
# 이 파일이 AWS에 만드는 것: 없습니다(자동 검사 파일).
#   확인하는 것: 새 구성(Patroni)의 DB가 보존 버킷 백업을 "조회·읽기"할 수 있는지, 단일 DB 권한은 그대로인지
# 알아야 할 것:
#   - run·assert·mock_provider·variables ← tests/database_backup.tftest.hcl
#   - 검사 대상: 12 database-backup.tf 의 aws_iam_role_policy.database_restore
# ============================================================

# 재구성한 Patroni DB가 보존된 버킷의 백업을 읽을 수 있는지, 단일 DB 권한은 그대로인지 확인합니다.
# 가짜 공급자 설정(← tests/database_backup.tftest.hcl 과 같음)
mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_data "aws_partition" {
    defaults = { partition = "aws" }
  }
  mock_data "aws_ssm_parameter" {
    defaults = { value = "ami-0123456789abcdef0" }
  }
}
mock_provider "http" {}
mock_provider "tls" {}

# override_resource = 특정 resource의 값을 정해 둔 값으로 바꿔치기
#   plan 단계(override_during = plan)에서 모니터링 데이터 디스크의 id를 "vol-0123456789abcdef0"으로 채웁니다.
override_resource {
  target          = aws_ebs_volume.monitoring
  override_during = plan
  values          = { id = "vol-0123456789abcdef0" }
}

variables {
  ssh_public_key                      = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFixtureFixtureFixtureFixtureFixtureFixtu fixture" # 가짜 공개 키
  albatross_retained_db_backup_bucket = "fixture-db-from-a-previous-vpc"                                                        # 보존 버킷(가짜)
}

# 검사 1: 새 구성(기본값)일 때 복원 정책이 정확히 이 JSON과 같은가
run "patroni_database_can_read_only_its_retained_backups" {
  command = plan

  # 아래 jsonencode 안에는 주석을 달지 않습니다. 기대하는 Statement 3개:
  #   1) s3:ListBucket on "arn:aws:s3:::fixture-db-from-a-previous-vpc", 조건 s3:prefix = backups/*
  #   2) s3:GetObject  on ".../backups/*"
  #   3) s3:PutObject  on ".../receipts/*"
  #   한 글자라도 다르면(권한이 더 많거나 적으면) 실패 → "이 권한만 더한다"를 보장
  assert {
    condition = aws_iam_role_policy.database_restore[0].policy == jsonencode({
      Version = "2012-10-17"
      Statement = [
        {
          Effect    = "Allow"
          Action    = ["s3:ListBucket"]
          Resource  = "arn:aws:s3:::fixture-db-from-a-previous-vpc"
          Condition = { StringLike = { "s3:prefix" = ["backups/*"] } }
        },
        {
          Effect   = "Allow"
          Action   = ["s3:GetObject"]
          Resource = "arn:aws:s3:::fixture-db-from-a-previous-vpc/backups/*"
        },
        {
          Effect   = "Allow"
          Action   = ["s3:PutObject"]
          Resource = "arn:aws:s3:::fixture-db-from-a-previous-vpc/receipts/*"
        },
      ]
    })
    error_message = "Patroni DB에는 해당 버킷의 백업 조회·읽기와 확인서 쓰기 권한만 더해야 합니다."
  }
}

# 검사 2: 새 구성을 끈 단일 DB는 복원 정책이 없고, db 정책에 읽기(GetObject)가 없는가
run "single_database_keeps_write_only_access" {
  command = plan

  variables {
    target_architecture = null # 새 구성 끔
  }

  assert {
    condition = (
      length(aws_iam_role_policy.database_restore) == 0 &&                    # 복원 정책 0개
      !strcontains(aws_iam_role_policy.database["db"].policy, "s3:GetObject") # db 정책에 읽기 권한 없음
    )
    error_message = "단일 DB 구성의 백업 권한은 바뀌지 않아야 합니다."
  }
}
