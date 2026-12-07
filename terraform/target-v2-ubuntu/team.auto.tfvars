# VM의 terraform.tfvars에서 지정하는 개별 변수는 이 파일에서 설정하지 않습니다.
team_defaults = {
  vpc_cidr                = "10.92.0.0/16"
  internal_domain         = "ubuntu-v2.albatross.test"
  instance_type           = "t3.small"
  witness_instance_type   = "t3.small"
  db_backup_bucket_prefix = "albatross-db"
}
