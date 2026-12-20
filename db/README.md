# Albatross MGMT PostgreSQL

관리 API의 CCE 점검 큐·현재 판정, 복구 사고 기록과 관리 화면의 데모 데이터를 관리합니다. [DB 구성도와 ERD](../docs/development/db-schema.md)

실제 관리 VM의 계정과 점검 이력은 [운영 관리 DB](#운영-관리-db)에 있습니다. 화면 개발에 필요한 샘플은 [Compose 데모](#compose에서-데모-실행)나 [단독 데모 DB](#단독-데모-postgresql-시작)에서만 불러오세요.

## 운영 관리 DB

운영 PostgreSQL은 [배포 구성](../deploy/)의 `postgres` 서비스와 볼륨을 사용합니다. Compose의 `schema` 작업은 [관리 API](../api/)의 `AuditStore.initialize()`를 실행하고 `01_incident_schema.sql`을 적용합니다. 기존 DB의 마이그레이션도 이 경로에서 처리합니다.

Compose 설정과 DB 암호 파일을 준비한 뒤 `deploy/`에서 실행합니다.

```shell
docker compose up -d postgres
docker compose run --rm schema
docker compose exec postgres psql -X -U albatross -d albatross
```

접속 명령의 사용자와 DB 이름은 Compose 기본값입니다. `MGMT_DB_USER`나 `MGMT_DB_NAME`을 지정했다면 실제 값으로 바꿉니다. 앱 연결은 `MGMT_DB_DSN` 또는 `MGMT_DB_HOST`, `MGMT_DB_NAME`, `MGMT_DB_USER`, `MGMT_DB_PASSWORD_FILE`을 사용합니다.

현재 점검 결과의 상태를 조회할 수 있습니다.

```sql
SELECT node_id, node_name, state, audit_scope, finished_at
FROM public.albatross_audit_run
ORDER BY requested_at DESC;
```

사고와 단계별 이벤트를 조회할 수 있습니다.

```sql
SELECT i.id, i.primary_id, i.target_id, e.kind, e.occurred_at, e.source
FROM public.albatross_incident AS i
JOIN public.albatross_incident_event AS e ON e.incident_id = i.id
WHERE i.environment = 'prod'
ORDER BY i.detected_at DESC, e.occurred_at, e.id;
```

`00_audit_schema.sql`은 신규 또는 현재 스키마에 적용할 SQL입니다. 과거 이력형 스키마를 사용하는 DB는 `schema` 작업으로 먼저 이관합니다. 스키마 변경 시 앱의 초기화 코드와 이 저장소의 SQL 및 ERD를 함께 갱신합니다.

### CCE 조치 이력

워커가 시작할 때 기존 DB에 조치 단계(`stage`), 후속 점검 ID(`recheck_id`), 조치한 항목(`recheck_code`)을 저장할 열을 추가합니다. 조치 결과 저장과 후속 점검 접수는 한 트랜잭션에서 처리합니다. 이전 보고서는 새 점검이 성공한 경우에만 바뀝니다.

## 파일 구성

| 파일 | 내용 |
| --- | --- |
| `sql/00_audit_schema.sql` | 신규 관리 DB의 테이블, 점검 상태 제약, 노드별 부분 고유 인덱스 |
| `sql/01_incident_schema.sql` | 사고, 목표 RTO/RPO, 복구 구간 시각, 단계별 이벤트 |
| `sql/10_demo_schema.sql` | 데모 데이터용 `albatross_demo.fixture_document` |
| `sql/11_demo_seed.sql` | 인벤토리, 서비스, CCE 가이드, 8대 노드의 가상 메트릭 |
| `sql/12_export_demo.sql` | 두 문서를 같은 PostgreSQL 스냅샷에서 조회 |
| `sql/13_demo_incidents.sql` | dev 사고 타임라인과 복구 노드의 최신 CCE 결과 시드 |
| `sql/14_demo_web16.sql` | dev Nginx 변경 계획과 재점검 시연 데이터 |
| `scripts/export_demo.py` | 점검이나 데이터 이전용으로 `environment.json`과 `metrics.json`을 내보내기 |

## Compose에서 데모 실행

`MGMT_ENV=dev`로 Compose를 시작하면 DB 초기화 서비스가 점검과 사고 시연에 필요한 시드를 적용합니다. 관리 화면은 FastAPI를 통해 데모 환경과 사고를 조회합니다. 시드와 DB 파일은 dev 전용 볼륨 `demo-database`를 사용합니다. [Compose 데모 실행](../docs/operations/management.md#데모-실행)

## 단독 데모 PostgreSQL 시작

저장소 루트에서 `cd db`로 이동한 뒤 실행합니다. PostgreSQL 이미지는 [배포 구성](../deploy/)의 Compose와 같은 `postgres:18.6`을 사용합니다. 데이터는 `albatross-db-demo` 볼륨에 저장되고, PC의 로컬 포트 `55432`로 접속할 수 있습니다. [PostgreSQL Docker 공식 이미지](https://hub.docker.com/_/postgres)

Linux 또는 macOS의 Bash

```bash
read -r -s -p 'Demo PostgreSQL password: ' POSTGRES_PASSWORD
printf '\n'
export POSTGRES_PASSWORD
docker run -d --name albatross-db-demo --publish 127.0.0.1:55432:5432 \
  --env POSTGRES_DB=albatross_demo --env POSTGRES_USER=albatross \
  --env POSTGRES_PASSWORD --volume albatross-db-demo:/var/lib/postgresql postgres:18.6
unset POSTGRES_PASSWORD
```

Windows PowerShell 7

```powershell
$env:POSTGRES_PASSWORD = Read-Host '데모 PostgreSQL 암호' -MaskInput
docker run -d --name albatross-db-demo --publish 127.0.0.1:55432:5432 `
  --env POSTGRES_DB=albatross_demo --env POSTGRES_USER=albatross `
  --env POSTGRES_PASSWORD --volume albatross-db-demo:/var/lib/postgresql postgres:18.6
Remove-Item Env:POSTGRES_PASSWORD
```

`accepting connections`를 확인한 뒤 SQL을 적용합니다.

```shell
docker exec albatross-db-demo pg_isready -h 127.0.0.1 -U albatross -d albatross_demo
docker exec albatross-db-demo mkdir -p /tmp/mgmt-db-sql
docker cp ./sql/. albatross-db-demo:/tmp/mgmt-db-sql
docker exec albatross-db-demo psql -X -v ON_ERROR_STOP=1 -U albatross -d albatross_demo -f /tmp/mgmt-db-sql/00_audit_schema.sql -f /tmp/mgmt-db-sql/01_incident_schema.sql -f /tmp/mgmt-db-sql/10_demo_schema.sql -f /tmp/mgmt-db-sql/11_demo_seed.sql -f /tmp/mgmt-db-sql/13_demo_incidents.sql -f /tmp/mgmt-db-sql/14_demo_web16.sql
docker exec albatross-db-demo psql -X -U albatross -d albatross_demo -c "SELECT fixture_key FROM albatross_demo.fixture_document ORDER BY fixture_key;"
```

`environment`와 `metrics`가 조회됩니다. 같은 SQL을 다시 적용하면 테이블과 인덱스를 재사용하고 이미 저장된 데모 문서는 보존합니다.

설치된 `psql`로 같은 DB에 직접 접속하거나 SQL을 적용할 수도 있습니다. 접속할 때 컨테이너를 생성하며 지정한 암호를 입력합니다.

```shell
psql -X -h 127.0.0.1 -p 55432 -U albatross -d albatross_demo
```

`psql`에서 `\dt public.*`와 `\dt albatross_demo.*`로 테이블을 확인하고 `\q`로 종료합니다. [psql 매뉴얼](https://www.postgresql.org/docs/18/app-psql.html)

## 데모 데이터 확인과 내보내기

내보내기는 Python 3.10 이상에서 실행합니다. PostgreSQL의 두 문서를 조회해 UTF-8 JSON으로 만듭니다.

```shell
python scripts/export_demo.py --container albatross-db-demo --output demo-fixtures
```

설치된 PostgreSQL의 데모 DB를 사용하려면 호스트와 포트, 사용자, DB 이름을 맞춰 실행합니다.

```shell
psql -X -v ON_ERROR_STOP=1 -h 127.0.0.1 -p 5432 -U albatross -d albatross_demo -c '\encoding UTF8' -f sql/00_audit_schema.sql -f sql/01_incident_schema.sql -f sql/10_demo_schema.sql -f sql/11_demo_seed.sql -f sql/13_demo_incidents.sql -f sql/14_demo_web16.sql
python scripts/export_demo.py --host 127.0.0.1 --port 5432 --user albatross --database albatross_demo --output demo-fixtures
```

## 데모 DB 중지, 재시작, 백업

```shell
docker stop albatross-db-demo
docker start albatross-db-demo
docker logs --tail 100 albatross-db-demo
```

데모 DB를 덤프 파일로 보관하고 새 DB에 복원하는 예시입니다.

```shell
docker exec albatross-db-demo pg_dump -U albatross -d albatross_demo -Fc -f /tmp/albatross_demo.dump
docker cp albatross-db-demo:/tmp/albatross_demo.dump ./albatross_demo.dump
docker exec albatross-db-demo pg_restore --list /tmp/albatross_demo.dump
docker exec albatross-db-demo createdb -U albatross albatross_demo_restore
docker exec albatross-db-demo pg_restore --exit-on-error -U albatross -d albatross_demo_restore /tmp/albatross_demo.dump
```

복원한 데모 문서를 사용하려면 내보내기에 `--database albatross_demo_restore`를 지정합니다.
