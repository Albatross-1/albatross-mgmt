# 실습 스택 등록

[첫 설치](team-install.md)로 띄운 관리 서버에 팀에서 승인한 AWS 실습 스택을 연결합니다. 계정을 공유하는 경우 각 사람이 사용할 프로젝트 태그와 네트워크 범위를 먼저 정합니다.

팀 설치로 기본 관리 서버와 AWS 인벤토리를 준비합니다. 별도 Terraform 실행 경로나 호스트 Ansible 워커를 사용하는 VM은 필요한 값만 `deploy/.env`에 추가합니다. 아래 명령은 저장소의 `deploy/`에서 실행합니다.

## Terraform 연결

웹에서 **기존 VPC**를 연결하면 관리 서버가 그 VPC를 관리하는 로컬 Terraform 작업 폴더를 찾습니다. 검색 범위는 VM의 `deploy/ops/terraform/<폴더>`와 저장소의 `terraform/<폴더>`입니다. `MGMT_OPS_DIR`을 지정했다면 첫 번째 경로는 해당 운영 폴더를 따릅니다. 작업 폴더의 Terraform 구성과 `terraform.tfstate`를 함께 사용합니다.

Terraform 출력의 VPC ID·리전·프로젝트와 state에 기록된 VPC 소유자가 기존 AWS VPC 조회 결과와 일치하고 후보가 하나일 때 연결합니다. VPC 조회와 실행에는 팀원 각자가 VM에 설정한 AWS 프로필을 사용합니다. 기존 카드에 빈 state만 있었다면 운영 현황을 다시 열면 됩니다. 이름과 state 파일은 그대로 사용합니다. 후보가 여러 개이거나 원본 state를 찾지 못하면 관측 전용 또는 이미 선택한 기존 VPC용 구성으로 남습니다.

자동 연결한 작업 폴더는 **인프라 구성**의 **연결한 Terraform 작업 폴더**에서 확인합니다. 이 경우에도 Plan 검토와 승인이 필요하며 웹에서 기존 VPC 전체를 삭제할 권한은 부여하지 않습니다. 호스트 Ansible 작업에는 같은 state에서 검증한 EC2를 사용합니다. 워커는 해당 EC2의 SSH 키와 Vault 파일 두 개를 사용합니다. 기본 경로는 `deploy/ops/recovery/<스택 ID>/`입니다. 스택 폴더에 Vault 파일이 하나도 없으면 기존 CLI 프로젝트의 `deploy/ops/recovery/<실제 Project>/`에 있는 파일을 사용합니다.

웹에서 등록한 스택을 처음 가동할 때 Vault가 없으면 워커가 `workloads.vault.yml`과 `vault-password`를 생성합니다. Patroni만 먼저 실행 중이거나 배포 전에 중지를 눌렀어도 처음 가동할 때 생성됩니다. 앱 DB 계정은 `albatross_app`, 관리자 이메일은 `admin@example.com`을 사용합니다. 암호와 앱 시크릿은 무작위로 만들고, 암호화가 끝난 뒤 두 파일을 한 폴더로 함께 저장합니다.

기존 Vault는 그대로 사용합니다. 파일이 하나만 남아 있거나, 앱 설치 또는 이전 가동 성공이 확인됐는데 Vault가 없으면 사용했던 Vault와 암호 파일을 복원하세요. 예시 앱을 처음 배포할 때는 워커에 등록한 배포 자산도 필요합니다.

1. 처음 구성할 때는 [Terraform 구성 목록](../../terraform/README.md)에서 폴더를 고릅니다. 웹에서는 등록한 프로젝트, 리전과 VM의 AWS 인증 및 설치 때 준비한 SSH 공개 키로 바로 계획을 확인합니다. 작업 파일은 `deploy/ops/terraform/`에 생성됩니다.
   CLI에서는 사용할 AWS 프로필과 리전, 프로젝트 및 작업 대상 SSH 공개 키를 지정합니다. 접속 허용 대역이나 기존 스택의 입력을 지정할 때는 VM의 `terraform.tfvars`를 사용합니다.
   기존 스택이 ALB 인증서와 같은 로컬 파일을 참조하면 그 파일도 기존 경로에 준비합니다. 기존 state와 인증서 개인 키는 VM에서 접근 권한을 제한해 보관합니다.
2. [스택 등록 예시](../../deploy/stacks.example.json)를 참고해 실제 프로젝트·리전과 계정이 일치하는 `stacks.json`을 준비합니다. 팀 VM에서는 `ops/inventory/stacks.json`에 승인된 설정을 저장합니다.
3. 이미 등록한 외부 실행 디렉터리를 연결하는 VM은 기존 `targets.json`과 state lineage를 사용합니다. 등록 파일의 컨테이너 경로는 `/srv/terraform/amazon`·`/srv/terraform/ubuntu`에 맞춥니다. 외부 경로용 값을 `deploy/.env`에 넣습니다.

   ```dotenv
   MGMT_TERRAFORM_TARGETS_FILE=/run/terraform-targets.json
   MGMT_TERRAFORM_RUN_DIR=/var/lib/albatross-terraform
   MGMT_TERRAFORM_TARGETS_HOST=/실제경로/targets.json
   MGMT_TERRAFORM_RUN_HOST=/실제경로/terraform-runs
   MGMT_TERRAFORM_AMAZON_HOST=/실제경로/terraform/amazon
   MGMT_TERRAFORM_UBUNTU_HOST=/실제경로/terraform/ubuntu
   ```

## 웹에서 별도 Terraform 구성 선택

팀 Compose는 관리 VM의 `albatross-mgmt/terraform/`을 API에 읽기·쓰기 마운트합니다. `terraform/newtf/main.tf`처럼 이 경로 바로 아래에 프로젝트 폴더를 두고 **인프라 구성** 창을 다시 열면 `newtf`가 선택지에 나타납니다. 폴더 안에는 `.tf` 또는 `.tf.json`이 하나 이상 있어야 합니다. 폴더를 추가할 때 컨테이너 재시작은 필요 없습니다. 기존 Amazon·Ubuntu 스택의 등록 입력으로 Plan을 만들려면 **Git 작업 트리**를 선택합니다.

**Terraform 파일** 창도 같은 구성 목록을 사용합니다. 구성 폴더를 더 추가하면 두 창에서 바로 선택할 수 있습니다. 기존 별도 디렉터리에 보관하던 사용자 구성은 저장소의 `terraform/` 아래로 옮깁니다. 선택한 폴더의 `.tf` 및 `.tf.json` 파일을 생성·수정할 수 있고, 다음 Plan에 저장 내용이 반영됩니다. Terraform state와 승인 기록은 기존 운영 경로에 둡니다.

- 폴더에는 해당 스택을 구성할 Terraform 루트 전체와 함께 쓰는 로컬 파일을 둡니다. 사용자는 관리 VM에서 이 디렉터리에 쓸 수 있는 운영자입니다. 신뢰하는 구성에 한해 추가하세요. `terraform.tfstate`, `.terraform`, 저장 Plan과 심볼릭 링크는 받지 않습니다. 스택의 등록 state를 사용하므로 구성에는 `backend` 및 `cloud` 블록을 두지 않습니다.
- 구성은 선택한 스택의 리전과 프로젝트를 사용합니다. Terraform은 VM의 `AWS_PROFILE`로 인증하고, 워크로드가 사용하는 계정 값은 Terraform 입력으로 전달할 수 있습니다. Terraform이 기존 리소스의 삭제, 교체, 가져오기 또는 상태 이동을 제안하면 구성 적용을 막습니다.
- 실제 AWS Plan을 확인하고 `ready`에 한해 승인합니다. 변경이 없으면 콘솔에 `변경 없음`이 표시됩니다. 적용에 사용한 구성은 서버가 작업 폴더에 보관하므로 이후 인프라 삭제도 같은 구성과 state로 진행합니다. **인프라 삭제**를 누르면 Terraform 삭제가 시작되고 같은 실행 콘솔에 결과가 나타납니다.

## 호스트 워커와 SSM 연결

호스트 워커는 AWS Systems Manager로만 대상에 연결합니다. 수동 등록 스택에는 `"management_transport": "ssm"`을 설정합니다.

1. VM에 AWS Session Manager 플러그인과 Python 3.12용 [관리 API 소스 및 의존성](../../api/)을 준비합니다. `/etc/albatross/ansible-web.env`에 그 소스·패키지를 찾을 `PYTHONPATH`, 현재 저장소 워커의 절대 경로인 `ALBATROSS_ANSIBLE_WORKER`, 워커 JSON의 절대 경로인 `ALBATROSS_ANSIBLE_CONFIG`를 설정합니다.
2. [워커 JSON 예시](../../deploy/scripts/ansible-web-config.example.json)를 참고해 스택별 Terraform 경로·실행 잠금, 공유 디렉터리, SSH 키와 Vault 경로를 입력합니다. `ansible_source`는 이 저장소의 `ansible/deployment/`에 대한 절대 경로이고, 지문은 관리 API의 `digest(deployment_source(Path(...)))`으로 계산합니다. 워커는 이미지에 포함된 `uv`를 사용합니다. 대상 아키텍처에 맞춘 `artifacts/uv`가 있으면 그 파일을 우선합니다. `artifacts/telegraf`는 인프라 수집기가 없는 서버에 이전 방식을 적용할 때 x86_64 EC2 공식 설치 경로를 쓸 수 없는 대상에만 필요합니다.
   VM에서 사용 중인 [팀 릴리스 파일](../../deploy/releases/README.md)의 `MGMT_ANSIBLE_IMAGE` 값을 워커 JSON의 `ansible_image`에 사용합니다.
3. 예시 앱의 비공개 FE·BE 릴리스를 읽을 GitHub 인증을 워커에 설정합니다. `github_releases.token_file`을 쓰려면 VM의 전용 파일에 저장하고 권한을 `0600`으로 제한합니다.
4. VM의 `deploy/.env`에 같은 지문과 공유 경로를 적습니다. Terraform 실행 디렉터리와 이 공유 디렉터리가 관리 API의 `MGMT_UID`·`MGMT_GID`로 쓰기 가능한지 확인합니다.

   ```dotenv
   MGMT_ANSIBLE_WEB_STACKS=amazon,ubuntu
   MGMT_ANSIBLE_DEPLOY_REVISION=실제_64자리_배포_지문
   MGMT_ANSIBLE_WEB_STATE_HOST=/실제경로/ansible-workspace
   ```

5. 호스트 워커를 등록합니다. [Ansible SSM 설치 플레이북](../../ansible/management/configure-ssm-paths.yml)은 `deploy/.env`에서 운영 경로를 읽습니다.

   ```sh
   sudo install -m 0644 scripts/albatross-ansible-web.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable albatross-ansible-web
   MGMT_DOCKER_SUDO=1 sh scripts/team-compose.sh update
   sudo systemctl start albatross-ansible-web

   ansible-playbook -i localhost, ../ansible/management/configure-ssm-paths.yml --tags install -K

   MGMT_DOCKER_SUDO=1 sh scripts/team-compose.sh deploy
   ```

브라우저에서 스택·프로젝트·리전을 확인한 뒤 실습합니다. EC2가 모두 SSM에 연결되고 서비스 상태가 확인되면 서비스 가동 버튼이 열립니다.

### Prometheus·Loki 조회 연결

팀 릴리스의 설치·업데이트는 관리 VM에 기본 SSM 조회 서비스가 필요한 경우 이를 준비합니다. 각 VPC의 모니터링 EC2와 실제 AZ로 연결하며, 관측 전용 카드는 그 VPC에서 확인한 모니터링 EC2를 사용합니다. SSM 조회와 EC2 인벤토리 권한, 그리고 VPC 안의 Prometheus·Loki가 준비돼 있으면 카드별로 해당 지표와 로그를 볼 수 있습니다.

기존 VM에서 AZ별 조회를 사용하려면 `deploy/`에서 아래 순서로 실행합니다. 호스트 설치기는 각 VM의 `deploy/.env`를 읽습니다. Compose는 호스트 서비스가 기본 위치에 `status.json`을 만들면 같은 디렉터리를 API에 연결합니다. 이미 지정한 `MGMT_PROMETHEUS_SSM_HOST`는 운영자 설정을 따릅니다.

```sh
ansible-playbook -i localhost, ../ansible/management/configure-prometheus-ssm.yml -K
MGMT_DOCKER_SUDO=1 sh scripts/team-compose.sh deploy
```

고정 배포 지문을 쓰는 VM은 API와 호스트 워커가 새 플레이북 지문을 함께 사용하도록 위의 등록 값을 갱신합니다. 인프라가 Telegraf를 설치한 호스트는 서비스 배포에서 이전 수집기 설정을 건너뜁니다. 이전 수집기를 쓰는 호스트는 해당 AZ의 Loki 주소로 로그를 보냅니다. 가동을 접수하면 PostgreSQL·FastAPI·Nginx의 상태를 한 플레이북에서 동시에 조회합니다. 새로 배포했거나 이미 가동 중인 서비스를 확인할 때는 PostgreSQL 검증을 마친 뒤 FastAPI와 Nginx의 응답을 병렬로 확인합니다. [수집 항목과 로그 확인](../../ansible/docs/metrics.md#prometheus와-loki-연결)

서비스 가동과 중지는 워커가 작업을 시작한 때부터 최대 8분 동안 실행합니다. 배포와 응답 검증에 이 시간을 함께 사용합니다. Patroni 스택을 중지할 때의 DB 백업에는 최대 5분을 따로 씁니다. 가동한 뒤 FastAPI의 DB 조회는 내부 NLB가 Primary를 정상으로 판정할 때까지 2분가량 재시도합니다. 제한 시간에 도달하면 실행 중인 플레이북을 종료하고 SSM 포워딩을 정리합니다.

### 개인 팀 VM의 Git 작업 트리 사용

[팀 개발 변경 확인](team-install.md#개발-변경-확인)에서 변경 종류에 맞는 경로를 선택합니다. Terraform의 **Git 작업 트리** 선택은 VM의 `albatross-mgmt/terraform/`을 읽습니다. 앱 변수를 바꿀 때는 VM의 등록 입력을 사용하고, 계정 입력과 state는 VM의 운영 디렉터리에 둡니다. 편집 내용을 반영하려면 계획을 새로 만듭니다. Plan 생성 후 state가 바뀌면 다시 계획해야 합니다.

개인 VM에서 웹으로 등록한 스택에 Git 체크아웃의 Ansible 파일을 시험하려면 저장소 루트에서 한 번 실행합니다.

```sh
MGMT_DOCKER_SUDO=1 sh deploy/scripts/team-compose.sh update --ansible-source=worktree
```

업데이트가 API에 마운트된 `ansible/deployment/`를 읽어 호스트 워커 설정에 등록합니다. 이후 `update`를 실행해도 작업 트리 선택이 유지됩니다. 파일을 고친 뒤 웹에서 **서비스 중지 → 서비스 가동**으로 확인하세요. 가동을 누르는 시점에 배포 파일을 고정합니다.

팀 릴리스의 플레이북을 다시 사용하려면 같은 명령에 `--ansible-source=release`를 지정합니다. 특정 버전으로 바꿀 때는 옵션 뒤에 버전을 적습니다.

## 실습 서비스 상태 확인

예시 서비스는 관리 서버 설치가 끝난 뒤 **서비스 가동**으로 배포합니다. 배포 후 ALB의 웹·API 대상과 Prometheus의 Telegraf 대상 상태를 확인합니다.

- FastAPI 초기화가 실패하면 API 노드의 `fastapi-prepare-db` 로그에서 DB 연결과 Vault의 초기 관리자 이메일을 확인합니다.
- Nginx `/healthz`가 `503`이면 웹 루트의 `index.html`과 Nginx 계정의 파일·상위 디렉터리 읽기 권한을 확인합니다.
- Prometheus 수집이 시간 초과되면 Telegraf가 실행 중인지, 모니터링 서버의 Prometheus에서 대상 TCP `9273`에 닿는지 확인합니다.

예시 서비스가 가동 중이어도 선택한 스택의 구성 계획을 다시 확인할 수 있습니다. 관리 대상 인프라는 삭제 확인창에서 바로 삭제할 수 있으며 DB 백업 S3는 보존합니다. 같은 스택에서 Terraform 또는 Ansible 가동·중지 작업이 진행 중이면 완료 뒤 다시 시도하세요. 일부만 삭제됐으면 콘솔에서 원인을 확인하세요. [운영 설정](management.md#인벤토리와-권한)

CCE를 사용하는 VM은 [CCE 점검 준비](cce-audit.md)에서 인벤토리와 승인된 점검 소스를 설정합니다.
