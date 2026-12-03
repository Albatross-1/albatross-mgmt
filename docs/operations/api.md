# Albatross 관리 API 운영 가이드

[처음 실행하기](../../api/README.md) · [API 계약](../development/api-requirements.md)

관리 화면에 AWS 인벤토리, Prometheus 지표와 서비스 상태, Ansible 점검 및 PostgreSQL 보고서 API를 제공합니다. `MGMT_ENV=dev`에서는 PostgreSQL에 시드한 데모 데이터를 제공합니다. 운영 API는 `MGMT_ENV=prod`일 때 열립니다.

## 실행

Python 3.12 이상과 `uv`를 사용합니다.

```bash
uv sync --locked
cp .env.example .env
uv run --env-file .env uvicorn app.main:app --host 127.0.0.1 --port 8001
```

운영에서는 `.env`에 `MGMT_ENV=prod`, `AWS_REGION`, `MGMT_AWS_PROJECT`를 설정합니다. 리전과 프로젝트 값은 Terraform과 맞춥니다. Boto3는 MGMT에 설정된 AWS 프로필이나 IAM 역할에서 인증을 가져옵니다. [Boto3 인증 설정](https://docs.aws.amazon.com/boto3/latest/guide/credentials.html)

인벤토리 권한은 `ec2:DescribeVpcs`, `ec2:DescribeSubnets`, `ec2:DescribeInstances`, `ec2:DescribeRouteTables`입니다. 관리망의 Nginx에서 `/api/`를 이 서비스로 프록시합니다.

## 콘솔 인증

운영 API는 관리 콘솔 세션을 확인합니다. 기존 `dev` 데모는 인증 설정 없이 실행할 수 있습니다. 인증을 함께 검증할 때는 운영과 분리한 PostgreSQL을 사용하고 `MGMT_AUTH_ORIGIN`과 최초 비밀번호 파일을 설정합니다.

- 초기 계정은 `albatross`입니다. API 컨테이너에만 읽기 전용 시크릿 `/run/secrets/console-auth/initial-password`를 마운트하고 `MGMT_AUTH_BOOTSTRAP_PASSWORD_FILE`에 지정합니다. 파일은 UTF-8 한 줄입니다. 선택 설정 `MGMT_AUTH_BOOTSTRAP_USERNAME`은 `albatross`입니다.
- API는 최초 기동 때 관리 PostgreSQL에 인증 테이블과 초기 계정을 생성합니다. API의 관리 DB 계정에 해당 스키마의 테이블·인덱스 생성 권한이 필요합니다. 이미 계정이 있으면 파일을 다시 읽지 않습니다. 변경한 비밀번호와 세션은 관리 DB 볼륨에 남습니다.
- `MGMT_AUTH_ORIGIN`에는 브라우저의 정확한 출처를 지정합니다. 현재 VMware SSH 터널처럼 loopback HTTP인 경우 `MGMT_AUTH_COOKIE_SECURE=false`, TLS 게이트웨이는 `true`를 사용합니다. HTTPS 출처의 세션 쿠키에는 항상 `Secure`가 붙습니다.
- 기존 VMware HTTP SD를 외부에서 사용하는 환경에서는 별도의 32~256자 ASCII Bearer 토큰을 API와 해당 수집기에 읽기 전용으로 마운트합니다. API의 `MGMT_AUTH_INTERNAL_TOKEN_FILE`과 수집기의 `authorization.credentials_file`에 각 경로를 지정합니다. 토큰 권한은 `GET /api/metrics/vmware-targets`로 제한됩니다. CCE 워커는 관리 DB에 직접 연결합니다.

| 요청 | 응답 |
| --- | --- |
| `GET /api/health` | 인증 없이 기존 `{"status":"ok","environment":...}` |
| `GET /api/auth/session` | `200 {"username":"albatross"}` 또는 `401 AUTH_REQUIRED` |
| `POST /api/auth/login` | `{"username","password"}` → `200 {"username":"albatross"}` 및 `HttpOnly` 세션 쿠키 |
| `POST /api/auth/logout` | `204`, 세션 폐기 및 쿠키 삭제 |
| `POST /api/auth/password` | `{"current_password","new_password"}` → `204`, 현재 세션 교체 및 다른 세션 폐기 |

인증 변경 요청은 브라우저와 같은 출처에서 보냅니다. 오류는 `{"detail":{"code":"…","message":"…"}}`입니다. 자격 증명이 틀리면 `401`, 요청 형식이나 새 비밀번호 길이(12~128자)가 잘못되면 `422`입니다. 반복 실패 시 `429`와 `Retry-After`를 반환합니다. 세션은 12시간 후 만료됩니다. PostgreSQL 통합 테스트는 격리 DB에 `ALBATROSS_AUTH_TEST_DSN`을 설정해 실행합니다.

### 개인 VM 비밀번호 복구

개인 VM Compose에서만 기존 FastAPI 이미지의 복구 서비스를 별도로 실행합니다. 같은 관리 PostgreSQL 연결과 브라우저의 루프백 `MGMT_AUTH_ORIGIN`, 기존 `MGMT_AUTH_COOKIE_SECURE` 값을 전달합니다. 기존 `albatross` 계정과 인증 테이블을 사용하므로 추가 SQL이나 초기 비밀번호 파일은 필요 없습니다.

```sh
docker build --tag albatross-local/mgmt-fastapi:password-recovery .
python -m app.auth_recovery --socket /run/albatross-recovery/password.sock
```

두 번째 명령은 위 이미지에서 복구 서비스의 Compose `command`로 실행합니다. 복구 사용자가 쓸 수 있는 전용 런타임 디렉터리를 준비하고, 복구 프로세스와 개인 루프백 프록시에만 연결합니다. 소켓 모드는 `0660`이므로 프록시 프로세스에 연결 권한을 부여합니다. Rocky의 SELinux를 적용하는 경우 컨테이너와 호스트 프록시 양쪽에서 접근 가능한 런타임 레이블을 사용합니다. 복구 프로세스의 TCP 포트와 AWS 관련 마운트는 구성하지 않습니다.

개인 VM의 실제 호스트 루프백에 바인딩된 프록시는 브라우저의 `Host`를 유지한 채 두 복구 주소만 이 소켓으로 전달하고, 요청 본문을 4 KiB로 제한합니다. 기존 로컬 SSH 포워딩도 그 루프백 주소로 연결합니다. 같은 Docker 네트워크의 일반 게이트웨이와 TCP API에는 복구 주소를 연결하지 않습니다. [개인 VM 설치 안내](team-install.md)

| 요청 | 응답 |
| --- | --- |
| `GET /api/auth/password/recovery` | 연결된 개인 VM에서 `200 {"enabled":true}` |
| `POST /api/auth/password/reset` | 같은 출처의 JSON `{"new_password":"…"}` → `204` 및 기존 세션 폐기. 로그인 화면에서 새 비밀번호로 로그인합니다. |

일반 경로는 `404`를 반환합니다. 개인 경로에서는 출처 오류를 `403 AUTH_ORIGIN_DENIED`, 입력 오류를 `422 AUTH_INVALID_INPUT`, 재시도 제한을 `429 AUTH_RATE_LIMITED`, 인증 DB 문제를 `503 AUTH_UNAVAILABLE`로 구분합니다. `429`는 `Retry-After`를 반환합니다. 비밀번호와 기존 여타 데이터는 관리 DB를 사용하며, 복구 서비스가 새 로그인 세션을 만들지 않습니다.

## 두 AWS 스택 연결

운영 API와 CCE 워커에 `MGMT_STACKS_FILE=/etc/albatross/stacks.json`을 지정하고 같은 인벤토리 디렉터리를 마운트합니다. 스택별 파일 경로는 설정 파일 옆에서 해석합니다. `stack_id`는 VPC 생성 전에 고정하고 `project`는 Terraform의 실제 `Project` 태그 및 Prometheus 라벨과 일치시킵니다. 프로젝트 라벨은 스택마다 고유해야 합니다. 아래 값은 등록 형식의 예시입니다.

```json
{
  "default_stack_id": "rocky",
  "stacks": [
    {
      "stack_id": "rocky",
      "display_name": "Rocky Linux",
      "os": "rocky",
      "project": "albatross-rocky",
      "region": "ap-northeast-2",
      "audit_nodes_file": "rocky/audit-nodes.json",
      "recovery_status_file": "rocky/database-recovery-status.json",
      "expected_topology_file": "rocky/expected-topology.json",
      "database_endpoint": {"hostname": "db.rocky.example", "port": 5432},
      "alb_probe": {
        "origin": "https://rocky-alb.example",
        "name": "albatross-rocky-alb",
        "paths": ["/healthz", "/api/v1/utils/db-readiness/"]
      },
      "network_interface_pattern": "eth.*|en.*"
    },
    {
      "stack_id": "ubuntu",
      "display_name": "Ubuntu",
      "os": "ubuntu",
      "project": "albatross-ubuntu",
      "region": "ap-northeast-2",
      "audit_nodes_file": "ubuntu/audit-nodes.json",
      "recovery_status_file": "ubuntu/database-recovery-status.json"
    }
  ]
}
```

- API는 같은 AWS 자격 증명 공급자를 사용하고 각 스택의 리전과 프로젝트 태그로 조회합니다. 실측 게이트웨이에는 `ec2:DescribeInternetGateways`와 `ec2:DescribeNatGateways`가 추가로 필요합니다. 권한이 빠진 수집 항목의 `gateway_status`는 `unavailable`입니다. ALB 권한은 기존 Describe 권한을 사용합니다.
- CCE 워커는 등록 파일을 합쳐 실행 대상을 확인합니다. API와 워커에 두 스택의 승인된 SSH 호스트 키를 담은 `MGMT_AUDIT_KNOWN_HOSTS`를 마운트하고 기존 CCE 저장소·리비전·키 설정을 유지합니다. VMware 노드의 운영 화면·CCE와 Prometheus 프로젝트 라벨은 기본 스택에 연결됩니다.
- 스택마다 별도 디렉터리에 복구 설정을 동기화합니다. 해당 복구 프로세스는 `--config` 옆에 `database-recovery-status.json`과 `database-recovery-watch.json`을 기록합니다. 각 스택의 실제 ALB 이름·origin·DB readiness 경로를 등록하면 관리 API가 스택별 미확인 사고를 관측합니다. Ansible 진행 디렉터리와 `vpc_id` 계약은 공유할 수 있습니다.
- Prometheus는 두 프로젝트의 EC2를 발견하고 기존 `instance_id`·`project` 라벨을 붙여야 합니다. 한 노드의 개요 응답은 `overview.cpu`, `.memory`, `.rx`, `.tx`이며 각 항목에 `unit`, `status`, `latest`, `points`가 있습니다. `points[].at`는 Unix 밀리초이며 유효 샘플이 없는 값은 `null`입니다. CPU·메모리는 `%`, RX/TX는 `B/s`입니다. 속도는 설정한 NIC의 1분 카운터 변화율입니다. 스택 조회는 기존 `series`에 `overview.*` ID로 같은 시계열도 제공합니다.
- 설정 없이 실행하면 기존 `AWS_REGION`, `MGMT_AWS_PROJECT` 및 파일 환경변수를 사용합니다. 등록 파일이 있으면 `stack_id` 없는 운영 조회에서 기본 스택을 사용합니다. `/api/stacks`는 `{stacks, default_stack_id}`를 반환하며 VPC 조회 실패는 `vpc_status: unavailable`로 표시합니다.

### 홈 AWS 요약과 무료 한도

`GET /api/aws/resources/summary`는 등록 스택의 중복 없는 리전에서 API 자격 증명으로 접근하는 계정의 VPC, 서브넷, 실행 중·기타 EC2, NAT, ELBv2 수를 집계합니다. 기존 EC2·ELBv2 클라이언트를 사용하며 프로젝트 태그 필터를 적용하지 않습니다. EC2는 종료된 인스턴스를 제외하고 NAT는 `pending`, `available`, `deleting`을 셉니다. 리전별 조회 결과는 프로세스에서 60초 동안 재사용합니다. 실패는 `status: unavailable`, `counts: null`로 반환합니다.

- 조회에 필요한 IAM 권한은 `ec2:DescribeVpcs`, `ec2:DescribeSubnets`, `ec2:DescribeInstances`, `ec2:DescribeNatGateways`, `elasticloadbalancing:DescribeLoadBalancers`입니다. AWS 과금표는 리소스·트래픽 사용량을 표시하며 여기에 사용되는 Describe 호출에는 별도 요청 요금을 명시하지 않습니다. [EC2](https://aws.amazon.com/ec2/pricing/on-demand/) · [VPC](https://aws.amazon.com/vpc/pricing/) · [ELB](https://aws.amazon.com/elasticloadbalancing/pricing/)
- 배포 전 관리 DB 설정으로 새 코드에서 `python -m app.aws_free_tier init`을 실행합니다. 이 명령은 기존 스냅샷 행을 보존하며 선택적 `credit` 열을 추가합니다. 재실행할 수 있으며 AWS를 호출하지 않습니다. `MGMT_AWS_ACCOUNT_ID`가 지정되면 그 계정을 사용합니다. 이 값이 생략되면 기존 `MGMT_TERRAFORM_TARGETS_FILE`의 모든 항목이 공유하는 `aws_account_id`를 사용할 수 있습니다.
- `GET /api/aws/free-tier-usage`는 UTC 이번 달의 등록 계정 자료를 PostgreSQL에서 읽습니다. `POST /api/aws/free-tier-usage/refresh`만 AWS STS로 자격 증명의 계정을 확인하고 `us-east-1`의 `freetier:GetFreeTierUsage`를 호출합니다. POST는 기존 운영자 세션과 동일 출처가 필요하며 별도 본문이나 사용자 지정 헤더는 없습니다. 이 Free Tier 조회 권한은 리소스 ARN으로 제한할 수 없어 IAM의 `Resource: "*"`를 사용합니다. [Free Tier API 요금](https://aws.amazon.com/about-aws/whats-new/2023/11/aws-free-tier-usage-getfreetierusage-api/) · [Free Tier 권한](https://docs.aws.amazon.com/service-authorization/latest/reference/list_freetier.html)
- 월과 계정이 일치하는 마지막 성공 자료만 반환합니다. 조회 성공이 0건이면 `ready`와 빈 배열이며, 미조회면 `not_collected`와 `collected_at: null`입니다. AWS가 사용량 필드를 생략하면 `null`로 표시합니다. 실패한 새로고침은 이전 성공을 유지합니다. 동시 새로고침은 `409 FREE_TIER_REFRESH_IN_PROGRESS`, 계정 불일치는 `409 FREE_TIER_ACCOUNT_MISMATCH`, IAM 거부는 `503 FREE_TIER_AWS_FORBIDDEN`, DB 저장 실패는 `503 FREE_TIER_CACHE_WRITE_FAILED`로 구분합니다.
- POST에서 모든 사용량 페이지를 읽은 뒤 같은 AWS 세션으로 무료 `GetAccountPlanState`를 호출합니다. 권한은 `freetier:GetAccountPlanState`이며 리소스는 `"*"`입니다. `credit`은 `status`, `remaining_amount`, `currency`, `collected_at`으로 Free Tier 잔액을 반환합니다. 응답이 없거나 접근이 거부되면 `unavailable` 및 `null`로 저장하며 정상 수집한 사용량은 함께 저장합니다. 실제 잔액 0은 `ready`로 표시합니다. 잔액 조회 기록이 없는 이전 행에는 `credit`이 없습니다. 사용된 크레딧과 청구 금액은 AWS Billing 콘솔에서 확인합니다. [AWS Free Tier FAQ](https://aws.amazon.com/free/free-tier-faqs/) · [잔액 응답 필드](https://docs.aws.amazon.com/aws-cost-management/latest/APIReference/API_freetier_GetAccountPlanState.html) · [Free Tier 권한](https://docs.aws.amazon.com/service-authorization/latest/reference/list_freetier.html)

### Terraform 기대 구성과 실행 기록

`GET /api/stacks/{stack_id}/expected-topology`는 선택적인 공개용 Terraform 산출물을 읽습니다. 파일은 `stack_id`, `revision`, `resources`(`key`, `kind`, `enabled`, 선택적 `aws_id`, `availability_zone`, `cidrs`, `role`), `links`(`from_key`, `to_key`, `kind`)를 가집니다. `aws_id`는 논리 키와 연결할 Terraform ID입니다. 리소스의 표시와 연결선은 별도의 AWS 인벤토리·ALB 응답으로 확인합니다.

관리 DB 초기화 서비스에서 `python -m app.terraform_runs init`을 실행합니다. 승인된 외부 실행기는 공개용 JSON을 만든 뒤 관리 DB 접속 설정과 스택 등록값을 사용하는 `python -m app.terraform_runs record <snapshot.json>`으로 적재할 수 있습니다. 실행 UUID와 `(stack_id, source, external_run_id)`는 고정합니다. 스냅샷은 `run_id`, `stack_id`, `source`, `external_run_id`, `revision`, `status`, `updated_at`, 선택적 `started_at`·`finished_at`, `events`를 가집니다. 이벤트는 `seq`, `source`, `step`, `status`, `observed_at`, 선택적 `resource_address`·`aws_id`·`evidence`를 포함합니다. `evidence`에는 `apply_complete` 같은 짧은 근거 코드만 사용합니다. 같은 이벤트를 재전송해도 `(run_id, seq)`로 한 번만 기록됩니다.

목록 `GET /api/stacks/{stack_id}/terraform/runs`는 활성 실행을 먼저, 각 그룹의 최신 기록을 앞에 반환합니다. `GET /api/stacks/{stack_id}/terraform/runs/{run_id}`는 해당 실행과 순서대로 정렬한 `events`를 반환합니다.

### Terraform 변수 편집과 계획 승인

등록된 루트가 `ingress_desired_count` 변수(정수 2~4, 기본 2)를 지원한다면 `MGMT_TERRAFORM_TARGETS_FILE`의 해당 항목에 `"variable_editing_enabled": true`를 지정합니다. 루트 변경 시 기존 등록 절차대로 구성 지문을 갱신합니다. 새 DB 스키마는 필요 없으며, 이미 마운트된 쓰기 가능한 `MGMT_TERRAFORM_RUN_DIR`를 유지합니다.

- `GET .../terraform/variables`가 편집 기준 `revision`과 마지막으로 성공한 값을 반환합니다. `POST .../terraform/plans`에는 `{"revision":"…","values":{"ingress_desired_count":3}}`을 보냅니다.
- 계획은 `GET .../terraform/plans/{plan_id}`에서 조회합니다. `ready`에는 `expires_at`과 `changes`가 있습니다. `changes: []`은 리소스 변경이 없다는 의미이며 승인할 수 있습니다.
- `POST .../terraform/plans/{plan_id}/confirm`에 `{}`를 보내면 실행 이력의 `run_id`가 반환됩니다. 기존처럼 POST는 관리 세션, 같은 출처, `X-Albatross-Terraform: 1`이 필요합니다. 승인한 동일 바이너리만 적용하고, 만료는 `410`, 상태·리비전 충돌 및 동시 작업은 `409`로 반환합니다.
- 활성 스택의 기존 Apply 경로는 `409 plan_approval_required`입니다. 호스트에서 CLI로 조작할 경우 운영 state 잠금을 유지하고 최근 승인 값과 입력을 맞춥니다.

### Terraform 원본 편집과 격리 계획

`GET /api/stacks/{stack_id}/terraform/source`는 운영자 세션으로 등록된 루트와 하위 폴더의 `.tf`, `.tf.json` 파일을 읽습니다. 응답은 `{status, revision, files:[{path,content,editable}], preview_enabled, error}`입니다. `path`는 `/`로 구분한 루트 기준 상대경로입니다. 루트 파일은 `editable: true`, 하위 파일은 `editable: false`이며 숨김 디렉터리나 심볼릭 링크를 따라가지 않습니다. 하위 파일만 있는 응답은 `ready`이며 `revision: null`, `preview_enabled: false`입니다. 로컬 소스가 없으면 등록 항목의 선택적 `source_git_ref`(예: `refs/heads/main`)에서 `albatross-mgmt`의 `terraform/<stack_id>/`를 읽습니다. 원격 인증이 필요하면 API에만 읽기 전용 저장소 토큰 파일을 마운트하고 `MGMT_TERRAFORM_SOURCE_GIT_TOKEN_FILE`에 절대 경로를 둡니다. 구성되지 않은 원격, 빈 소스나 없는 ref, 원격 접근 실패에 각각 오류 코드를 반환합니다.

- 인프라 구성 목록의 `configuration_id`를 파일 조회 쿼리, 초안 Plan 요청 본문, 결과 조회 쿼리에 전달합니다. 세 응답은 같은 구성 ID를 돌려줍니다. 리비전은 스택과 구성에 묶이며 다른 구성의 결과는 `404`입니다. 구성 ID를 생략하면 기존 등록 루트 동작을 사용합니다.
- `POST .../terraform/source/plans`는 `{revision,files:[{path,content}]}`에 등록된 루트 파일만 받습니다. 수정한 파일을 원본의 나머지 루트 파일과 합쳐 계획합니다. 리비전은 루트 파일을 기준으로 계산합니다. 운영자 세션, 동일 출처, `X-Albatross-Terraform: 1` 헤더가 필요합니다.
- `GET .../terraform/source/plans/{plan_id}`는 최신 초안 계획의 `planning`, `ready`, `failed`, `stdout`, `stderr`, `diagnostics`, `expires_at`, `mode: isolated_preview`를 반환합니다. 진단에는 Terraform이 제공한 파일, 줄 및 열을 표시합니다. 초안이 바뀐 원본을 기준으로 작성됐거나 다른 초안 계획이 실행 중이면 `409`입니다. 해당 스택의 최신 계획은 15분간 조회할 수 있습니다. 만료된 최신 계획은 `410`, 다른 스택 또는 이미 교체된 계획은 `404`입니다.
- 호스트에 `requirements-terraform-source.txt`의 의존성을 설치하고 비특권 계정으로 `python -m app.terraform_source_worker --socket <host-socket> --provider-mirror <trusted-unpacked-provider-mirror> --fixtures-dir <fixtures-dir>`를 실행합니다. 기본 바이너리는 `/usr/bin/terraform`, `/usr/bin/bwrap`이며 `--terraform`, `--bwrap`으로 지정할 수 있습니다. `<fixtures-dir>/<stack_id>.json`은 `{variables:{...},files:{"상대경로":"합성 파일 원문"}}` 형식입니다. 모든 스택에서 같은 입력을 쓰려면 `--fixtures`로 파일 하나를 지정합니다. 합성 키·인증서·스크립트와 운영 상태에서 독립된 입력값을 준비합니다. worker 임시 경로는 용량이 제한된 tmpfs에 두고 서비스 메모리를 제한합니다.
- 소켓 디렉터리를 API 컨테이너에 읽기 전용으로 마운트하고 `MGMT_TERRAFORM_SOURCE_SOCKET`에 컨테이너 내 소켓 경로를 지정합니다. 컨테이너 API 계정과 소켓 소유 UID를 맞춥니다. 기존 `MGMT_TERRAFORM_RUN_DIR`를 사용하므로 새 DB 스키마는 필요 없습니다.
- 격리 실행의 Terraform은 네트워크, 운영 state, AWS 자격 증명 없이 `terraform plan -refresh=false`를 실행합니다. 고정 로컬 미러의 HashiCorp AWS·Archive만 사용할 수 있으며 외부 모듈, backend/cloud, provisioner는 허용되지 않습니다. 실행 결과는 현재 AWS와 비교하지 않는 계획이며 `source` 계획 ID로는 승인 Apply를 시작할 수 없습니다. AWS 조회에 의존하는 초안은 격리 환경에서 실패할 수 있습니다. 길이 제한을 넘은 콘솔 출력은 앞부분과 끝부분을 유지합니다.

### 서비스 로그

`GET /api/stacks/{stack_id}/service-logs?service=web`는 운영자 세션으로 호출합니다. 서비스는 `web`, `api`, `db`, `proxy` 중 하나입니다. 수집기는 실제 로그를 정리해 `/etc/albatross/service-logs/<stack_id>/<service>.json`으로 원자적으로 교체합니다. 테스트에서는 `MGMT_SERVICE_LOGS_DIR`로 디렉터리를 지정할 수 있습니다. API는 파일을 읽기 전용으로 사용합니다.

응답은 `{stack_id, service, collected_at, sources:[{node, stream, status, lines:[{timestamp,message}]}]}`입니다. 소스 상태는 `ok` 또는 `unavailable`이며 `lines: []`을 허용합니다. 스냅샷은 최대 4MiB이고, 파일이 없거나 형식·스코프가 잘못되면 `503 SERVICE_LOGS_UNAVAILABLE`입니다. 동일 출처의 `POST .../service-logs/refresh?service=…`는 기존 호스트 수집 소켓으로 새 스냅샷을 요청합니다.

### 화면 하단의 배포 콘솔

기존 대시보드 Terraform 실행기는 `plan`과 `apply`의 진행 출력을 같은 실행 UUID로 전달합니다. API와 실행기가 지정한 `MGMT_DEPLOY_CONSOLE_DIR`를 함께 사용합니다. 기본 경로는 `MGMT_TERRAFORM_RUN_DIR/deployment-console`이고, 실행기 설정 없이 조회만 사용하는 환경에서는 `MGMT_ANSIBLE_PROGRESS_DIR` 옆의 `deployment-console`입니다. 대시보드 실행기 계정에는 기록 경로의 쓰기 권한이 필요합니다.

MGMT 호스트에서 원래 Terraform·Ansible 명령을 실행할 때도 같은 경로에 기록할 수 있습니다. `--directory`에는 위 디렉터리의 호스트 쪽 경로, `--stack-id`에는 화면에 등록된 ID를 넣습니다. `--` 뒤에는 기존 명령의 인자를 전달합니다. 원문은 기존 터미널에도 그대로 출력됩니다.

```sh
# 예시. CONSOLE_DIR에는 API가 읽는 볼륨의 호스트 경로를 지정합니다.
python3 /path/to/albatross-mgmt/api/app/deployment_console.py --directory "$CONSOLE_DIR" --stack-id rocky \
  --tool terraform -- plan -out=lab.tfplan
python3 /path/to/albatross-mgmt/api/app/deployment_console.py --directory "$CONSOLE_DIR" --stack-id rocky \
  --tool ansible --ansible-playbooks-dir "$PWD" -- \
  -i /path/to/inventory/deployment.json deploy.yml --ask-vault-pass -e @/path/to/workloads.vault.yml
```

`GET /api/stacks/{stack_id}/console/stream`는 `ready`, `log`, `run`, `reset` 이벤트를 반환합니다. 최초 연결은 최근 200개를 보여주며 이후 연결은 `Last-Event-ID` 또는 `after`부터 이어 받습니다. 웹에는 공개 가능한 진행 출력만 표시합니다.

## API 사용법

위 실행 명령을 사용하면 `http://127.0.0.1:8001/docs`에서 요청과 응답 스키마를 확인할 수 있습니다.

### 데모

`deploy/`의 dev Compose가 데모 스키마와 시드를 적용합니다. 이 API만 로컬에서 실행한다면 `.env`에 `MGMT_ENV=dev`와 데모 DB의 `MGMT_DB_DSN`을 지정한 뒤 `uv run --env-file .env python -m app.demo_data ../db/sql`로 초기화합니다. API 단독 실행에는 [이 저장소의 SQL](../../db/sql/)을 사용합니다. [Compose 안내](management.md#데모-실행)

| 메서드 | 경로 | 반환 내용 |
| --- | --- | --- |
| GET | `/api/demo/environment` | 데모 구성도, 노드, 서비스, CCE 기준과 예시 비용 |
| GET | `/api/demo/metrics/{node_id}` | 선택한 데모 노드의 지표 시계열 |

두 경로는 `dev`에서 열립니다. 등록되지 않은 데모 노드의 지표는 `404`, DB 접속 또는 시드 오류는 `503`, 운영 환경의 데모 요청은 `409`를 반환합니다.

### 인벤토리·모니터링

아래 운영 요청은 `MGMT_ENV=prod`로 실행한 API를 사용합니다.

| 메서드 | 경로 | 반환 내용 |
| --- | --- | --- |
| GET | `/api/health` | API 응답 상태와 실행 환경 |
| GET | `/api/inventory/aws` | 리전과 `Project` 태그가 일치하는 VPC, 서브넷, EC2. 생성 전에는 빈 인벤토리 |
| GET | `/api/inventory/vmware` | 인벤토리에 등록한 VMware 노드 |
| GET | `/api/metrics/nodes/{node_id}` | 해당 노드의 최근 15분 Prometheus 시계열, 지표 라벨과 수집 시각 |
| GET | `/api/metrics/service-health` | 노드별 서비스와 수집기의 `healthy`, `unhealthy`, `unknown` 상태 |
| GET | `/api/metrics/vmware-targets` | Prometheus가 VMware 수집기를 등록할 때 사용하는 대상 목록 |
| GET | `/api/traffic/alb` | ALB 규칙, 대상 상태와 사유 코드, 설정한 HTTP 요청에 응답한 노드 |
| GET | `/api/database/recovery` | PostgreSQL 복원과 사설 DNS 전환 단계. 일치하는 기록이 없으면 `null` |
| GET | `/api/database/recovery-watch` | 운영 DB 감시 단계와 최근 갱신 시각. 일치하는 기록이 없으면 `null` |
| GET | `/api/incidents` | dev 시드 사고 또는 prod 리전·프로젝트의 복구 사고 목록 |
| GET | `/api/incidents/{incident_id}` | 사고 요약, 시각순 이벤트, 복구 EC2 등록 기준 최신 CCE 결과 |

### CCE 점검과 보고서

CCE의 POST 요청은 `Content-Type: application/json`을 사용합니다. 입력 필드가 없는 요청에는 `{}`를 보냅니다.

| 메서드 | 경로 | 동작 |
| --- | --- | --- |
| GET | `/api/audit/catalog` | 등록 노드, Unix·Web·DB 범위, 고정 커밋의 자동 점검 목록과 항목별 스크립트 경로 조회 |
| POST | `/api/audit/catalog/sync` | 설정한 Git 커밋의 점검 파일 동기화 |
| POST | `/api/audit/runs` | `node_ids`와 `audit_scope`로 점검 등록. `202`와 노드별 작업 ID 반환 |
| GET | `/api/audit/runs` | 현재 등록 노드의 최신 결과와 실제 Ansible 진행 단계, 적용 범위 및 코드 조회 |
| GET | `/api/audit/runs/{run_id}` | 작업 상태와 저장된 결과 조회. 완료 결과의 `report.findings`에 현재 판정과 `checked_at` 포함 |
| POST | `/api/audit/runs/{run_id}/recheck` | 현재 결과의 최근 점검 범위를 다시 실행. `202`와 새 작업 반환 |
| POST | `/api/audit/runs/{run_id}/repair` | 승인된 노드의 취약한 auditd 설정을 조치하고 재점검. `202`와 새 작업 반환 |
| POST | `/api/audit/runs/{run_id}/web16-plan` | 최신 Nginx `WEB-16` 취약 결과의 변경 계획 조회 작업을 등록. `202`와 계획 ID 반환 |
| GET | `/api/audit/runs/{run_id}/web16-plan` | 계획 상태, 수정 대상과 근거 또는 실행 오류 조회 |
| POST | `/api/audit/runs/{run_id}/web16-plan/{plan_id}/apply` | 확인한 계획을 적용하고 같은 노드의 Nginx를 재점검. `202`와 새 작업 반환 |

`audit_scope`는 `auto`, `linux`, `nginx`, `postgresql` 중 하나입니다. 기본값 `auto`에서는 Ansible이 각 노드에서 확인한 OS와 설치 서비스 기준으로 적용 항목을 정합니다. `node_ids`는 한 번에 1개에서 10개까지 받습니다. AWS 노드의 ID는 Terraform이 반환한 EC2 인스턴스 ID입니다.

```bash
API=http://127.0.0.1:8001
curl -fsS "$API/api/audit/catalog"
curl -fsS -H 'Content-Type: application/json' -d '{}' "$API/api/audit/catalog/sync"
# NODE_ID는 위 목록에 있는 대상 ID로 지정합니다.
NODE_ID='i-00000000000000001'
curl -fsS -H 'Content-Type: application/json' \
  -d "{\"node_ids\":[\"$NODE_ID\"],\"audit_scope\":\"nginx\"}" "$API/api/audit/runs"
# RUN_ID는 점검 등록 응답의 id로 지정합니다.
RUN_ID='00000000-0000-4000-8000-000000000001'
curl -fsS "$API/api/audit/runs/$RUN_ID"
```

워커가 작업을 실행하면 `state`가 `queued`, `running`, `succeeded` 순으로 바뀝니다. 실패한 작업은 `failed`와 오류 메시지를 반환합니다. 점검에 성공하면 같은 서버의 완료 결과가 교체되므로 목록에서 새 작업 ID를 읽어야 합니다. 등록 해제된 서버나 교체된 결과를 기존 작업 ID로 조회하면 `404`를 반환합니다.

이미 점검 중인 노드에 중복 실행을 요청하거나 Git 커밋이 준비되지 않으면 `409`를 반환합니다. 등록하지 않은 노드나 잘못된 점검 범위에는 `422`, 자동 조치 권한이 없는 노드의 조치 요청에는 `403`을 반환합니다.

## Terraform과 연결

AWS provider에 Terraform으로 만들 프로젝트의 공통 태그를 지정합니다. VPC, 서브넷, EC2의 개별 `tags`에는 화면에 표시할 `Name`을 지정합니다.

```hcl
provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project = var.project
    }
  }
}
```

Terraform의 `var.aws_region`을 `AWS_REGION`에, `var.project`를 `MGMT_AWS_PROJECT`에 사용합니다. 프로젝트 VPC는 같은 리전에서 하나의 `Project` 값으로 식별합니다. 관리 API는 태그가 맞는 VPC가 생기면 실제 ID로 서브넷과 EC2를 조회합니다. 생성 전에는 빈 인벤토리를 반환하고, 같은 `Project` 값을 가진 VPC가 여러 개면 조회 오류를 반환합니다.

- `Name` 태그가 비어 있으면 리소스 ID를 화면 이름으로 사용합니다.
- 서브넷은 AZ별로 표시합니다. 연결된 라우팅 테이블 또는 메인 라우팅 테이블에 활성 인터넷 게이트웨이 경로가 있으면 퍼블릭으로 표시합니다. [AWS 서브넷 라우팅 테이블](https://docs.aws.amazon.com/vpc/latest/userguide/subnet-route-tables.html)
- 실행 중과 중지된 EC2를 포함해 AWS 수명 주기 상태를 표시합니다. 인스턴스, 서브넷, VPC의 데이터는 AWS 조회 시점 기준입니다.

API 경로는 `GET /api/inventory/aws`이며 `GET /api/health`에서 백엔드 환경 설정을 확인할 수 있습니다.

## ALB 대상 상태와 응답 확인

`GET /api/traffic/alb`는 프로젝트 VPC의 ALB 리스너 규칙, 대상 그룹 및 EC2의 대상 상태와 AWS 사유 코드를 반환합니다. IAM 역할에 `elasticloadbalancing:DescribeLoadBalancers`, `DescribeListeners`, `DescribeRules`, `DescribeTargetGroups`, `DescribeTargetHealth` 권한을 추가합니다. 구성은 1분, 대상 상태는 5초 단위로 조회합니다. [AWS 대상 상태와 사유 코드](https://docs.aws.amazon.com/elasticloadbalancing/latest/APIReference/API_TargetHealth.html)

실제 요청을 처리한 노드를 보려면 `MGMT_ALB_PROBE_NAME`에 Terraform `alb.name`을, `MGMT_ALB_PROBE_PATHS`에 같은 출력의 `probe_paths` JSON 배열을 설정합니다. `MGMT_ALB_PROBE_ORIGIN`은 그 ALB로 연결되고 ACM 인증서와 이름이 일치하는 HTTPS 주소를 사용합니다. IP 제한 HTTP 실습 환경에서는 ALB의 HTTP 주소를 사용할 수 있습니다. 모든 프런트 요청은 관리 API를 사용합니다.

관리 API는 설정한 경로를 한 번씩 요청하고, 응답의 `X-Albatross-Node`를 해당 ALB 대상의 실제 EC2 ID에서 산출한 식별값과 매칭합니다. Nginx는 제공한 배포 플레이북에서 헤더를 설정하고, 예시 FastAPI는 배포 시 `ALBATROSS_NODE_ID`에 실제 EC2 ID를 받습니다. HTTP 응답에 식별값이 없으면 처리 서버 미확인으로 표시합니다. [ALB 대상 상태](https://docs.aws.amazon.com/elasticloadbalancing/latest/APIReference/API_DescribeTargetHealth.html)

`/api/v1/utils/db-readiness/` 관측은 예시 FastAPI가 앱 DB에 실제 쿼리를 실행하고 받은 PostgreSQL 주소를 해시로 전달합니다. 관리 API는 ALB 응답의 FastAPI 노드와 프로젝트 인벤토리의 DB 주소를 대조하고 개별 요청 시작 시각을 반환합니다. 구성도는 DNS 전환 뒤에 시작한 조회로 복구 연결을 확인합니다.

### 복구 노드로 사설 DNS 전환

Linux MGMT의 `app.db_recovery`는 백업 선택, 복구 EC2의 PostgreSQL 준비와 복원, 확인서 검증, 사설 DNS 전환을 실행합니다. 운영 EC2가 중지 또는 종료된 상태에서 `api/` 디렉터리에서 실행합니다. 복원 직후 운영 EC2의 상태를 다시 확인합니다. `sync-terraform.py`로 받은 인벤토리와 처음 배포에 사용한 Vault를 지정합니다. 새 복구 EC2에서 패키지를 설치하려면 배포와 같은 HTTPS 송신 경로가 필요합니다.

종료된 운영 EC2가 조회 목록에서 사라졌다면 최초 배포의 `database-recovery.json`에 저장된 VPC와 운영 DB의 AZ를 사용합니다. 복구 대상이 같은 VPC의 다른 AZ에 있고, 운영 DB의 기존 프라이빗 IP가 그 VPC의 어떤 네트워크 인터페이스에도 할당되어 있지 않아야 합니다. 이 경우 `ec2:DescribeNetworkInterfaces` 조회 권한이 추가로 필요합니다.

```bash
uv run --locked --group ops python -m app.db_recovery \
  --config ../deploy/ops/inventory/database-recovery.json \
  --inventory ../deploy/ops/inventory/deployment.json \
  --variables /path/to/workloads.vault.yml --ask-vault-pass \
  --latest --apply
```

복구 EC2가 한 대면 등록된 대상을 사용합니다. 여러 대면 `--target RECOVERY_EC2_ID`를 지정합니다. `--latest`는 운영 DB와 프로젝트가 일치하고 덤프 크기가 확인된 백업 중, 확인 파일에 기록된 백업 시각이 가장 최근인 백업을 선택합니다. 새 확인 파일에는 덤프 시작 시각을 기록합니다. 백업 시각이 기록된 백업이 하나도 없으면 S3에 확인 파일이 올라온 시각을 사용합니다. 같은 대상의 복구를 재실행할 때는 기록에 남은 백업을 다시 사용합니다. 백업을 직접 선택하려면 `--backup-id BACKUP_ID`를 사용합니다.

`--latest`를 처음 실행할 때는 관리 IAM에 해당 버킷의 `s3:ListBucket` 권한이 필요합니다. `s3:prefix` 조건은 `backups/`로 제한할 수 있습니다. [Amazon S3 ListObjectsV2](https://docs.aws.amazon.com/AmazonS3/latest/API/API_ListObjectsV2.html)

`--apply`를 생략하면 복구 대상, 백업 ID와 백업 생성 시각을 조회할 수 있습니다. 복구 단계는 설정 파일 옆 `database-recovery-status.json`에 쓰이고, Compose 관리 API는 이 파일을 읽습니다. 운영 화면에 선택한 백업의 생성 시각과 복구 단계가 표시됩니다. FastAPI 연결 판정은 예시 앱이 실제 SQL 조회에 성공한 응답에서 가져옵니다.

`MGMT_ENV=prod`로 실행하고 관리 PostgreSQL 연결을 설정하면 `app.db_recovery --apply`의 단계가 사고별로 저장됩니다. Compose의 `db-recovery`가 이 설정을 주입합니다. 호스트에서 실행할 때는 `MGMT_DB_DSN` 또는 관리 DB 접속 변수를 사용합니다. 목표값은 `MGMT_DR_RTO_SECONDS`, `MGMT_DR_RPO_SECONDS`에서 읽어 최초 감지 시점에 저장합니다.

복구 시간은 EC2 중지·종료 감지부터 ALB에서 해당 복구 EC2의 SQL 조회 성공을 받은 시각까지입니다. DNS 확인 후의 요청만 종료 시각 판단에 사용합니다. 백업 기준 손실 추정치는 사용한 백업의 `pg_dump` 시작 시각과 감지 시각의 차이입니다. 시각 정보가 없는 백업은 미확인으로 표시합니다.

Route 53이 변경 요청을 받으면 그 ID를 복구 기록에 남깁니다. `INSYNC` 확인 전에 작업이 끊겼다면 같은 대상과 백업으로 재실행합니다. 기존 요청의 전파를 다시 확인하고, 현재 DNS가 복구 주소를 가리키는지 조회합니다. 요청 ID 없이 복구 주소가 발견되면 복구 DB에 저장된 백업 식별자와 앱 계정의 SQL 조회를 확인한 뒤 **레코드 확인**을 표시합니다. 활성 복구 기록과 다른 백업은 이 경로로 전환할 수 없습니다. [Route 53 변경 상태](https://docs.aws.amazon.com/Route53/latest/APIReference/API_GetChange.html)

#### 운영 DB EC2 감시

서비스 배포와 첫 백업이 끝난 뒤, 시연 전에 Linux MGMT에서 `--watch`로 실행합니다. 등록된 운영 EC2의 상태를 5초 간격으로 조회합니다. AWS에서 `stopped`나 `terminated`를 확인하면 백업 선택과 복구를 시작합니다. 종료된 인스턴스가 조회에서 사라진 경우에는 위의 VPC·AZ·기존 IP 검증을 적용합니다. 한 번의 복구 작업이 끝나면 명령이 종료됩니다. [EC2 인스턴스 상태](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-instance-lifecycle.html)

EC2 조회의 일시적 연결 오류는 간격을 늘리며 최대 5회 재시도합니다. DNS 변경 직전과 전파 확인 후에도 운영 DB의 중지 상태를 확인합니다. 복구 DB에서 쓰기를 받기 시작하면 운영 DB는 데이터 재동기화나 폐기가 끝날 때까지 중지 상태를 유지합니다.

```bash
ANSIBLE_VAULT_PASSWORD_FILE=/path/to/vault-password \
uv run --locked --group ops python -m app.db_recovery \
  --config ../deploy/ops/inventory/database-recovery.json \
  --inventory ../deploy/ops/inventory/deployment.json \
  --variables /path/to/workloads.vault.yml \
  --latest --watch --apply
```

무인 실행에서는 MGMT 계정이 읽을 수 있는 Vault 암호 파일을 지정합니다. 화면에서는 **복원 중**부터 DNS 전환과 FastAPI 연결 확인까지 같은 복구 상태를 조회합니다. [Ansible Vault 암호 파일 설정](https://docs.ansible.com/ansible/latest/reference_appendices/config.html#default-vault-password-file)

Terraform 출력에 VPC ID가 있으면 감시 상태를 복구 실행 이력과 별도 파일에 기록합니다. 관리 API는 `/api/database/recovery-watch`로 이 상태를 제공합니다. 정상 감시 신호가 오래 갱신되지 않으면 화면에서 이를 표시합니다. Compose는 `--vault-password-file`과 컨테이너의 검증된 SSH 파일 경로를 사용하며, Vault를 읽을 수 있는지 먼저 확인합니다. [Compose로 감시 시작](management.md#postgresql-복구-감시)

#### 기존 복구 확인서로 DNS만 전환

Ansible 복구 작업이 확인서를 올린 뒤, MGMT에서 Terraform의 `database_recovery` 출력을 사용합니다. 운영 EC2의 중지 또는 종료 상태, 복구 인스턴스의 프로젝트·AZ, 원본 백업과 확인서를 확인한 후 사설 A 레코드를 전환합니다.

```bash
uv run --locked python -m app.db_cutover --config database-recovery.json --target RECOVERY_EC2_ID --backup-id BACKUP_ID
uv run --locked python -m app.db_cutover --config database-recovery.json --target RECOVERY_EC2_ID --backup-id BACKUP_ID --apply
```

첫 명령은 현재 값과 복구 대상만 조회합니다. 적용에는 `ec2:DescribeInstances`, 프로젝트 백업·확인서의 `s3:GetObject`, 사설 영역의 `route53:GetHostedZone`, `ListResourceRecordSets`, `ChangeResourceRecordSets`, `GetChange` 권한이 필요합니다. 전환 후에는 구성도의 PostgreSQL 연결 대상이 복구 노드로 바뀌는지 확인합니다.

## 운영 지표

`GET /api/metrics/nodes/{node_id}`는 선택한 노드의 최근 15분 지표를 조회합니다. AZ별 운영 환경은 `MGMT_PROMETHEUS_SSM_DIR`에 등록된 해당 AZ의 읽기 전용 Prometheus 경로를 사용합니다. 기존 단일 Prometheus를 외부에서 운영하는 환경에서는 아래 환경 변수를 사용할 수 있습니다.

```dotenv
MGMT_PROMETHEUS_URL=https://prometheus.example.internal
MGMT_PROMETHEUS_NODE_LABEL=instance_id
MGMT_PROMETHEUS_PROJECT_LABEL=project
```

Prometheus가 EC2를 탐색한다면 대상 설정에 다음 라벨을 추가합니다. `Project` 태그는 관리 API의 `MGMT_AWS_PROJECT`와 같은 값을 사용합니다.

```yaml
relabel_configs:
  - source_labels: [__meta_ec2_instance_id]
    target_label: instance_id
  - source_labels: [__meta_ec2_tag_Project]
    target_label: project
```

수집기에서 `display_name`이나 `unit` 라벨을 내려주면 화면에도 사용합니다. `MGMT_METRICS_DISPLAY_FILE`에 JSON 파일을 지정하면 라벨이 일치하는 지표에 표시 이름, 단위와 차트의 기본 위치(`trend`, `usage`, `samples`)를 추가할 수 있습니다. 수집기의 표시 이름과 단위가 우선합니다. 파일 설정에 포함되지 않은 지표도 조회와 선택이 가능합니다. 수집값이 없거나 지표 소스에 연결되지 않으면 화면에서 해당 상태를 표시합니다. [Prometheus HTTP API](https://prometheus.io/docs/prometheus/latest/querying/api/)

### 서비스 헬스체크

`GET /api/metrics/service-health`는 같은 프로젝트의 헬스체크 결과를 반환합니다. 수집기에서 내보내는 0/1 게이지 이름과 실제 서비스 이름을 담은 라벨을 지정합니다. `check_kind="collector"`로 기록된 시계열은 수집기 연결 상태로 반환하며, 나머지 시계열은 서비스 상태로 반환합니다.

```dotenv
MGMT_PROMETHEUS_HEALTH_METRIC=service_health
MGMT_PROMETHEUS_SERVICE_LABEL=service
```

예를 들어 `service_health{instance_id="i-…",project="…",service="FastAPI"} 1`은 FastAPI 정상, `0`은 장애입니다. 노드와 프로젝트 라벨은 지표 API와 동일합니다. 45초 이내에 수집된 샘플만 사용하며 나머지는 화면에서 미수집으로 표시합니다. HTTP나 DB readiness 검사 결과를 사용하면 프로세스가 실행 중인 상태에서도 서비스 장애를 표시할 수 있습니다. 시연 환경은 5초 수집 주기로 설정하면 화면에서도 5초마다 조회됩니다. [PromQL timestamp](https://prometheus.io/docs/prometheus/latest/querying/functions/#timestamp)

## 테스트

```bash
uv run python -m unittest discover -s tests -v
```

## CCE 점검 및 보고서

관리 애플리케이션에 전용 PostgreSQL 데이터베이스와 역할을 제공합니다. 점검 결과는 피점검 애플리케이션 DB와 분리된 관리 DB에 저장합니다. 프런트의 **스크립트 동기화**가 설정된 저장소의 지정 커밋을 가져오고, **점검 실행**이 선택한 노드별 작업을 PostgreSQL에 등록합니다. API와 별도로 실행하는 워커가 Ansible 플레이북을 실행합니다.

```dotenv
MGMT_DB_DSN=postgresql://USER:PASSWORD@DB_HOST/DATABASE
MGMT_AUDIT_REPO=/path/to/approved/audit-checkout
MGMT_AUDIT_REVISION=APPROVED_40_CHARACTER_GIT_COMMIT
MGMT_AUDIT_NODES=/path/to/audit-nodes.json
MGMT_AUDIT_KNOWN_HOSTS=/path/to/known_hosts
```

`MGMT_AUDIT_REPO`는 승인된 원격이 `origin`으로 등록된 로컬 Git 저장소입니다. 통상적인 Git 인증을 관리 서버에 설정합니다. 워커는 승인한 Git 커밋의 파일을 사용합니다. 공개키 SSH와 비대화형 sudo가 가능한 계정을 노드별로 등록합니다. 호스트 키는 신뢰할 수 있는 경로에서 확인하고 대상 ID를 별칭으로 `MGMT_AUDIT_KNOWN_HOSTS`에 등록합니다. 관리 서버 SSH 에이전트를 사용하거나 `MGMT_AUDIT_SSH_KEY`로 관리용 개인키 경로를 지정합니다.

AWS 대상은 Terraform의 `audit_nodes` 출력에서 가져옵니다. VMware 대상은 같은 형식으로 작성하고 `MGMT_AUDIT_VMWARE_NODES`로 추가할 수 있습니다. 노드 ID는 서로 달라야 합니다.

AWS 결과의 식별자는 Terraform에서 받은 EC2 인스턴스 ID입니다. 새 인프라를 적용한 뒤 `sync-terraform.py`로 점검 대상을 다시 등록하면, 같은 이름이나 IP를 재사용했어도 새 ID는 점검 결과가 없는 상태에서 시작합니다. 목록, 상세 조회, 재점검은 현재 등록된 ID와 등록 설정이 일치하는 결과를 사용합니다.

```json
{
  "vm-lab-id": {
    "name": "실습 노드",
    "address": "192.0.2.25",
    "ssh_user": "ubuntu",
    "ssh_port": 2222,
    "allow_auditd_repair": true,
    "scap": {
      "datastream": "/usr/share/xml/scap/ssg/content/ssg-ubuntu2404-ds.xml",
      "profile": "SET_THE_PROFILE_ID_FROM_OSCAP_INFO"
    }
  }
}
```

`scap`은 선택 사항입니다. 대상 OS에 맞는 데이터스트림에서 `oscap info`로 프로파일을 확인합니다. 점검 화면에서는 서버별 자동 선택 또는 Unix, Web, DB 중 하나를 지정할 수 있습니다. 등록된 점검 스크립트를 갱신한 뒤 승인한 Git 커밋을 `MGMT_AUDIT_REVISION`에 지정합니다.

워커는 고정 커밋의 플레이북과 체크 파일을 가져옵니다. Ansible이 OS·서비스 확인, 스크립트 전송, 점검, 결과 수집 단계에 진입하면 작업의 `progress`를 갱신합니다. 결과에는 등록 IP와 항목별 판정 근거 및 조치 안내가 저장됩니다. 항목별 스크립트 형식은 [Ansible 점검 문서](../../ansible/audit/README.md)에서 확인합니다.

관리 DB는 서버별 최신 완료 결과 한 건을 유지합니다. 전체 점검은 전체 결과를 갱신하고, 서비스별 점검은 같은 등록과 점검 커밋에서 해당 범위의 판정만 교체합니다. 항목마다 점검 시각을 기록합니다. 최근 실행이 실패하면 화면에서 실패와 마지막 완료 결과를 함께 확인할 수 있습니다. 감사 서비스 자동 조치는 저장된 현재 결과의 취약 판정과 등록된 권한을 확인한 뒤 감사 서비스가 포함된 범위를 다시 점검합니다.

Nginx `WEB-16` 변경 계획은 고정 Git 커밋에 관리 화면용 `remediate-kisa.yml`과 스크립트가 포함되면 사용할 수 있습니다. 워커는 계획 조회 시 설정을 읽고, 적용 시 노드 등록·점검 커밋·현재 점검 ID와 설정 지문을 검증합니다. Nginx 재점검이 완료되면 같은 노드의 최신 보고서를 갱신합니다. `report.findings[].assessment`의 `automatic`, `manual`, `not_applicable`, `error` 값은 판정 방식을 나타냅니다. 기존 결과의 `assessment`는 비어 있을 수 있습니다.

기존 비교용 보고서가 있는 DB에서 초기화 명령을 실행하면 서버별 최신 결과로 정리됩니다. 같은 등록과 커밋에서 점검한 범위별 판정은 최신 결과에 반영됩니다.

```bash
uv run --env-file .env python -m app.audit_worker --init-only
uv run --env-file .env python -m app.audit_worker
```

초기화는 관리 DB에 전용 테이블과 인덱스를 생성합니다. 워커는 `ansible-playbook`과 `git`을 Linux MGMT의 PATH에서 사용합니다. 관리 API와 화면은 관리자가 접속하는 VPN 내부에서 서빙합니다. `ALBATROSS_AUDIT_TEST_DSN`에 별도 테스트 DB를 지정하면 Git 동기화, 큐, 결과 보존 및 조치 전후 비교를 PostgreSQL 통합 테스트로 검증할 수 있습니다.
