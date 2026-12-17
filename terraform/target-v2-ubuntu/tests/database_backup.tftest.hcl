mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }

  mock_data "aws_partition" {
    defaults = { partition = "aws" }
  }

  # [Ubuntu 전용] AMI는 aws_ami(Canonical Ubuntu 24.04)로 조회합니다.
  mock_data "aws_ami" {
    defaults = { id = "ami-0123456789abcdef0" }
  }
}

mock_provider "http" {}
mock_provider "tls" {}

variables {
  ssh_public_key      = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFixtureFixtureFixtureFixtureFixtureFixtu fixture"
  target_architecture = null
}

run "new_stack_manages_a_private_bucket" {
  command = plan

  variables {
    project = "stack-new-fixture"
  }

  assert {
    condition     = aws_s3_bucket.database[0].bucket_prefix == "albatross-db-123456789012-stack-new-"
    error_message = "A new bucket must use the team prefix, account and project."
  }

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

run "recreated_stack_uses_retained_backup_without_managing_its_bucket" {
  command = plan

  variables {
    albatross_retained_db_backup_bucket = "fixture-db-from-a-previous-vpc"
  }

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
