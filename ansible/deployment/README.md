# 배포 플레이북

전체 배포는 [deploy.yml](deploy.yml)에서 시작합니다. Telegraf 지표 수집만 확인하려면 [deploy-observability.yml](deploy-observability.yml)을 실행합니다. 인벤토리와 배포 절차는 [배포 가이드](../docs/deploy.md)를 참고하세요.

## 서비스 로그 시간

[서버 준비 단계](prepare-hosts.yml)에서 Amazon Linux 2023과 Ubuntu 24.04의 Web·API·DB 서버를 한국 시간(Asia/Seoul)으로 맞춥니다. 설치된 서비스를 다시 켤 때도 시간대를 확인합니다. 이미 실행 중인 서비스의 상태를 조회하거나 중지할 때는 설정을 바꾸지 않습니다.

Patroni를 처음 구성할 때 PostgreSQL 로그도 한국 시간으로 설정합니다. 기존 DB 데이터와 매일 새벽 3시 백업 일정은 그대로 유지합니다.

## 재구성 후 DB 복원

Patroni 스택에 앱 DB가 없으면 [deploy-patroni-app-db.yml](deploy-patroni-app-db.yml)이 보존된 S3 백업 중 최신 것을 복원합니다. 백업이 없으면 빈 DB로 시작하고, 앱 DB가 이미 있으면 데이터를 그대로 둡니다. 복원에 실패하면 배포를 멈춥니다. 단일 DB 배포 방식은 달라지지 않습니다. [복원 기준과 실서버 확인 순서](../docs/db-operations.md#재구성한-patroni의-자동-복원)

## 장애 시연과 정상 중지

Web의 Nginx와 FastAPI는 장애로 프로세스가 종료되면 각 서버의 systemd가 2초 뒤 다시 시작합니다. 두 서비스 모두 60초에 최대 5번까지 시작하도록 제한합니다. 정상 서비스 중지에는 이 정책이 작동하지 않습니다. PostgreSQL 복구는 Patroni가 담당합니다. [장애 시연 준비와 확인 방법](../../docs/operations/failover-demo.md)을 참고하세요.

## Telegraf 지표 확인이 실패할 때

호스트에 `/opt/albatross/telegraf-setup.sh`가 있고 재시도 후에도 `:9273/metrics`에서 `cpu_usage` 지표를 확인하지 못하면 플레이북이 아래 메시지를 출력하고 실패합니다.

> Terraform 첫 부팅 Telegraf 설치가 끝나지 않았거나 실패했습니다. /var/log/albatross-telegraf.log 확인

실패 메시지에는 Telegraf 서비스 상태(`systemctl is-active telegraf`), `cloud-init status --long` 결과(`cloud-init`이 있을 때), `/var/log/albatross-telegraf.log`의 마지막 30줄이 담깁니다. Terraform이 구성한 첫 부팅 절차에서 Telegraf를 설치합니다.
