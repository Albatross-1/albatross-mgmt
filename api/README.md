# Albatross 관리 API

Albatross 관리 화면에 AWS 리소스, Prometheus 지표, Ansible 배포·점검과 장애 복구 기록을 제공하는 FastAPI 서버입니다.

| 작업 | 관련 코드와 문서 |
| --- | --- |
| API 실행과 연결 확인 | [API만 실행하기](#api만-실행하기) · [요청 경로](app/main.py) |
| 계획을 검토하고 인프라 구성 | [Terraform](app/terraform/) · [일반 Terraform 스택](#일반-terraform-스택) |
| 점검·조치·재점검 | [CCE 워커](app/audit_worker.py) · [실행 버전과 측정 방법](#cce-실행-버전) |
| 장애와 복구 이력 조회 | [장애 관측](#장애-관측-api) · [복구 정책](#서비스-복구-api) |

관리 화면도 함께 실행하려면 [팀 설치 가이드](../docs/operations/team-install.md)를 따릅니다. API만 확인하려면 아래 명령으로 시작합니다.

## API만 실행하기

Git과 Python 3.12 이상, `uv`를 준비하세요. 비공개 저장소를 내려받으려면 본인 GitHub 계정에 읽기 권한이 있어야 합니다. Linux나 WSL 터미널에서 실행하세요. 이미 `.env`가 있다면 복사 명령은 건너뛰세요.

```bash
cd api
uv sync --locked
cp .env.example .env
uv run --env-file .env uvicorn app.main:app --host 127.0.0.1 --port 8001
```

다른 터미널에서 API가 응답하는지 확인합니다.

```bash
curl -fsS http://127.0.0.1:8001/api/health
```

`{"status":"ok","environment":"dev"}`가 나오면 API가 실행 중입니다. 데모 데이터까지 보려면 관리 PostgreSQL에 데모 SQL을 적용하세요. [데모 DB 설정](../docs/operations/api.md#데모)

## 어느 계정이 필요한가요?

| 인증 | 사용처 |
| --- | --- |
| 운영 콘솔 로그인 | VMware의 관리 화면에 로그인할 때 씁니다. SSH 포워딩을 연결한 PC에서는 [운영 화면](http://127.0.0.1:8080)을 엽니다. |
| AWS 프로필 | 운영 API는 관리 서버의 AWS 프로필이나 IAM 역할로 AWS 리소스를 조회합니다. |
| GitHub 인증 | 본인 계정으로 비공개 소스를 내려받거나 GHCR 이미지를 받을 때 각각 저장소 또는 패키지 읽기 권한이 필요합니다. |

`dev` API 기동과 헬스체크에는 AWS 프로필과 운영 콘솔 계정은 필요하지 않습니다. 토큰, 비밀번호, 실제 `.env` 파일을 Git에 올리지 마세요.

## 개인 VM의 비밀번호 초기화

팀 Compose의 `app.console_server`가 관리 API와 [로컬 비밀번호 초기화](../docs/operations/api.md#개인-vm-비밀번호-복구)를 한 프로세스에서 처리합니다. 개인 VM에서만 `gateway`가 두 초기화 요청을 전용 Unix 소켓으로 보냅니다. 일반 API 포트로는 초기화할 수 없습니다.

## 실행이 막히면

- 헬스체크가 응답하지 않으면 Uvicorn이 실행 중인지 확인합니다. `8001` 포트가 사용 중이라면 먼저 어떤 프로세스가 포트를 쓰는지 확인하세요.
- 헬스체크가 `503`이면 `.env`의 `MGMT_ENV=dev` 설정을 확인하세요. 운영 API가 `401`이면 관리 화면에서 먼저 로그인하세요.
- 헬스체크는 정상인데 데모 데이터가 없으면 `MGMT_DB_DSN`에 설정된 PostgreSQL에 데모 SQL을 적용했는지 확인하세요. [데모 DB 설정](../docs/operations/api.md#데모)

운영 설정과 점검·복구 명령은 [운영 가이드](../docs/operations/api.md)에 있습니다. 모의 장애는 운영 현황에서 고른 한 대에만 실행합니다. 중지 후에는 systemd, Patroni 또는 모니터링 서버의 복구 과정을 관측하고 기록합니다. API는 서비스 중지와 서버 중지의 준비 상태를 따로 확인하고, 시작 직전에 선택한 EC2와 복구 설정을 다시 대조합니다. Web·FastAPI·PostgreSQL 시연에 필요한 SSM 문서와 FIS 템플릿은 [실습 가이드](../docs/operations/failover-demo.md)를 참고하세요. API 계약은 [요구사항 문서](../docs/development/api-requirements.md)에 있습니다.

## 코드를 찾을 때

요청 경로는 `app/main.py`에 등록합니다. Terraform 실행 기록은 `app/terraform/controller.py`에서 요청을 받고 `repository.py`에서 PostgreSQL을 조회합니다. 계획 검증은 `plans.py`, 적용은 `apply.py`, 삭제는 `destroy.py`에서 처리합니다. 실행 잠금과 프로세스 관리는 `app/terraform_execution.py`에서 맡습니다.

CCE 스크립트와 점검 대상은 각각 `app/audit/catalog.py`와 `targets.py`에서 확인하세요. 모의 장애의 AWS 요청은 `app/failover/provider.py`, 중지와 복구 판정은 `evidence.py`에 있습니다. 복구 정책과 접수 조건은 `app/recovery/service.py`에서 확인할 수 있습니다.

구버전 관리 VM도 업데이트할 때 호스트 워커에 `app/ansible_workflow.py`를 복사합니다. 이 파일은 단독으로 불러올 수 있어야 하므로 배포와 복구 이력은 파일 안에서 클래스로 나눕니다.

## CCE 실행 버전

팀 설정에서 `POST /api/audit/catalog/sync`에 `{}`를 보내면 세 저장소의 `main`을 읽습니다. 새 점검은 `POST /api/audit/runs`에 목록에서 받은 `revision`을 함께 보냅니다. 그사이 다른 화면에서 버전을 바꾸면 API는 `409`를 반환합니다.

대기 중인 점검, 조치, 재점검은 DB에 저장한 실행 버전을 씁니다. API와 워커는 같은 Git 저장소를 읽어야 합니다. `refs/albatross/audit-revisions/`는 통합 실행본을, `refs/albatross/audit-repository/`는 저장소별 원본 커밋을 보관합니다. [CCE 동기화와 재점검](../docs/operations/cce-audit.md#팀-cce-저장소-동기화)

### CCE 조치 대기와 재점검

워커 한 개가 서로 다른 서버를 최대 세 대까지 처리합니다. 대기 중인 조치를 먼저 꺼내고 조치 후 재점검, 일반 점검 순으로 처리합니다. 이미 시작한 작업은 끝까지 진행합니다. 같은 서버의 조치와 재점검이 끝나기 전에는 다른 점검이나 조치를 접수하지 않습니다.

새 점검에서 만든 계획은 적용 직전에 같은 플레이북으로 다시 확인합니다. 이전 보고서가 고정한 플레이북에 이 기능이 없으면 기존처럼 두 번 실행합니다. 조치에 쓴 커밋은 그대로 유지합니다. 재점검 항목은 [관련 항목 목록](app/audit_runner.py)의 설정을 따릅니다. 예를 들어 U-02를 조치하면 같은 인증 설정을 쓰는 U-03도 확인합니다. 다른 항목의 판정과 점검 시각은 유지합니다.

#### 소요 시간 비교

설치된 VM의 저장소 루트에서 `MGMT_DOCKER_SUDO=1 bash api/tests/benchmark_cce_fix.sh`를 실행하세요. Docker에 직접 접근할 수 있다면 앞의 환경변수는 생략합니다. 기본값은 체크아웃한 코드입니다. `CCE_BENCH_BUNDLED=1`을 추가하면 실행 중인 워커 이미지에 포함된 코드와 플레이북을 확인합니다. `CCE_BENCH_DRIFT=1`은 승인 직후 계획이 바뀌었을 때 적용이 차단되는지 검사합니다.

전용 임시 DB와 네트워크가 격리된 컨테이너에서 테스트 파일만 변경합니다. 미리보기부터 보고서 저장까지 걸린 시간은 `end_to_end`, 세 서버의 대기 시간은 `queue_wait`입니다. 실제 SSH·SSM 연결 시간과 사용자가 승인하기까지 기다린 시간은 포함하지 않습니다.

## 스택과 인프라 관리

운영 현황에서 표시 이름과 리전으로 스택을 만듭니다. 새 스택에는 첫 Terraform 계획을 승인할 때 폴더를 연결합니다. 카드의 연필을 누르면 표시 이름을 바꾸거나 이전에 등록한 관측 전용 VPC에 호환 구성을 연결할 수 있습니다. 등록 정보와 state 저장 위치는 [팀 설치 가이드](../docs/operations/team-install.md#4-같은-웹에서-aws-인프라-구성)를 참고하세요.

웹에서 인프라를 삭제하면 등록된 DB 백업 S3와 백업 버전은 보존합니다. 보존 버킷은 정리한 인프라의 VPC 구성도에서 빠지고, 삭제 실행 이력에는 백업 보존이 기록됩니다.

웹에서 DB 백업을 켠 Albatross 스택은 `albatross-stack.json`의 `persistent` 값으로 [공통 백업 구성](../terraform/README.md#db-백업의-보존-기간)을 고릅니다. API는 `MGMT_TERRAFORM_CONFIGURATIONS_DIR` 아래의 `persistent/database-backup/`에서 `main.tf`와 `.terraform.lock.hcl`을 읽어 각 스택의 실행 폴더에 복사합니다. 승인한 계획에서 백업을 먼저 적용하고 출력한 버킷 이름을 인프라에 넘깁니다. 구버전의 단일 state에 등록된 버킷은 그대로 두세요. 인프라 삭제 후 보존 버킷을 재사용하거나 스택을 삭제할 때 Terraform이 전용 state로 가져옵니다.

**스택 삭제**는 `app/stack_removal.py`에서 처리합니다. 미사용 스택이나 인프라 삭제를 확인한 스택만 대상으로 합니다. 백업이 있으면 계정, 리전, 태그, 다른 스택의 참조, 객체 버전과 삭제 마커를 검사합니다. 확인한 계획으로 Terraform이 버킷을 삭제하고 AWS에서 삭제가 확인되면 등록과 전용 state, 저장된 계획을 정리합니다. 작업 이력, 원본 폴더와 복구 키는 남습니다. 일반 Terraform에서 선언한 S3는 해당 구성의 인프라 state를 따릅니다.

V2 Amazon·Ubuntu에서 같은 스택을 다시 구성하면 Plan이 삭제 이력에 기록된 DB 백업 버킷을 확인합니다. 현재 AWS 계정과 스택 리전에 버킷이 있으면 재사용합니다. 조회 권한이나 리전을 확인해야 할 때는 실행 콘솔에서 사유를 볼 수 있습니다.

V2 모니터링 서버를 새로 만들 때 승인한 계획에 `telegram_sync`가 표시되면 관리 API가 [VM의 Telegram 설정](../docs/operations/team-install.md#telegram-알림-설정)을 먼저 SSM에 저장합니다. Terraform에는 SSM 경로만 전달합니다.

Terraform 통합 테스트는 Linux에서 PATH에 Terraform이 있으면 임시 디렉터리에서 호스트 실행기를 시작합니다. PostgreSQL이 필요한 테스트를 함께 실행하려면 운영과 분리된 DB의 DSN을 `ALBATROSS_TERRAFORM_TEST_DSN`으로 지정하세요.

## 일반 Terraform 스택

새 스택(`pending`)에서 `POST /api/stacks/{stack_id}/terraform/source`에 `{"configuration_id":"my-lab"}`을 보내면 공용 Terraform 경로에 `my-lab/main.tf`를 만들고 `201`과 목록 항목(`id`, `label`)을 돌려줍니다. 이미 같은 이름의 파일이나 폴더가 있거나 스택에 구성을 연결했다면 `409`를 반환합니다. 폴더를 만들어도 스택의 state나 연결은 바뀌지 않습니다.

`GET /api/stacks/{stack_id}/terraform/source?configuration_id=...`는 선택한 구성의 `directories`와 `files`를 돌려줍니다. 같은 경로의 `PUT`에 `configuration_id`, `path`, `content`, `create`를 보내면 원본을 저장합니다. 빈 폴더를 만들 때만 `kind`를 `directory`, `create`를 `true`, `content`를 빈 문자열로 보내세요. 상위 폴더는 미리 만들어야 합니다. 첫 Plan 전에도 해당 스택에서 고를 수 있는 구성을 편집할 수 있습니다. 저장만으로 스택에 폴더를 연결하거나 Terraform을 실행하지 않습니다.

새 화면은 `POST /api/stacks`에 `display_name`과 `region`만 보냅니다. 서버는 스택 ID와 빈 state를 만들고 `vpc_mode`를 `pending`으로 저장합니다. **인프라 구성**을 열면 `GET /api/stacks/{stack_id}/terraform/configurations`에서 선택 가능한 폴더를 읽습니다. 계획을 다시 만들면 이전 계획은 만료됩니다. 첫 계획을 승인할 때 폴더를 연결하고 같은 state를 사용합니다.

`GET /api/stacks/templates`는 `terraform/` 바로 아래에서 루트 모듈을 찾습니다. 별도 설정 파일이 없는 폴더는 `vpc_modes: ["terraform"]`으로 반환합니다. 기존 클라이언트에서 `POST /api/stacks`에 `vpc_mode: "terraform"`, `configuration_id`, `display_name`, `region`을 보내면 해당 폴더만 사용하는 스택과 빈 state를 만듭니다.

일반 스택은 Terraform이 공급자, 모듈, 프로비저너를 검증합니다. 로컬 파일의 확장자에 제한이 없으므로 Python이나 JavaScript로 Lambda 코드를 생성할 수 있습니다. `local-exec`는 관리 VM의 실행기 계정으로 동작합니다. 일반 스택도 기존 `configuration-plans`와 `confirm`을 사용합니다. 승인할 때 Plan 만료와 state 변경 여부를 다시 확인합니다. `destroy`는 저장된 적용본을 사용합니다. [입력 파일과 실행 범위](../terraform/README.md#일반-terraform-폴더-실행)를 확인하세요.

`local-exec`에서 `ansible-playbook`을 실행하면 **인프라 콘솔 로그**에 `PLAY`, `TASK`, 서버별 결과와 `PLAY RECAP`이 나옵니다. 실행 명령과 인자는 표시하지 않습니다. API는 저장 전에 비밀번호·토큰·개인키 등 식별 가능한 민감값을 가립니다. 이름표 없이 비밀값을 출력하는 작업에는 `no_log: true`를 설정하세요. Plan 단계에서는 플레이북을 실행하지 않습니다.

## 운영 현황과 관측 API

`GET /api/stacks/{stack_id}/expected-topology`의 `nginx_access`에는 스택의 EC2 ID별 HTTPS 주소가 들어갑니다. 공개 ALB를 쓰면 DNS 별칭과 인증서가 연결된 443 리스너, Web 대상 그룹과 EC2 등록을 대조합니다. 일반 스택에서 [서버별 주소](../terraform/README.md#nginx-접속-버튼)를 지정할 때는 `nginx_https_urls` 출력을 씁니다. API가 이 주소로 직접 요청을 보내지는 않습니다.

`GET /api/stacks/{stack_id}/ansible/deployments?latest_only=true`는 서비스 상태와 최근 실행 한 건을 반환합니다. `previous_count`는 펼쳐 볼 수 있는 이전 실행 건수입니다. 전체 이력이 필요하면 `latest_only`를 빼세요. 최근 실행을 포함해 최대 20건을 받습니다.

운영 현황에서 ALB를 선택하면 그룹별 분산 방식을 조회합니다. 선택한 ALB가 스택의 VPC에 있는지 확인한 뒤 대상 그룹의 속성을 최대 60초간 보관합니다. 속성 조회 권한이 없어도 대상 상태는 계속 확인할 수 있습니다.

DB 백업 주기는 같은 VPC에 등록된 DB의 타이머 기록을 우선합니다. 기록이 없으면 [서비스 가동 플레이북](../ansible/deployment/backup-db.yml)에서 백업 타이머의 서울 시간 기준 일정을 읽습니다. 관측 기록이 없을 때는 다음 실행 시각을 추정하지 않습니다.

운영 현황의 지표와 로그 조회는 `app/observations/`에서 처리합니다. 단일 Prometheus와 기존 ALB 설정은 `app/compatibility/standalone.py`에서 읽습니다. `app/core/origin.py`는 관리 화면 주소를 확인하고, `app/deployments/context.py`는 Ansible 워커가 갱신한 스택별 배포 대상을 읽습니다.

운영 현황의 인벤토리, 서비스 상태, 서버 지표와 Loki 로그는 선택한 VPC의 EC2 확인 결과를 최대 4초 동안 함께 씁니다. AZ별 모니터링 연결과 노드 일치는 각 조회에서 확인합니다. 상세 차트는 `GET /api/metrics/nodes/{node_id}?view=overview`로 요약 시계열을 읽습니다. 기존 요청에서 `view`를 생략하면 전체 시계열을 반환합니다.

운영 현황은 `GET /api/stacks/{stack_id}/request-activity`로 최근 5분 동안 각 서버에 들어온 요청을 확인합니다. Web은 페이지 요청, FastAPI는 로그인·회원 가입과 Items 요청을 셉니다. 헬스체크와 정적 파일은 제외합니다. 화면이 자동으로 다시 보낸 요청도 한 건으로 셉니다.

노드 로그 조회에서 `include_health=false`를 지정하면 Loki가 정상 헬스체크를 먼저 걸러낸 뒤 최근 30분 중 최대 200줄을 반환합니다. 실패한 헬스체크는 남습니다. 이 옵션을 생략하면 기존처럼 전체 로그에서 최근 200줄을 읽습니다.

Patroni 노드는 같은 응답의 `database`에 최근 45초 안에 확인한 역할과 WAL 수신·적용 위치를 담습니다. 표본이 오래됐거나 서버가 멈췄다면 현재 역할을 비워 둡니다. `include_health=false`로 요청하면 평상시 역할을 반복하는 문장을 숨깁니다. 상태 표본이나 숨길 문구가 최근 200줄에 포함돼 한도가 찼다면 같은 시간 범위에서 해당 문구를 먼저 제외하고 본문을 다시 읽습니다. 쿼리는 DB 서버에서 입력값을 가린 다음 Loki로 보냅니다. 수집기 테스트에 필요한 `pglast`는 개발 의존성에 포함돼 있습니다.

### 서버 지표와 Loki 로그의 주기

`GET /api/inventory/aws`는 선택한 스택의 `monitoring_intervals`를 함께 반환합니다. `collection`은 Telegraf의 수집 주기, `loki_flush`는 Loki 전송 주기, `prometheus_scrape`는 Prometheus가 Telegraf를 읽는 주기입니다. 마지막 Apply가 남긴 설정 사본을 읽으므로 편집하거나 Plan만 만든 값은 표시되지 않습니다. EC2 안에서 직접 바꾼 값은 이 사본에 반영되지 않습니다.

## AWS 인증과 장애 판정

팀 웹 로그인 프로필 `albatross-team`에서 설치 기본값인 AWS CLI를 쓰면, API가 만료 4분 전부터 임시 자격 증명 갱신을 시도합니다. 만료까지 90초가 남으면 갱신이 끝날 때까지 요청을 기다립니다. 다른 프로필과 직접 지정한 인증 도구에는 SDK 기본 설정을 적용합니다. 다시 로그인하면 새 세션으로 조회합니다.

DB를 선택하면 `workloads.db.primary`에 Writer의 `/primary` 상태 검사를 통과한 한 대가 표시됩니다. 현재 리더가 불분명하면 이 값은 비어 있습니다. 실제 승격과 쓰기 성공은 별도로 기록합니다.

모의 장애 진행은 `GET /api/stacks/{stack_id}/failover-demo/runs/{run_id}`에서 조회합니다. `vpc_id`, `node_id`, `workload`가 실행 기록과 일치해야 합니다. 가동과 중지의 모의 측정 방법은 [운영 현황 성능 측정](../docs/development/console-benchmark.md)에 있습니다.

## 장애 관측 API

관리 VM의 FastAPI가 등록된 스택에서 EC2 상태와 서비스 응답을 주기적으로 확인합니다. 브라우저를 닫아도 계속 기록합니다. 복구 워커를 실행할 필요는 없습니다.

`GET /api/stacks/{stack_id}/observed-incidents`로 최근 관측 기록을 읽습니다. `vpc_id`를 지정하면 해당 VPC로 좁혀집니다. 자세한 기준은 [장애 감지와 복구](../docs/operations/service-recovery.md)를 참고하세요.

## 서비스 복구 API

서비스 복구 시연을 복구 작업과 연결할 때 워커의 중지 확인 결과와 시연 요청 시각을 함께 저장합니다. `GET /api/stacks/{stack_id}/recovery/runs`의 `evidence`에서 `service_stop_confirmed`와 `drill_requested_at`을 확인하세요. 이전 기록에는 두 필드가 없을 수 있습니다.

로그인한 사용자는 `/api/stacks/{stack_id}/recovery`에서 대상과 이력을 조회합니다. 설정 변경과 실행 요청에는 동일 출처 검사를 적용합니다. 자동 감지는 운영 환경의 관리 API가 맡고 호스트 워커가 대상 한 대를 다시 검증한 뒤 작업을 실행합니다. [요청 경로와 복구 조건](../docs/operations/service-recovery.md)

Web·API·이중화 DB의 서버 자동 복구는 `PUT /api/stacks/{stack_id}/recovery/targets/{instance_id}/server-policy`로 설정합니다. 서비스 복구 시연과 부하 점검은 `/recovery/drills`로 요청합니다. 서버 복구 시연은 `/failover-demo`로 요청합니다. 수동 시작이 가능한 시연에서는 대상 조회가 `manual_demo_id`와 `manual_until`을 반환합니다. `POST /recovery/runs`에 `demo_id`를 함께 보내면 시연이 바뀌거나 종료됐을 때 요청을 거절합니다. 복구 대상 조회의 `counts`는 서비스, `server_counts`는 EC2의 자동·수동 성공 횟수입니다. 점검 중에도 긴급 중지 요청을 받을 수 있습니다. [실행 조건과 기록](../docs/operations/service-recovery.md#복구-시연과-부하-점검)

## 예시 앱 배포

호스트 워커가 가동을 확인하면 해당 VPC에서 설정이 없는 Web과 FastAPI의 자동 배포를 켭니다. `app/deployments/releases.py`는 직접 끄거나 이전 버전으로 되돌린 서비스의 설정을 유지합니다. 현재 VPC와 최근 가동 관측이 일치할 때 기존 배포 큐에 넣습니다. 호스트 워커가 실제 대상과 상태를 다시 확인하고 API 이미지에 포함된 `deploy/delivery/deploy.yml`을 실행합니다. [운영 절차](../deploy/README.md#예시-서비스-자동-배포)

## 홈 사용량과 콘솔 버전

팀 로그인 환경에서는 활성 AWS 프로필에서 계정을 확인합니다. 운영 설치와 업데이트가 사용량 테이블을 준비합니다. 홈을 열 때는 저장된 이번 달 자료를 읽고 **사용량 조회**를 눌러야 AWS에 요청합니다.

크레딧만 조회하지 못한 경우에도 사용량은 저장합니다. 원인을 구분할 수 있으면 응답의 `credit.reason`에 `plan_not_found`, `access_denied`, `no_balance`, `retry_later` 중 하나를 담습니다. 이전 기록에는 이 값이 없을 수 있습니다. 잔액이 0이면 `credit.status`는 `ready`입니다.

`GET /api/management/releases`는 이 VM의 호스트 워커가 확인한 팀 릴리스 최대 20건을 최신순으로 반환합니다. [조회 기준](../docs/operations/api.md#관리-콘솔-업데이트-이력)
