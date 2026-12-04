# Albatross Ansible 플레이북

작업 범위와 주제별 문서는 [Ansible 작업 지침](AGENTS.md)에서 찾을 수 있습니다.

## 관리 VM의 SSM 연결

관리 VM의 `ansible/`에서 `ansible-playbook -K -i localhost, management/configure-ssm-paths.yml --tags install`을 실행합니다. `MGMT_OPS_DIR`을 바꿨다면 `controller_registry`에 실제 `stacks.json` 경로를 지정합니다. SSM 경로가 준비되고 AWS 운영 스택을 내린 뒤에는 같은 플레이북의 `--tags retire_vpn`으로 Terraform 입력과 OpenVPN 자동 시작을 갱신할 수 있습니다. 이때 `terraform_parent`에 실제 스택 상위 디렉터리를 지정합니다. [호스트 워커와 SSM 연결](../docs/operations/lifecycle.md#호스트-워커와-ssm-연결)

서비스 가동 중 Telegraf를 설정합니다. 기존 지표와 함께 서비스 로그를 각 EC2와 같은 AZ의 등록 Loki로 보냅니다. 관리 화면의 조회 경로와 확인 방법은 [Prometheus·Loki 연결](docs/metrics.md#prometheus와-loki-연결)을 참고하세요.
