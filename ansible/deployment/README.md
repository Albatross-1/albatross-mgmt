# 배포 플레이북

전체 배포는 [deploy.yml](deploy.yml)에서 시작합니다. Telegraf 지표 수집만 확인하려면 [deploy-observability.yml](deploy-observability.yml)을 실행합니다. 인벤토리와 배포 절차는 [배포 가이드](../docs/deploy.md)를 참고하세요.

## 서비스 로그 시간

[서버 준비 단계](prepare-hosts.yml)에서 Amazon Linux 2023과 Ubuntu 24.04의 Web·API·DB 서버를 한국 시간(Asia/Seoul)으로 맞춥니다. 설치된 서비스를 다시 켤 때도 시간대를 확인합니다. 이미 실행 중인 서비스의 상태를 조회하거나 중지할 때는 설정을 바꾸지 않습니다.

Patroni를 처음 구성할 때 PostgreSQL 로그도 한국 시간으로 설정합니다. 기존 DB 데이터와 매일 새벽 3시 백업 일정은 그대로 유지합니다.

## PostgreSQL 쿼리와 복제 로그

Amazon Linux 2023과 Ubuntu 24.04의 관리형 Patroni 노드는 PostgreSQL 16에서 실행한 SQL과 오류 코드를 수집합니다. [수집기](files/postgres_activity.py)는 10초마다 로컬 소켓에서 역할과 복제 위치를 읽습니다. Secondary에서 WAL 위치나 수신 상태가 바뀌면 변경 내용을 저널에 보냅니다. 트랜잭션 시각은 마지막으로 재생한 트랜잭션이 원본 서버에서 끝난 시각입니다. 복제 지연 시간은 이 값만으로 알 수 없습니다.

새 클러스터는 첫 기동 전에 [로그 설정](tasks/postgres-logging.yml)을 적용합니다. 기존 클러스터는 새 워커와 배포 소스를 함께 설치하면 다음 정상 가동 때 [수집 준비](prepare-postgres-activity.yml)를 먼저 실행합니다. 이미 가동 중이면 상태만 확인합니다. `logging_collector`는 PostgreSQL 시작 때 적용하므로 관리 콘솔을 업데이트하는 것만으로는 SQL이 나타나지 않습니다. SQL 수집은 앱 배포용 두 DB에서만 설정하며, 단일 DB와 복원 노드는 그대로 둡니다.

바인드 값 기록은 끕니다. PostgreSQL이 직접 받은 SQL에는 입력값이 포함될 수 있어 원문은 `postgres` 전용 폴더 `/var/lib/albatross-patroni/activity`에만 둡니다. 파일은 1분마다 교체합니다. 수집기가 동작하면 가장 최근 파일을 남겨 두고 마지막 수정 후 2분이 지난 이전 파일을 정리합니다. 전체 SQL을 기록하므로 요청이 많을 때는 디스크 사용량과 로그 유실 여부를 확인하세요.

`albatross-postgres-logs.service`는 `pglast==6.17`로 문자열과 숫자를 가리고 주석을 뺍니다. 분석할 수 없는 문장과 비밀번호 문장은 원문을 보내지 않습니다. 테이블·열 이름은 화면에 남습니다. 오류에는 SQLSTATE를 표시합니다. 기존 Telegraf가 해당 저널을 Loki로 보냅니다. SQL 실행 기록은 트랜잭션 커밋의 증거로 쓸 수 없습니다.

## 재구성 후 DB 복원

Patroni 스택에 앱 DB가 없으면 [deploy-patroni-app-db.yml](deploy-patroni-app-db.yml)이 보존된 S3 백업 중 최신 것을 복원합니다. 백업이 없으면 빈 DB로 시작하고, 앱 DB가 이미 있으면 데이터를 그대로 둡니다. 복원에 실패하면 배포를 멈춥니다. 단일 DB 배포 방식은 달라지지 않습니다. [복원 기준과 실서버 확인 순서](../docs/db-operations.md#재구성한-patroni의-자동-복원)

## 장애 시연과 정상 중지

Web의 Nginx와 FastAPI는 장애로 프로세스가 종료되면 각 서버의 systemd가 2초 뒤 다시 시작합니다. 두 서비스 모두 60초에 최대 5번까지 시작하도록 제한합니다. 정상 서비스 중지에는 이 정책이 작동하지 않습니다. PostgreSQL 복구는 Patroni가 담당합니다. [장애 시연 준비와 확인 방법](../../docs/operations/failover-demo.md)을 참고하세요.

## Telegraf 지표 확인이 실패할 때

호스트에 `/opt/albatross/telegraf-setup.sh`가 있고 재시도 후에도 `:9273/metrics`에서 `cpu_usage` 지표를 확인하지 못하면 플레이북이 아래 메시지를 출력하고 실패합니다.

> Terraform 첫 부팅 Telegraf 설치가 끝나지 않았거나 실패했습니다. /var/log/albatross-telegraf.log 확인

실패 메시지에는 Telegraf 서비스 상태(`systemctl is-active telegraf`), `cloud-init status --long` 결과(`cloud-init`이 있을 때), `/var/log/albatross-telegraf.log`의 마지막 30줄이 담깁니다. Terraform이 구성한 첫 부팅 절차에서 Telegraf를 설치합니다.
