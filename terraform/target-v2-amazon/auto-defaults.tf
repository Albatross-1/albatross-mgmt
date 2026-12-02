# 사람이 입력하던 값을 Terraform이 스스로 채웁니다. (terraform.tfvars 없이도 "인프라 구성"이 동작하는 이유)
#  - AMI: 최신 Amazon Linux 2023을 AWS에서 조회
#  - ALB 접속 허용 IP: Terraform을 실행하는 관리 서버의 공인 IP
#  - SSH 공개 키(Ansible이 쓰는 개인 키와 한 쌍이어야 함). 찾는 순서:
#      1) terraform.tfvars의 ssh_public_key
#      2) /opt/albatross/team-terraform.pub (팀 설치 프로그램이 컴퓨터마다 자동 생성하는 키. 콘솔 컨테이너에 마운트될 때만 보임)
#      3) 이 폴더의 team-ssh.pub (Git으로 배포됨. 공개 키라 비밀 아님)
#      4) 관리 서버의 ~/.ssh (터미널 실행 때만 가능. 웹 콘솔은 컨테이너 안에서 돌아 ~/.ssh 를 볼 수 없음)
#  - 인증서: network.tf가 자체 서명 인증서를 생성
# 값을 직접 정하고 싶으면 terraform.tfvars에 같은 이름의 변수를 적으면 그 값이 우선합니다.

data "aws_ssm_parameter" "al2023" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

data "http" "my_ip" {
  count = length(var.edge_ipv4_cidrs) == 0 ? 1 : 0

  url = "https://checkip.amazonaws.com"

  lifecycle {
    postcondition {
      condition     = self.status_code == 200
      error_message = "관리 서버의 공인 IP를 확인하지 못했습니다. terraform.tfvars에 edge_ipv4_cidrs = [\"내IP/32\"]를 적으세요."
    }
  }
}

locals {
  default_ami_id = nonsensitive(data.aws_ssm_parameter.al2023.value)

  edge_ipv4_cidrs = length(var.edge_ipv4_cidrs) > 0 ? var.edge_ipv4_cidrs : toset(["${chomp(data.http.my_ip[0].response_body)}/32"])

  ssh_key_candidates = compact([var.ssh_public_key_file, "/opt/albatross/team-terraform.pub", "${path.module}/team-ssh.pub", "~/.ssh/albatross-amazon.pub", "~/.ssh/id_ed25519.pub", "~/.ssh/id_rsa.pub"])
  ssh_key_found      = [for path in local.ssh_key_candidates : path if fileexists(pathexpand(path))]
  ssh_public_key     = var.ssh_public_key != null ? var.ssh_public_key : (length(local.ssh_key_found) > 0 ? trimspace(file(pathexpand(local.ssh_key_found[0]))) : null)
}
