# 관리 VM 배포와 업데이트

팀 기본 설치는 [팀 설치 가이드](team-install.md)를 사용합니다. VM별 환경값은 [`.env.example`](../../deploy/.env.example)을 참고해 `deploy/.env`에 둡니다. 서비스와 마운트는 [`compose.yaml`](../../deploy/compose.yaml)에 있습니다. DB 암호, 콘솔 비밀번호, AWS 세션, SSH 키, Terraform 상태는 VM의 `MGMT_OPS_DIR`에서 보관합니다.

## 실행과 버전 선택

기존 관리 VM의 저장소에서 업데이트합니다.

```sh
cd ~/albatross-mgmt
MGMT_DOCKER_SUDO=1 sh deploy/scripts/team-compose.sh update
```

명령은 기존 DB 볼륨과 운영 경로를 확인한 뒤 추적 중인 Git 브랜치를 fast-forward로 갱신합니다. 이어서 `deploy/.env`가 지정한 이미지를 받고, 기존 프로젝트에서 Compose가 감지한 변경을 적용한 뒤 서비스 상태를 표시합니다. Git 갱신이나 이미지 가져오기가 실패하면 컨테이너 전환 전에 중단합니다. Terraform·서비스 배포·CCE 작업을 마치고 실행하세요.

`MGMT_IMAGE_TAG=latest`는 조직에서 검증해 승격한 이미지 조합을 받습니다. 특정 릴리스나 이전 버전을 쓰려면 `MGMT_IMAGE_TAG=v0.1.5`와 같이 지정합니다. `MGMT_FE_IMAGE`, `MGMT_API_IMAGE`, `MGMT_WORKER_IMAGE`를 다이제스트로 지정하면 해당 이미지가 공통 태그보다 우선합니다. 이미지 변경 전에 현재 이미지와 DB 볼륨을 기록하고 진행 중인 Terraform·Ansible 작업을 마칩니다.

공개 이미지는 인증 없이 받을 수 있습니다. 비공개 레지스트리를 쓰는 VM에서는 읽기 권한으로 `docker login ghcr.io`를 사용합니다. 일회성 로그인은 `sh scripts/team-compose.sh pull-interactive`로 지원합니다. [GitHub Container Registry 인증](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry#authenticating-to-the-container-registry)

`MGMT_DOCKER_SUDO=1 sh scripts/team-compose.sh deploy`도 같은 파일을 사용하며, 실행 전 마운트 원본과 기존 프로젝트의 DB 비밀번호 경로를 대조합니다. `MGMT_IMAGE_ENV_FILE`에 별도 이미지 핀 파일을 지정하면 한 번의 배포에만 적용됩니다.

웹만 바뀐 버전은 [팀 실행용 이미지 조합](../../deploy/releases/README.md)에서 호환되는 API·워커와 함께 선택할 수 있습니다.


### 테스트 VM에서 로컬 이미지 확인

실제 컨테이너를 확인할 때는 개인 테스트 VM에서 바꾼 서비스의 이미지를 지정합니다. 아래 예에서는 API와 워커를 같은 빌드로 확인합니다. 테스트용 설정은 이 배포에만 사용합니다.

```sh
(
  set -eu
  cd deploy
  image=albatross-local/albatross-mgmt-api:dev
  sudo "$(command -v docker)" build -t "$image" ../api
  pins=$(mktemp)
  trap 'rm -f -- "$pins"' EXIT
  printf 'MGMT_API_IMAGE=%s\nMGMT_WORKER_IMAGE=%s\nMGMT_IMAGE_PULL_POLICY=missing\n' "$image" "$image" > "$pins"
  MGMT_DOCKER_SUDO=1 MGMT_IMAGE_ENV_FILE="$pins" sh scripts/team-compose.sh deploy
)
```

팀 이미지로 돌아갈 때는 평소처럼 `deploy/`에서 `MGMT_DOCKER_SUDO=1 sh scripts/team-compose.sh deploy`를 실행합니다.

## 기존 설치 전환

1. 현재 Compose 프로젝트명, PostgreSQL 볼륨, 운영 `ops`, 포워딩 호스트 포트, 이전 이미지 핀을 기록합니다. 스키마가 바뀌면 DB도 백업합니다.
2. 기존 `deploy/.env`에서 `COMPOSE_PROJECT_NAME`, `MGMT_OPS_DIR`, `MGMT_DB_NAME`, `MGMT_DB_USER`, `MGMT_HTTP_PORT`와 브라우저 출처를 유지합니다.
3. `deploy/`에서 `python3.12 scripts/compose_settings.py`를 실행하면 예전 `.env.images`, `ops/ansible-team.env`와 개인 복구·SSM 설정을 `.env`로 이전합니다. 기존 운영값은 유지하고, 개인 복구·SSM의 이전 키는 새 설정에 반영한 뒤 정리합니다. 최초 변경 전 파일은 `.env.before-single-compose`에 백업합니다. 외부 Terraform 설정 파일은 `--legacy-terraform /absolute/path/to/terraform.env`로 전달합니다. 별도 Ansible 설정 파일은 `--legacy-ansible`로 전달합니다.
4. 기존 VM에서 아직 없는 기본 디렉터리는 `ansible-playbook -K deploy/ansible/install.yml --tags settings`로 준비합니다. 새 설치와 동일한 프로젝트로 다시 배포하고 관리 DB 볼륨 이름, 웹 로그인과 `/api/health`를 확인합니다.

예전 로컬 Grafana·Prometheus를 더 이상 쓰지 않는 VM에서는 전환 확인 후 해당 프로젝트의 로컬 모니터링 컨테이너를 정리할 수 있습니다. 저장소 루트에서 아래의 `<기존_프로젝트명>`을 실제 Compose 프로젝트명으로 바꿔 실행하면 기존 모니터링 볼륨은 보관됩니다.

```sh
sh deploy/scripts/remove-local-monitoring.sh "<기존_프로젝트명>" sudo "$(command -v docker)"
```

기존 VM을 별도 Git 체크아웃에서 검증할 때는 `MGMT_OPS_DIR`에 이전 운영 디렉터리의 절대 경로를 사용합니다. 이전 설정을 사용해야 한다면 기록해 둔 이미지 핀과 Compose 소스로 복귀합니다. 이미지 버전 변경으로 DB 스키마나 데이터가 이전 상태로 돌아가지는 않습니다.

## 옵션

- 개인용 비밀번호 복구는 `COMPOSE_PROFILES=personal-recovery`와 `MGMT_GATEWAY_PORT=18087`을 함께 지정합니다. 게이트웨이 내부 포트는 `MGMT_HTTP_PORT`와 달라야 합니다. 접속은 루프백 또는 SSH 포워딩을 사용합니다.
- AZ별 Prometheus·Loki는 호스트 서비스가 준비된 VM의 `MGMT_PROMETHEUS_SSM_HOST=/run/albatross-prometheus-ssm`으로 연결합니다.
- 호스트 Ansible 배포는 `MGMT_ANSIBLE_WEB_STATE_HOST`에 기존 워커 작업 공간을 지정합니다. Terraform 외부 작업 루트와 사용자 구성 디렉터리도 같은 `.env`에서 지정합니다. [실습 스택 등록](lifecycle.md)
- CCE에서 승인된 점검 소스의 Git SHA, 인벤토리, 점검 키 준비는 [CCE 점검 준비](cce-audit.md)를 사용합니다.
- AWS 워크로드 DB 자동 복구는 선택할 스택의 `MGMT_RECOVERY_INVENTORY_DIR`, `MGMT_RECOVERY_HOST`를 확인한 뒤 `db-recovery` 프로필을 명시적으로 실행합니다. 운영 관리 DB는 기본 서비스 `postgres`입니다.

## VMware에서 Windows 접속

VM 게이트웨이는 루프백에서만 수신합니다. Windows에서 기존 SSH 호스트와 포트를 사용합니다.

```powershell
.\scripts\windows-mgmt-tunnel.ps1 -SshHost albatross-mgmt -LocalPort 8080 -GuestPort 8080
```

Windows 브라우저 포트가 VM의 포트와 다르면 `MGMT_AUTH_ORIGIN`을 브라우저 주소로 설정합니다. 포워딩 확인 후 웹과 `/api/health`에 접속합니다.

## 릴리스 발행

[이미지 발행 워크플로](../../.github/workflows/publish-images.yml)는 같은 버전 태그에서 Web과 API를 빌드합니다. 검증한 정식 릴리스는 [팀 이미지 승격 워크플로](../../.github/workflows/promote-team-images.yml)에서 두 이미지의 다이제스트를 확인해 `latest`를 갱신합니다. 개발자가 VM에서 소스를 빌드할 때는 [테스트 VM에서 로컬 이미지 확인](#테스트-vm에서-로컬-이미지-확인)를 사용합니다.
