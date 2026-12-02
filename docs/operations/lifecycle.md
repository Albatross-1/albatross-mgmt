# 실습 스택 등록

[첫 설치](team-install.md)로 띄운 관리 서버에 팀에서 승인한 AWS 실습 스택을 연결합니다. 계정을 공유하는 경우 각 사람이 사용할 프로젝트 태그와 네트워크 범위를 먼저 정합니다.

팀 설치 플레이북은 기본 관리 서버와 AWS 인벤토리를 올립니다. 다음 명령은 저장소의 `deploy/`에서 실행합니다. `ops/terraform-team.env`와 `ops/ansible-team.env`를 만든 뒤 기동합니다.

## Terraform 연결

1. [Terraform 소스](../../terraform/README.md)의 `amazon/`·`ubuntu/`를 참고해 본인 계정에 맞춘 입력 파일과 기존 state를 별도 작업 디렉터리에 준비합니다. 웹에서 처음 구성하는 스택의 작업 파일은 `deploy/ops/terraform/`에 생성됩니다. `enable_ssm_management = true`, `client_vpn = null`을 사용합니다.
   Amazon Linux 2023 스택을 CLI로 준비할 때는 [입력 예시](../../terraform/amazon/terraform.tfvars.example)의 계정 ID, 리전의 AMI, SSH 공개 키와 ALB 접속을 허용할 공인 IP를 실제 환경에 맞춥니다.
   기존 스택이 ALB 인증서와 같은 로컬 파일을 참조하면 그 파일도 기존 경로에 준비합니다. 기존 state와 인증서 개인 키는 VM에서 접근 권한을 제한해 보관합니다.
2. [스택 등록 예시](../../deploy/stacks.example.json)를 참고해 실제 프로젝트·리전과 계정이 일치하는 `stacks.json`을 준비합니다. 팀 VM에서는 `ops/inventory/stacks.json`에 승인된 설정을 저장합니다.
3. 각 스택의 실제 state lineage와 구성 지문을 [Terraform 실행 대상 등록 방법](team-deploy.md#terraform-실행-연결)에 따라 `targets.json`에 적습니다. 컨테이너 안의 작업 경로는 `/srv/terraform/amazon`·`/srv/terraform/ubuntu`입니다. VM에서 `ops/terraform-team.env`를 만듭니다.

   ```dotenv
   MGMT_TERRAFORM_TARGETS_HOST=/실제경로/targets.json
   MGMT_TERRAFORM_RUN_HOST=/실제경로/terraform-runs
   MGMT_TERRAFORM_AMAZON_HOST=/실제경로/terraform/amazon
   MGMT_TERRAFORM_UBUNTU_HOST=/실제경로/terraform/ubuntu
   ```

## 웹에서 별도 Terraform 구성 선택

팀 Compose는 관리 VM의 `albatross-mgmt/terraform/`을 API에 읽기 전용으로 마운트합니다. `terraform/newtf/main.tf`처럼 이 경로 바로 아래에 프로젝트 폴더를 두고 **인프라 구성** 창을 다시 열면 `newtf`가 선택지에 나타납니다. 폴더 안에는 `.tf` 또는 `.tf.json`이 하나 이상 있어야 합니다. 폴더를 추가할 때 컨테이너 재시작은 필요 없습니다. 기존 Amazon·Ubuntu 스택의 등록 입력으로 Plan을 만들려면 **Git 작업 트리**를 선택합니다.

별도 디렉터리를 구성 목록으로 쓰는 배포에서는 `compose.terraform-configurations.yaml`을 추가합니다. `MGMT_TERRAFORM_CONFIGURATIONS_HOST`를 Compose 실행 환경에 설정하면 API는 해당 위치를 읽기 전용으로 받습니다.

```sh
mkdir -p "$HOME/albatross-terraform-configurations"
export MGMT_TERRAFORM_CONFIGURATIONS_HOST="$HOME/albatross-terraform-configurations"
```

별도 디렉터리를 처음 연결할 때는 위 환경 변수와 기존 `MGMT_TERRAFORM_ENV`, `MGMT_ANSIBLE_ENV`를 전달해 Compose를 다시 실행합니다.

- 폴더에는 해당 스택을 구성할 Terraform 루트 전체와 함께 쓰는 로컬 파일을 둡니다. 사용자는 관리 VM에서 이 디렉터리에 쓸 수 있는 운영자입니다. 신뢰하는 구성에 한해 추가하세요. `terraform.tfstate`, `.terraform`, 저장 Plan과 심볼릭 링크는 받지 않습니다. 스택의 등록 state를 사용하므로 구성에는 `backend` 및 `cloud` 블록을 두지 않습니다.
- 구성은 선택한 스택의 리전, 프로젝트 태그와 AWS 계정에 맞춥니다. 해당 변수가 선언되어 있다면 실행기가 `aws_region`, `project`, `aws_account_id` 환경 기본값을 전달합니다. Terraform이 기존 리소스의 삭제, 교체, 가져오기 또는 상태 이동을 제안하면 구성 적용을 막습니다.
- 실제 AWS Plan을 확인하고 `ready`에 한해 승인합니다. 변경이 없으면 콘솔에 `변경 없음`이 표시됩니다. 적용에 사용한 구성은 서버가 작업 폴더에 보관하므로 이후 인프라 삭제도 같은 구성과 state로 진행합니다. 실제 삭제 대상으로 나온 리소스가 있으면 기존 승인 단계가 표시됩니다.

## 호스트 워커와 SSM 연결

1. VM에 AWS Session Manager 플러그인과 Python 3.12용 [관리 API 소스 및 의존성](../../api/)을 준비합니다. `/etc/albatross/ansible-web.env`에 그 소스·패키지를 찾을 `PYTHONPATH`, 현재 저장소 워커의 절대 경로인 `ALBATROSS_ANSIBLE_WORKER`, 워커 JSON의 절대 경로인 `ALBATROSS_ANSIBLE_CONFIG`를 설정합니다.
2. [워커 JSON 예시](../../deploy/scripts/ansible-web-config.example.json)를 참고해 등록 계정, 스택별 Terraform 경로·실행 잠금, 공유 디렉터리, SSH 키와 Vault 경로를 입력합니다. `ansible_source`는 이 저장소의 `ansible/deployment/`에 대한 절대 경로이고, 지문은 관리 API의 `digest(deployment_source(Path(...)))`으로 계산합니다. 워커의 `artifacts/uv`와 `artifacts/telegraf`는 플레이북에 적힌 공식 배포본과 SHA-256을 확인해 준비합니다.
3. 예시 앱의 비공개 FE·BE 릴리스를 읽을 GitHub 인증을 워커에 설정합니다. `github_releases.token_file`을 쓰려면 VM의 전용 파일에 저장하고 권한을 `0600`으로 제한합니다.
4. VM의 `ops/ansible-team.env`에 같은 지문과 공유 경로를 적습니다. Terraform 실행 디렉터리와 이 공유 디렉터리가 관리 API의 `MGMT_UID`·`MGMT_GID`로 쓰기 가능한지 확인합니다.

   ```dotenv
   MGMT_ANSIBLE_WEB_STACKS=amazon,ubuntu
   MGMT_ANSIBLE_DEPLOY_REVISION=실제_64자리_배포_지문
   MGMT_ANSIBLE_WEB_STATE_HOST=/실제경로/ansible-workspace
   ```

5. 호스트 워커를 등록합니다. [Ansible SSM 설치 플레이북](../../ansible/management/configure-ssm-paths.yml)은 `--tags install`과 본인 VM의 경로를 사용합니다.

   ```sh
   sudo install -m 0644 scripts/albatross-ansible-web.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now albatross-ansible-web

   ansible-playbook -i localhost, ../ansible/management/configure-ssm-paths.yml \
     --tags install -K -e "ssm_source_dir=$PWD/scripts" \
     -e "controller_registry=$PWD/ops/inventory/stacks.json"

   sudo -v
   export MGMT_DOCKER_SUDO=1
   export MGMT_TERRAFORM_ENABLED=1
   export MGMT_TERRAFORM_ENV=ops/terraform-team.env
   export MGMT_ANSIBLE_ENV=ops/ansible-team.env
   sh scripts/team-compose.sh config -q && sh scripts/team-compose.sh deploy
   ```

브라우저에서 스택·프로젝트·리전을 확인한 뒤 실습합니다. EC2가 모두 SSM에 연결되고 서비스 상태가 확인되면 서비스 가동 버튼이 열립니다. 삭제 확인 창에는 해당 스택과 삭제 예정 리소스가 표시됩니다.

### 개인 팀 VM의 Git 작업 트리 사용

[팀 VM 갱신](team-install.md#같은-git-체크아웃에서-수정하고-웹에서-시험하기) 옵션과 함께 사용합니다. Terraform의 **Git 작업 트리** 선택은 VM의 `albatross-mgmt/terraform/`을 읽습니다. 앱 변수를 바꿀 때는 VM의 등록 입력을 사용하고, 계정 입력과 state는 VM의 운영 디렉터리에 둡니다. 웹 Plan의 승인은 편집 내용 또는 state가 바뀌면 다시 생성합니다.

Ansible은 위의 호스트 워커 준비를 한 뒤 워커 JSON에서 `ansible_source`를 해당 VM의 `albatross-mgmt/ansible/deployment/` 절대경로로 지정하고 `"worktree": true`를 추가합니다. 기존 스택의 SSM, SSH 키, Vault, 테스트 인벤토리와 공유 디렉터리는 같은 값을 유지합니다.

VM의 `deploy/ops/ansible-team.env`에는 다음 값을 설정합니다. `MGMT_OPS_DIR`을 바꾼 설치는 해당 디렉터리에 둡니다. 설치기는 이 파일이 있을 때 Ansible Compose 설정을 포함합니다.

```dotenv
MGMT_ANSIBLE_WEB_STACKS=amazon,ubuntu
MGMT_ANSIBLE_WORKTREE_DIR=/opt/albatross/team-ansible-source
MGMT_ANSIBLE_WEB_STATE_HOST=/실제경로/ansible-workspace
```

`MGMT_ANSIBLE_WEB_STATE_HOST`는 워커 JSON의 `workspace_state`와 같은 호스트 경로를 사용합니다. 가동 요청의 소스는 요청 시점에 고정되며, 워커가 주기적으로 실행하는 상태 확인은 설치된 Git 커밋의 점검 코드로 수행합니다. 개인 VM에서 파일을 고친 뒤에는 Compose나 워커를 재시작하지 않고 새 가동 요청을 할 수 있습니다. 배포를 고정 지문으로 운영하는 환경은 기존 `MGMT_ANSIBLE_DEPLOY_REVISION` 설정을 사용합니다.

## 실습 서비스 상태 확인

예시 서비스는 관리 서버 설치가 끝난 뒤 **서비스 가동**으로 배포합니다. 배포 후 ALB의 웹·API 대상과 Prometheus의 Telegraf 대상 상태를 확인합니다.

- FastAPI 초기화가 실패하면 API 노드의 `fastapi-prepare-db` 로그에서 DB 연결과 Vault의 초기 관리자 이메일을 확인합니다.
- Nginx `/healthz`가 `503`이면 웹 루트의 `index.html`과 Nginx 계정의 파일·상위 디렉터리 읽기 권한을 확인합니다.
- Prometheus 수집이 시간 초과되면 Telegraf가 실행 중인지, 같은 AZ의 Prometheus에서 대상 TCP `9273`에 닿는지 확인합니다.

인프라를 삭제할 때는 서비스가 중지될 때까지 기다린 뒤 Terraform 실행 기록과 삭제 계획을 확인합니다. 일부만 삭제됐으면 같은 AWS 계정과 기존 Terraform state에서 새 삭제 계획을 확인합니다. [운영 설정](management.md#인벤토리와-권한)

이 릴리스는 기존 CCE 화면과 실행기를 포함합니다. 팀 CCE 스크립트를 이용한 새 항목별 조치·보고서 흐름은 설계 합의 단계입니다.
