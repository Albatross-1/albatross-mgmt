# Albatross 운영 점검

`audit.yml`은 등록한 노드의 OS와 설치된 systemd 유닛을 확인합니다. 기본 점검은 Ubuntu 24.04, Rocky Linux 9, Amazon Linux 2023의 Unix 항목을 선택하고, Nginx와 PostgreSQL을 발견한 노드에는 해당 Web·DB 항목도 적용합니다. MGMT가 노드별로 선택된 스크립트를 보내 실행하고 최신 보고서를 저장합니다.

## 2026 KISA 점검 기준

한국인터넷진흥원의 2026년 「주요정보통신기반시설 기술적 취약점 분석·평가 방법 상세가이드」에서 현재 프로젝트에 해당하는 Unix 서버 67개, Nginx 20개, PostgreSQL 12개를 선정했습니다. [항목별 기준 목록](files/kisa_controls.json)에 점검 항목, 중요도, 원문 시작 페이지, 점검·조치 방법이 있습니다.

| 범위 | 자동 점검 |
| --- | --- |
| Unix | 팀 점검 스크립트 U-01~U-67 |
| Nginx | WEB-04·16·18·19 설정과 로컬 HTTP의 서버 버전 표시 |
| PostgreSQL | D-08 기본 클러스터의 비밀번호 저장 기본값과 SCRAM 이외 방식의 저장 건수 |
| Unix 프로젝트 기준 | auditd 유닛의 설치·활성·가동 설정 |
| OpenSCAP | 등록한 OS 프로파일과 데이터스트림에서 감사 패키지·서비스 두 규칙의 판정 |

목록에서 `method: automatic`이고 내장 점검 또는 Git 스크립트가 준비된 항목이 실행 대상에 포함됩니다. KISA 코드, 프로젝트 기준 ID와 OpenSCAP의 CCE ID는 원래 식별자를 사용합니다. WEB-16의 자동 판정은 표준 Nginx 설정과 로컬 HTTP 응답을 검사합니다.

## 팀 점검 스크립트 등록

항목별 Bash 스크립트는 코드명으로 저장합니다. 예를 들어 `U-16.sh`, `WEB-16.sh`, `D-08.sh`를 아래 위치에 둡니다.

```text
files/checks/unix/U-16.sh
files/checks/web/WEB-16.sh
files/checks/db/D-08.sh
```

같은 커밋의 `files/kisa_controls.json`에서 항목을 `automatic`으로 등록합니다. 기존 자동 항목과 코드명이 같은 스크립트를 추가하면 그 파일이 해당 항목의 점검에 사용됩니다. 스크립트는 `ALBATROSS_OS_ID`, `ALBATROSS_OS_VERSION`으로 배포판과 버전을 확인할 수 있습니다.

읽기 전용 점검 결과는 UTF-8 JSON 한 건을 표준 출력에 쓰고 종료 코드 `0`을 반환합니다. `status`는 `pass`, `fail`, `not_applicable` 중 하나이며, `evidence`에는 판정에 사용한 관측값을 기록합니다. `pass`와 `fail` 모두 점검이 정상 수행된 결과입니다.

```json
{"status":"pass","evidence":"확인한 설정과 기준 기록"}
```

CCE-UNIX 팀 스크립트는 `schema_version`과 항목 코드가 포함된 JSON을 반환합니다. 종료 코드 `0`과 `1`은 JSON의 양호·취약 판정을 사용하고, `2`는 수동 확인으로 표시합니다. 보고서 근거는 요약과 상세 관측값을 합해 최대 1024자로 저장합니다. 형식 오류, 항목 코드 불일치, 시간 초과는 실행 오류로 기록합니다.

Unix 스크립트와 공통 파일은 [CCE-UNIX의 c277a42](https://github.com/Albatross-1/CCE-UNIX/tree/c277a420ab53f0bc6979b928689c888a645121ec/check)에서 가져왔습니다. U-45와 U-49의 RPM 계열 패치 확인은 DNF 캐시와 로그를 쓰지 않도록 수동으로 남깁니다. 팀 파일을 포함한 커밋을 `MGMT_AUDIT_REVISION`에 지정하고 화면에서 동기화하면 준비된 항목이 표시됩니다. `MGMT_AUDIT_REPO_DIR`에는 통합 저장소 또는 플레이북이 저장소 루트에 있는 기존 점검 체크아웃을 사용할 수 있습니다.

## 항목별 조치

`remediate-kisa.yml`에 인벤토리의 호스트 한 대와 KISA 코드를 넘깁니다. 먼저 계획을 읽고 적용할 때만 `kisa_apply=true`를 전달합니다. 배포 인벤토리와 검증한 SSH 호스트 키를 사용합니다.

관리 화면의 `WEB-16` 조치는 이 플레이북에서 읽어 온 변경 계획을 보여줍니다. 워커는 확인한 계획의 설정 지문을 적용 시 전달합니다. 설정과 판정이 일치하면 주 설정 파일을 검증하고 Nginx를 reload한 뒤 응답을 다시 확인합니다.

```sh
ansible-playbook -i deployment.json remediate-kisa.yml --limit NODE_ID -e kisa_control=WEB-16
ansible-playbook -i deployment.json remediate-kisa.yml --limit NODE_ID -e kisa_control=WEB-16 -e kisa_apply=true
```

| 항목 | 스크립트가 하는 작업 |
| --- | --- |
| U-16 · U-19 · U-20 · U-21 · U-22 · U-29 | 정해진 표준 파일 경로의 소유자와 초과 권한을 보정하고 다시 확인합니다. 파일을 새로 만들지 않습니다. |
| WEB-04 · WEB-16 · WEB-18 · WEB-19 | 표준 `/etc/nginx/nginx.conf`의 해당 지시자를 변경하고 검증·reload합니다. 포함 파일에서 활성화한 옵션은 구성 원본에서 직접 조치합니다. |
| D-08 | 로컬 소켓 5432의 실행 클러스터에서 신규 비밀번호 저장 방식을 SCRAM으로 정하고 reload합니다. 기존 비밀번호가 남으면 승인된 방식으로 계정별 재발급과 앱 접속 검증을 진행합니다. |

작업 출력에서 변경 여부와 선택한 항목의 판정 근거를 확인할 수 있습니다. MGMT에서 **같은 범위 재점검**을 누르면 현재 보고서가 갱신됩니다. 설정 원본을 관리하는 Ansible 템플릿이 있다면 승인한 변경을 그 원본에도 반영합니다.

`recheck.yml`은 auditd가 필요할 때 OS 패키지로 설치하고 부팅 활성화 및 가동 상태를 설정한 뒤 재점검합니다. 관리 API는 Ubuntu 24.04, Rocky Linux 9, Amazon Linux 2023에서 `allow_auditd_repair`가 설정된 호스트의 직전 Linux 보고서를 확인해 이 작업을 요청합니다.

## 관리 서버 실행

Ansible Core와 SSH 클라이언트가 설치된 Linux MGMT에서 백엔드 README의 워커를 실행합니다. 플레이북은 `target` 별칭을 사용하며, 워커가 대상의 SSH 설정과 보고서 경로를 작업별로 생성합니다.

`deploy.yml`은 Terraform에서 `scap`이 지정된 노드에 `deploy-scap.yml`을 실행합니다. Ubuntu 24.04에서 스캐너 설치에 서명된 `universe` 저장소가 필요합니다. 데이터스트림이 필요하면 MGMT에서 ComplianceAsCode 0.1.82 릴리스를 검증하고 해당 XML만 SSH로 전송합니다. Rocky Linux 9에서는 배포판의 `scap-security-guide` 패키지를 사용합니다. 데이터스트림이 이미 있으면 해당 파일을 사용합니다. 마지막에 지정한 프로파일을 읽을 수 있는지 확인합니다. Amazon Linux 2023은 OpenSCAP 설치를 건너뛰고 점검 보고서에 미적용으로 표시합니다. [ComplianceAsCode 0.1.82](https://github.com/ComplianceAsCode/content/releases/tag/v0.1.82)

```bash
ansible-playbook -i 'target,' --syntax-check audit.yml recheck.yml remediate-kisa.yml
```

## Web·API 배포

### 첫 배포

`deploy/sync-terraform.py`가 생성한 배포 인벤토리를 사용합니다. 관리 VM에서 대상 서버에 연결할 경로와 검증한 SSH 호스트 키, 배포 키, 대상 아키텍처용 Linux `uv`·Telegraf 바이너리를 준비합니다. 아래 예시에서는 `example-fe`, `example-be`를 `albatross-mgmt` 옆에 내려받았다고 가정합니다. 명령은 `ansible/audit/`에서 실행합니다.

```sh
(cd ../../../example-fe && npm ci && VITE_API_URL= npm run build)
ansible-vault create /path/to/workloads.vault.yml
# 배포에 사용하는 Terraform 상태와 MGMT 인벤토리의 경로를 지정합니다.
terraform_dir=../../deploy/ops/terraform/amazon
inventory_dir=../../deploy/ops/inventory
export ALBATROSS_PROGRESS_DIR="$inventory_dir/ansible-progress"
export ALBATROSS_PROGRESS_VPC_ID="$(terraform -chdir="$terraform_dir" output -raw vpc_id)"
export ALBATROSS_PROGRESS_INVENTORY_SET="$(terraform -chdir="$terraform_dir" output -json management_env | python3 -c 'import json, sys; print(json.load(sys.stdin)["MGMT_AWS_PROJECT"])')"
export ANSIBLE_CALLBACK_PLUGINS="$PWD/callback_plugins${ANSIBLE_CALLBACK_PLUGINS:+:$ANSIBLE_CALLBACK_PLUGINS}"
export ANSIBLE_CALLBACKS_ENABLED="albatross_progress${ANSIBLE_CALLBACKS_ENABLED:+,$ANSIBLE_CALLBACKS_ENABLED}"
ansible-playbook -i "$inventory_dir/deployment.json" deploy.yml \
  --ask-vault-pass -e @/path/to/workloads.vault.yml
```

관리 화면은 공유 인벤토리 아래의 `ansible-progress/<run_id>.json`에서 실제 단계와 확인 시각을 읽습니다. Rocky와 Ubuntu를 각각 배포할 때 각 Terraform 상태의 VPC 및 프로젝트와 해당 인벤토리를 같이 지정합니다. `--check`는 진행 기록을 만들지 않습니다.

Vault에는 `db_app_name`, `db_app_role`, `db_app_password`, `api_secret_key`, `api_first_superuser`, `api_first_superuser_password`, `api_uv_binary`, `telegraf_binary`를 넣습니다. `api_uv_binary`와 `telegraf_binary`에는 MGMT에서 읽을 수 있는 절대 경로를 지정합니다. `api_first_superuser`에는 예시 앱 로그인에 쓸 이메일을 지정합니다. 인벤토리의 DB DNS와 Vault의 앱 계정을 합쳐 API 환경을 생성합니다.

`deploy.yml`은 SSH 연결과 첫 부팅을 확인하고 **Telegraf → PostgreSQL → FastAPI → Nginx**를 설치합니다. Ubuntu의 기본 공식 APT 저장소는 HTTPS로 연결합니다. 첫 API 노드에서 Alembic과 초기 관리자 생성을 실행한 뒤 API에서 앱 DB 조회까지 확인합니다. Terraform에서 S3 백업을 켰으면 배포 마지막에 초기 백업을 저장하고 `backup_id`를 출력합니다. 앱에 시연 데이터를 입력한 뒤에는 `backup-db.yml`을 다시 실행해 해당 데이터가 포함된 백업을 만듭니다.

첫 배포의 PostgreSQL 설치는 운영 DB에 적용됩니다. 복구 EC2는 Telegraf가 동작하는 대기 상태로 두고, 실제 복구 시 `recover-db.yml`이 PostgreSQL을 설치한 뒤 백업을 복원합니다.

### 서비스별 배포

Terraform의 `deployment_inventory` 출력을 Ansible 인벤토리로 사용합니다. 대상 ID를 별칭으로 확인된 SSH 호스트 키를 등록합니다. `deploy-web.yml`은 빌드된 React 파일과 Nginx 구성을 Web 그룹에 하나씩 배포합니다. `deploy-api.yml`은 잠금 파일이 포함된 예시 API를 API 그룹에 하나씩 배포합니다. 각 서비스는 자기 인스턴스의 응답 식별값을 헬스체크 헤더로 제공합니다.

서비스별 태스크와 핸들러는 `roles/example_web`, `roles/example_api`, `roles/example_db`에 있습니다. 전체 배포와 개별 배포에서 같은 역할을 사용합니다. `recover-db.yml`도 `deploy-db.yml`을 통해 `example_db` 역할을 복구 대상에 적용합니다.

```bash
ansible-playbook -i deployment.json deploy-web.yml -e "web_build_dir=/path/to/example-fe/dist"
ansible-playbook -i deployment.json deploy-api.yml \
  -e "api_source_dir=/path/to/example-be api_env_file=/path/to/example-be.env api_uv_binary=/path/to/linux-uv"
```

API 배포에는 대상 아키텍처의 Linux uv 바이너리와 예시 API 환경 파일이 필요합니다. 환경 파일에는 서비스가 사용할 PostgreSQL 주소와 예시 API의 필수 값을 넣습니다. 의존 패키지 설치에는 인스턴스에서 HTTPS 연결이 필요합니다. Web은 `/healthz`, API는 `/api/v1/utils/health-check/`에서 준비 상태와 응답 식별값을 반환합니다.

## PostgreSQL 백업과 복구

`deploy-db.yml`은 운영 DB와 복구 DB에 PostgreSQL과 애플리케이션 계정을 준비합니다. 운영 DB에만 초기 애플리케이션 DB를 만듭니다. 두 노드에는 같은 DB 이름, 계정 및 암호를 사용합니다. 백업이 설정된 DB에서 AWS CLI를 사용할 수 없으면 Ansible이 공식 Linux 아카이브의 SHA-256을 확인해 설치합니다. 설치 시 패키지 미러와 `awscli.amazonaws.com`에 HTTPS로 연결해야 합니다. S3 요청에는 Terraform이 연결한 인스턴스 역할을 사용합니다.

PostgreSQL에서 새로 저장하는 비밀번호의 기본 방식을 SCRAM-SHA-256으로 맞춥니다. 설정이 다른 경우 PostgreSQL 설정을 다시 불러오고 실제 적용된 값을 확인합니다. [PostgreSQL 비밀번호 저장 설정](https://www.postgresql.org/docs/16/runtime-config-connection.html#GUC-PASSWORD-ENCRYPTION)

Terraform `database_recovery` JSON에 S3 버킷, 리전, 프로젝트와 앱 서브넷 CIDR이 들어 있습니다. DB 사용자 값은 Ansible Vault 변수로 전달합니다.

```bash
ansible-playbook -i deployment.json deploy-db.yml -e @database-recovery.json -e @db-vault.yml
ansible-playbook -i deployment.json backup-db.yml -e @database-recovery.json -e @db-vault.yml
ansible-playbook -i deployment.json restore-db.yml --limit RECOVERY_EC2_ID \
  -e @database-recovery.json -e @db-vault.yml -e "db_backup_id=BACKUP_ID"
```

앱 DB 변수는 `db_app_name`, `db_app_role`, `db_app_password`입니다. 백업 작업이 출력한 `backup_id`를 복구에 사용합니다. 복구 작업은 체크섬을 비교하고 새 DB에 트랜잭션으로 복원한 뒤, 같은 앱 계정으로 접속해 데이터 읽기를 확인합니다. 검증이 끝나면 S3에 확인서를 올립니다. 같은 백업을 재실행하면 기존에 복구한 DB의 동일한 식별값과 접속을 확인합니다.

Linux MGMT의 `app.db_recovery --latest --apply`는 최근 완료 백업을 선택하고 `recover-db.yml`을 통해 지정된 복구 EC2에 PostgreSQL 준비와 복원을 실행합니다. 검증이 끝나면 사설 DNS를 전환합니다. [관리 API 복구 명령](../../docs/operations/api.md#복구-노드로-사설-dns-전환)

Compose의 `db-recovery`는 복원 작업의 Ansible 단계를 같은 공유 디렉터리에 사고 ID와 함께 기록합니다. 수동 복원이 시작되는 순간부터 화면에서 대상 EC2를 표시하려면 배포 절차의 진행 기록 환경을 설정하고, 실제 EC2 ID를 두 위치에 같은 값으로 지정합니다.

```sh
recovery_id=RECOVERY_EC2_ID
ALBATROSS_PROGRESS_TARGET_ID="$recovery_id" \
  ansible-playbook -i "$inventory_dir/deployment.json" recover-db.yml --limit "$recovery_id" \
  --ask-vault-pass -e "@$inventory_dir/database-recovery.json" \
  -e @/path/to/workloads.vault.yml -e "db_backup_id=BACKUP_ID"
```

## 운영 지표 수집기

`deploy-observability.yml`은 Web, API, DB, 복구 DB, VMware 그룹의 호스트에 네이티브 Telegraf를 배포합니다. 대상 아키텍처의 공식 Telegraf 1.39 이상 바이너리를 준비해 `telegraf_binary`로 전달합니다. Telegraf는 해당 노드의 관리 IP에서 TCP 9273을 수신하며, 별도 수신 주소가 있는 경우 `telegraf_bind_ip`를 지정할 수 있습니다.

```bash
ansible-playbook -i deployment.json deploy-observability.yml -e "telegraf_binary=/path/to/linux-telegraf"
```

AWS 그룹의 기본 검사는 배포한 Nginx, FastAPI, PostgreSQL을 조회합니다. VMware에는 실제 배포한 서비스에 맞춰 `telegraf_checks`를 지정합니다. `http`는 `service`, `kind`, `port`, `path`를, `postgres`는 `service`, `kind`, `port`를, `systemd`는 `service`, `kind`, `unit`을 받습니다. HTTP와 PostgreSQL 검사는 각 노드에서 루프백으로 연결합니다.

복구 DB의 기본 PostgreSQL 검사에는 `installed_unit: postgresql.service`가 지정됩니다. systemd에 해당 유닛이 등록된 뒤부터 PostgreSQL 상태를 표시합니다. 설치 전에는 Telegraf 연결 상태를 확인할 수 있습니다.
