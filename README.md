# Albatross 관리 서버

Albatross는 VMware에 설치하는 AWS 관리 서버입니다. 팀원은 각자 VMware에 관리 서버를 설치해 본인의 AWS 계정을 연결할 수 있습니다. 한 웹에서 AWS 리소스와 비용을 확인하고 Amazon Linux 2023 또는 Ubuntu 24.04로 실습 인프라를 구성할 수 있습니다.

## 설치

인터넷과 `sudo`를 사용할 수 있는 x86-64 VM을 준비합니다. 지원 운영체제는 Ubuntu 24.04와 Rocky Linux 8/9입니다. VM에 SSH로 접속한 뒤 Git과 Ansible을 설치합니다.

- Ubuntu에서 `sudo apt-get update && sudo apt-get install -y git ansible-core`
- Rocky Linux에서 `sudo dnf install -y git ansible-core`

### 1. VM에서 관리 서버 설치

VM에서 아래 명령을 실행합니다. 설치기가 Docker를 준비하고 공개 GHCR에서 검증된 최신 웹·API 이미지를 받아 관리 서버를 시작합니다.

```sh
git clone https://github.com/Albatross-1/albatross-mgmt.git
cd albatross-mgmt
ansible-playbook -K deploy/ansible/install.yml -e team_personal_recovery=true
```

VM마다 수정할 값은 `deploy/.env`에 둡니다. `deploy/compose.yaml`을 사용해 실행하고 `MGMT_IMAGE_TAG`로 팀 이미지 버전을 고릅니다. [VM별 설정과 갱신](docs/operations/team-install.md#vm별로-수정할-설정)

### 2. 관리 웹 열기

Windows PowerShell에서 VM 접속 정보를 넣고 SSH 포워딩을 실행합니다.

```powershell
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8080:127.0.0.1:8080 -i "개인키_경로" "사용자@VM_IP"
```

[관리 웹](http://127.0.0.1:8080)을 열고 `albatross`로 로그인합니다. 첫 비밀번호는 VM의 `deploy/ops/secrets/console-auth/initial-password`에 있습니다. 포트 변경과 기존 VM 전환 방법은 팀 설치 가이드에 정리했습니다. [팀 설치 가이드](docs/operations/team-install.md)

### 3. AWS 계정 연결

홈, 운영 현황 또는 AWS 비용 화면에서 **AWS 로그인**을 누릅니다. 팝업에서 공식 AWS 로그인과 필요한 MFA를 마치면 관리 웹에서 AWS 정보를 볼 수 있습니다. **운영 현황**에서 스택을 고르고 **인프라 구성**을 누르면 Terraform 계획이 열립니다. [AWS 연결과 인프라 구성](docs/operations/team-install.md#3-내-aws-계정-연결)

## 기존 VM 업데이트

진행 중인 Terraform·Ansible·CCE 작업을 마치고 VM에서 실행합니다.

```sh
cd ~/albatross-mgmt && MGMT_DOCKER_SUDO=1 sh deploy/scripts/team-compose.sh update
```

공식 팀 릴리스에서 Compose, 웹·API·CCE 워커 이미지, 설치된 호스트 Ansible 워커를 함께 갱신합니다. 현재 작업 브랜치와 VM의 `.env`, DB 볼륨, AWS 인증, Terraform 상태는 그대로 사용합니다. 새 서비스가 정상 기동하면 이 프로젝트의 퇴역 컨테이너만 정리합니다. 명령이 끝나면 기존 웹 주소와 `/api/health`를 확인하세요.

이전 브랜치에는 팀 릴리스 갱신 도구를 한 번 반영합니다. 이후에는 위 명령 한 줄로 팀 릴리스를 적용합니다. [호스트 실행기 설치와 기존 구성 호환성](docs/operations/team-install.md#통합-저장소-업데이트)

### 여러 Compose 파일로 설치한 VM의 첫 전환

기존 `deploy/.env`와 `MGMT_OPS_DIR`을 사용합니다. 설정 플레이북이 기존 설정을 옮기고 새 Compose에 필요한 디렉터리를 준비합니다. 별도 Terraform·Ansible 환경 파일을 사용했거나 예전 로컬 모니터링을 정리할 때는 먼저 [기존 설치 전환](docs/operations/team-deploy.md#기존-설치-전환)을 확인하세요.

```sh
cd ~/albatross-mgmt &&
git pull --ff-only &&
ansible-playbook -K deploy/ansible/install.yml --tags settings &&
MGMT_DOCKER_SUDO=1 sh deploy/scripts/team-compose.sh update
```

다음부터는 위의 한 줄 업데이트를 사용하세요.

## 개발 변경 확인

- 화면은 [웹 개발 모드](web/README.md#화면-코드-수정)에서 수정하고 브라우저로 확인합니다.
- API는 [로컬 API 실행](api/README.md#api만-실행하기)과 API 테스트를 이용합니다. PR의 [관리 서버 검사](.github/workflows/ci.yml)에서도 웹·API 검사를 실행합니다.
- Terraform·Ansible 작업 트리 확인은 [개발 변경 확인](docs/operations/team-install.md#개발-변경-확인)을 참고하세요. 팀에서 승격한 이미지를 사용할 때는 위의 한 줄 업데이트를 실행합니다.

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

## Terraform 구성별 안내

- [Amazon Linux 2023 V2](terraform/target-v2-amazon/README.md)
- [Ubuntu 24.04 V2](terraform/target-v2-ubuntu/README.md)
