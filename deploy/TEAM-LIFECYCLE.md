# 실습 스택 등록

[첫 설치](README.md)로 띄운 관리 서버에 팀에서 승인한 AWS 실습 스택을 연결합니다. 계정을 공유하는 경우 각 사람이 사용할 프로젝트 태그와 네트워크 범위를 먼저 정합니다.

README의 Ansible 플레이북은 기본 관리 서버와 AWS 인벤토리를 올립니다. 이 문서에서 `ops/terraform-team.env`와 `ops/ansible-team.env`를 직접 만든 뒤 마지막 기동 명령을 실행하세요. Compose가 `couldn't find env file`을 표시하면 오류에 나온 파일을 해당 단계에서 먼저 준비합니다.

## Terraform 연결

1. 설치된 [Terraform 소스](https://github.com/Albatross-1/mgmt-terraform-private/blob/a3117f2171b934eafaec81278dcb87179d4ee76c/README.md)의 `ops/sources/mgmt-terraform-private/amazon/`·`ubuntu/`에 본인 계정에 맞춘 입력 파일과 별도 state를 준비합니다. `enable_ssm_management = true`, `client_vpn = null`을 사용합니다.
2. [스택 등록 예시](stacks.example.json)를 참고해 실제 프로젝트·리전과 계정이 일치하는 `stacks.json`을 준비합니다. 팀 VM에서는 `ops/inventory/stacks.json`에 승인된 설정을 저장합니다.
3. 각 스택의 실제 state lineage와 구성 지문을 [Terraform 실행 대상 등록 방법](TEAM-VMWARE.md#terraform-실행-연결)에 따라 `targets.json`에 적습니다. 컨테이너 안의 작업 경로는 `/srv/terraform/amazon`·`/srv/terraform/ubuntu`입니다. VM에서 `ops/terraform-team.env`를 만듭니다.

   ```dotenv
   MGMT_TERRAFORM_TARGETS_HOST=/실제경로/targets.json
   MGMT_TERRAFORM_RUN_HOST=/실제경로/terraform-runs
   MGMT_TERRAFORM_AMAZON_HOST=/실제경로/terraform/amazon
   MGMT_TERRAFORM_UBUNTU_HOST=/실제경로/terraform/ubuntu
   ```

## 호스트 워커와 SSM 연결

1. VM에 AWS Session Manager 플러그인과 Python 3.12용 [관리 API 소스 및 의존성](https://github.com/Albatross-1/mgmt-fastapi/tree/2c124bf7e808f530c254835f434413e74bc54bc0)을 준비합니다. `/etc/albatross/ansible-web.env`에 그 소스·패키지를 찾을 `PYTHONPATH`, 현재 저장소 워커의 절대 경로인 `ALBATROSS_ANSIBLE_WORKER`, 워커 JSON의 절대 경로인 `ALBATROSS_ANSIBLE_CONFIG`를 설정합니다.
2. [워커 JSON 예시](scripts/ansible-web-config.example.json)를 참고해 등록 계정, 스택별 Terraform 경로·실행 잠금, 공유 디렉터리, SSH 키와 Vault 경로를 입력합니다. `ansible_source`는 고정된 Ansible의 `deployment/`이고, 지문은 관리 API의 `digest(deployment_source(Path(...)))`으로 계산합니다. 워커의 `artifacts/uv`와 `artifacts/telegraf`는 고정된 Ansible에 적힌 공식 배포본과 SHA-256을 확인해 준비합니다.
3. FE·BE 비공개 릴리스를 읽을 GitHub 인증을 워커에 설정합니다. `github_releases.token_file`을 쓰려면 VM의 전용 파일에 저장하고 권한을 `0600`으로 제한합니다. GHCR 이미지 다운로드 인증은 첫 설치에서 별도로 받습니다.
4. VM의 `ops/ansible-team.env`에 같은 지문과 공유 경로를 적습니다. Terraform 실행 디렉터리와 이 공유 디렉터리가 관리 API의 `MGMT_UID`·`MGMT_GID`로 쓰기 가능한지 확인합니다.

   ```dotenv
   MGMT_ANSIBLE_WEB_STACKS=amazon,ubuntu
   MGMT_ANSIBLE_DEPLOY_REVISION=실제_64자리_배포_지문
   MGMT_ANSIBLE_WEB_STATE_HOST=/실제경로/ansible-workspace
   ```

5. 호스트 워커를 등록합니다. [Ansible SSM 설치 플레이북](https://github.com/Albatross-1/mgmt-ansible-private/blob/e4ca4deeb6d7958a72b7cc69c0c443d237ca6475/management/configure-ssm-paths.yml)은 `--tags install`과 본인 VM의 경로를 사용합니다.

   ```sh
   sudo install -m 0644 scripts/albatross-ansible-web.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now albatross-ansible-web

   ansible-playbook -i localhost, ops/sources/mgmt-ansible-private/management/configure-ssm-paths.yml \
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

이 릴리스는 기존 CCE 화면과 실행기를 포함합니다. 팀 CCE 스크립트를 이용한 새 항목별 조치·보고서 흐름은 설계 합의 단계입니다.
