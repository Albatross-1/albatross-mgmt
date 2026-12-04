# 사람이 입력하던 값을 Terraform이 스스로 채웁니다.
#  - AMI: 최신 Amazon Linux 2023을 AWS에서 조회
#  - ALB 접속 허용 IP: terraform.tfvars의 edge_ipv4_cidrs (자동 조회는 "인프라 삭제"를 막아 제거함)
#  - SSH 공개 키(Ansible이 쓰는 개인 키와 한 쌍이어야 함). 찾는 순서:
#      1) terraform.tfvars의 ssh_public_key
#      2) /opt/albatross/team-terraform.pub (기본·자동. 팀 설치 프로그램이 컴퓨터마다 만들어 콘솔 컨테이너에 연결해 둔 키)
#      3) 이 폴더의 team-ssh.pub (Git으로 배포됨. 공개 키라 비밀 아님)
#      4) 관리 서버의 ~/.ssh (터미널 실행 때만 가능. 웹 콘솔은 컨테이너 안에서 돌아 ~/.ssh 를 볼 수 없음)
#  - 인증서: network.tf가 자체 서명 인증서를 생성
# 값을 직접 정하고 싶으면 terraform.tfvars에 같은 이름의 변수를 적으면 그 값이 우선합니다.

data "aws_ssm_parameter" "al2023" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

locals {
  vpc_cidr        = var.vpc_cidr != null ? var.vpc_cidr : var.team_defaults.vpc_cidr
  internal_domain = var.internal_domain != null ? var.internal_domain : var.team_defaults.internal_domain
  default_ami_id  = nonsensitive(data.aws_ssm_parameter.al2023.value)

  # 접속 허용 IP는 자동 조회하지 않고 terraform.tfvars에서 받습니다. 인터넷 조회 결과(HTTP 응답 시각 등)는 읽을 때마다 달라져
  # 웹 콘솔의 "인프라 삭제" 검증(삭제 전후 계획 비교)이 stale_plan으로 실패하기 때문입니다. 비우면 ALB 접속이 모두 닫힙니다.
  edge_ipv4_cidrs = var.edge_ipv4_cidrs

  ssh_key_candidates = compact([var.ssh_public_key_file, "/opt/albatross/team-terraform.pub", "${path.module}/team-ssh.pub", "~/.ssh/albatross-amazon.pub", "~/.ssh/id_ed25519.pub", "~/.ssh/id_rsa.pub"])
  ssh_key_found      = [for path in local.ssh_key_candidates : path if fileexists(pathexpand(path))]
  ssh_public_key     = var.ssh_public_key != null ? var.ssh_public_key : (length(local.ssh_key_found) > 0 ? trimspace(file(pathexpand(local.ssh_key_found[0]))) : null)
}
