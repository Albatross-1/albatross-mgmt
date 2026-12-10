# Terraform이 자동으로 읽는 Ubuntu 24.04 LTS V2 팀 공통값입니다.
team_defaults = {
  vpc_cidr                = "10.92.0.0/16"
  internal_domain         = "ubuntu-v2.albatross.test"
  db_backup_bucket_prefix = "albatross-db"
}
