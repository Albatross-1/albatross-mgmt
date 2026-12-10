# [Ubuntu 전용] AMI 조회: target-v2-amazon은 Amazon Linux 2023 SSM 공개 파라미터를 읽고,
# 이 구성은 Canonical(소유자 계정)이 올린 Ubuntu 24.04 LTS AMI 중 가장 최신을 aws_ami로 찾습니다.
# (웹 콘솔 실행기는 aws_ssm_parameter를 /aws/service/ami-amazon-linux-latest/ 경로로만 허용하므로
#  Canonical SSM 파라미터 대신 허용 목록의 aws_ami·aws_partition을 씁니다.)
# 그 밖의 내용은 target-v2-amazon과 같습니다.
#
# 사람이 입력하던 값을 Terraform이 스스로 채웁니다.
#  - AMI: 최신 Ubuntu 24.04 LTS(Noble)를 AWS에서 조회
#  - ALB 접속 허용 IP: terraform.tfvars의 edge_ipv4_cidrs (자동 조회는 "인프라 삭제"를 막아 제거함)
#  - SSH 공개 키(Ansible이 쓰는 개인 키와 한 쌍이어야 함). 찾는 순서:
#      1) terraform.tfvars의 ssh_public_key
#      2) /opt/albatross/team-terraform.pub (기본·자동. 팀 설치 프로그램이 컴퓨터마다 만들어 콘솔 컨테이너에 연결해 둔 키)
#      3) 이 폴더의 team-ssh.pub (Git으로 배포됨. 공개 키라 비밀 아님)
#      4) 관리 서버의 ~/.ssh (터미널 실행 때만 가능. 웹 콘솔은 컨테이너 안에서 돌아 ~/.ssh 를 볼 수 없음)
#  - 인증서: network.tf가 자체 서명 인증서를 생성
# 값을 직접 정하고 싶으면 terraform.tfvars에 같은 이름의 변수를 적으면 그 값이 우선합니다.

data "aws_partition" "ubuntu" {}

data "aws_ami" "ubuntu" {
  most_recent = true
  owners      = [local.canonical_ami_owners[data.aws_partition.ubuntu.partition]]

  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-*"]
  }

  filter {
    name   = "architecture"
    values = ["x86_64"]
  }

  filter {
    name   = "root-device-type"
    values = ["ebs"]
  }
}

locals {
  vpc_cidr        = var.vpc_cidr != null ? var.vpc_cidr : var.team_defaults.vpc_cidr
  internal_domain = var.internal_domain != null ? var.internal_domain : var.team_defaults.internal_domain
  default_ami_id  = data.aws_ami.ubuntu.id

  # Canonical이 Ubuntu 공식 AMI를 올리는 계정입니다(파티션별).
  canonical_ami_owners = {
    aws        = "099720109477"
    aws-cn     = "837727238323"
    aws-us-gov = "513442679011"
  }

  # 접속 허용 IP는 자동 조회하지 않고 terraform.tfvars에서 받습니다. 인터넷 조회 결과(HTTP 응답 시각 등)는 읽을 때마다 달라져
  # 웹 콘솔의 "인프라 삭제" 검증(삭제 전후 계획 비교)이 stale_plan으로 실패하기 때문입니다. 비우면 ALB 접속이 모두 닫힙니다.
  edge_ipv4_cidrs = var.edge_ipv4_cidrs

  ssh_key_candidates = compact([var.ssh_public_key_file, "/opt/albatross/team-terraform.pub", "${path.module}/team-ssh.pub", "~/.ssh/albatross-ubuntu.pub", "~/.ssh/id_ed25519.pub", "~/.ssh/id_rsa.pub"])
  ssh_key_found      = [for path in local.ssh_key_candidates : path if fileexists(pathexpand(path))]
  ssh_public_key     = var.ssh_public_key != null ? var.ssh_public_key : (length(local.ssh_key_found) > 0 ? trimspace(file(pathexpand(local.ssh_key_found[0]))) : null)
}
