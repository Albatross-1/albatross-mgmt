# 계정, SSH 공개 키, 외부 접속 허용 IP는 각 관리 VM에서 관리합니다.
team_defaults = {
  vpc_cidr              = "10.91.0.0/16"
  internal_domain       = "ubuntu.albatross.test"
  instance_type         = "t3.small"
  ssh_user              = "ubuntu"
  enable_nat            = true
  nat_availability_mode = "regional"
}
