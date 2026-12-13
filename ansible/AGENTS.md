# Ansible 작업 지침

- `ansible/`은 실습 스택 배포, CCE 점검, 운영 지표 수집을 담당한다. `deploy/ansible/`은 관리 VM 자체 설치에 사용한다.
- [deployment/deploy.yml](deployment/deploy.yml)은 실습 스택 전체 배포, [audit/audit.yml](audit/audit.yml)은 CCE 점검 진입점이다. 개별 배포와 기존 Telegraf 설정 확인은 `deployment/`의 해당 플레이북을 사용한다.
- UNIX 조치 로직은 `CCE-UNIX/fix/`에서 관리한다. `albatross-mgmt`에 새 UNIX 조치 코드를 만들지 말고, 승인된 스냅샷의 fix 계약 v2와 `--describe`를 통해 연결한다.
- PostgreSQL 단일 항목 조치 로직은 `CCE-DBMS/fix/`에서 관리한다. 같은 방식으로 `cce_dbms_revision.txt`의 승인 SHA를 통해 연결한다.
- [audit/recover-db.yml](audit/recover-db.yml)은 기존 S3 복구 경로에 사용한다. [management/](management/)에는 관리 VM의 SSM 경로, Prometheus SSM 연결과 CCE 실행 환경을 준비하는 플레이북이 있다.
- Terraform 배포 인벤토리 그룹은 `web`, `api`, `db`, `db_restore`이고 v2가 켜진 구성은 `db_standby`도 출력한다. Telegraf 플레이북은 추가로 `vmware` 그룹을 받을 수 있다. CCE 워커는 `target` 별칭을 생성한다.
- 전체 배포 순서는 사전 확인 → 호스트 준비 → Telegraf 설정 → `example_db` → `example_api` → `example_web` → 선택적 `priority_proxy` → 설정된 경우 초기 백업이다.
- 목표 구성과 다름
- PostgreSQL 역할 전환은 `patronictl`만 사용한다. `pg_ctl promote` 직접 호출과 수동 재시작을 금지한다.
- 요청 없이 Markdown 외 파일을 수정하지 않는다.
- 실행 절차는 [CCE 점검](audit/README.md), [Web·API 배포](docs/deploy.md), [DB 운영](docs/db-operations.md), [지표 수집](docs/metrics.md)을 따른다.
