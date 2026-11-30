# Albatross Ansible 작업본

운영 VMware에서 사용한 두 Ansible 소스를 보관합니다.

- `deployment/`에는 웹·API·DB를 배포하는 플레이북과 역할이 있습니다.
- `audit/`에는 관리 스택의 CCE 점검·재점검·조치 플레이북과 스크립트가 있습니다.
- `management/`에는 관리 VM의 SSM 경로를 설치하고 기존 VPN 설정을 정리하는 플레이북이 있습니다.

실제 서버에서 실행할 때는 해당 환경의 인벤토리, SSH 접속 설정과 필요한 변수 파일을 준비합니다. 전체 배포 순서는 [배포 플레이북](deployment/deploy.yml), CCE 사용법은 [점검 문서](audit/README.md)에서 확인할 수 있습니다.

EC2는 Telegraf와 uv를 HTTPS로 직접 받고 SHA-256을 확인합니다. 운영 배포에서는 관리 VM 워커가 승인한 GitHub 릴리스에 대해 30분 동안 새 다운로드 링크를 발급합니다. 각 EC2는 설치 직전에 링크를 받아 파일을 검증합니다. 단독 실행 시에는 유효한 `url`과 `sha256`을 `web_github_release`, `api_github_release`로 전달할 수도 있습니다.

## 운영 관리 VM

관리 VM에서 `ansible-playbook -i localhost, management/configure-ssm-paths.yml --tags install -e ssm_source_dir=/경로/mgmt-docker/scripts`를 실행합니다. SSM 경로가 준비되면, AWS 운영 스택을 내린 상태에서 같은 플레이북의 `--tags retire_vpn`으로 두 스택의 Terraform 입력과 OpenVPN 자동 시작을 갱신합니다.
