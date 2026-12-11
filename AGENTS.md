# Albatross 관리 저장소 작업 지침

## 팀 공유 확인

- 변경 전에 팀원이 Git의 소스와 공통 설치·업데이트 명령으로 같은 동작을 재현할 수 있는지 확인한다. 공통 설정과 생성 절차는 Git에 반영하고, VM별 설정은 해당 VM에서 생성한다.

## Git 브랜치와 병합

1. 팀원과 에이전트는 작업마다 최신 `origin/main`에서 작업 브랜치를 만든다.
2. 작업 브랜치에서 변경하고 테스트한다.
3. 게시 직전에 `git fetch origin main`과 `git merge origin/main`을 실행해 최신 `main`을 작업 브랜치에 병합한다.
4. 병합 충돌을 해결하고 관련 테스트를 다시 실행한다.
5. 검증한 작업 브랜치를 푸시하고 GitHub PR로 `main`에 병합한다. `main` 직접 푸시는 금지한다.

- VMware `261201-mgmt`의 관리 코드와 Compose 설정 작업은 `/home/user1/albatross-mgmt`에서 진행한다. 시작할 때 `git rev-parse --show-toplevel`로 경로를 확인한다.
- 관련 계약을 확인하고 해당 서비스의 기존 테스트를 실행한다. [화면](docs/development/web-requirements.md) · [API](docs/development/api-requirements.md) · [관리 DB](docs/development/db-requirements.md)
- 실행 경로와 팀 설치가 함께 바뀌면 통합 Compose 구성과 [팀 설치 가이드](docs/operations/team-install.md)를 대조한다.
- 로컬 환경 설정과 작업 자료는 각 경로의 `.gitignore`와 루트의 `.local/`을 사용한다.
- 커밋 제목은 핵심 변경 내용을 짧은 한국어 한 줄로 요약한다.
- 변경한 폴더의 `README.md`를 확인하고 실제 코드·설정·사용법과 달라진 내용은 같은 변경에서 갱신한다.
- 이 저장소에서 `README.md`를 새로 쓰거나 수정할 때는 항상 저장소의 [humanize-korean 스킬](.agents/skills/humanize-korean/SKILL.md)을 적용한다. 기술 내용을 확인한 뒤 한국어 문장을 다듬고, 사실·명령어·변수명·경로는 보존한다. 윤문 작업 파일은 Git 변경에 포함하지 않는다.

## UNIX 조치

- UNIX 조치 로직은 `CCE-UNIX/fix/`에서 관리한다. `albatross-mgmt`에 새 UNIX 조치 코드를 만들지 말고, 승인된 스냅샷의 fix 계약 v2와 `--describe`를 통해 연결한다.

## VM별 운영 설정

- 운영자가 해당 VM과 변경할 항목을 명시하기 전까지 `deploy/.env`와 별도 환경 파일의 값을 그대로 둔다. 팀 공통 작업, 테스트, 설치 오류를 이유로 개인 값을 덮어쓰거나 다른 VM의 설정을 복사하지 않는다. 테스트 설정은 별도 작업 환경에 둔다.
- 접속 주소와 포트(`MGMT_HTTP_PORT`, `MGMT_AUTH_ORIGIN`, `MGMT_GATEWAY_PORT`, `MGMT_TERRAFORM_BROWSER_ORIGIN`), AWS 리전·프로필·인증 경로(`AWS_REGION`, `AWS_PROFILE`, `AWS_CONFIG_FILE`, `AWS_SHARED_CREDENTIALS_FILE`), 프로젝트와 데이터 경로(`COMPOSE_PROJECT_NAME`, `MGMT_OPS_DIR`, `MGMT_DB_NAME`, `MGMT_DB_USER`), 실행 계정(`MGMT_UID`, `MGMT_GID`), `COMPOSE_PROFILES`와 외부 마운트를 보존한다. `MGMT_IMAGE_TAG`, `MGMT_FE_IMAGE`, `MGMT_API_IMAGE`, `MGMT_WORKER_IMAGE`, `MGMT_IMAGE_ENV_FILE`로 지정한 개인 이미지 핀도 그대로 둔다.
- AWS 인증, SSH 키, 로그인 시크릿, 운영 인벤토리, 스택 등록 정보, 관리 DB 볼륨, VM별 Terraform 입력(`*.tfvars`, `*.tfvars.json`), state와 Plan도 같은 기준으로 보호한다. 기본 운영 폴더와 `MGMT_OPS_DIR` 등으로 연결한 외부 경로 모두에 적용한다.
- 공통값은 `deploy/.env.example`, 설치 코드, 공식 릴리스 파일 또는 Git에서 추적하는 `team.auto.tfvars`에 반영한다. Ansible 재설치와 `update`를 바꿀 때는 VM에 이미 설정한 지원값이 유지되고 필요한 누락값만 채워지는지 확인한다. 팀 웹 로그인은 `albatross-team`을 사용하고 수동 연동은 VM에 지정된 `AWS_PROFILE`을 유지한다.
