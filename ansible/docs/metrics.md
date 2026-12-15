# 운영 지표 수집기

[target-v2-amazon](../../terraform/target-v2-amazon/telegraf.tf)과 [target-v2-ubuntu](../../terraform/target-v2-ubuntu/telegraf.tf)는 EC2 최초 부팅 때 Telegraf를 설치합니다. 서비스 가동은 시스템 Telegraf의 지표 응답을 확인하고 기존 Albatross 수집기의 설정을 적용합니다.

## Telegraf 설정

공통 설정은 [deployment/templates/telegraf.conf.j2](../deployment/templates/telegraf.conf.j2), 그룹별 기본 검사는 [deployment/deploy-observability.yml](../deployment/deploy-observability.yml)의 `role_checks`에서 관리합니다.

Web, API, DB, 복구 DB, VMware 그룹의 호스트에 Telegraf가 준비되어 있어야 합니다. Telegraf는 관리 주소의 `:9273/metrics`를 노출합니다. 수신 주소는 `telegraf_bind_ip`로 지정할 수 있습니다. 명령은 `ansible/deployment/`에서 실행합니다.

```bash
ansible-playbook -i deployment.json deploy-observability.yml
```

AWS 그룹의 기본 검사는 배포한 Nginx, FastAPI, PostgreSQL을 조회합니다. VMware에는 실제 배포한 서비스에 맞춰 `telegraf_checks`를 지정합니다. `http`는 `service`, `kind`, `port`, `path`를, `postgres`는 `service`, `kind`, `port`를, `systemd`는 `service`, `kind`, `unit`을 받습니다. HTTP와 PostgreSQL 검사는 각 노드에서 루프백으로 연결합니다.

복구 DB의 기본 PostgreSQL 검사에는 `installed_unit: postgresql.service`가 지정됩니다. systemd에 해당 유닛이 등록된 뒤부터 PostgreSQL 상태를 표시합니다. 설치 전에는 Telegraf 연결 상태를 확인할 수 있습니다.

## Prometheus와 Loki 연결

[configure-prometheus-ssm.yml](../management/configure-prometheus-ssm.yml)은 관리 VM에 조회용 SSM 서비스를 구성합니다. 호스트 서비스는 Compose의 운영 디렉터리, API 그룹, AWS 접속 설정을 읽고 각 스택에 등록된 리전과 AZ를 사용합니다.

Loki를 제공하는 스택은 Terraform 출력에서 전송 주소와 모니터링 노드의 AZ를 같이 제공합니다. 배포 인벤토리를 만들 때 각 EC2에는 같은 AZ의 사설 Loki 주소가 설정됩니다. 모니터링 서버가 한 대뿐이면(target-v2는 AZ B) AZ와 상관없이 모든 EC2에 그 주소가 설정됩니다. 기존 `albatross-telegraf` 서비스는 호스트 지표를 Prometheus에 제공하고, Nginx 접근·오류 로그와 Nginx·FastAPI·DB의 systemd 저널은 Loki에 보냅니다. 이 경로의 파일과 저널 유닛은 이전 수집기 플레이북에 정의되어 있습니다. 팀원별 리전, 경로, 사설 IP 입력은 필요 없습니다.

서비스 가동 뒤 AWS 노드의 로그 창을 열어 최근 30분 로그를 확인합니다. 로그가 없다면 해당 노드의 `journalctl -u telegraf` 또는 `journalctl -u albatross-telegraf`에서 수집기와 전송 상태를 확인합니다. Loki 주소가 배정된 노드만 로그를 전송합니다.
