# 관리 VM 배포

[처음 설치하기](../docs/operations/team-install.md) · [릴리스 선택하기](releases/README.md) · [환경변수 예시](.env.example)

## 관리 VM에서 실행되는 구성

| 컨테이너 | 역할 |
| --- | --- |
| `gateway` | 관리 화면 제공, `/api` 요청과 콘솔 로그 스트림 중계 |
| `api` | AWS 연결, 스택과 작업 관리, 지표·로그·보고서 조회 |
| `worker` | CCE 점검과 조치 큐 처리 |
| `postgres` | 계정, 작업 이력, 보고서 저장 |

Terraform과 서비스 배포용 Ansible 워커는 관리 VM에서 실행합니다. [호스트 실행기](#terraform-호스트-실행기)와 [서비스 복구 워커](#서비스-복구-워커)를 참고하세요.

## 개인 VM 업데이트

기존 VM에서 DB 백업을 쓴다면 업데이트 전에 `terraform/persistent/database-backup/`에 `main.tf`와 `.terraform.lock.hcl`이 있는지 확인하세요. 파일이 없다면 깨끗한 `main`에서 `git pull --ff-only origin main`으로 소스를 먼저 받으세요. 작업 브랜치에서는 `git fetch origin main` 후 `git merge origin/main`으로 병합합니다. `update`는 VM에 마운트한 Terraform 원본을 덮어쓰지 않습니다. 이후 [공통 백업 설정](../terraform/README.md#db-백업의-보존-기간)을 수정하면 다음 계획부터 반영됩니다.

진행 중인 작업이 끝나면 저장소 루트에서 다음 명령을 실행하세요.

```sh
MGMT_DOCKER_SUDO=1 sh deploy/scripts/team-compose.sh update
MGMT_DOCKER_SUDO=1 sh deploy/scripts/team-compose.sh ps --status running
curl -fsS http://127.0.0.1:8080/api/health
```

Compose가 이 프로젝트의 기존 비밀번호 복구 컨테이너 두 개를 정리하고 `gateway`가 `127.0.0.1:8080`을 이어받습니다. 기존 설치에서 포트를 바꿨다면 `MGMT_HTTP_PORT`를 그대로 씁니다. `deploy/.env`를 수정하거나 컨테이너를 미리 내릴 필요가 없습니다.

`schema`는 DB 초기화를 마치면 종료합니다. `personal-recovery`와 `personal-recovery-ingress`는 구버전에서 전환할 때 쓰는 이름으로, 실행 개수는 0입니다. 선택 기능인 `db-recovery`는 별도로 관리합니다.

## 이 VM의 업데이트 이력

팀 릴리스를 설치하면 호스트 워커가 이미지와 기동 확인을 통과한 버전을 기록합니다. 화면 아래 **업데이트 이력**에서 최근 20건의 버전과 워커가 확인한 시각을 볼 수 있습니다. 같은 버전을 연달아 설치하면 한 건만 남고 이전 버전으로 돌아가면 새 기록이 생깁니다.

기록을 시작하기 전의 설치 이력과 수동으로 교체한 개별 컨테이너는 추적하지 않습니다. 예시 앱의 기록은 **예시 서비스 → CI/CD 설정 → 최근 배포 기록**에서 확인하세요.

복구 시연과 부하 점검에는 관리 웹·API와 같은 소스에서 만든 호스트 워커가 필요합니다. 워커는 `example-service-lifecycle.yml`의 `drill` 태그로 선택한 한 대에서만 작업합니다. 이중화 DB는 Patroni를 통해 복구합니다. 관리 API에서 서버 자동 복구를 바꾸려면 대상 EC2의 복구 태그 두 개에 한해 `ec2:CreateTags`와 `ec2:DeleteTags` 권한이 필요합니다. [대상 조건과 안전 종료](../docs/operations/service-recovery.md#복구-시연과-부하-점검)

## Terraform 호스트 실행기

웹에서 선택한 [Terraform 폴더](../terraform/README.md#일반-terraform-폴더-실행)는 관리 VM에서 실행합니다. 팀 설치와 업데이트는 기존 `albatross-terraform-sandbox.service`와 소켓 이름을 그대로 씁니다. 실행기는 Bubblewrap 없이 설치 계정으로 Terraform을 시작합니다. 웹에서 바꾼 코드도 이 계정의 파일과 도구에 접근합니다.

## 예시 서비스 시간대

서비스 가동 시 Ansible이 Web·API·DB 서버의 시간대를 한국 시간으로 맞춥니다. 설치된 서비스를 다시 켤 때는 [서버 준비 플레이북](../ansible/deployment/prepare-hosts.yml)에서 시간대 설정만 먼저 실행합니다. 관리 VM의 시간대는 바꾸지 않습니다.

## 서비스 복구 워커

배포와 복구가 끝나면 기존 `update` 명령으로 관리 API와 호스트 워커를 함께 갱신하세요. 워커는 `ansible_workflow.py`의 복구 규칙과 `example-service-lifecycle.yml`의 `recovery` 태그를 사용합니다. 별도로 복사할 파일은 없습니다. [서비스 복구 확인 방법](../docs/operations/service-recovery.md)

## 예시 서비스 자동 배포

1. 각자 관리 화면에서 AWS 연결을 확인하고 운영 현황에서 VPC를 선택합니다. 인프라와 서비스가 없다면 평소처럼 먼저 구성하고 가동합니다.
2. **예시 서비스 → CI/CD 설정**에서 Web과 FastAPI를 확인하세요. 둘 다 기본으로 켜져 있습니다. 꺼둔 서비스를 다시 자동 배포하려면 스위치를 누르고 **자동 배포 켜기**를 선택하세요.
3. example-fe 또는 example-be에서 작업 브랜치의 PR을 main에 병합합니다. GitHub Actions가 빌드와 검사를 마치면 해당 커밋의 배포 파일을 공개합니다.
4. 각 VM의 관리 API가 약 90초마다 빌드를 확인합니다. 예시 서비스의 **최근 배포 기록**에서 각자 같은 커밋이 배포 완료로 표시되는지 확인하세요. GitHub 빌드 시간과 실제 배포 시간은 별도입니다.

별도 GitHub 러너를 VM에 설치하거나 GitHub에 AWS 키를 넣을 필요가 없습니다. 기존 관리 API와 호스트 Ansible 워커가 각자 등록한 AWS 계정과 VPC에서 동작합니다. VM과 워커가 켜져 있고 AWS 인증과 SSM 연결이 유효해야 합니다. 관리 VM은 GitHub에, 대상 EC2는 배포 파일과 필요한 패키지 저장소에 접속할 수 있어야 합니다.

- 자동 배포 설정은 스택·VPC·서비스별로 저장합니다. 새 VPC와 설정 이력이 없는 기존 VPC는 워커가 가동을 확인하면 최신 빌드를 받습니다. 중지한 서비스는 그대로 둡니다. 직접 끈 설정은 재가동이나 관리 VM 업데이트 후에도 유지됩니다.
- Web은 모든 서버에 새 정적 파일을 준비한 뒤 화면을 바꿉니다. FastAPI는 한 대씩 재시작하고 응답과 DB 연결을 확인합니다. DB 마이그레이션이 달라진 버전은 자동 배포하지 않습니다.
- 실패하면 **인프라 콘솔 로그**를 확인하세요. 전환 중 오류가 나면 변경을 시도한 서버부터 역순으로 복구합니다. 복구 실패나 워커 중단 시에는 각 서버의 응답을 확인한 뒤 다시 시도하세요.
- 성공한 자동 배포가 두 번 이상이면 **이전 버전으로**를 누를 수 있습니다. 복구하면 자동 배포가 꺼집니다. 단순히 자동 배포를 끄면 현재 서비스는 유지됩니다.

## Grafana 텔레그램 알림

`target-v2-amazon`과 `target-v2-ubuntu`에서 장애·복구 알림을 받으려면 **모니터링 서버를 만들기 전에** 봇 토큰과 채팅 ID를 입력하세요. Grafana는 첫 부팅 때만 설정을 읽으므로 기존 서버에서는 `update`를 실행해도 알림 대상이 바뀌지 않습니다.

### 1. 관리 VM에 봇 토큰과 채팅 ID 입력

Telegram에서 봇을 만든 뒤 채팅창에서 `/start`를 보냅니다. 그룹에서 알림을 받으려면 봇을 먼저 초대하세요.

관리 VM에서 `deploy/.env`를 열고 아래 두 줄을 추가합니다. 같은 항목이 있으면 값만 바꿉니다. 실제 토큰과 채팅 ID를 Git이나 Terraform 입력에 넣지 마세요.

```dotenv
TELEGRAM_BOT_TOKEN=<봇 토큰>
TELEGRAM_CHAT_ID=<숫자 채팅 ID>
```

그룹 ID 앞의 `-`도 입력합니다. 채팅방이 여러 개면 ID를 쉼표로 구분합니다.

### 2. 저장소 루트에서 업데이트

`update`는 현재 작업 폴더의 스크립트를 사용합니다. v0.1.33 이전 소스에서 처음 설정한다면 먼저 최신 코드를 받으세요.

- `main`에서 작업한다면 `git pull --ff-only origin main`을 한 번 실행합니다.
- 작업 브랜치에서는 `git fetch origin main` 후 `git merge origin/main`으로 병합합니다.

이제 아래 명령을 실행하세요. 이후 `.env`의 값만 바꿀 때도 같은 명령을 씁니다.

```sh
MGMT_DOCKER_SUDO=1 sh deploy/scripts/team-compose.sh update
```

설치·업데이트 스크립트는 두 값을 API 전용 파일(`$MGMT_OPS_DIR/secrets/console-auth/telegram.json`, 권한 `0600`)에 복사합니다. 이 단계에서는 AWS에 쓰지 않습니다.

### 3. 관리 웹에서 확인

**운영 현황 → 인프라 구성 → 계획 확인**에서 새 모니터링 서버와 Telegram 설정 저장 안내를 확인합니다. **승인하고 적용**을 누르면 관리 API가 Terraform 실행 전에 해당 리전의 SSM Parameter Store에 `bot-token`과 `chat-id`를 `SecureString`으로 저장합니다. 같은 값은 다시 쓰지 않습니다.

인프라 콘솔 로그에 `Telegram 설정 SSM 저장 완료` 또는 `기존 Telegram 설정 유지`가 나타납니다. 첫 부팅이 끝나면 Grafana에서 **Alerting → Contact points → Telegram_Alert**를 확인하세요.

### 같은 계정에서 여러 스택을 쓸 때

두 구성은 같은 AWS 계정과 리전에서 기본 경로 `/albatross-amazon/telegram`을 공유합니다. 프로젝트명이나 VPC 표시 이름을 바꿔도 경로는 유지됩니다. 이 경로에 다른 값을 저장하면 다음에 만드는 서버도 그 값을 읽습니다.

별도 경로를 쓰려면 `deploy/.env`의 `TELEGRAM_SSM_PREFIX`와 개인 tfvars의 `telegram_ssm_prefix`를 같은 경로로 맞추세요. 경로 끝에 `/`를 붙이지 마세요.

### 설정이 적용되지 않을 때

- 두 값을 모두 비우면 기존 SSM 설정을 사용합니다. SSM에도 값이 없으면 알림 없이 설치합니다. 인프라를 삭제해도 두 파라미터는 남습니다.
- 계획 확인 중 입력 오류가 뜨면 두 항목을 모두 입력했는지, 채팅 ID가 숫자 5~20자리인지 확인하세요. 고친 뒤 `update`를 실행하고 새 계획을 확인합니다.
- 관리 계정에는 해당 파라미터의 `ssm:GetParameters`와 `ssm:PutParameter` 권한이 필요합니다. 읽기나 저장에 실패하면 Terraform 적용을 시작하지 않습니다. 두 값 중 하나만 저장됐을 수 있으니 권한을 확인한 뒤 새 계획으로 다시 시도하세요.
