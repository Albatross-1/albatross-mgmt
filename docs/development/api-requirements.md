# Albatross 관리 API PRD

## 목적

관리 화면에 AWS·VMware 인벤토리, 지표, CCE 현재 결과와 복구 사고를 제공한다. 점검 요청은 PostgreSQL의 작업으로 등록하고 워커가 Ansible을 실행한다. 복구 작업과 관측 API가 남긴 실제 증거로 장애 타임라인을 구성한다.

## 구현 순서와 범위

- 첫 연결 대상은 두 독립 AWS 스택의 선택과 AWS·ALB 구성도 조회다. 운영 화면은 실행 이력과 실제 관측값을 읽고, 배포와 장애 시연 조작은 데모 환경에서 모의한다.
- 운영 화면에서 서버에 등록한 Terraform 상태에 한해 구성과 삭제를 실행한다. 장애 주입, 수동 DB 복구, 패킷 재생과 트래픽 캡처는 범위 밖이다.

## 조회 계약

| API | 응답과 기준 |
| --- | --- |
| `GET /api/health` | 실행 환경을 확인한다. |
| `GET /api/auth/session`, `POST /api/auth/login`, `POST /api/auth/logout`, `POST /api/auth/password` | 콘솔 계정 확인, 로그인, 로그아웃, 비밀번호 변경을 처리한다. |
| `GET /api/stacks` | `{stacks, default_stack_id}`를 반환한다. 각 스택은 `stack_id`, `display_name`, `os`, `project`, `region`, `vpc_id`, `vpc_status`를 제공한다. |
| `GET /api/aws/resources/summary` | 등록 리전별로 관리 계정의 VPC·서브넷·EC2·NAT·ELBv2 개수를 반환한다. |
| `GET /api/aws/free-tier-usage`, `POST /api/aws/free-tier-usage/refresh` | 현재 청구월의 무료 한도 사용량과 선택적 Free Tier 크레딧 잔액을 읽고 운영자의 명시적 요청으로만 갱신한다. |
| `GET /api/stacks/{stack_id}/console/stream` | 운영 배포 화면 하단의 읽기 전용 콘솔에 기존 실행의 시작·종료와 공개 가능한 콘솔 출력을 SSE로 제공한다. |
| `GET /api/stacks/{stack_id}/expected-topology` | 공개용 Terraform 기대 구성과 논리 키·AWS ID 매핑을 반환한다. |
| `GET /api/stacks/{stack_id}/database-backup` | 검증한 Terraform 상태로 스택 VPC와 백업 대상 버킷을 확인한다. S3 매니페스트의 원본 EC2·프로젝트·백업 ID와 실제 덤프 크기가 일치하면 최신 백업 시각과 원본 EC2를 제공한다. 등록된 타이머 관측이 같은 VPC와 운영 DB EC2에 속하면 `schedule`도 제공한다. 미구성·백업 없음·조회 불가를 구분한다. |
| `GET /api/stacks/{stack_id}/terraform/runs`, `GET /api/stacks/{stack_id}/terraform/runs/{run_id}` | 관리 DB에 적재한 Terraform 실행과 순서가 보존된 이벤트를 조회한다. |
| `GET /api/stacks/{stack_id}/terraform/source`, `POST .../terraform/source/plans`, `GET .../terraform/source/plans/{plan_id}` | 인프라 구성 목록에서 선택한 `configuration_id`의 원본을 트리용 상대경로와 함께 조회한다. 루트 파일의 편집 초안을 격리 환경에서 계획하고 구성 ID와 Terraform 출력·파일·줄 진단을 반환한다. |
| `GET /api/stacks/{stack_id}/terraform/variables`, `POST .../plans`, `GET .../plans/{plan_id}`, `POST .../plans/{plan_id}/confirm` | 허용 변수 값을 편집하고 서버가 저장한 계획을 검토·승인한다. |
| `GET /api/stacks/{stack_id}/service-logs?service=web\|api\|db\|proxy` | 인증된 운영자가 등록 스택의 서비스별 로그 스냅샷을 조회한다. |
| `GET /api/stacks/{stack_id}/nodes/{node_id}/logs` | 인증된 운영자가 AWS 노드의 실제 AZ에 등록된 Loki에서 최근 로그를 읽는다. |
| `GET /api/inventory/aws?stack_id=…`, `GET /api/inventory/vmware` | 선택 스택의 리전·`Project` 태그에서 확인한 VPC와 실제 리소스 및 등록된 VMware 노드를 전달한다. AWS `Name`이 비어 있으면 화면에서 해당 리소스 ID를 사용한다. |
| `GET /api/metrics/management-host` | 로그인한 관리 콘솔에서 현재 VMware 게스트의 CPU 사용률, RAM 사용량·전체 용량과 관측 시각을 조회한다. |
| `GET /api/metrics/nodes/{node_id}` | 선택한 AWS 노드의 최근 시계열과 수집 시각을 제공한다. AZ 모드에서는 같은 AZ에 등록한 Prometheus만 조회한다. |
| `GET /api/metrics/service-health`, `GET /api/metrics/vmware-targets` | 관측된 서비스 상태와 수집기 상태를 구분한다. 등록된 VMware 노드의 수집 주소를 Prometheus에 제공한다. |
| `GET /api/traffic/alb?stack_id=…` | 선택 스택의 VPC에서 ALB 서브넷·리스너 규칙·대상 그룹·등록 대상 상태·프로브 결과를 제공한다. 등록된 활성 퍼블릭 ALB의 `/healthz`가 같은 VPC에서 실행 중인 Web EC2로 확인되면 `example_origin`도 제공한다. |
| `GET /api/stacks/{stack_id}/example/nginx/{resource}` | 격리된 스택별 로컬 게이트웨이 호스트에 예시 웹의 허용된 문서와 정적 파일을 제공한다. 활성 ALB와 Web EC2 응답을 재확인하고 설정된 서비스 이름으로 TLS를 검증한다. |
| `GET /api/operations/runs?vpc_id=<VPC ID>` | 지정 VPC에서 관측한 Ansible 배포·복원 실행을 `{ "runs": [...] }`로 제공한다. 프런트는 5초마다 조회한다. |
| `GET /api/database/recovery`, `GET /api/database/recovery-watch` | 백업 복원·DNS 전환 결과와 복구 감시 상태를 제공한다. |
| `GET /api/incidents`, `GET /api/incidents/{incident_id}` | 환경과 프로젝트의 사고 요약 및 시각순 이벤트를 제공한다. 사고 상세에는 복구 EC2 ID와 일치하는 최신 CCE 결과를 연결한다. |

## 콘솔 인증

- 운영 API는 서버에서 세션을 검증한다. 헬스체크는 공개 상태를 유지한다. 예시 NGINX는 기존 별도 로컬 호스트에서 제한된 공개 정적 경로를 유지한다. Prometheus는 별도 토큰으로 VMware 대상 조회에 접근한다.
- 최초 `albatross` 계정은 런타임 시크릿으로 한 번 초기화한다. 비밀번호 해시와 세션 토큰 해시는 관리 PostgreSQL에 저장한다. 변경 요청은 현재 비밀번호를 확인하고 새 비밀번호 12~128자를 받아 변경한 뒤, 현재 쿠키를 갱신하고 이전 세션을 폐기한다.
- 로그인과 변경 요청은 동일 출처를 확인한다. 쿠키는 `HttpOnly`·`SameSite=Strict`이며 TLS에서 `Secure`가 적용된다. 배포 콘솔 SSE는 열린 연결의 세션도 다시 확인한다.
- 개인 팀 VM의 호스트 루프백 또는 그 주소로 향하는 기존 SSH 포워딩에서만 전용 Unix 소켓으로 비밀번호 복구를 제공한다. 일반 게이트웨이와 TCP API에는 복구 주소를 등록하지 않는다. 소켓에 도달한 요청에도 등록된 브라우저의 Host와 변경 요청의 동일 출처를 확인한다.
- 전용 `GET /api/auth/password/recovery`가 `{"enabled":true}`를 반환하면 로그인 화면에 복구를 표시한다. `POST /api/auth/password/reset`은 `new_password` 12~128자를 받고 기존 해시 정책으로 계정의 암호를 바꾸며, 같은 트랜잭션에서 이전 세션을 모두 폐기한다. 성공은 `204`이며 새 암호로 다시 로그인한다. 기존 인증 DB와 계정을 사용한다.

## 스택 범위와 실측 구성

- `MGMT_STACKS_FILE`에 등록한 스택은 VPC 생성 전부터 고정된 `stack_id`로 선택한다. 등록 파일을 사용하는 운영 조회의 기본 범위는 `default_stack_id`다. 미등록 ID는 `404`다. 기존 단일 프로젝트 환경변수와 Ansible의 `vpc_id` 전용 조회를 지원한다. 사고 및 복구 상태는 선택적으로 `vpc_id`까지 제한할 수 있다.
- 리전과 `Project` 태그에 일치하는 VPC를 AWS에서 확인하면 `vpc_id`와 `vpc_status: observed`를 반환한다. VPC가 아직 없으면 `not_created`, 권한·연결·범위 오류면 `unavailable`, AWS 조회를 수행하지 않는 환경이면 `not_checked`다. 최초 배포 전에는 안내 상태를 표시한다.
- 홈 리소스 요약은 등록 리전에서 계정 단위로 EC2·ELBv2 Describe만 사용한다. 리전별 응답은 60초 동안 재사용하고, 조회 실패를 0건으로 표시하지 않는다.
- 홈 무료 한도 GET은 AWS 호출 없이 관리 PostgreSQL의 등록 계정·UTC 현재 청구월 스냅샷을 읽는다. 새로고침 POST만 무료 AWS API로 계정과 모든 사용량 페이지를 확인한다. 같은 계정의 요청을 직렬화하며, 전체 페이지와 DB 저장이 성공한 경우에만 마지막 정상 자료를 갱신한다. 0건 성공과 미조회를 구분하고 이전 청구월은 현재 월로 표시하지 않는다.
- 사용량 수집이 완료되면 같은 계정의 `GetAccountPlanState`에서 Free Tier 크레딧 잔액·통화를 읽고 수집 시각과 함께 같은 스냅샷에 저장한다. 크레딧 조회가 실패하거나 값이 없으면 `credit.status=unavailable`과 `null`을 저장하되 수집한 사용량은 제공한다. 확인된 잔액 0과 미조회 상태를 구분한다. 사용된 크레딧 및 청구액은 AWS Billing 콘솔로 안내한다.
- AWS 인벤토리는 서브넷의 AZ와 유효 `route_table_id`, IPv4·IPv6 기본 경로의 대상 ID·타입·상태, IGW의 VPC 연결, NAT의 상태·소속 서브넷, EC2의 서브넷과 역할을 제공한다. 라우트 연결 전환 중 유효 경로가 불명확하면 해당 서브넷은 `unknown`으로 표시한다. 게이트웨이 수집 성공 후 빈 목록과 조회 불가를 `gateway_status`로 구분한다.
- NAT의 `availability_mode`는 AWS가 제공한 `zonal` 또는 `regional`이다. AWS 응답에 필드가 없으면 null을 제공한다.
- 스택의 선택 설정 `database_backup_schedule_file`은 DB EC2의 `albatross-db-backup.timer`에서 읽은 `vpc_id`, `source_instance_id`, `status`, `on_calendar`, `enabled`, `next_run_at`, `observed_at` JSON을 가리킨다. 타이머 설정과 최근 S3 백업 결과는 서로 다른 관측으로 취급한다.
- ALB의 스킴·상태·서브넷·리스너 ARN과 대상 그룹·등록 대상은 선택 VPC의 AWS 응답으로 제공한다. 구성도는 배포 중 확인된 리소스와 연결선부터 채운다. Terraform 기대 구성은 논리 키와 AWS ID의 매핑에 사용한다. Terraform 실행 상태, AWS 리소스 관측, 서비스 준비는 각 출처의 근거를 따른다.
- 노드 개요는 선택한 EC2 한 대의 동일 시각축에서 CPU·메모리 `%`와 RX/TX `B/s`를 제공한다. 측정값이 없으면 `null`이며 관측·누락·조회 불가 상태를 구분한다. 전체 탭은 이 노드의 CPU·메모리·같은 시각의 RX+TX를 겹쳐 표시한다. 네트워크 비율 기준은 실측 링크 용량이며, 용량 정보가 없으면 표시 구간 최고값을 썼음을 화면에 명시한다.
- Terraform 실행과 이벤트는 신뢰한 실행기의 공개용 자료를 관리 DB에 적재한다. 스택·외부 실행 식별자, 실행 UUID와 이벤트 시퀀스로 이력을 분리하고 재전송을 처리한다. FE는 진행을 5초마다 조회하고 새로고침 시 서버 이력에서 복원한다. 연결 오류 시 같은 스택·VPC의 마지막 정상 응답과 관측 시각을 표시한다.
- 기대 구성 파일이 없는 등록 AWS 실행기는 검증된 로컬 상태에서 화면이 대조할 리소스 ID와 서브넷의 라우팅 테이블 연결을 반환한다. 각 항목은 해당 스택과 등록 구성 지문에 속한다. Terraform 상태 파일 원문, 출력값, 다른 속성은 응답에 포함하지 않는다.
- `GET /api/stacks/{stack_id}/terraform/execution`에서 실행기 등록·진행 상태와 `variable_editing_enabled`를 조회한다. 변수 편집 스택은 `POST .../apply` 대신 저장 계획 승인으로 적용한다. 기존 스택은 요청 UUID를 받는 Apply 흐름을 유지한다. 삭제는 기존 `.../destroy-plans` 생성·조회·승인 흐름을 사용한다.
- 허용 변수는 `ingress_desired_count` 정수 2~4이며 기본값은 2다. 등록된 HCL과 운영 state를 그대로 사용하고 초안 값만 고정 Terraform 인자로 넘긴다. 스택·계정·리전·구성 지문·state lineage와 serial 및 파일 지문·변수 초안·계획 파일과 관련 로컬 아티팩트 지문이 일치하고 5분 안에 승인한 저장 계획만 적용한다. 확인 요청을 재전송해도 같은 실행이 반환된다. 성공한 변수 값은 스택 lineage의 영속 실행 디렉터리에 남긴다.
- 구성 계획은 `planning`, `ready`, `failed`를 구분한다. 준비된 계획에는 만료 시각과 공개 가능한 리소스 주소·동작 목록을 제공한다. 변경 없는 계획은 빈 목록이며 명시적으로 확인할 수 있다. 계획 생성은 인프라 수정이나 실행 성공을 의미하지 않는다. 승인 후에는 반환된 실행 UUID로 기존 실행 이력과 콘솔을 조회한다.
- 구성 계획에 삭제, 교체, 리소스 이전이나 가져오기가 포함되면 실행을 막는다. 삭제는 계획 작성 후 5분 안에 승인할 수 있다. 적용 전에 스택 등록, 상태, AWS 계정, 계획 파일 해시와 최신 삭제 계획을 대조한다. 새로 조회한 HTTP 데이터 소스의 응답 `Date` 헤더만 달라졌다면 이전 계획을 유효하게 본다. 응답 내용, 다른 헤더, 리소스 변경은 계속 대조한다. 실행 경로와 계획 원문은 API에서 제공하지 않는다.
- 원본 조회는 등록한 루트와 하위 폴더의 `.tf`·`.tf.json` 원문과 루트 기준 상대경로를 제공한다. 루트 파일에만 `editable: true`를 반환하며 편집 기준 리비전과 초안 계획은 해당 파일을 기준으로 구성한다. 하위 파일만 있는 스택은 원문을 읽을 수 있다. 로컬 소스가 없을 때만 고정 원격과 운영자가 등록한 ref를 임시 디렉터리에서 조회한다. 숨김 디렉터리와 심볼릭 링크를 따라가지 않으며 운영 state, 실제 tfvars, SSH 키와 인증서 파일은 원본 목록 밖에 둔다.
- 원문 초안은 별도 소켓 워커의 임시 루트에서 고정 제공자 미러, 합성 입력, 네트워크 격리 조건으로 실제 `terraform plan -refresh=false`를 실행한다. 화면은 현재 AWS와 비교하지 않는 계획임을 표시하고, Terraform stdout/stderr와 파일·줄 정보를 보존한다. 초안 계획은 승인 Apply에서 사용할 수 없으며 등록된 운영 루트는 기존 변수 계획 승인과 삭제 계약으로 관리한다.

### 관리 VM과 AWS AZ별 모니터링

- 관리 VM 현재값 API는 기존 콘솔 세션을 확인하고 AWS 인증 및 스택 선택 없이 동작한다. Compose는 호스트 `/proc/stat`과 `/proc/meminfo`를 각각 API의 `/run/albatross-host/stat`과 `/run/albatross-host/meminfo`에 읽기 전용으로 마운트하고 `MGMT_HOST_PROC_DIR=/run/albatross-host`를 설정한다. 응답의 `status`는 `ready`, `warming_up`, `unavailable`이며 `observed_at`은 UTC다. 첫 CPU 구간은 `cpu_percent=null`이다. `memory_used_bytes`는 `MemTotal - MemAvailable`이고 `memory_total_bytes`와 함께 제공한다. 읽지 못한 항목과 전체 미확인 시각은 각각 `null`이다.
- AWS 인벤토리의 EC2 `state`는 AWS 수명주기다. `aws_status_checks`의 `system`과 `instance`는 AWS 검사 원값을 보존하고 `status`로 `observed`, `unavailable`, `permission_denied`, `not_applicable`을 구분한다. 서버는 확인한 VPC의 실행 중인 인스턴스 ID를 `ec2:DescribeInstanceStatus`로 조회한다. 검사 권한이 없어도 인벤토리와 수명주기는 제공한다.
- `MGMT_PROMETHEUS_SSM_DIR=/run/albatross-prometheus-ssm`을 설정하면 읽기 전용 디렉터리의 `status.json`과 등록 Unix 소켓을 사용한다. API는 선택 스택·리전·AWS 실측 VPC·노드의 전체 AZ를 대조하고 90초 이내의 등록을 받아들인다. A와 C의 소켓은 독립적이다. B와 etcd 감시자는 `not_monitored`이며 다른 스택이나 미등록 노드의 차트는 `404`다. 기존 단일 Prometheus URL은 이 변수가 비어 있을 때 사용한다.
- AZ 모드에서 노드 지표의 `monitoring`과 서비스 헬스의 `az_status`, `node_status`는 `observed`, `preparing`, `awaiting_samples`, `unavailable`, `permission_denied`, `not_monitored` 및 기계 판독용 `reason`을 제공한다. 확인된 VPC가 없으면 서비스 헬스는 빈 목록과 상태 맵을 반환한다. VPC를 조회할 수 없으면 기존 AWS 오류 응답을 사용한다. 연결 실패의 상태 응답은 지표를 비우며 서비스 결과는 성공한 AZ를 보존한다.
- 팀 Amazon 대상은 Prometheus의 `job=telegraf`, `instance_id`, `az`를 사용한다. 프로젝트 라벨이 없는 표본은 AWS·SSM 범위 검증과 정확한 AZ/EC2 ID 대조가 끝난 뒤 해석한다. `service_health`는 최신 `up=1`인 같은 노드의 서비스 확인이며 `up` 자체는 Telegraf 수집기 확인이다. 배포·중지 여부는 기존 배포 상태에서 읽는다. 서비스 증거가 없으면 표본 대기 또는 조회 불가로 표시한다.
- A/C 모니터링 EC2의 서비스 상태는 동일 AZ Prometheus의 `up` 표본에서 검증된 EC2의 사설 IP·포트에 해당하는 Prometheus·Grafana·Loki만 읽는다. 프로세스 상주 메모리와 스크레이프 표본은 노드 지표의 선택형 `process_series`로 반환하며 EC2 호스트 지표와 구분한다.
- AWS 노드 로그는 같은 스택·VPC·AZ의 Loki 소켓에서 최근 30분 최대 200줄을 조회한다. 수집 로그의 `instance_id`가 현재 EC2 ID와 일치해야 하며, `az` 또는 `project` 라벨이 있으면 인벤토리의 범위와 일치해야 한다. 성공한 빈 응답은 `observed`와 빈 `sources`, 연결 대기·조회 불가·권한 부족·범위 밖은 상태와 빈 `sources`로 반환한다. AWS B/etcd는 조회 대상에서 제외한다. 미등록 또는 다른 스택의 노드는 404다. 새로고침도 같은 GET이며 VMware·ALB 스냅샷의 기존 계약을 유지한다.

### 호스트 Terraform 구성 폴더와 재실행 결과

- 선택된 등록 스택의 `GET /api/stacks/{stack_id}/terraform/configurations`는 기본 구성, 운영자가 지정한 로컬 디렉터리의 직접 하위 Terraform 폴더, 현재 적용에 사용한 구성 ID를 반환한다. 스택과 VPC 추가 등록은 포함하지 않는다.
- `POST .../configuration-plans`는 `{configuration_id}`로 해당 스택의 현재 state와 AWS를 읽는 Plan을 만들고, `GET .../configuration-plans/{plan_id}`는 `planning`, `ready`, `no_changes`, `failed`와 공개용 주소·동작을 반환한다. `ready` 계획은 `POST .../configuration-plans/{plan_id}/confirm`에서 승인하며 같은 요청은 동일 실행을 반환한다.
- 폴더, 적용 입력, state lineage·내용, 계획 바이너리와 만료 시각을 대조한다. 커스텀 소스는 전용 작업 디렉터리에 보관하며 스택의 등록 state와 공유 잠금을 사용한다. Apply에 삭제·교체·가져오기·리소스 이동을 허용하지 않는다. 선택된 구성의 결과가 반영된 뒤 삭제도 같은 구성과 state를 사용한다.
- `no_changes`와 삭제 대상이 없는 Plan은 콘솔에 결과를 남긴다. Ansible은 실행 시각에 다시 관측해 이미 가동 또는 중지 상태이면 `already_running` 또는 `already_stopped`로 마치고 변경 명령을 보내지 않는다. 실행 중의 작업 충돌 차단과 실제 삭제 확인을 유지한다.
- 팀 Compose의 `worktree` 구성은 읽기 전용으로 마운트된 현재 Git 체크아웃에서 선택 스택의 소스를 스냅샷으로 만든다. 등록된 VM의 변수·state를 사용하며, 저장 Plan 승인 전 소스와 state 변경을 검사한다.
- 개인 VM에서 Ansible 작업 트리를 명시적으로 켜면 같은 배포 엔드포인트가 요청할 때의 소스를 실행 기록에 고정한다. 호스트 워커는 일치하는 스냅샷으로 가동하고, 주기 점검은 설치된 커밋의 프로브를 사용한다. 고정 지문을 사용하는 기존 배포는 기존 흐름을 유지한다.

## Ansible 배포와 복원 진행

### 등록 스택의 Ansible 서비스 배포

| 경로 (`/api/stacks/{stack_id}/ansible` 기준) | 계약 |
| --- | --- |
| `GET /deployments` | 스택의 등록 배포 버전 `source_revision`과 각 실행이 사용한 버전 및 단계 목록을 반환한다. |
| `POST /deployments` | 운영 세션에서 UUID `Idempotency-Key`와 선택적 `retry_of`를 보내면 서버 설정의 배포 버전을 고정해 실행을 등록한다. |
| `GET /deployments/{run_id}` | 스택에 속한 실행의 상태, 실행에 사용된 버전, 확인된 VPC와 VPN, 순서가 있는 단계 이벤트를 반환한다. 이전 승인본의 실행도 당시 버전과 함께 조회할 수 있다. |

- 웹 원문 편집, 검증 및 승인 저장 API는 철회됐다. 변경 요청은 운영 세션, 동일 출처와 `X-Albatross-Ansible: 1`을 확인한다.
- 같은 스택의 같은 키와 요청 본문은 현재 배포 버전이 바뀌어도 기존 실행 ID를 반환한다. 같은 키에 다른 재시도 대상은 409다. 이전 실행을 재시도할 때는 같은 스택의 실패 ID와 새 키를 사용하며 현재 서버 버전을 실행한다.
- 실행기는 등록된 소스의 해시를 대조한 뒤 전체 `deploy.yml`을 실행한다. 같은 스택은 한 번에 하나만 실행하고 중단된 배포를 자동으로 다시 실행하지 않는다.
- 기존 `/api/stacks/{stack_id}/console/stream`의 `tool=ansible` 이벤트는 같은 실행 UUID를 사용한다. 기존 VPC별 Ansible·복구 조회를 유지하고 서버 자격 증명과 원시 stdout/stderr를 응답에 싣지 않는다.

### 인프라와 서비스 수명 주기

- `GET /ansible/deployments`는 기존 실행 이력과 함께 `lifecycle`의 상태, 확인 시각, VPC, 가동·중지 가능 여부와 근거 코드를 반환한다. `POST /ansible/deployments`는 `action=start|stop`을 받으며 이전 클라이언트의 기본값은 `start`다. 멱등성은 스택, 요청 ID, 작업과 재시도 대상에 적용한다.
- 인증된 서비스 요청은 Terraform과 같은 스택 잠금에서 현재 state와 배포 대상의 관측을 확인한 뒤 예약한다. 실행 중이거나 대기 중인 작업이 있으면 같은 스택의 다른 변경을 거부한다.
- Ansible 작업공간을 연결한 스택은 삭제 계획, 승인과 실제 삭제 직전에 최신 서비스 관측을 확인한다. 등록 대상 없음, 미설치 또는 중지를 확인한 경우 삭제 승인 흐름을 사용한다. 작업공간을 설정했지만 접근할 수 없거나 작업 중인 경우 Terraform 작업을 차단하며, 서비스 관측이 오래되거나 실패한 경우 삭제를 차단한다. 팀 Compose에서 작업공간을 비워 Ansible 기능을 끈 경우 등록된 Terraform 스택은 계획과 승인 흐름을 그대로 사용한다. Terraform의 백업 버킷 `BucketNotEmpty` 오류는 버킷 이름과 함께 실행 결과에 기록한다.

- `MGMT_ANSIBLE_PROGRESS_DIR`에서 Ansible이 원자적으로 갱신한 `<run_id>.json`을 읽는다. Compose의 경로는 `/etc/albatross/ansible-progress`이며 호스트의 `ops/inventory/ansible-progress`에 대응한다. 경로 설정, 디렉터리 또는 일치하는 실행이 없으면 `runs`는 빈 배열이다.
- 실행에는 `run_id`(UUID), `kind`(`deploy`, `recovery`), `vpc_id`, `inventory_set`(실제 프로젝트 식별자), `status`(`running`, `succeeded`, `failed`), `updated_at`, `incident_id`(ID 또는 `null`), `events`를 제공한다. VPC ID는 정확히 일치해야 하며 실행별 기록을 최신 갱신순으로 반환한다.
- 이벤트는 `seq`, `step`, `status`(`running`, `succeeded`, `failed`, `skipped`), `observed_at`, `node_id`, `evidence`를 제공한다. `node_id`와 `evidence`는 `null`일 수 있다. 시각은 RFC3339 UTC로 제공하고, 응답에는 정해진 필드와 콜백이 만든 증거만 포함한다. Ansible 원문 출력과 비밀값은 공개하지 않는다.
- 배포 단계는 `preflight`, `prepare_hosts`, `telegraf`, `scap`, `postgresql`, `fastapi`, `nginx`, `initial_backup`이다. 복원 단계는 `prepare_hosts`, `postgresql`, `restore`다.
- 실제 복원 플레이북 실행 시 체크아웃에 진행 콜백이 있으면 기존 Ansible 환경에 추가한다. 확인한 VPC ID, 복구 EC2 ID, 프로젝트 식별자 기본값(`backup_project`), 해당 사고 ID를 전달한다. 별도 진행 경로 지정 없이 실행할 때는 인벤토리 옆 `ansible-progress`를 사용한다. 검증 전용 호출은 진행 이벤트를 기록하지 않는다.
- 진행 상태는 Ansible이 보고한 실행과 단계의 결과다. 실제 설정 변경 여부, DNS 전환과 앱 정상화는 기존 복구·사고 API에서 각 증거를 확인한다.

## 배포 콘솔

- 기존 대시보드 Terraform 실행기는 `plan`과 `apply`의 공개 가능한 진행 출력을 실행 중 전송한다. MGMT 호스트에서 운영자가 실행하는 Terraform·Ansible은 로컬 기록기로 같은 스트림에 기록할 수 있다. Ansible 고정 작업명과 호스트별 상태, Terraform 리소스 진행 줄과 종료 결과를 보여준다.
- 서비스 로그 조회는 수집기가 정리한 읽기 전용 JSON 스냅샷을 같은 스택·서비스에 한해 제공한다. 수집된 줄이 없는 소스는 빈 목록으로, 읽을 수 없는 스냅샷은 `503 SERVICE_LOGS_UNAVAILABLE`로 구분한다.
- 입력값·출력값과 모듈 결과 본문은 웹 기록에서 제외한다. 기존 콘솔에서 실행한 명령의 원문은 기존 터미널에서 확인할 수 있다.
- 첫 연결은 스택별 최근 200개 이벤트를 보여준다. `Last-Event-ID` 또는 `after`로 이어 받으며 보존 범위를 넘어가면 `reset` 뒤 최근 기록으로 갱신한다. 연결 유지를 위한 heartbeat를 보내고 스택당 최근 이벤트 10,000개를 보존한다.

## CCE 실행과 결과

1. `GET /api/audit/catalog`에서 등록 노드와 현재 준비된 실행 범위를 조회한다. `POST /api/audit/catalog/sync`는 승인된 저장소에서 `MGMT_AUDIT_REVISION`의 커밋을 동기화한다.
2. `POST /api/audit/runs`는 노드 ID와 선택 범위를 검증하고 노드별 작업을 등록한다. 워커가 OS·서비스 확인, 스크립트 전송, 점검 및 결과 수집의 실제 진행을 저장한다.
3. `GET /api/audit/runs`와 `GET /api/audit/runs/{run_id}`로 작업 상태, 항목별 증적, 판정 방식과 점검 시각을 읽는다. `POST /api/audit/runs/{run_id}/recheck`는 최근 실행 범위를 다시 확인한다.
4. `WEB-16`은 `web16-plan`에서 읽은 파일과 변경 계획을 확인하고 승인한 계획 ID로 적용한다. 현재 점검 결과, 등록 정보, 고정 커밋과 설정 지문을 대조한 후 같은 Nginx 범위를 재점검한다. auditd 조치는 별도 승인된 노드에 적용한다.
5. 현재 결과는 등록 노드의 실제 ID·등록 정보로 매칭한다. 새 EC2가 이전 EC2와 같은 이름을 써도 새 ID의 결과를 수집한 뒤 표시한다.

## 사고와 복구 판정

- 종료·중지 감지, 복원 시작과 검증, DNS 전환, 앱 정상화를 같은 사고에 기록한다. 최종 앱 정상화는 전환 이후 FastAPI 요청이 실제 복구 DB를 읽은 증거에 근거한다.
- 실제 복구 시간은 장애 시각에서 앱 정상화까지 계산한다. 장애 시각이 확인되지 않은 경우 감지 시각을 시작점으로 쓴다.
- 백업 기준 손실 추정치는 복구에 사용한 백업 시각에서 장애 또는 감지 시각까지의 차이다. 목표 RTO와 RPO는 사고 생성 시 저장된 설정값을 응답에 포함한다.
- 자료가 없거나 수집에 실패한 경우 원인과 관측 시각을 반환해 화면에서 정상이나 0과 구별할 수 있게 한다.

## 환경과 완료 기준

- `dev`는 `/api/demo/environment`와 `/api/demo/metrics/{node_id}`에서 시드된 관리 DB를 읽는다. 사고 역시 dev 시드에서 읽는다.
- `prod`는 AWS, Prometheus, 실제 등록 인벤토리와 운영 관리 DB 기록을 읽는다. 연결·권한·등록 오류가 생겼을 때 프런트가 대기 또는 오류를 구체적으로 표시할 수 있어야 한다.
- 같은 이름의 새 EC2, 수집기 단절, 재점검 전후, 잘못된 복구 대상 ID, 전환 이전 DB 응답으로 각각 확인한다. 등록 ID가 바뀐 경우 이전 판정이 묶이지 않고 전환 이후 증거를 확인했을 때 사고가 정상화로 끝나야 한다.
- 배포와 복원 중 같은 실행 ID에서 관측 이벤트가 늘어나는지 확인한다. 두 OS 프로젝트의 VPC, 동일 VPC의 여러 실행, 진행 파일이 없는 VPC를 조회해 범위를 검증한다. 복원 진행 성공 뒤에도 DNS와 앱 검증이 기존 API의 증거에 따라 갱신되어야 한다.
- AWS 비용 실데이터 연동의 완료 기준은 지정한 계정·기간의 서비스별 집계를 조회 권한으로 받아 출처, 집계일과 함께 반환하는 것이다. 개발 비용 표는 시드 데이터를 사용한다.

실행과 요청 예시는 [README](../../api/README.md), CCE 작업 인터페이스는 [audit_api.py](../../api/app/audit_api.py), 사고 시각 계산과 저장은 [incidents.py](../../api/app/incidents.py)에 있다.
