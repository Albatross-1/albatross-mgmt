# 관리 VM 배포

[처음 설치하기](../docs/operations/team-install.md) · [릴리스 선택하기](releases/README.md) · [환경변수 예시](.env.example)

## 예시 서비스 시간대

서비스 가동 시 Ansible이 Web·API·DB 서버의 시간대를 한국 시간으로 맞춥니다. 설치된 서비스를 다시 켤 때는 [서버 준비 플레이북](../ansible/deployment/prepare-hosts.yml)에서 시간대 설정만 먼저 실행합니다. 관리 VM의 시간대는 바꾸지 않습니다.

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

## 서비스 복구 워커

배포와 복구가 끝나면 기존 `update` 명령으로 관리 API와 호스트 워커를 함께 갱신하세요. 워커는 `ansible_workflow.py`의 복구 규칙과 `example-service-lifecycle.yml`의 `recovery` 태그를 사용합니다. 별도로 복사할 파일은 없습니다. [서비스 복구 확인 방법](../docs/operations/service-recovery.md)
