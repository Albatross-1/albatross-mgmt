# 운영 지표 수집기

`deploy-observability.yml`은 Web, API, DB, 복구 DB, VMware 그룹의 호스트에 네이티브 Telegraf를 배포합니다. 대상 아키텍처의 공식 Telegraf 1.39 이상 바이너리를 준비해 `telegraf_binary`로 전달합니다. Telegraf는 해당 노드의 관리 IP에서 TCP 9273을 수신하며, 별도 수신 주소가 있는 경우 `telegraf_bind_ip`를 지정할 수 있습니다.

```bash
ansible-playbook -i deployment.json deploy-observability.yml -e "telegraf_binary=/path/to/linux-telegraf"
```

AWS 그룹의 기본 검사는 배포한 Nginx, FastAPI, PostgreSQL을 조회합니다. VMware에는 실제 배포한 서비스에 맞춰 `telegraf_checks`를 지정합니다. `http`는 `service`, `kind`, `port`, `path`를, `postgres`는 `service`, `kind`, `port`를, `systemd`는 `service`, `kind`, `unit`을 받습니다. HTTP와 PostgreSQL 검사는 각 노드에서 루프백으로 연결합니다.

복구 DB의 기본 PostgreSQL 검사에는 `installed_unit: postgresql.service`가 지정됩니다. systemd에 해당 유닛이 등록된 뒤부터 PostgreSQL 상태를 표시합니다. 설치 전에는 Telegraf 연결 상태를 확인할 수 있습니다.
