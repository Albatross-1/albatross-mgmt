# 팀원 VMware 초기 설정과 GHCR 배포

처음 설치할 때는 [README의 설치 스크립트](README.md)를 사용합니다. 아래에는 수동 설치와 운영 절차가 있습니다.

지원 환경은 인터넷과 sudo를 사용할 수 있는 x86-64 Ubuntu 24.04, Rocky Linux 8, Rocky Linux 9입니다. FE와 FastAPI는 조직 GHCR에서 받습니다. PostgreSQL 스키마는 승인된 `mgmt-db` 체크아웃에서 적용하고, Ansible Core는 FastAPI와 같은 이미지에서 실행합니다.

## 최초 설치

팀원 계정으로 `Albatross-1/mgmt-docker`와 `Albatross-1/mgmt-db`를 같은 디렉터리에 체크아웃합니다. HTTPS에서 암호를 요구하면 두 저장소를 읽을 수 있는 본인 GitHub 토큰을 프롬프트에 입력합니다. 본인 SSH 키로 GitHub 인증을 설정한 경우에는 SSH 클론 주소를 사용할 수 있습니다. Git이 없는 VM은 Ubuntu에서 `sudo apt-get update && sudo apt-get install -y git`, Rocky에서 `sudo dnf install -y git`으로 준비합니다.

```sh
git clone --branch codex/team-vmware-rc1 https://github.com/Albatross-1/mgmt-docker.git
git clone --branch v0.1.0-rc.1 https://github.com/Albatross-1/mgmt-db.git
cd mgmt-docker
sudo bash scripts/bootstrap-vm.sh
```

SSH 세션을 끊고 다시 로그인해 `docker` 그룹을 반영합니다. 이 그룹의 구성원은 Docker를 통해 호스트의 root 권한을 사용할 수 있습니다. 부트스트랩은 기존 Podman 및 OS의 기본 Python을 유지하고 `albatross-docker.service`를 등록합니다. 다른 Docker Engine이 이미 실행 중인 호스트는 기존 서비스와 데이터 경로를 확인한 뒤 별도로 전환합니다.

```sh
docker version
docker compose version
python3.12 --version
terraform version
aws --version
sh scripts/team-compose.sh init
```

처음 실행하면 현재 팀원 계정의 UID·GID로 `.env`를 준비하고, DB와 Grafana 암호, 인벤토리 디렉터리와 `.env.images`를 생성합니다. 기존 파일은 재사용합니다. 기본 관리 주소는 `http://127.0.0.1:8080`이고 Grafana는 `/grafana/`입니다. 초기 Grafana 계정은 `admin`이며 암호는 팀원 VM의 `ops/secrets/grafana_password`에 있습니다. 다른 PC에서 접속하려면 SSH 포워딩을 사용하거나 관리망 주소에 맞춰 `MGMT_HTTP_BIND`와 `MGMT_HTTP_ORIGIN`을 함께 설정합니다.

## 운영 이미지 선택과 배포

최초 설치는 FE, FastAPI 및 관리 DB의 공통 릴리스 `v0.1.0-rc.1`을 사용합니다. `init`은 발행 다이제스트를 고정한 `.env.images`를 생성합니다. 팀원 VM에 기존 파일이 있다면 예시 파일과 아래 태그에 해당하는 버전인지 확인합니다. DB 태그의 커밋은 `57163bf1b571075ec9ce6da68495e24a3f6d32c0`입니다.

```dotenv
MGMT_FE_IMAGE=ghcr.io/albatross-1/mgmt-fe:v0.1.0-rc.1
MGMT_API_IMAGE=ghcr.io/albatross-1/mgmt-fastapi:v0.1.0-rc.1
```

본인 GitHub 계정에 두 패키지의 읽기 권한이 있어야 합니다. GHCR은 `read:packages` 권한이 있는 개인용 classic PAT를 사용하며, 조직 SSO가 필요하면 토큰을 해당 조직에 승인합니다. Git 체크아웃 인증과 GHCR 인증은 각각 설정합니다. [GitHub Container Registry 인증](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry#authenticating-to-the-container-registry)

```sh
sh scripts/team-compose.sh access
python3.12 scripts/prepare-console-auth.py ops/secrets
sh scripts/team-compose.sh deploy-interactive
```

`access`는 운영 연동에 필요한 다음 항목을 받습니다. 빈 VM에서 관리 화면 설치만 확인하려면 Enter를 눌러 건너뜁니다. 다시 실행할 때 비워 둔 항목은 기존 설정을 유지합니다.

- AWS를 연동할 팀원은 VM에서 회사 계정으로 `aws configure sso --profile albatross`와 `aws sso login --profile albatross`를 실행합니다. 조직에서 개인 IAM 키를 발급했다면 `aws configure --profile albatross`로 프로필을 준비합니다. `access`에서 프로필 이름을 선택하면 Compose가 읽는 로컬 자격 파일을 생성합니다. SSO·역할의 임시 세션은 표시된 만료 시각 전에 다시 로그인하고 `access`를 실행한 뒤 `sh scripts/team-compose.sh up -d --force-recreate api prometheus`로 갱신합니다. [AWS CLI 프로필 자격 증명 내보내기](https://docs.aws.amazon.com/cli/latest/reference/configure/export-credentials.html)
- `stacks.json`은 팀에서 승인한 프로젝트와 리전 설정을 지정합니다. 템플릿은 `stacks.example.json`이며 `project`가 AWS `Project` 태그와 일치해야 합니다. Terraform이 내보낸 스택별 인벤토리와 수집 포트 접근은 [운영 설정](OPERATIONS.md#인벤토리와-권한)을 따릅니다.
- CCE나 운영 자동화가 필요한 팀원은 본인이 관리하는 전용 SSH 키 파일 경로와 검증한 `known_hosts` 파일 경로를 입력합니다. 워크로드 SSH와 Git 동기화 SSH는 각각 지정할 수 있습니다. 팀에서 해당 공개 키를 대상에 등록해야 합니다. 자동화용 개인 키에는 팀의 운영 권한 범위를 적용합니다.

`deploy-interactive`는 GHCR 토큰을 가린 입력으로 받아 배포 중에만 임시 Docker 설정을 사용합니다. AWS 자격 파일과 SSH 키는 Git에서 제외된 VM의 `ops`에 권한 `0600`으로 저장됩니다. 정기 배포 자동화는 이미 해당 VM의 Docker 인증을 준비한 상태에서 `deploy`를 사용할 수 있습니다.

`deploy`는 마운트 경로를 확인하고 필요한 이미지를 받은 뒤 기존 볼륨에 연결해 기동합니다. 관리 DB의 운영 SQL(`0x_*.sql`)은 API 기동 전에 순서대로 적용됩니다. 별도 위치의 SQL은 `MGMT_DB_SQL_DIR`로 지정합니다. 모드와 프로젝트 이름 기본값은 각각 `prod`, `albatross-mgmt`입니다. 기존 운영 Compose 볼륨을 이어 쓸 때는 기존 컨테이너의 `com.docker.compose.project` 라벨과 볼륨을 먼저 확인하고 `.env`의 `COMPOSE_PROJECT_NAME`을 기존 이름에 맞춥니다.

```sh
sh scripts/team-compose.sh ps --all
curl -fsS http://127.0.0.1:8080/ >/dev/null
curl -fsS http://127.0.0.1:8080/api/health
curl -fsS http://127.0.0.1:8080/grafana/api/health
sh scripts/team-compose.sh exec -T postgres pg_isready
sh scripts/team-compose.sh exec -T prometheus wget -qO- http://127.0.0.1:9090/-/ready
sh scripts/team-compose.sh run --rm --no-deps worker ansible localhost -i localhost, -c local -m ansible.builtin.ping
```

CCE 점검과 운영 플레이북을 사용하려면 팀에서 승인한 `mgmt-ansible` 체크아웃을 준비해 `.env`의 `MGMT_AUDIT_REPO_DIR`과 `MGMT_AUDIT_REVISION`을 설정합니다. 복구용 체크아웃을 별도로 둘 때는 `MGMT_ANSIBLE_DIR`을 지정합니다. 기타 운영 설정은 [인벤토리와 권한](OPERATIONS.md#인벤토리와-권한)을 따릅니다. Terraform의 출력으로 생성된 변수도 적용하려면 `MGMT_TERRAFORM_ENV=ops/inventory/terraform.env sh scripts/team-compose.sh deploy`를 사용합니다. 초기 설치 때는 AWS 인벤토리와 등록 키 없이도 관리 스택과 Ansible 로컬 실행을 확인할 수 있습니다. 조직의 `mgmt-ansible`과 `mgmt-terraform` 원격이 비어 있는 경우 팀이 별도로 승인한 소스를 사용합니다.

## 업데이트와 이전 이미지 선택

1. 현재 `.env.images`의 두 이미지 참조와 대응하는 DB SQL 리비전을 기록합니다. 스키마 변경이 있는 릴리스는 적용 전에 DB를 백업하고 이전 앱과 스키마의 호환성을 확인합니다.
2. `.env.images`에 새 태그 또는 다이제스트를 적고 GHCR에 로그인한 뒤 같은 `sh scripts/team-compose.sh deploy`로 갱신합니다. 위 헬스체크를 반복합니다.
3. 이전 버전으로 돌아갈 때는 기록한 호환 태그 또는 다이제스트를 다시 적고 같은 명령으로 기동합니다. 이미지 선택으로 PostgreSQL의 스키마나 레코드가 이전 상태로 돌아가지는 않습니다.

같은 Compose 프로젝트로 실행하면 PostgreSQL, Prometheus, Grafana 볼륨을 재사용합니다. 데이터가 필요한 환경에서 `down --volumes`는 볼륨을 삭제합니다.

## 운영 VM에서 이미지 교체와 Windows 접속

현재 Compose 프로젝트 이름과 DB·Prometheus·Grafana 볼륨을 확인합니다. 새 릴리스 경로에서는 기존 `.env`를 사용하고, `MGMT_TERRAFORM_ENV`로 전달할 환경 파일을 이용해 `MGMT_OPS_DIR`, `MGMT_AUDIT_REPO_DIR`, `MGMT_DB_SQL_DIR`의 실제 경로를 지정합니다. `MGMT_STACKS_FILE=/etc/albatross/stacks.json`은 기존 인벤토리에 연결합니다. 기존 DB를 백업하고, 관리 API에 포함된 Terraform 이력 스키마는 Compose의 `schema` 서비스에서 초기화합니다.

릴리스의 정확한 GHCR 다이제스트를 `.env.images`에 고정합니다. Docker에 sudo가 필요한 운영 VM에서는 운영자가 `sudo /usr/local/bin/docker login ghcr.io`의 암호 프롬프트에 조직 패키지를 읽을 수 있는 토큰을 입력하고, 아래 명령을 운영자 계정으로 실행합니다.

```sh
export MGMT_DOCKER_SUDO=1
export MGMT_TERRAFORM_ENV=/path/to/production.binds.env
sh scripts/team-compose.sh config -q
sh scripts/team-compose.sh pull --policy always gateway api
sh scripts/team-compose.sh deploy
```

`pull`만 실행하면 실행 중인 컨테이너는 유지됩니다. `sudo docker login`으로 저장한 로그인 상태는 다음 배포에도 사용할 수 있습니다. 일회성 인증에는 `pull-interactive`를 사용합니다. 토큰을 가린 입력으로 받아 내려받기가 끝나면 임시 Docker 설정을 정리합니다.

### 검증된 GHCR 릴리스로 기동

Terraform 대시보드 운영 릴리스에서 `compose.vmware-entry.yaml`을 `mgmt-docker/`와 `terraform.env`가 있는 상위 디렉터리에 `compose.yaml`로 설치합니다. 그 디렉터리에서 실행하면 Compose가 GHCR의 `mgmt-compose-release:verified`를 읽고, 그 안의 FE·FastAPI 다이제스트를 함께 사용합니다. 앱 이미지는 `up`마다 확인하며, 프로젝트 이름 `albatross-mgmt`와 기존 PostgreSQL·Prometheus·Grafana 볼륨을 재사용합니다. VM의 GHCR 인증 계정에는 릴리스 패키지와 두 이미지의 읽기 권한이 있어야 합니다.

```sh
sudo /usr/local/bin/docker compose up -d --wait
```

새 FE·FastAPI 조합을 운영과 같은 구성에서 검증한 뒤, 패키지 게시 권한이 있는 운영자가 두 다이제스트를 하나의 릴리스로 등록합니다. FE만 바뀌면 그 FE와 함께 검증한 FastAPI 다이제스트를 전달합니다.

```sh
MGMT_DOCKER_SUDO=1 sh mgmt-docker/scripts/publish-verified-release.sh "$FE_DIGEST" "$FASTAPI_DIGEST"
```

직전 검증 다이제스트 두 개를 다시 게시하면 다음 `up`에서 그 조합을 사용합니다. GHCR을 조회할 수 없는 경우에는 릴리스의 `team-prod.sh`와 `mgmt-docker/.env.images`에 보관한 고정 참조를 사용하며, 필요한 이미지는 VM에 적재되어 있어야 합니다.

Windows에서 VM 게이트웨이에 접근할 때는 VM의 `MGMT_HTTP_BIND=127.0.0.1`과 기존 포트(예시 `18082`)를 유지합니다. 브라우저 주소에 맞춰 `MGMT_HTTP_ORIGIN=http://127.0.0.1:8080`을 설정합니다. Windows에서 기존 OpenSSH 호스트로 연결할 수 있는 계정으로 예약 작업을 등록합니다.

```powershell
.\scripts\windows-mgmt-tunnel.ps1 -SshHost albatross-mgmt -LocalPort 8080 -GuestPort 18082
```

`Albatross MGMT SSH Tunnel` 작업은 Windows 로그인 후 포워딩을 시작하고, SSH가 끊기면 다시 연결합니다. 터널이 연결되면 `http://127.0.0.1:8080/`, `/api/health`, `/api/stacks`를 확인합니다.

## Terraform 실행 연결

실제 환경에서 쓰는 Amazon Linux 2023과 Ubuntu 24.04의 Terraform 루트를 각각 준비합니다. 두 루트에는 설치한 Linux 공급자, 입력 파일과 서로 다른 lineage의 기본 로컬 `terraform.tfstate`가 있어야 합니다. 실행기는 같은 Compose의 읽기 전용 AWS 프로필을 사용합니다. 검토한 AWS 구성에 리전, 프로젝트 태그와 `allowed_account_ids`를 고정합니다.

API 이미지에서 `python -m app.terraform_execution digest <루트>`로 루트 구성의 다이제스트를 구하고, `terraform.tfstate`에서 lineage를 읽습니다. 실행 대상 JSON 배열의 각 항목에 등록된 `stack_id`, `project`, `region`, 컨테이너의 `root`(`/srv/terraform/amazon` 또는 `/srv/terraform/ubuntu`), `lineage`, `configuration_sha256`, `aws_account_id`를 지정합니다. 파일을 검토한 운영자만 변경할 수 있도록 관리합니다. 구성이나 입력을 변경할 때는 다시 검토한 뒤 다이제스트를 갱신합니다.

별도의 운영 환경 파일에 `MGMT_TERRAFORM_TARGETS_HOST`, `MGMT_TERRAFORM_AMAZON_HOST`, `MGMT_TERRAFORM_UBUNTU_HOST`와 `MGMT_TERRAFORM_RUN_HOST`를 절대 경로로 설정합니다. 실행 디렉터리는 API UID가 읽고 쓸 수 있는 모드 0700 디렉터리로 준비합니다. 브라우저 루프백 주소는 기본적으로 `MGMT_HTTP_ORIGIN`을 사용합니다. SSH 포워딩을 사용해 브라우저 포트가 다르면 `MGMT_TERRAFORM_BROWSER_ORIGIN`을 지정합니다.

```sh
export MGMT_TERRAFORM_ENABLED=1
export MGMT_TERRAFORM_ENV=/absolute/path/to/terraform-deployment.env
sh scripts/team-compose.sh run --no-deps --rm api python -m app.terraform_execution check amazon
sh scripts/team-compose.sh run --no-deps --rm api python -m app.terraform_execution check ubuntu
sh scripts/team-compose.sh deploy
```

확인 명령은 상태 식별자, AWS 계정, Terraform 구성을 읽고 검증합니다. 운영 전환에서는 기존 PostgreSQL과 Compose 설정, 이미지 태그를 보관합니다. 동일 Terraform 상태를 수정하는 작업과 앱 재배포는 실행이 완료된 뒤 진행합니다.

## 조직 릴리스 발행

배포할 커밋을 검토한 다음 `mgmt-fe`와 `mgmt-fastapi`에서 각각 `v1.2.3` 같은 새 태그를 푸시합니다. 각 워크플로는 해당 커밋의 Dockerfile과 잠금 파일로 `linux/amd64` 이미지를 빌드하고 해당 저장소의 `GITHUB_TOKEN`으로 조직 패키지에 발행합니다. FE는 빌드 시 `MGMT_ENV=prod`를 사용합니다. 발행된 다이제스트는 Actions 실행 요약에서 확인합니다. 버전 태그는 이동시키지 말고 패키지의 가시성을 Private으로 유지합니다. 패키지가 저장소 권한을 상속하지 않는 경우 관리자가 팀 읽기 권한과 해당 저장소의 Actions 발행 권한을 지정합니다.

## 버전 기준

| 실행 위치 | `albatross-mgmt`에서 확인한 버전 | 팀원 VM 설치 기준 |
| --- | --- | --- |
| Rocky Linux 8.10 호스트 | Docker Engine 29.10.1, Compose 5.8.1, Docker 내장 containerd 2.4.2 및 runc 1.5.3 | 세 OS에서 같은 공식 바이너리 버전 사용. Rocky의 Podman과 OS runc는 별도로 유지 |
| 호스트 운영 도구 | Terraform 1.17.2, AWS CLI 2.42.1, GitHub CLI 2.106.0, Git 2.43.7, jq 1.6, rsync 3.1.3, OpenSSH 8.0p1 | Terraform·AWS CLI·GitHub CLI는 같은 버전. Git·jq·rsync·OpenSSH 등은 배포판 패키지 |
| 호스트 Python/Ansible | 시스템 Python 3.6.8, 별도 Python 3.12.14, Ansible Core 2.16.3 | 세 OS에서 배포판 Python 3.12로 `python3.12 sync-terraform.py` 실행. Ansible은 컨테이너에서 실행 |
| FastAPI·워커 컨테이너 | Python 3.12.16, uv 0.10.7, Ansible Core 2.19.15, Git 2.39.5 | Python 3.12와 uv 0.10.7 Dockerfile, `uv.lock`의 Ansible과 앱 의존성 |
| FE 빌드/실행 | Dockerfile Node.js 24 빌드, 실행 중인 Nginx 1.30.8 | Dockerfile Node.js 24와 `package-lock.json`, Nginx 1.30 런타임 |
| 데이터·관측 컨테이너 | PostgreSQL 18.6, Prometheus 3.16.0, Grafana 13.3.2 | Compose의 동일 버전 |

부트스트랩은 바이너리 버전을 고정하고 다운로드의 SHA-256을 비교합니다. Docker Engine·Compose의 보안 업데이트는 검증한 버전과 체크섬을 스크립트에 함께 반영해 배포합니다. [Docker Engine 공식 바이너리](https://docs.docker.com/engine/install/binaries/)
