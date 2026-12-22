# Albatross 관리 서버

각 팀원은 관리 VM 한 대에 자신의 AWS 계정을 연결합니다. 웹에서 Terraform 계획을 확인하고 인프라를 구성한 뒤 Ansible로 서비스를 설치합니다. 운영 중에는 서버 지표와 로그, 장애 복구 이력, CCE 점검 결과를 같은 스택에서 확인할 수 있습니다.

| 하려는 일 | 시작할 곳 |
| --- | --- |
| 서비스와 관리 VM의 연결 구조 보기 | [시스템 구성도](#시스템-구성도) |
| 처음 설치하고 로그인하기 | [설치](#설치) · [팀 설치 가이드](docs/operations/team-install.md) |
| 기존 VM에 팀 릴리스 적용하기 | [기존 VM 업데이트](#기존-vm-업데이트) · [설정 변경](#vm별-설정) |
| 스택 만들고 인프라 구성하기 | [AWS 연결과 Plan](#3-aws-연결과-terraform-plan) · [Terraform 폴더 선택](terraform/README.md) |
| 서비스 가동과 자동 배포 확인하기 | [배포 플레이북](ansible/deployment/README.md) · [CI/CD 설정](deploy/README.md#예시-서비스-자동-배포) |
| 서버 점검과 조치하기 | [점검 기준과 실행](ansible/audit/README.md) · [조치와 재점검](api/README.md#cce-조치-대기와-재점검) |
| 화면과 API 개발하기 | [웹](web/README.md) · [FastAPI](api/README.md) · [관리 DB](db/README.md) · [문서 목록](docs/README.md) |

## 시스템 구성도

서울 리전에서 [Amazon Linux 2023](terraform/target-v2-amazon/README.md) 또는 [Ubuntu 24.04](terraform/target-v2-ubuntu/README.md)로 이중화 구성을 만들면 스택 하나에 **EC2 8대**를 사용합니다. 가용 영역(AZ) A와 C에는 각각 Web, API, DB 서버가 한 대씩 있습니다. B에는 etcd 투표 서버와 모니터링 서버가 한 대씩 있습니다.

```mermaid
flowchart TB
    user["서비스 사용자"] -->|HTTPS 443| alb["공개 ALB"]
    admin["운영자"] -->|SSH 포워딩 · 8080| vm["VMware 관리 VM"]
    alb -->|기본 경로| web
    alb -->|"/api 및 /api/*"| api
    vm -.->|Ansible · SSM| app
    subgraph app["AZ A · C"]
        web["Nginx · 2대"]
        api["FastAPI · 2대"] -->|내부 NLB · 5432| db["PostgreSQL · 2대<br/>Patroni · etcd"]
    end
    db -->|DB 백업| s3["Amazon S3"]
    db -.- witness["etcd 투표 서버 · AZ B"]
    app -.-> monitor["지표·로그 수집 · AZ B<br/>Prometheus · Loki<br/>Grafana"]
```

공개 ALB는 `/api`와 `/api/*` 요청을 FastAPI로, 나머지 요청을 Nginx로 보냅니다. DB 리더가 바뀌면 내부 NLB가 Patroni의 `/primary` 응답을 확인해 새 연결을 현재 리더로 보냅니다. 리더만 S3에 백업을 저장합니다.

관리 웹의 **인프라 구성**에서 계획을 승인하면 Terraform이 AWS 자원을 만듭니다. **서비스 가동**을 누르면 관리 VM에서 Ansible이 AWS Systems Manager(SSM)를 통해 각 서버에 필요한 프로그램을 설치합니다.

[도메인과 HTTPS 설정](terraform/DOMAIN-HTTPS.md) · [서비스 설치 순서](ansible/deployment/README.md) · [DB 백업과 복원](ansible/docs/db-operations.md)

## 설치

### 1. VM에 관리 서버 설치

인터넷에 접속할 수 있고 `sudo` 권한이 있는 x86-64 VM이 필요합니다. Ubuntu 24.04 또는 Rocky Linux 8/9에 일반 사용자로 SSH 접속해 Git과 Ansible을 설치하세요.

- Ubuntu에서는 `sudo apt-get update && sudo apt-get install -y git ansible-core`
- Rocky Linux에서는 `sudo dnf install -y git ansible-core`

아래 명령을 차례로 실행합니다. 설치기가 Docker와 필요한 도구를 준비하고 공식 팀 릴리스의 공개 GHCR 이미지로 관리 서버를 띄웁니다.

```sh
cd ~
git clone https://github.com/Albatross-1/albatross-mgmt.git
cd albatross-mgmt
ansible-playbook -i localhost, -K deploy/ansible/install.yml -e team_personal_recovery=true
```

`sudo -n true`가 성공하면 `-K`를 생략할 수 있습니다. 설치기가 `deploy/.env`와 운영 파일을 준비합니다.

### 2. 관리 웹 열기

Windows PowerShell에서 포워딩을 엽니다. `mgmt-test` 자리에 본인 VM의 SSH 별칭을 넣으세요.

```powershell
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8080:127.0.0.1:8080 mgmt-test
```

[관리 웹](http://127.0.0.1:8080)에서 `albatross`로 로그인합니다. 기본 설치 경로에서는 VM의 `deploy/ops/secrets/console-auth/initial-password`에 첫 비밀번호가 있습니다. [API 상태](http://127.0.0.1:8080/api/health)에 `"status":"ok"`가 표시되면 API가 준비된 상태입니다. 컨테이너 상태는 VM에서 `MGMT_DOCKER_SUDO=1 sh deploy/scripts/team-compose.sh ps`로 확인합니다.

개인 VM에서 비밀번호 초기화를 쓰던 팀원도 기존 `update` 명령만 실행하세요. 관리 콘솔은 `gateway`, `api`, `worker`, `postgres` 4개로 동작합니다. 접속 주소와 로그인 화면의 **비밀번호 초기화**는 그대로입니다. [개인 VM 설정과 주의 사항](docs/operations/team-install.md)

`-L`의 첫 포트는 Windows 포트이고 마지막 포트는 VM의 `MGMT_HTTP_PORT`입니다. Windows에서 이미 8080을 쓰고 있다면 기존 포워딩을 끄거나 첫 포트를 바꿉니다. 첫 포트를 18088로 바꿨다면 VM의 `MGMT_HTTP_ORIGIN`에 `http://127.0.0.1:18088`을 지정하고 [VM별 설정 반영](#vm별-설정-반영) 명령을 실행합니다.

### 3. AWS 연결과 Terraform Plan

예시 웹을 열려면 인프라를 구성하기 전에 PC의 공인 IPv4 주소를 `edge_ipv4_cidrs`에 `/32`로 추가하세요. 설정 위치는 [Amazon Linux](terraform/target-v2-amazon/README.md#로컬-입력과-alb-접속-허용-ip)와 [Ubuntu](terraform/target-v2-ubuntu/README.md#웹에서-실행) 안내를 참고하세요.

Grafana 알림을 받으려면 새 모니터링 서버를 만들기 전에 [텔레그램 설정 안내](deploy/README.md)를 따라 관리 VM의 `deploy/.env`에 봇 토큰과 채팅 ID를 입력하고 `update`를 실행하세요. 기존 SSM 값을 그대로 쓰려면 두 칸을 비워 둡니다.

1. 관리 화면에서 **AWS 로그인**을 눌러 본인 AWS 계정으로 로그인하고 필요한 MFA를 마칩니다.
2. **운영 현황 → 스택 추가**에서 표시 이름과 AWS 리전을 입력하고 **스택 생성**을 누릅니다. 기존 스택은 목록에서 그대로 선택하세요.
3. **인프라 구성**에서 팀 구성이나 [직접 작성한 Terraform 폴더](terraform/README.md#일반-terraform-폴더-실행)를 고릅니다. **계획 확인**을 눌러 추가·변경·삭제 건수를 봅니다. Plan 확인은 여기서 끝입니다. **승인하고 적용**을 눌러야 실제 AWS 반영이 시작됩니다.
4. 이중화 구성을 적용한 뒤 **예시 서비스 → 서비스 가동**을 누릅니다. **최근 가동**에서 응답 확인이 끝나면 예시 웹을 엽니다. 관리 콘솔이 HTTPS 주소를 확인하면 Nginx 서버 상세에 **접속** 버튼이 나타납니다.
5. 예시 웹에 로그인해 항목을 추가한 뒤 페이지를 새로고침하세요. 추가한 항목이 다시 보이면 FastAPI를 통한 DB 쓰기와 조회까지 확인한 것입니다.

[팀 설치 가이드](docs/operations/team-install.md) · [네 구성의 공통 Terraform 입력](terraform/README.md#구성별-팀-공통-입력) · [서비스 배포용 호스트 Ansible 워커](docs/operations/lifecycle.md#호스트-워커와-ssm-연결)

## 기존 VM 업데이트

Terraform·Ansible·CCE 작업이 끝난 뒤 필요한 업데이트를 실행합니다.

| 필요한 작업 | 명령과 반영 범위 |
| --- | --- |
| 저장소 소스 받기 | 깨끗한 `main` 체크아웃에서 `git pull --ff-only origin main`을 실행합니다. README, 설정 예시, 웹·API·설치 소스와 네 공통 `team.auto.tfvars`를 받습니다. 마운트된 Terraform 소스와 작업 트리 방식으로 등록한 Ansible은 다음 실행부터 체크아웃의 변경을 읽습니다. |
| 팀 실행 버전 바꾸기 | 아래 `update` 명령을 실행합니다. 공식 `main`에서 팀 버전을 읽어 해당 릴리스의 Compose·DB SQL과 고정된 GHCR 웹·API·CCE 워커 이미지를 적용합니다. 호스트 Ansible 워커가 설치돼 있으면 함께 갱신합니다. |
| VM별 설정 반영 | [VM별 설정 반영](#vm별-설정-반영)의 `deploy` 명령을 사용합니다. 현재 선택한 팀 릴리스에 로컬 설정을 적용합니다. |

```sh
cd ~/albatross-mgmt
MGMT_DOCKER_SUDO=1 sh deploy/scripts/team-compose.sh update
```

`update`는 현재 작업 브랜치와 Terraform·Ansible 작업 소스 마운트를 유지합니다. 소스와 실행 버전을 모두 갱신할 때는 Git 소스를 받은 뒤 `update`를 실행합니다. 기존 운영 경로와 지원 중인 VM별 설정을 이어 씁니다. AWS 프로필, DB 볼륨, Terraform state도 유지합니다. 끝나면 기존 웹 주소와 `/api/health`를 확인하세요.

이미지 충돌 때문에 `update`로 기동할 수 없다면 [관리 VM 스킬의 복구 순서](.agents/skills/albatross-mgmt/SKILL.md#기존-vm-업데이트)를 확인하세요. 해당 프로젝트를 중지한 뒤 깨끗한 `main`에서 Git을 갱신하고 공식 `update`를 다시 실행합니다.

팀 릴리스 버전은 [deploy/releases/team-version](deploy/releases/team-version)과 릴리스별 고정 이미지 파일에서 확인합니다. `update` 명령이 없는 이전 브랜치에는 새 갱신 스크립트를 먼저 반영합니다. 여러 Compose 파일로 구성한 VM은 [기존 설치 전환](docs/operations/team-deploy.md#기존-설치-전환)을 확인합니다. 개인 이미지 핀으로 시험할 때는 [테스트 VM의 로컬 이미지 실행](docs/operations/team-deploy.md#테스트-vm에서-로컬-이미지-확인)을 사용합니다.

## 이 VM의 관리 콘솔 버전

화면 아래 **이미지 정보**에서 관리 웹, FastAPI, CCE 워커, Ansible 실행기 이미지를 확인하세요. **업데이트 이력**에는 이 VM에서 확인한 팀 릴리스가 최신순으로 나옵니다. 다른 팀원의 VM이나 예시 앱 배포 내역은 포함하지 않습니다.

## VM별 설정

기본 포트와 경로로 설치하면 환경변수를 따로 채울 필요가 없습니다. VM의 SSH 주소·사용자·키와 관리 콘솔 비밀번호, AWS 계정과 MFA는 각자 관리합니다. 인프라 리전은 스택을 등록할 때 선택합니다.

기본값을 바꿀 때는 VM의 `deploy/.env`에서 필요한 항목만 수정합니다. [설정 예시](deploy/.env.example)

| 변수 | 언제 설정하나요? |
| --- | --- |
| `MGMT_HTTP_PORT`, `MGMT_HTTP_ORIGIN` | VM의 포트와 브라우저 접속 주소를 지정합니다. 기존 VM에 `MGMT_AUTH_ORIGIN`이 있으면 그 주소가 우선입니다. |
| `AWS_REGION`, `AWS_PROFILE` | 관리용 AWS 기본 리전을 바꾸거나 수동 AWS 프로필을 쓰는 VM에서 지정합니다. 팀 웹 로그인은 `albatross-team`을 사용합니다. |
| `MGMT_OPS_DIR`, `COMPOSE_PROJECT_NAME` | 기존 운영 디렉터리나 Compose 프로젝트를 이어 쓸 때 기존 값을 유지합니다. 기본 운영 디렉터리는 `deploy/ops/`입니다. |
| `COMPOSE_PROFILES`, 외부 마운트와 개인 이미지 핀 | 개인 VM의 비밀번호 초기화 설정과 운영 경로를 유지합니다. 이전 `MGMT_GATEWAY_PORT` 값이 남아 있어도 내부 전달 포트는 열지 않습니다. |

각 VM의 `deploy/.env`, AWS 로그인·키·시크릿, 인벤토리와 스택 등록, 관리 DB 볼륨, 개인 `*.tfvars`·`*.tfvars.json`, Terraform state·Plan은 해당 VM에 보관합니다. Git에서 받는 `team.auto.tfvars`는 네 구성의 공통값입니다. ALB 접속 허용 IP와 같이 계정별로 다른 값은 VM의 개인 입력 파일에 둡니다.

### VM별 설정 반영

`deploy/.env`를 수정했다면 아래 명령으로 현재 팀 릴리스에 반영합니다.

```sh
cd ~/albatross-mgmt
MGMT_DOCKER_SUDO=1 sh deploy/scripts/team-compose.sh deploy
```

포트를 바꿨다면 Windows 포워딩과 브라우저 주소도 함께 확인합니다. [환경변수와 이미지 핀 상세](docs/operations/team-deploy.md#실행과-버전-선택)

## 예시 Web과 FastAPI 자동 배포

**운영 현황 → VPC 선택 → 예시 서비스 → CI/CD 설정**에서 확인하세요. Web과 FastAPI는 기본으로 켜져 있습니다. 서비스를 처음 가동하고 나서 스위치를 다시 누르면 자동 배포가 꺼집니다.

[example-fe](https://github.com/Albatross-1/example-fe)나 [example-be](https://github.com/Albatross-1/example-be)의 `main`에 변경을 병합하면 빌드가 끝난 서비스만 갱신합니다. 관리 콘솔은 다시 업데이트할 필요가 없습니다.

기존 VM도 설정한 적이 없는 서비스는 다음 가동 확인부터 최신 빌드를 받습니다. 직접 끄거나 이전 버전으로 되돌린 설정은 유지됩니다. [배포 확인과 복구 방법](deploy/README.md#예시-서비스-자동-배포)

## CCE 점검 스크립트 변경

**점검 스크립트를 바꾸면 해당 항목의 조치 스크립트도 함께 수정해 같은 커밋으로 올려 주세요.** CCE-UNIX, CCE-WEB, CCE-DBMS에 모두 적용합니다. 예를 들어 CCE-WEB의 `check/WEB-16.sh`에서 취약 판정 기준을 바꾸면 `fix/WEB-16-fix.sh`도 그 기준을 충족하도록 고쳐야 합니다. 두 파일을 따로 올리면 새 기준으로 점검한 서버에 예전 조치가 실행될 수 있습니다.

1. 변경한 항목의 미리보기와 조치 결과를 확인한 뒤 같은 스크립트로 재점검합니다. 백업을 복원할 수 있는지도 확인하세요.
2. 팀이 변경 사항을 검토해 `main`에 병합하면 **CCE 점검**을 열거나 **다시 조회**를 누르세요. 세 저장소의 `main`을 확인하고 동기화합니다. 각자 VM에 따로 복제한 저장소에서 `git pull`을 할 필요는 없습니다.
3. **점검 실행**을 누르면 관리 앱이 그때의 커밋을 저장합니다. 이후 `main`이 바뀌어도 기존 보고서의 조치와 **같은 범위 재점검**은 저장한 버전을 씁니다. 새 코드를 시험할 때는 **CCE 점검**에서 새 점검을 시작하세요.

[점검과 조치 파일 작성법](ansible/audit/README.md#팀-점검-스크립트-등록) · [CCE 항목별 조치와 백업 복구](ansible/docs/cce-remediation.md)

## 개발 안내

| 경로 | 문서 |
| --- | --- |
| `web/`, `api/` | [웹 개발](web/README.md) · [API 실행과 검사](api/README.md) · [웹 Dockerfile](web/Dockerfile) · [API Dockerfile](api/Dockerfile) |
| `db/`, `deploy/` | [관리 DB 요구사항](docs/development/db-requirements.md) · [관리 VM 배포](docs/operations/team-deploy.md) |
| `terraform/`, `ansible/` | [Amazon Linux 2023 V2](terraform/target-v2-amazon/README.md) · [Ubuntu 24.04 V2](terraform/target-v2-ubuntu/README.md) · [서비스 배포와 점검](docs/operations/lifecycle.md) |

[개발 변경 확인](docs/operations/team-install.md#개발-변경-확인) · [GitHub Actions 관리 서버 검사](.github/workflows/ci.yml)

<details>
<summary>팀 Codex 스킬 사용법</summary>

팀의 `main` 체크아웃에서 `git pull --ff-only origin main`을 실행한 뒤 Codex에서 이 저장소를 엽니다. `.agents/skills/`의 공용 스킬을 다음처럼 불러 쓰세요.

```text
$albatross-mgmt mgmt-team-test라는 새 관리 VM을 설치해 줘.
$albatross-mgmt 지금 VS Code로 접속한 VM에 Albatross를 처음 설치해 줘.
$albatross-mgmt 내 기존 mgmt-team-test VM을 업데이트해 줘.
$humanize-korean README의 한국어 문장을 다듬어 줘.
```

`$albatross-mgmt`는 새 VM을 복제해 SSH와 VS Code를 연결하고 이 README의 Ansible 설치 절차를 따릅니다. 기존 VM은 아래의 업데이트 절차를 사용합니다. 새 VM은 4 vCPU·8 GiB로 만들고 `user1`로 접속합니다. 원본 VM이나 SSH 키 경로를 찾지 못하면 사용자에게 묻습니다. `$humanize-korean`은 명령어와 기술 내용을 그대로 두고 한국어 문장을 다듬습니다.

VS Code Remote SSH로 접속한 VM에서는 바로 작업을 시작할 수 있습니다. Albatross가 처음이면 설치하고 이미 쓰고 있다면 업데이트하세요. 원격 VM에 저장소가 없다면, 스킬이 있는 Codex 창에서 VM의 SSH 별칭을 알려 주거나 원격 터미널에서 아래 Git clone 명령까지 실행한 뒤 그 폴더를 Codex로 엽니다.

[관리 VM 스킬](.agents/skills/albatross-mgmt/SKILL.md) · [한국어 윤문 스킬](.agents/skills/humanize-korean/SKILL.md)

</details>
