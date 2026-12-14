# 재구성한 Patroni DB가 보존된 버킷의 백업을 읽을 수 있는지, 단일 DB 권한은 그대로인지 확인합니다.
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

override_resource {
  target          = aws_ebs_volume.monitoring
  override_during = plan
  values          = { id = "vol-0123456789abcdef0" }
}

variables {
  ssh_public_key                      = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFixtureFixtureFixtureFixtureFixtureFixtu fixture"
  albatross_retained_db_backup_bucket = "fixture-db-from-a-previous-vpc"
}

run "patroni_database_can_read_only_its_retained_backups" {
  command = plan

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

run "single_database_keeps_write_only_access" {
  command = plan

  variables {
    target_architecture = null
  }

  assert {
    condition = (
      length(aws_iam_role_policy.database_restore) == 0 &&
      !strcontains(aws_iam_role_policy.database["db"].policy, "s3:GetObject")
    )
    error_message = "단일 DB 구성의 백업 권한은 바뀌지 않아야 합니다."
  }
}
