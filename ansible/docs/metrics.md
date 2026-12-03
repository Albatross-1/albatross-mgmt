# 운영 지표 수집기

목표 구성과 다름

## Telegraf 설정

공통 설정은 [deployment/templates/telegraf.conf.j2](../deployment/templates/telegraf.conf.j2), 그룹별 기본 검사는 [deployment/deploy-observability.yml](../deployment/deploy-observability.yml)의 `role_checks`에서 관리합니다.

이 플레이북은 Web, API, DB, 복구 DB, VMware 그룹의 호스트에 네이티브 Telegraf를 배포합니다. x86_64 EC2는 플레이북에 고정된 Telegraf 릴리스를 직접 다운로드하고 SHA-256을 검증합니다. 다른 대상에는 관리 노드의 대상 아키텍처용 실행 파일을 `telegraf_binary`로 전달합니다. Telegraf는 관리 주소의 `:9273/metrics`를 노출합니다. 수신 주소는 `telegraf_bind_ip`로 지정할 수 있습니다. 명령은 `ansible/deployment/`에서 실행합니다.

```bash
ansible-playbook -i deployment.json deploy-observability.yml -e "telegraf_binary=/path/to/linux-telegraf"
```

AWS 그룹의 기본 검사는 배포한 Nginx, FastAPI, PostgreSQL을 조회합니다. VMware에는 실제 배포한 서비스에 맞춰 `telegraf_checks`를 지정합니다. `http`는 `service`, `kind`, `port`, `path`를, `postgres`는 `service`, `kind`, `port`를, `systemd`는 `service`, `kind`, `unit`을 받습니다. HTTP와 PostgreSQL 검사는 각 노드에서 루프백으로 연결합니다.

복구 DB의 기본 PostgreSQL 검사에는 `installed_unit: postgresql.service`가 지정됩니다. systemd에 해당 유닛이 등록된 뒤부터 PostgreSQL 상태를 표시합니다. 설치 전에는 Telegraf 연결 상태를 확인할 수 있습니다.

## Prometheus 연결

[configure-prometheus-ssm.yml](../management/configure-prometheus-ssm.yml)은 관리 VM에서 수집기 접근용 SSM 연결 서비스를 구성합니다. v2 스택의 Prometheus 인스턴스와 대상 탐색 설정은 Terraform에서 생성합니다.
