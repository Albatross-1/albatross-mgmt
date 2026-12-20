# Albatross Ansible 플레이북

팀 설치는 [관리 VM 설치 플레이북](../deploy/ansible/install.yml)에서 시작합니다. 아래 표는 설치를 마친 뒤 실행하는 작업입니다.

| 작업 | 시작 파일 | 확인할 내용 |
| --- | --- | --- |
| 예시 서비스 가동 | [deployment/deploy.yml](deployment/deploy.yml) | [DB 초기화와 복원, API·Web 설치, 응답 확인](deployment/README.md) |
| 서버 점검 | [audit/audit.yml](audit/audit.yml) | [KISA 점검 범위와 스크립트 버전](audit/README.md) |
| 취약 항목 조치 | [audit/remediate-kisa.yml](audit/remediate-kisa.yml) | 변경 계획을 확인하고 승인한 항목만 적용 |
| DB 복구 | [audit/recover-db.yml](audit/recover-db.yml) | [복구 조건과 운영 절차](docs/db-operations.md) |
| 관리 VM 준비 | [management/](management/) | 점검 대상과 연결 경로 준비 |

## 관리 VM의 SSM 연결

관리 VM의 `ansible/`에서 `ansible-playbook -K -i localhost, management/configure-ssm-paths.yml --tags install`을 실행합니다. `MGMT_OPS_DIR`을 바꿨다면 `controller_registry`에 실제 `stacks.json` 경로를 지정합니다. SSM 경로가 준비되고 AWS 운영 스택을 내린 뒤에는 같은 플레이북의 `--tags retire_vpn`으로 Terraform 입력과 OpenVPN 자동 시작을 갱신할 수 있습니다. 이때 `terraform_parent`에 실제 스택 상위 디렉터리를 지정합니다. [호스트 워커와 SSM 연결](../docs/operations/lifecycle.md#호스트-워커와-ssm-연결)

이미 팀 릴리스로 갱신한 VM에서 SSM 경로 설치를 다시 실행해도 호스트 Ansible 워커의 릴리스 경로를 유지합니다.

## Telegraf와 Loki

Amazon Linux와 Ubuntu의 Target V2는 EC2가 처음 부팅할 때 Terraform에서 Telegraf를 설치합니다. 서비스 가동에서는 기존 수집기의 설정과 지표 응답을 확인합니다.

Telegraf는 호스트 지표를 내보냅니다. Loki가 등록된 노드는 같은 AZ의 Loki로 로그를 보냅니다. 모니터링 서버가 한 대뿐인 구성(target-v2의 AZ B)에서는 모든 노드가 그 서버로 보냅니다. 관리 화면에서 지표와 로그를 확인하는 방법은 [Prometheus·Loki 연결](docs/metrics.md#prometheus와-loki-연결)에 있습니다.

작업 범위와 주제별 문서는 [Ansible 작업 지침](AGENTS.md)에서 찾을 수 있습니다.
