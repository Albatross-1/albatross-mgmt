# Terraform이 자동으로 읽는 Amazon Linux 2023 V2 팀 공통값입니다.
team_defaults = {
  vpc_cidr                = "10.40.0.0/16"
  internal_domain         = "amazon.albatross.test"
  db_backup_bucket_prefix = "albatross-db"
}
