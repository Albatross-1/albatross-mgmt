# ============================================================
# [읽는 순서 19/19] tests/database_backup.tftest.hcl  (19번 안에서 1/7)
# 이전 파일: target-outputs.tf  →  다음 파일: tests/database_restore.tftest.hcl
# 이 파일이 AWS에 만드는 것: 없습니다. terraform test 로 실행하는 "자동 검사" 파일입니다.
#   확인하는 것: DB 백업 S3 버킷의 이름 규칙·보안 설정, 보존 버킷을 쓸 때 새 버킷을 만들지 않는지
# 알아야 할 것(테스트 문법은 여기서 한 번 설명하고, 다른 테스트 파일은 이 파일을 가리킵니다):
#   - terraform test = tests/ 폴더의 *.tftest.hcl 을 읽어 run 블록을 차례로 실행하는 명령
#   - run "이름" { command = plan ... } = 실제로 만들지 않고 "계획(plan)"만 세워 본 뒤 결과를 검사
#   - assert { condition, error_message } = condition이 false면 그 검사가 실패하고 error_message를 보여 줌
#   - mock_provider = 가짜 공급자. 진짜 AWS에 접속하지 않고, 정해 준 값이나 임의 값을 돌려줍니다.
#       그래서 AWS 계정 없이도 검사할 수 있습니다.
#   - 검사 대상: 12 database-backup.tf, 17 outputs.tf
# ============================================================

# 가짜 AWS 공급자
mock_provider "aws" {
  # mock_data "종류" { defaults = {...} } = 이 종류의 data(조회)를 하면 이 값을 돌려줌
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" } # 계정 번호 조회 → 가짜 번호 123456789012
  }

  mock_data "aws_partition" {
    defaults = { partition = "aws" } # 파티션 조회 → "aws"
  }

  mock_data "aws_ssm_parameter" {
    defaults = { value = "ami-0123456789abcdef0" } # 최신 AMI 조회(4 auto-defaults.tf) → 가짜 AMI ID
  }
}

# 2 variables.tf 에 선언된 http·tls 공급자도 가짜로 바꿔 둡니다(진짜를 내려받거나 쓰지 않게).
mock_provider "http" {}
mock_provider "tls" {}

# 이 파일의 모든 run에 공통으로 넣을 입력값
variables {
  ssh_public_key      = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFixtureFixtureFixtureFixtureFixtureFixtu fixture" # 시험용 가짜 공개 키(7 services.tf 의 precondition 통과용)
  target_architecture = null                                                                                    # 새 구성을 끈 단일 DB 상태로 검사
}

# 검사 1: 새 스택이면 이 폴더가 버킷을 직접 만들고 보안 설정을 모두 거는가
run "new_stack_manages_a_private_bucket" {
  command = plan

  # 이 run에서만 쓰는 입력값(위 공통값에 더함)
  variables {
    project = "stack-new-fixture"
  }

  # 버킷 이름 앞부분 확인
  #   "albatross-db" + "-" + "123456789012"(가짜 계정) + "-" + trim(substr("stack-new-fixture", 0, 10), "-") + "-"
  #   substr → "stack-new-",  trim → "stack-new"  → "albatross-db-123456789012-stack-new-"
  assert {
    condition     = aws_s3_bucket.database[0].bucket_prefix == "albatross-db-123456789012-stack-new-"
    error_message = "A new bucket must use the team prefix, account and project."
  }

  # 보안 설정 4가지가 모두 있는가
  #   1) 공개 정책 차단 = true
  #   2) 버전 보관 = "Enabled" (versioning_configuration은 블록이라 목록으로 보여서 [0]으로 첫 번째를 꺼냄)
  #   3) 암호화 설정 1개   4) HTTPS 강제 정책 1개
  assert {
    condition = (
      aws_s3_bucket_public_access_block.database[0].block_public_policy &&
      aws_s3_bucket_versioning.database[0].versioning_configuration[0].status == "Enabled" &&
      length(aws_s3_bucket_server_side_encryption_configuration.database) == 1 &&
      length(aws_s3_bucket_policy.database) == 1
    )
    error_message = "The new bucket must have versioning, S3 public access controls, encryption and a TLS policy."
  }
}

# 검사 2: 보존 버킷 이름을 받으면 버킷을 새로 만들지 않고 그 버킷을 가리키기만 하는가
run "recreated_stack_uses_retained_backup_without_managing_its_bucket" {
  command = plan

  variables {
    albatross_retained_db_backup_bucket = "fixture-db-from-a-previous-vpc" # 이전 스택의 버킷 이름(가짜)
  }

  # 버킷과 그 설정 4가지가 모두 0개인가(create_db_backup_bucket = false)
  assert {
    condition = (
      length(aws_s3_bucket.database) == 0 &&
      length(aws_s3_bucket_public_access_block.database) == 0 &&
      length(aws_s3_bucket_versioning.database) == 0 &&
      length(aws_s3_bucket_server_side_encryption_configuration.database) == 0 &&
      length(aws_s3_bucket_policy.database) == 0
    )
    error_message = "The retained bucket and its settings must stay outside this VPC state."
  }

  # 출력·권한·엔드포인트가 보존 버킷을 가리키는가
  #   output.이름 = 17 outputs.tf 의 결과값을 꺼내 봄
  #   strcontains(글자, 찾을 것) = 파이썬 (찾을 것 in 글자)
  #   1) database_recovery.backup_bucket == 보존 버킷 이름
  #   2) retained_database_backup_bucket 출력도 같은 이름
  #   3) db 역할 정책에 "arn:aws:s3:::fixture-db-from-a-previous-vpc/backups/*" 가 들어 있음
  #   4) db_restore 역할 정책에 ".../receipts/*" 가 들어 있음
  #   5) S3 게이트웨이 엔드포인트는 1개(보존 버킷이어도 만듦)
  assert {
    condition = (
      output.database_recovery.backup_bucket == "fixture-db-from-a-previous-vpc" &&
      output.retained_database_backup_bucket == output.database_recovery.backup_bucket &&
      strcontains(aws_iam_role_policy.database["db"].policy, "arn:aws:s3:::fixture-db-from-a-previous-vpc/backups/*") &&
      strcontains(aws_iam_role_policy.database["db_restore"].policy, "arn:aws:s3:::fixture-db-from-a-previous-vpc/receipts/*") &&
      length(aws_vpc_endpoint.database_s3) == 1
    )
    error_message = "The recovery output, DB access policies and VPC endpoint must work with the retained bucket."
  }
}
