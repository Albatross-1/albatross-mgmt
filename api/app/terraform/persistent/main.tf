# 인프라와 별개로 관리하는 스택 전용 백업. 콘솔이 검증한 계정과 버킷만 허용한다.
terraform {
  required_version = ">= 1.11, < 2.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.47"
    }
  }
}

variable "account" { type = string }
variable "project" { type = string }
variable "region" { type = string }
variable "bucket_name" { type = string }

provider "aws" {
  region              = var.region
  allowed_account_ids = [var.account]
  default_tags {
    tags = { Project = var.project, ManagedBy = "Terraform" }
  }
}

resource "aws_s3_bucket" "database" {
  bucket = var.bucket_name
  # 이 루트의 destroy는 별도로 확인한 스택 삭제 계획에만 허용한다.
  force_destroy = true
  tags          = { Name = "${var.project}-database-backups", AlbatrossDatabaseBackup = "true" }
}

resource "aws_s3_bucket_public_access_block" "database" {
  bucket                  = aws_s3_bucket.database.bucket
  block_public_acls       = true
  ignore_public_acls      = true
  block_public_policy     = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "database" {
  bucket = aws_s3_bucket.database.bucket

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "database" {
  bucket = aws_s3_bucket.database.bucket

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_policy" "database" {
  bucket = aws_s3_bucket.database.bucket
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "SecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.database.arn, "${aws_s3_bucket.database.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
}

output "bucket_name" {
  value = aws_s3_bucket.database.bucket
}
