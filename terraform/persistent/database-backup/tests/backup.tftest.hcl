mock_provider "aws" {}

variables {
  account     = "123456789012"
  project     = "stack-0123456789ab"
  region      = "ap-northeast-2"
  bucket_name = "albatross-db-123456789012-stack-0123-0123456789ab"
}

run "dedicated_private_backup" {
  command = plan
  assert {
    condition = (
      aws_s3_bucket.database.bucket == var.bucket_name &&
      aws_s3_bucket.database.force_destroy &&
      aws_s3_bucket_versioning.database.versioning_configuration[0].status == "Enabled" &&
      aws_s3_bucket_public_access_block.database.block_public_policy &&
      aws_s3_bucket_public_access_block.database.restrict_public_buckets &&
      output.bucket_name == var.bucket_name
    )
    error_message = "Check backup ownership, versioning, public access and managed removal."
  }
}
