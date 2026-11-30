# Albatross 관리 서버

Albatross는 VMware에 설치하는 AWS 관리 서버입니다. 팀원은 각자 VMware에 관리 서버를 설치해 본인의 AWS 계정을 연결할 수 있습니다. 한 웹에서 AWS 리소스와 비용을 확인하고 Amazon Linux 2023 또는 Ubuntu 24.04로 실습 인프라를 구성할 수 있습니다.

## 설치

인터넷과 `sudo`를 사용할 수 있는 x86-64 VM을 준비합니다. 지원 운영체제는 Ubuntu 24.04와 Rocky Linux 8/9입니다. VM에 SSH로 접속한 뒤 Git과 Ansible을 설치합니다.

- Ubuntu에서 `sudo apt-get update && sudo apt-get install -y git ansible-core`
- Rocky Linux에서 `sudo dnf install -y git ansible-core`

### 1. VM에서 관리 서버 설치

VM에서 저장소를 내려받고 Docker를 준비합니다.

```sh
git clone https://github.com/Albatross-1/albatross-mgmt.git
cd albatross-mgmt
ansible-playbook -K deploy/ansible/install.yml --tags bootstrap
```

비공개 팀 이미지를 받으려면 GitHub 계정으로 GHCR에 로그인합니다. 암호 입력란에 조직 패키지를 읽을 수 있는 `read:packages` 토큰을 입력한 뒤 설치를 실행합니다. [GHCR 읽기 인증](docs/operations/team-install.md#ghcr-읽기-인증)

```sh
sudo -H "$(command -v docker)" login ghcr.io
ansible-playbook -K deploy/ansible/install.yml -e team_personal_recovery=true
```

### 2. 관리 웹 열기

Windows PowerShell에서 VM 접속 정보를 넣고 SSH 포워딩을 실행합니다.

```powershell
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8080:127.0.0.1:8080 -i "개인키_경로" "사용자@VM_IP"
```

[관리 웹](http://127.0.0.1:8080)을 열고 `albatross`로 로그인합니다. 첫 비밀번호는 VM의 `deploy/ops/secrets/console-auth/initial-password`에 있습니다. 포트 변경과 기존 VM 전환 방법은 팀 설치 가이드에 정리했습니다. [팀 설치 가이드](docs/operations/team-install.md)

### 3. AWS 계정 연결

홈, 운영 현황 또는 AWS 비용 화면에서 **AWS 로그인**을 누릅니다. 팝업에서 공식 AWS 로그인과 필요한 MFA를 마치면 관리 웹에서 AWS 정보를 볼 수 있습니다. **운영 현황**에서 스택을 고르고 **인프라 구성**을 누르면 Terraform 계획이 열립니다. [AWS 연결과 인프라 구성](docs/operations/team-install.md#3-내-aws-계정-연결)

## 저장소 구조

| 경로 | 관리하는 파일 |
| --- | --- |
| [`web/`](web/) | React 관리 화면과 Nginx |
| [`api/`](api/) | FastAPI와 워커 |
| [`db/`](db/) | PostgreSQL 스키마와 데모 데이터 |
| [`deploy/`](deploy/) | 관리 서버 설치, Compose, 모니터링 |
| [`terraform/`](terraform/) | Amazon Linux 2023·Ubuntu 24.04 스택 소스 |
| [`ansible/`](ansible/) | 서비스 배포, 점검, SSM 플레이북 |
| [`docs/`](docs/) | 개발 문서와 운영 절차 |

관리 화면과 API의 Docker 이미지는 각각 빌드합니다. VM별 설정, 키와 Terraform 상태는 `.gitignore`로 Git에서 제외합니다.
