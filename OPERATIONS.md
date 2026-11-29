# Albatross 관리 서버

VMware의 Linux MGMT에서 Nginx 관리 화면, FastAPI, CCE 워커, 관리 PostgreSQL, Prometheus와 Grafana를 Docker Compose로 실행합니다. 관리 HTTP 포트만 호스트에 공개합니다. PostgreSQL 보고서, Prometheus 시계열, Grafana 설정은 각각 볼륨에 보존합니다.

새 팀원 VM에서 조직 이미지를 받아 운영하려면 [VMware 초기 설정과 GHCR 배포](TEAM-VMWARE.md)를 따릅니다.

## 배포 버전 호환성

여러 AWS 스택과 사고 타임라인을 사용하려면 스택 선택·사고 화면이 들어 있는 FE, `app.stacks`·`app.incidents`·`app.terraform_runs`가 들어 있는 FastAPI, 그리고 해당 앱과 호환되는 `mgmt-db` 리비전을 함께 준비합니다. GHCR로 배포할 때는 이 조합에 해당하는 승인된 FE·FastAPI 태그 또는 다이제스트를 `.env.images`에 설정합니다. 운영 DB에는 `00_audit_schema.sql`과 `01_incident_schema.sql`이 필요합니다. 새 dev 데모에는 `01_incident_schema.sql`, `10_demo_schema.sql`, `11_demo_seed.sql`, `13_demo_incidents.sql`, `14_demo_web16.sql`이 필요합니다.

FE, FastAPI, `mgmt-db`의 호환 태그는 모두 `v0.1.0-rc.1`입니다. [팀원 설치 절차](TEAM-VMWARE.md)에 나오는 DB 태그와 [고정 이미지 참조](images.env.example)를 함께 사용합니다. 기존 단일 환경은 `MGMT_STACKS_FILE`을 비워 두고 `AWS_REGION`, `MGMT_AWS_PROJECT`와 호스트 인벤토리 설정을 사용할 수 있습니다.

## 데모 실행

`mgmt-docker`, `mgmt-fastapi`, `mgmt-fe`, [mgmt-db](https://github.com/Albatross-1/mgmt-db)를 같은 상위 디렉터리에 둡니다. `mgmt-db`의 위치가 다르면 `MGMT_DB_SQL_DIR`에 해당 체크아웃의 `sql` 디렉터리를 지정합니다.

```sh
sh init.sh
MGMT_ENV=dev docker compose up -d --build --wait
```

기본 주소는 `http://127.0.0.1:8080`입니다. PostgreSQL이 준비되면 `schema` 서비스가 호환 `mgmt-db` 체크아웃의 데모 시드를 적용합니다. **장애 타임라인**에서 시드 사고를 열고 **사고 보고서 보기**로 이동할 수 있습니다. 타임라인과 보고서는 FastAPI의 `/api/incidents`에서 조회합니다.

데모는 `demo-database` 볼륨을 사용합니다. 시드가 재실행되면 누락된 문서를 추가하고 이미 저장된 문서를 보존합니다. 현재 시드 상태는 `MGMT_ENV=dev docker compose logs schema`에서 확인합니다.

## 운영 시작

`mgmt-docker`, `mgmt-fastapi`, `mgmt-fe`, `mgmt-ansible`, `mgmt-db`를 같은 상위 디렉터리에 둡니다. 운영의 `schema` 서비스는 CCE 저장소를 초기화하고 `mgmt-db/sql`에서 `00_audit_schema.sql`, `01_incident_schema.sql` 등 운영 SQL을 순서대로 적용합니다.

```sh
sh init.sh
MGMT_ENV=prod docker compose up -d --build --wait
```

`init.sh`는 비어 있는 등록 파일과 로컬 암호를 처음 한 번 생성합니다. `.env`의 `MGMT_UID`와 `MGMT_GID`는 Linux MGMT에서 인벤토리와 Git 체크아웃을 읽는 계정의 숫자 ID에 맞춥니다. 네트워크로 연결할 때는 `MGMT_HTTP_BIND`를 관리망 IP로 지정하고 `MGMT_HTTP_ORIGIN`에 관리자가 실제로 접속하는 주소를 지정합니다. 초기값은 로컬 접속용입니다.

기존 서버를 재현할 때는 `docker compose ls`로 기존 프로젝트 이름을 확인하고 `.env`의 `COMPOSE_PROJECT_NAME`에 넣습니다. `albatross-mgmt` 프로젝트는 같은 이름으로 실행해야 기존 DB·Prometheus·Grafana 볼륨에 연결됩니다. 호스트 포트를 바꿀 때는 `MGMT_HTTP_PORT`와 `MGMT_HTTP_ORIGIN`을 함께 맞춥니다.

`docker compose config -q`로 선언을 검증하고, 기동 후 `docker compose ps --all`에서 `schema`와 `monitoring-config`가 코드 0으로 종료했는지 확인합니다. 관리 주소의 `/`, `/api/health`, `/grafana/api/health`를 확인하면 게이트웨이의 각 프록시 경로까지 검사할 수 있습니다.

관리 화면은 `MGMT_HTTP_ORIGIN`에서 시작합니다. Grafana는 같은 주소의 `/grafana/`에 있으며 초기 관리 계정 `admin`의 암호는 `ops/secrets/grafana_password`에서 확인합니다. 운영 모드는 `database` 볼륨의 CCE 결과와 실제 AWS 인벤토리, Prometheus 지표를 사용합니다.

## 인벤토리와 권한

- `.env`에 Terraform의 `AWS_REGION`과 `MGMT_AWS_PROJECT`를 설정합니다. MGMT용 AWS 프로필의 `config`, `credentials` 파일은 `ops/aws/`에 둡니다. AWS 조회 권한은 관리 API README에 있고, Prometheus에도 `ec2:DescribeInstances` 권한이 필요합니다.
- Terraform의 `audit_nodes` JSON을 `ops/inventory/audit-aws.json`에 둡니다. VMware 노드는 같은 형식으로 `vmware.json`에 등록합니다. 두 인벤토리의 노드 ID는 고유해야 합니다.
- `ops/inventory/ssh-known-hosts`에는 검증한 SSH 호스트 키를 노드 ID 별칭으로 등록합니다. 점검용 개인키는 `ops/ssh/node_key`에 둡니다.
- `MGMT_AUDIT_REPO_DIR`은 승인된 점검 레포의 실제 체크아웃입니다. `MGMT_AUDIT_REVISION`은 읽을 Git 커밋의 전체 SHA입니다. SSH 원격에서 가져올 때는 전용 Git 읽기 키 `ops/git/deploy_key`와 검증한 `ops/git/known_hosts`를 사용합니다.
- 호스트에서 Ansible을 실행할 때는 `ALBATROSS_PROGRESS_DIR`에 Compose와 공유하는 `ops/inventory/ansible-progress`의 절대 경로를 지정합니다. API는 해당 디렉터리를 읽고, 복구 서비스는 같은 위치에 진행 기록을 씁니다.

`MGMT_OPS_DIR`을 별도 위치로 지정할 때는 `MGMT_OPS_DIR=/path/to/ops sh init.sh`로 준비하고 `.env`에도 같은 경로를 설정합니다. DB·Grafana 암호, AWS 인증, SSH 키, Vault와 인벤토리는 실행 환경에서 관리합니다.

### 여러 AWS 스택 등록

1. [스택 예시](stacks.example.json)를 `ops/inventory/stacks.json`으로 복사하고 `stack_id`, `project`와 `region`을 실제 환경에 맞춥니다. `project`는 Terraform의 `Project` 태그와 일치해야 합니다. 스택 ID와 프로젝트는 각각 고유해야 하며, `default_stack_id`가 가리키는 스택에 공용 VMware 인벤토리가 표시됩니다.
2. Terraform 상태별로 생성한 `audit-aws.json`을 예시의 스택별 하위 디렉터리에 둡니다. 등록 파일에 상대 경로로 적은 CCE 인벤토리와 복구 상태는 `stacks.json`이 있는 디렉터리를 기준으로 찾습니다. CCE 워커는 공용 `ops/inventory/ssh-known-hosts`를 읽으므로 파일에 점검하는 모든 노드의 검증된 호스트 키를 등록합니다.
3. `.env`에 `MGMT_STACKS_FILE=/etc/albatross/stacks.json`을 설정합니다. `GET /api/stacks`를 지원하는 FastAPI 버전이 필요합니다. API와 워커가 등록 파일·인벤토리를 읽고, Prometheus는 같은 등록 파일의 스택별 리전과 프로젝트 태그를 수집 대상으로 사용합니다. AWS 프로필은 모든 등록 리전에서 필요한 조회 권한을 가져야 합니다. 기존 VPC·서브넷·인스턴스·라우팅 조회에 더해 `ec2:DescribeInternetGateways`와 `ec2:DescribeNatGateways`가 필요합니다.
4. 유효한 등록 파일로 스택을 시작한 뒤 `/api/stacks`에서 등록과 기본값을 확인하고 Prometheus의 대상에서 스택별 `telegraf-ec2-<stack_id>` 작업을 확인합니다. 등록 설정이 없는 기존 설치는 `AWS_REGION`과 `MGMT_AWS_PROJECT`를 계속 사용합니다.

스택별 선택 설정은 다음과 같습니다.

- `expected_topology_file`에 Terraform의 기대 구성 JSON 경로를 지정할 수 있습니다. 예시의 `rocky/expected-topology.json`은 호스트의 `ops/inventory/rocky/expected-topology.json`에 해당하며, API는 기존 읽기 전용 마운트의 `/etc/albatross/rocky/expected-topology.json`에서 읽습니다. 파일의 `stack_id`는 등록한 스택과 같아야 합니다. 설정을 생략하거나 파일이 아직 생성되지 않으면 `/api/stacks/<stack_id>/expected-topology`는 `null`을 반환합니다.
- `network_interface_pattern`은 네트워크 수신·송신 지표를 집계할 때 Prometheus의 `interface` 라벨에 적용하는 정규식입니다. 생략하면 `eth.*|en.*`를 사용합니다. 다른 이름의 인터페이스를 수집하는 스택은 해당 라벨 값에 맞춰 지정합니다.

등록한 스택에 복구 감시를 연결하려면 해당 스택의 하위 디렉터리에 `database-recovery.json`, `deployment.json`과 검증한 `ssh-known-hosts`를 둡니다. `MGMT_RECOVERY_INVENTORY_DIR=/etc/albatross/<stack_id>`를 지정하면 선택 서비스 `db-recovery`는 그곳에 상태를 기록합니다. `recovery_status_file`은 그 디렉터리의 `database-recovery-status.json`을 가리켜야 합니다. 기존 복구 명령의 Vault·SSH 개인키·AWS 프로필은 해당 대상에 맞는 값을 사용합니다. 등록만으로 복구 감시가 시작되지는 않습니다.

운영 관리 VM은 인벤토리를 `class-amazon`, `class-ubuntu`에 자동으로 씁니다. 복구 EC2를 등록한 스택에서 `db-recovery`를 시작할 때 `MGMT_RECOVERY_INVENTORY_DIR=/etc/albatross/class-<stack_id>`와 Compose 파일 `/etc/albatross/db-recovery-<stack_id>.yaml`을 추가합니다. 이 파일은 해당 스택의 Vault를 선택합니다.

## Terraform에서 배포로 연결

MGMT에서 먼저 Terraform과 같은 AWS 프로필·리전·프로젝트를 설정하고 관리 화면을 실행합니다. 프로젝트 VPC 생성 전에는 운영 화면에 **Terraform 인프라 생성 대기**가 표시됩니다. **배포 관측**을 켜면 5초 간격으로 AWS를 조회하며 VPC, 서브넷, EC2와 서비스 상태가 관측된 시각을 표시합니다. Terraform 계획을 적용한 뒤 Linux MGMT의 `mgmt-docker`에서 운영 설정을 가져옵니다.

```sh
python3.12 sync-terraform.py --enroll-ssh
docker compose --env-file .env --env-file ops/inventory/terraform.env up -d --wait
```

동기화 명령이 현재 Terraform 상태에서 Compose 변수, Ansible 인벤토리, AWS CCE 등록 파일과 DB 복구 변수를 생성합니다. 생성 위치는 `ops/inventory/`입니다. `MGMT_OPS_DIR`을 다르게 지정했다면 `--ops-dir`과 Compose의 두 번째 `--env-file` 경로를 같은 디렉터리에 맞춥니다. HTTPS ALB의 응답 확인에는 `.env`의 `MGMT_ALB_PROBE_ORIGIN`에 ACM 인증서와 일치하는 서비스 URL을 넣습니다. HTTP 실습 ALB는 Terraform의 DNS 이름을 사용합니다.

동기화 명령은 호스트 AWS CLI에도 `ops/aws/config`와 `ops/aws/credentials`를 사용합니다. 기존 AWS 파일 경로 환경변수가 있으면 그 값을 우선합니다. 이름 있는 프로필을 사용하면 `.env`의 `AWS_PROFILE`과 같은 값을 `--aws-profile`로 지정합니다. 각 AZ에 Web과 API 배포 대상이 한 대 이상 있어야 하며, S3 복구 대상까지 설정했다면 해당 노드에도 `ssh_user`를 지정합니다.

`--enroll-ssh`는 같은 AWS CLI v2 프로파일로 EC2 ID, VPC, 프라이빗 IP와 프로젝트·역할 태그를 확인합니다. 새 인스턴스의 부팅 콘솔에서 공개 호스트 키와 SHA-256 지문을 맞춰 본 뒤, 실제 EC2 ID 별칭으로 `ops/inventory/ssh-known-hosts`에 추가합니다. 관리 프로파일에는 `ec2:DescribeInstances`와 `ec2:GetConsoleOutput` 읽기 권한이 필요합니다. [AWS의 호스트 지문 확인 절차](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/connection-prereqs-general.html)

SSM 배포 워커는 AWS에서 검증한 EC2의 공개 호스트 키를 읽습니다. 수동 인벤토리에서는 신뢰할 수 있는 경로로 확인한 호스트 키를 같은 파일에 EC2 ID 별칭으로 등록합니다. 관리 VM의 `albatross-ssm-paths` 서비스는 등록된 EC2의 SSH와 Telegraf 포트를 SSM으로 전달합니다. Prometheus, 로그 수집기와 DB 복구는 기존 인벤토리의 사설 IP를 사용하며 SSH 연결은 등록한 키를 검증합니다. 관리 VM에서 [SSM 경로 설치 플레이북](https://github.com/Albatross-1/mgmt-ansible-private/blob/main/management/configure-ssm-paths.yml)을 실행합니다.

### Terraform 실행 기록

Terraform 이력을 지원하는 API 이미지에서는 운영의 `schema` 서비스가 관리 PostgreSQL에 이력 테이블을 초기화합니다. 실제 실행에서 생성한 정규화된 스냅샷을 `ops/inventory/terraform-run.json`에 놓고 다음 명령으로 적재합니다. GHCR 배포에서는 같은 `exec` 인자를 `sh scripts/team-compose.sh`에 전달합니다.

```sh
docker compose exec -T api python -m app.terraform_runs record /etc/albatross/terraform-run.json
```

적재한 기록은 `/api/stacks/<stack_id>/terraform/runs`에서 볼 수 있습니다. 기록은 운영 DB 볼륨에 저장되며 입력 스냅샷에는 실행 상태와 확인된 단계만 담습니다. 명령 원문, Terraform 상태 파일, 키와 토큰은 적재하지 않습니다.

## 지표와 장애

### PostgreSQL 복구 감시

Terraform의 `database-recovery.json`을 동기화하고 복구 AZ의 EC2를 등록합니다. 애플리케이션 배포와 S3 백업이 끝나면 사용한 Ansible Vault를 `ops/recovery/workloads.vault.yml`, 대응하는 암호 파일을 `ops/recovery/vault-password`에 둡니다. 두 파일은 MGMT 실행 계정이 읽을 수 있게 준비합니다. 복구 대상은 등록한 SSH 호스트 키를 확인한 뒤 SSM을 통해 연결합니다.

```sh
docker compose --env-file .env --env-file ops/inventory/terraform.env \
  up -d --build db-recovery
docker compose --env-file .env --env-file ops/inventory/terraform.env logs -f db-recovery
```

`db-recovery`는 별도로 시작하는 Compose 서비스입니다. Terraform에 복구 EC2가 한 대 등록된 구성을 사용합니다. Vault를 확인한 뒤 운영 DB EC2를 5초 간격으로 확인하고, 중지·종료가 확인되면 검증된 백업을 복원합니다. 복구 확인이 끝나면 사설 DNS를 전환하고 작업을 종료합니다. 운영 화면 **PostgreSQL 복구**에서 감시 상태, 복원, DNS, FastAPI의 실제 DB 조회를 확인할 수 있습니다. [복구에 필요한 AWS 권한](../mgmt-fastapi/README.md#복구-노드로-사설-dns-전환)

`.env`의 `MGMT_DR_RTO_SECONDS`와 `MGMT_DR_RPO_SECONDS`에 팀이 정한 목표를 초 단위로 입력합니다. 목표는 사고가 생성될 때 기록됩니다. 값이 비어 있으면 화면에 목표 미설정이 표시됩니다. 장애 감지, 복원 확인, 사설 DNS 전환과 앱 정상화 이벤트는 운영 `database` 볼륨에 저장됩니다.

앱 정상화 확인에는 `MGMT_ALB_PROBE_NAME`, `MGMT_ALB_PROBE_ORIGIN`과 DB readiness 경로가 포함된 `MGMT_ALB_PROBE_PATHS`를 설정합니다. 관리 API는 DNS 전환 이후부터 자체적으로 ALB를 확인하고 예시 FastAPI의 복구 DB SQL 조회 성공을 기록합니다. **장애 타임라인**에서 진행 상태와 목표 대비 결과를 확인합니다.

감시를 먼저 멈추거나 호스트에서 별도 복구 명령을 실행해야 할 때는 `docker compose stop db-recovery`를 사용합니다. 감시와 수동 복구 명령은 같은 인벤토리에서 하나씩 실행됩니다.

작업 노드에는 Ansible의 `deploy-observability.yml`로 Telegraf를 설치합니다. AWS 수집기는 `Project` 태그와 실제 EC2 ID로 탐색합니다. VMware 수집기는 관리 API에 등록된 주소를 주기적으로 읽습니다. 수집 대상 주소의 TCP 9273이 MGMT에서 도달 가능해야 합니다.

Prometheus는 Telegraf 지표와 상태를 5초 간격으로 수집합니다. 관리 화면에는 서비스 헬스체크와 수집기 연결 상태가 표시됩니다. Prometheus는 실패 판정이 10초간 지속될 때 `AlbatrossServiceDown` 규칙을 발화합니다. Grafana의 Prometheus 데이터 소스에서 지표와 규칙을 조회할 수 있습니다.

`monitoring/metrics-display.json`에서 수집 지표의 표시 이름, 단위와 기본 차트 위치를 지정할 수 있습니다. `match`에 적은 라벨에 일치하는 시계열에만 적용됩니다. 다른 지표도 화면의 차트 선택기와 원본 표에서 볼 수 있습니다.

리전·프로젝트 설정을 바꾸면 사용하는 Compose 환경 파일과 함께 관리 서버를 다시 올려 수집 구성을 갱신합니다.

```sh
docker compose up -d --build --force-recreate --wait
```
