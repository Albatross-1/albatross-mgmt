# ============================================================
# [읽는 순서 4/19] auto-defaults.tf
# 이전 파일: target-variables.tf  →  다음 파일: network.tf
# 이 파일이 만드는 것: AWS에 만드는 물건은 없습니다.
#   - data: AWS에 "최신 Amazon Linux 2023 AMI ID가 뭐냐"고 조회만 합니다.
#   - locals: 비어 있는 입력(null)을 팀 공통값·조회 결과·파일 내용으로 채운 최종값
# 알아야 할 것:
#   - 다른 파일은 var.vpc_cidr 대신 여기서 고른 local.vpc_cidr 처럼 "최종값"을 씁니다.
#   - A ? B : C(조건식), [for ... if ...](골라내기), length ← 2 variables.tf 에서 설명
#   - AMI ← 2 variables.tf 의 instances 설명
# ============================================================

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
# 쉽게 말해: 실제 코드(아래 ssh_key_candidates)의 순서는 1) 다음에 ssh_public_key_file(적었을 때만)이 먼저 오고,
#   그 뒤가 2) → 3) → ~/.ssh/albatross-amazon.pub → id_ed25519.pub → id_rsa.pub 입니다.
#   3)의 team-ssh.pub 파일은 지금 저장소에 없어서, 찾는 단계에서 그냥 건너뜁니다.

# data 블록 = AWS에서 정보를 "조회만" 하는 블록(만들지 않음). 다른 곳에서 data.종류.이름 으로 씁니다.
# aws_ssm_parameter = SSM Parameter Store(AWS의 설정값 보관함)에서 값 하나를 읽습니다.
# 아래 경로는 AWS가 직접 관리하는 공개 값이라, 읽으면 늘 "지금 최신 Amazon Linux 2023(x86_64) AMI ID"가 나옵니다.
data "aws_ssm_parameter" "al2023" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64" # 읽을 값의 경로
}

locals {
  # 최종 VPC 범위: 개인 값(var.vpc_cidr)이 있으면 그것, 없으면 팀 공통값
  #   기본값: null != null → false → var.team_defaults.vpc_cidr → "10.40.0.0/16"
  vpc_cidr = var.vpc_cidr != null ? var.vpc_cidr : var.team_defaults.vpc_cidr
  # 최종 사설 도메인: 같은 방식. 기본값 → "amazon.albatross.test"
  internal_domain = var.internal_domain != null ? var.internal_domain : var.team_defaults.internal_domain
  # 기본 AMI ID: 위 data에서 읽은 값. 예) "ami-0123456789abcdef0" 모양
  #   nonsensitive(값) = "비밀" 표시를 떼는 함수. Parameter Store 값은 자동으로 비밀 취급되어
  #   plan 화면에 (sensitive)로 가려지는데, AMI ID는 비밀이 아니라서 보이게 합니다.
  default_ami_id = nonsensitive(data.aws_ssm_parameter.al2023.value)

  # 접속 허용 IP는 자동 조회하지 않고 terraform.tfvars에서 받습니다. 인터넷 조회 결과(HTTP 응답 시각 등)는 읽을 때마다 달라져
  # 웹 콘솔의 "인프라 삭제" 검증(삭제 전후 계획 비교)이 stale_plan으로 실패하기 때문입니다. 비우면 ALB 접속이 모두 닫힙니다.
  # 쉽게 말해: 입력값을 그대로 옮겨 담습니다. 기본값 [] → 7 services.tf 에서 허용 규칙이 0개가 됩니다.
  edge_ipv4_cidrs = var.edge_ipv4_cidrs

  # SSH 공개 키 파일 후보 목록(앞에 있을수록 우선)
  #   compact(목록) = null·빈 문자열("")을 빼는 함수. 파이썬 [x for x in 목록 if x]
  #   path.module   = 이 폴더(terraform/target-v2-amazon)의 경로
  #   "${식}"       = 문자열 안에 값 끼워 넣기. 파이썬 f"{식}"
  # 기본값으로 계산: var.ssh_public_key_file 이 null → compact가 뺌
  #   → ["/opt/albatross/team-terraform.pub", "<이 폴더>/team-ssh.pub",
  #      "~/.ssh/albatross-amazon.pub", "~/.ssh/id_ed25519.pub", "~/.ssh/id_rsa.pub"]
  ssh_key_candidates = compact([var.ssh_public_key_file, "/opt/albatross/team-terraform.pub", "${path.module}/team-ssh.pub", "~/.ssh/albatross-amazon.pub", "~/.ssh/id_ed25519.pub", "~/.ssh/id_rsa.pub"])
  # 후보 중 실제로 있는 파일만 골라냄
  #   pathexpand(경로) = ~ 를 홈 폴더로 바꿈(파이썬 os.path.expanduser)
  #   fileexists(경로) = 파일이 있나(파이썬 os.path.isfile)
  # 예) 웹 콘솔에서는 보통 ["/opt/albatross/team-terraform.pub"] 하나만 남습니다.
  ssh_key_found = [for path in local.ssh_key_candidates : path if fileexists(pathexpand(path))]
  # 최종 공개 키 내용
  #   file(경로)      = 파일 내용 읽기(파이썬 open(경로).read())
  #   trimspace(문자) = 앞뒤 공백·줄바꿈 제거(파이썬 str.strip())
  # 흐름: ① var.ssh_public_key 를 적었으면 그 값
  #       ② 아니면 찾은 파일이 1개 이상일 때 첫 번째 파일([0]) 내용
  #       ③ 하나도 없으면 null → 7 services.tf 의 precondition이 오류로 알려 줌
  ssh_public_key = var.ssh_public_key != null ? var.ssh_public_key : (length(local.ssh_key_found) > 0 ? trimspace(file(pathexpand(local.ssh_key_found[0]))) : null)
}
