# Web·API 배포

### 첫 배포

[deploy/sync-terraform.py](../../deploy/sync-terraform.py)가 생성한 배포 인벤토리를 사용합니다. 관리 VM에서 대상 서버에 연결할 경로와 검증한 SSH 호스트 키, 배포 키, 대상 아키텍처용 Linux `uv`를 준비합니다. x86_64 EC2에서 이전 수집기가 필요하면 자동으로 다운로드합니다. 그 외 대상에 이전 수집기를 설치할 때는 `telegraf_binary`로 실행 파일 경로를 지정합니다. 아래 예시에서는 `example-fe`, `example-be`를 `albatross-mgmt` 옆에 내려받았다고 가정합니다. 명령은 `ansible/deployment/`에서 실행합니다. 전체 배포 진입점은 [deploy.yml](../deployment/deploy.yml)입니다.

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

Vault에는 `db_app_name`, `db_app_role`, `db_app_password`, `api_secret_key`, `api_first_superuser`, `api_first_superuser_password`를 넣습니다. CLI로 직접 배포할 때 `api_uv_binary`에는 관리 노드에서 읽을 수 있는 Linux 실행 파일 경로를 지정합니다. 관리 화면의 서비스 가동은 실행 이미지에 들어 있는 `uv`를 사용하며, 기존 `artifacts/uv`가 있으면 그 파일을 우선합니다. `api_first_superuser`에는 예시 앱 로그인에 쓸 이메일을 지정합니다. 인벤토리의 DB DNS와 Vault의 앱 계정을 합쳐 API 환경을 생성합니다.

실행 순서는 [Ansible 작업 지침](../AGENTS.md)을 따릅니다. 첫 API 노드에서 Alembic과 초기 관리자 생성을 실행한 뒤 앱 DB 조회까지 확인합니다. 인벤토리에 `albatross_priority_proxy` 설정이 있는 Web·API 호스트에는 각 서비스가 준비된 뒤 HAProxy를 설치합니다.

운영 배포의 GitHub 릴리스 경로에서는 관리 VM 워커가 설치 직전에 다운로드 해석을 지원합니다. 단독 실행 시에는 유효한 `url`과 `sha256`을 `web_github_release`, `api_github_release`로 전달할 수 있습니다. 초기 백업과 기존 복구 절차는 [DB 운영 문서](db-operations.md)를 참고합니다.

### 서비스별 배포

`target-v2-amazon`과 `target-v2-ubuntu`에서 배포 인벤토리에 `db_standby`가 있으면, 전체 배포는 기존 Patroni DB를 사용합니다. 웹에서 새 스택의 **서비스 가동**을 누르면 워커가 DB 두 대와 etcd 투표 서버를 등록된 Terraform 상태에서 찾습니다. 기존 Patroni가 준비된 스택은 그 클러스터를 사용하고, 빈 스택에서는 [초기화 플레이북](../deployment/deploy-patroni-bootstrap.yml)으로 etcd를 구성한 다음 PostgreSQL을 초기화합니다. 두 DB의 로컬 소켓과 복제 상태를 확인해야 앱 DB 준비로 넘어갑니다. Terraform이 출력한 `db-writer.*` 주소가 해당 클러스터의 Writer NLB를 가리켜야 합니다.

`deploy.yml`은 쓰기 가능한 DB 한 대와 스트리밍 중인 대기 DB 한 대를 확인합니다. 확인된 쓰기 노드에만 앱 계정과 DB를 준비하고 A/C의 API 두 대와 Nginx 두 대를 배포합니다. API의 DB 연결은 쓰기 가능한 PostgreSQL 세션을 요구합니다. 관리 콘솔의 **서비스 가동**은 갱신된 호스트 워커에서 이 경로를 사용하고, 두 API의 DB 응답 식별값을 점검 시점의 Writer와 대조합니다. S3 버킷이 등록된 Patroni 구성은 현재 Primary에서 초기 백업을 만들고 두 DB에 매일 오전 3시(KST) 일정을 등록합니다.

공개 ALB가 `/api`와 `/api/*`를 FastAPI로 라우팅하는 구성에서는 Nginx가 이 경로에 404로 응답합니다. Web 배포는 두 AZ에 새 정적 파일을 모두 준비한 뒤 `index.html`을 게시합니다. HTML은 다시 확인하고, Vite 해시가 붙은 `/assets/` 파일은 장기 캐시를 사용합니다.

Terraform의 `deployment_inventory` 출력을 Ansible 인벤토리로 사용합니다. 대상 ID를 별칭으로 확인된 SSH 호스트 키를 등록합니다. [deploy-web.yml](../deployment/deploy-web.yml)은 빌드된 React 파일과 Nginx 구성을 Web 그룹에 하나씩 배포합니다. [deploy-api.yml](../deployment/deploy-api.yml)은 잠금 파일이 포함된 예시 API를 API 그룹에 하나씩 배포합니다. 각 서비스는 자기 인스턴스의 응답 식별값을 헬스체크 헤더로 제공합니다.

전체 배포와 개별 배포는 [roles/](../deployment/roles) 아래 역할을 공유합니다. 웹과 API 역할은 설치, 서비스 설정, 응답 확인 순으로 읽으면 됩니다. 단일 PostgreSQL 역할은 배포판별 설정을 읽어 설치, 인증 설정, 앱 계정·DB 준비 순으로 실행합니다.

```bash
ansible-playbook -i deployment.json deploy-web.yml -e "web_build_dir=/path/to/example-fe/dist"
ansible-playbook -i deployment.json deploy-api.yml \
  -e "api_source_dir=/path/to/example-be api_env_file=/path/to/example-be.env api_uv_binary=/path/to/linux-uv"
```

API 배포에는 대상 아키텍처의 Linux uv 바이너리와 예시 API 환경 파일이 필요합니다. 환경 파일에는 서비스가 사용할 PostgreSQL 주소와 예시 API의 필수 값을 넣습니다. 의존 패키지 설치에는 인스턴스에서 HTTPS 연결이 필요합니다. Web은 `/healthz`, API는 `/api/v1/utils/health-check/`에서 준비 상태와 응답 식별값을 반환합니다.

## CCE 점검

서비스를 가동한 뒤 관리 화면의 **CCE 점검**에서 대상 서버와 점검 범위를 골라 실행합니다. Unix 점검은 등록된 [CCE 셸 스크립트](../audit/files/checks/unix/)를 사용합니다. [점검 절차](../audit/README.md)
