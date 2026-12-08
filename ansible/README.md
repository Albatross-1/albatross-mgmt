# Albatross Ansible 플레이북

작업 범위와 주제별 문서는 [Ansible 작업 지침](AGENTS.md)에서 찾을 수 있습니다.

## 관리 VM의 SSM 연결

관리 VM의 `ansible/`에서 `ansible-playbook -K -i localhost, management/configure-ssm-paths.yml --tags install`을 실행합니다. `MGMT_OPS_DIR`을 바꿨다면 `controller_registry`에 실제 `stacks.json` 경로를 지정합니다. SSM 경로가 준비되고 AWS 운영 스택을 내린 뒤에는 같은 플레이북의 `--tags retire_vpn`으로 Terraform 입력과 OpenVPN 자동 시작을 갱신할 수 있습니다. 이때 `terraform_parent`에 실제 스택 상위 디렉터리를 지정합니다. [호스트 워커와 SSM 연결](../docs/operations/lifecycle.md#호스트-워커와-ssm-연결)

이미 팀 릴리스로 갱신한 VM에서 SSM 경로 설치를 다시 실행해도 호스트 Ansible 워커의 릴리스 경로를 유지합니다.

## Telegraf와 Loki

`target-v2-amazon`에서 EC2를 처음 부팅하면 Terraform이 Telegraf를 설치합니다. 인프라가 수집기를 설치한 호스트에서는 서비스 가동 단계가 수집기 설치를 건너뜁니다. 수집기가 없는 기존 구성은 이전 설치 경로를 사용합니다.

Terraform 수집기는 호스트 지표를 내보냅니다. 같은 AZ의 Loki로 서비스 로그를 전송하는 설정은 이전 수집기에 있습니다. 관리 화면에서 지표와 로그를 확인하는 방법은 [Prometheus·Loki 연결](docs/metrics.md#prometheus와-loki-연결)에 있습니다.
