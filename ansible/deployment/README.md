# 배포 플레이북

전체 배포는 [deploy.yml](deploy.yml)에서 시작합니다. Telegraf 지표 수집만 확인하려면 [deploy-observability.yml](deploy-observability.yml)을 실행합니다. 인벤토리와 배포 절차는 [배포 가이드](../docs/deploy.md)를 참고하세요.

## 가동 중 확인할 작업

| 단계 | 작업과 확인 위치 |
| --- | --- |
| 서버 준비 | [접속과 OS 확인](prepare-hosts.yml) |
| DB 준비 | [Patroni 클러스터 초기화](deploy-patroni-bootstrap.yml)와 [앱 DB 설정](deploy-patroni-app-db.yml) |
| 서비스 설치 | [FastAPI](deploy-api.yml)와 [Nginx](deploy-web.yml) 설정, 배포 파일 반영 |
| 결과 확인 | [서비스 응답 확인](verify-example-deployment.yml)과 [DB 백업](backup-db.yml) |

API와 Web 설치를 준비하는 동안 DB 초기화도 진행합니다. 콘솔에는 각 단계의 로그가 섞여 보일 수 있습니다.

## 재구성 후 DB 복원

Patroni 스택에 앱 DB가 없으면 [deploy-patroni-app-db.yml](deploy-patroni-app-db.yml)이 보존된 S3 백업 중 최신 것을 복원합니다. 백업이 없으면 빈 DB로 시작하고, 앱 DB가 이미 있으면 데이터를 그대로 둡니다. 복원에 실패하면 배포를 멈춥니다. 단일 DB 배포 방식은 달라지지 않습니다. [복원 기준과 실서버 확인 순서](../docs/db-operations.md#재구성한-patroni의-자동-복원)

## 장애 시연과 정상 중지

Web의 Nginx와 FastAPI는 장애로 프로세스가 종료되면 각 서버의 systemd가 2초 뒤 다시 시작합니다. 두 서비스 모두 60초에 최대 5번까지 시작하도록 제한합니다. 정상 서비스 중지에는 이 정책이 작동하지 않습니다. PostgreSQL 복구는 Patroni가 담당합니다. [장애 시연 준비와 확인 방법](../../docs/operations/failover-demo.md)을 참고하세요.

## 서비스 로그 시간

[서버 준비 단계](prepare-hosts.yml)에서 Amazon Linux 2023과 Ubuntu 24.04의 Web·API·DB 서버를 한국 시간(Asia/Seoul)으로 맞춥니다. 설치된 서비스를 다시 켤 때도 시간대를 확인합니다. 이미 실행 중인 서비스의 상태를 조회하거나 중지할 때는 설정을 바꾸지 않습니다.

Patroni를 처음 구성할 때 PostgreSQL 로그도 한국 시간으로 설정합니다. 기존 DB 데이터와 매일 새벽 3시 백업 일정은 그대로 유지합니다.

## PostgreSQL 쿼리와 복제 로그

Amazon Linux 2023과 Ubuntu 24.04의 관리형 Patroni 노드는 PostgreSQL 16에서 실행한 SQL과 오류 코드를 수집합니다. [수집기](files/postgres_activity.py)는 10초마다 로컬 소켓에서 역할과 복제 위치를 읽습니다. Secondary에서 WAL 위치나 수신 상태가 바뀌면 변경 내용을 저널에 보냅니다. 트랜잭션 시각은 마지막으로 재생한 트랜잭션이 원본 서버에서 끝난 시각입니다. 복제 지연 시간은 이 값만으로 알 수 없습니다.

새 클러스터는 Patroni를 처음 시작하기 전에 수집기를 준비합니다. 기존 클러스터는 워커와 배포 소스를 함께 업데이트한 뒤 다음 정상 가동 때 [수집 준비](prepare-postgres-activity.yml)를 실행합니다. 이미 가동 중인 DB는 재시작하지 않습니다. PostgreSQL은 시작할 때 `logging_collector`를 읽으므로 관리 콘솔만 업데이트하면 SQL이 바로 보이지 않을 수 있습니다. 단일 DB와 복원 노드에는 이 설정을 적용하지 않습니다.

구버전 설정에 `log_timezone`이 없으면 `Asia/Seoul`을 추가합니다. CCE에서 설정한 `log_statement`는 유지합니다. 수집기를 준비하지 못하면 실행 콘솔에 실패한 작업을 표시하고 서비스 가동과 응답 검증을 계속합니다. 전용 저장소를 연결할 수 없으면 [로그 설정](tasks/postgres-logging.yml)에서 Albatross가 관리하는 블록만 해제합니다. OS만 재부팅될 때도 Patroni가 시작되기 전에 [전용 공간을 확인](files/postgres_log_guard.py)합니다. 해제한 설정은 다음 서비스 가동 때 저장소가 정상이라면 다시 추가합니다.

PostgreSQL은 바인드 값을 기록하지 않습니다. SQL에 직접 적은 값은 원문에 남을 수 있습니다. 원문은 `postgres`만 읽을 수 있는 [32 MiB 임시 파일 시스템](tasks/postgres-log-storage.yml) `/var/log/albatrosspg`에 저장합니다. 1분마다 파일을 교체하고 다 읽은 이전 파일은 마지막 기록에서 2분이 지나면 정리합니다. 사용량이 80%를 넘으면 경고를 남기고 다 읽은 이전 파일부터 정리합니다. 공간이 가득 차면 일부 로그가 누락될 수 있습니다.

[파일 읽기 모듈](files/postgres_log_reader.py)은 읽은 위치를 저장해 수집기를 다시 시작하면 남은 행부터 읽습니다. 갑자기 종료하면 마지막 묶음이 중복될 수 있습니다. 서버를 재부팅하면 임시 파일과 읽은 위치가 함께 지워집니다.

[SQL 필터](files/postgres_sql.py)는 `pglast==6.17`로 문자열과 숫자를 가리고 주석을 뺍니다. 비밀번호 변경문, 설정값이 든 `SET` 문장, 분석하지 못한 SQL은 원문을 전송하지 않습니다. 오류에는 SQLSTATE와 값이 가려진 실행문만 남깁니다. 기존 Telegraf가 저널을 Loki로 보냅니다. `실행 시작`은 감사 설정에 따라 실행 전에 기록한 문장입니다. SQL이 기록돼도 트랜잭션이 커밋됐는지는 별도로 확인해야 합니다.

## Telegraf 지표 확인이 실패할 때

호스트에 `/opt/albatross/telegraf-setup.sh`가 있고 재시도 후에도 `:9273/metrics`에서 `cpu_usage` 지표를 확인하지 못하면 플레이북이 아래 메시지를 출력하고 실패합니다.

> Terraform 첫 부팅 Telegraf 설치가 끝나지 않았거나 실패했습니다. /var/log/albatross-telegraf.log 확인

실패 메시지에는 Telegraf 서비스 상태(`systemctl is-active telegraf`), `cloud-init status --long` 결과(`cloud-init`이 있을 때), `/var/log/albatross-telegraf.log`의 마지막 30줄이 담깁니다. Terraform이 구성한 첫 부팅 절차에서 Telegraf를 설치합니다.
