# Albatross 관리 API PRD

## 목적

관리 화면에 AWS·VMware 인벤토리, 지표, CCE 현재 결과와 복구 사고를 제공한다. 점검 요청은 PostgreSQL의 작업으로 등록하고 워커가 Ansible을 실행한다. 복구 작업과 관측 API가 남긴 실제 증거로 장애 타임라인을 구성한다.

## 구현 순서와 범위

- 첫 연결 대상은 두 독립 AWS 스택의 선택과 AWS·ALB 구성도 조회다. 운영 화면은 실행 이력과 실제 관측값을 읽고, 배포와 장애 시연 조작은 데모 환경에서 모의한다.
- 운영 화면에서 서버에 등록한 Terraform 상태에 한해 구성과 삭제를 실행한다. 장애 주입, 수동 DB 복구, 패킷 재생과 트래픽 캡처는 범위 밖이다.

## 조회 계약

Ansible 배포 목록은 요청마다 한 번 읽는다. 실행 직전에는 스택 잠금을 잡고 대상을 다시 확인한다. 워커 목록이 없거나 60초 넘게 갱신되지 않았거나 VPC가 바뀌면 `503 workflow_disabled`와 함께 `detail.reason_code`로 원인을 구분한다. 로그인과 Terraform·Ansible 실행은 같은 관리 주소를 사용한다. 실행 주소가 잘못됐거나 충돌하면 `origin_invalid` 또는 `origin_conflict`를 반환한다.

| API | 응답과 기준 |
| --- | --- |
| `GET /api/health` | 실행 환경을 확인한다. |
| `GET /api/auth/session`, `POST /api/auth/login`, `POST /api/auth/logout`, `POST /api/auth/password` | 콘솔 계정 확인, 로그인, 로그아웃, 비밀번호 변경을 처리한다. |
| `GET /api/stacks` | `{stacks, default_stack_id}`를 반환한다. 각 스택은 `stack_id`, `display_name`, `os`, `project`, `region`, `vpc_id`, `vpc_status`를 제공한다. |
| `GET /api/aws/resources/summary` | 등록 리전별로 관리 계정의 VPC·서브넷·EC2·NAT·ELBv2 개수를 반환한다. |
| `GET /api/aws/free-tier-usage`, `POST /api/aws/free-tier-usage/refresh` | 현재 청구월의 무료 한도 사용량과 선택적 Free Tier 크레딧 잔액을 읽고 운영자의 명시적 요청으로만 갱신한다. |
| `GET /api/stacks/{stack_id}/console/stream` | 운영 배포 화면 하단의 읽기 전용 콘솔에 기존 실행의 시작·종료와 공개 가능한 콘솔 출력을 SSE로 제공한다. |
| `GET /api/stacks/{stack_id}/expected-topology` | 공개용 Terraform 기대 구성과 논리 키·AWS ID 매핑을 반환한다. 검증한 state에서 공개 HTTPS 주소를 연결할 수 있으면 `nginx_access`에 EC2 ID별 `url`과 해당하는 `edge_arn`, `group_arn`, `vpc_id`를 담는다. 민감 출력과 정적 기대 구성의 주소는 제외한다. |
| `GET /api/stacks/{stack_id}/database-backup` | 검증한 Terraform 상태로 스택 VPC와 백업 대상 버킷을 확인한다. S3 매니페스트의 원본 EC2·프로젝트·백업 ID와 실제 덤프 크기가 일치하면 최신 백업 시각과 원본 EC2를 제공한다. 등록된 타이머 관측이 같은 VPC와 운영 DB EC2에 속하면 `schedule`도 제공한다. 미구성·백업 없음·조회 불가를 구분한다. |
| `GET /api/stacks/{stack_id}/terraform/runs`, `GET /api/stacks/{stack_id}/terraform/runs/{run_id}` | 관리 DB에 적재한 Terraform 실행과 순서가 보존된 이벤트를 조회한다. |
| `GET`, `PUT /api/stacks/{stack_id}/terraform/source` | 같은 구성 목록의 VM 작업 트리에서 Terraform 원문을 조회하고 생성 또는 저장한다. |
| `GET /api/stacks/{stack_id}/deletion` | 독립 스택의 삭제 가능 여부, 전용 백업과 버전 수, 현재 상태의 지문을 반환한다. |
| `POST /api/stacks/{stack_id}/deletion/plan` | 소유권이 확인된 보존 버킷을 필요할 때 별도 state로 가져온 뒤 Terraform 삭제 계획과 해시를 반환한다. |
| `POST /api/stacks/{stack_id}/deletion` | 스택 ID와 영구 삭제 동의를 검증한다. 백업이 있으면 동일한 버전 목록과 10분 이내의 승인 계획을 대조한다. 삭제가 확인된 후 스택별 등록과 state, 저장된 계획을 정리한다. |
| `POST /api/stacks/{stack_id}/terraform/destroy` | 일반 Terraform은 마지막 적용본으로 해당 state의 리소스를 삭제한다. Albatross 구성은 등록 DB 백업 S3를 보존하며 별도 계획·승인 없이 나머지 관리 리소스의 삭제를 예약한다. Patroni 스택은 삭제 직전에 DB를 S3에 백업한다. DB가 모두 꺼져 있으면 중지 시점 백업을 확인해 사용하고, 확인된 백업이 없으면 삭제하지 않는다. |
| `GET /api/stacks/{stack_id}/terraform/variables`, `POST .../plans`, `GET .../plans/{plan_id}`, `POST .../plans/{plan_id}/confirm` | 허용 변수 값을 편집하고 서버가 저장한 계획을 검토·승인한다. |
| `GET /api/stacks/{stack_id}/service-logs?service=web\|api\|db\|proxy` | 인증된 운영자가 등록 스택의 서비스별 로그 스냅샷을 조회한다. |
| `GET /api/stacks/{stack_id}/request-activity` | 선택한 VPC에서 Web·FastAPI 노드별로 최근 5분 요청 건수와 마지막 응답 상태를 조회한다. |
| `GET /api/stacks/{stack_id}/nodes/{node_id}/logs` | 인증된 운영자가 AWS 노드의 실제 AZ에 등록된 Loki에서 최근 로그를 읽는다. |
| `GET /api/inventory/aws?stack_id=…`, `GET /api/inventory/vmware` | 선택 스택의 리전·`Project` 태그에서 확인한 VPC와 실제 리소스 및 등록된 VMware 노드를 전달한다. AWS `Name`이 비어 있으면 화면에서 해당 리소스 ID를 사용한다. |
| `GET /api/metrics/management-host` | 로그인한 관리 콘솔에서 현재 VMware 게스트의 CPU 사용률, RAM 사용량·전체 용량과 관측 시각을 조회한다. |
| `GET /api/metrics/nodes/{node_id}` | 선택한 AWS 노드의 최근 시계열과 수집 시각을 제공한다. AZ 모드에서는 같은 AZ에 등록한 Prometheus만 조회한다. 모니터링 AZ가 하나만 게시되면(target-v2의 AZ B) 모든 AZ의 노드를 그 Prometheus에서 노드 AZ 라벨로 조회한다. |
| `GET /api/metrics/service-health`, `GET /api/metrics/vmware-targets` | 관측된 서비스 상태와 수집기 상태를 구분한다. 등록된 VMware 노드의 수집 주소를 Prometheus에 제공한다. |
| `GET /api/traffic/alb?stack_id=…` | 선택 스택의 VPC에서 ALB 서브넷·리스너 규칙·대상 그룹·등록 대상 상태·프로브 결과를 제공한다. 인프라 관측은 `include_probes=false`로 AWS 구조와 등록 대상을 조회한다. 이때 `probes`는 빈 배열이고 `example_origin`은 null이다. 기본 호출은 활성 퍼블릭 ALB의 `/healthz`가 같은 VPC에서 실행 중인 Web EC2로 확인되면 `example_origin`을 제공한다. |
| `GET /api/stacks/{stack_id}/example/nginx/{resource}` | 격리된 스택별 로컬 게이트웨이 호스트에 예시 웹의 허용된 문서와 정적 파일을 제공한다. 활성 ALB와 Web EC2 응답을 재확인하고 설정된 서비스 이름으로 TLS를 검증한다. |
| `GET /api/operations/runs?vpc_id=<VPC ID>` | 지정 VPC에서 관측한 Ansible 배포·복원 실행을 `{ "runs": [...] }`로 제공한다. 프런트는 5초마다 조회한다. |
| `GET /api/database/recovery`, `GET /api/database/recovery-watch` | 백업 복원·DNS 전환 결과와 복구 감시 상태를 제공한다. |
| `GET /api/incidents`, `GET /api/incidents/{incident_id}` | 환경과 프로젝트의 사고 요약 및 시각순 이벤트를 제공한다. 사고 상세에는 복구 EC2 ID와 일치하는 최신 CCE 결과를 연결한다. |

## 콘솔 인증

- 운영 API는 서버에서 세션을 검증한다. 헬스체크는 공개 상태를 유지한다. 예시 NGINX는 기존 별도 로컬 호스트에서 제한된 공개 정적 경로를 유지한다. Prometheus는 별도 토큰으로 VMware 대상 조회에 접근한다.
- 최초 `albatross` 계정은 런타임 시크릿으로 한 번 초기화한다. 비밀번호 해시와 세션 토큰 해시는 관리 PostgreSQL에 저장한다. 변경 요청은 현재 비밀번호를 확인하고 새 비밀번호 12~128자를 받아 변경한 뒤, 현재 쿠키를 갱신하고 이전 세션을 폐기한다.
- 로그인과 변경 요청은 동일 출처를 확인한다. 쿠키는 `HttpOnly`·`SameSite=Strict`이며 TLS에서 `Secure`가 적용된다. 배포 콘솔 SSE는 열린 연결의 세션도 다시 확인한다.
- 개인 VM에서만 기존 gateway가 호스트 루프백과 그곳으로 향하는 SSH 포워딩의 초기화 요청을 받는다. 관리 API와 같은 프로세스가 전용 Unix 소켓에서만 초기화를 처리한다. 일반 TCP API와 다른 컨테이너의 직접 접속은 차단한다. 등록된 브라우저의 Host와 변경 요청의 동일 출처를 확인한다.
- 전용 `GET /api/auth/password/recovery`가 `{"enabled":true}`를 반환하면 로그인 화면에 복구를 표시한다. `POST /api/auth/password/reset`은 `new_password` 12~128자를 받고 기존 해시 정책으로 계정의 암호를 바꾸며, 같은 트랜잭션에서 이전 세션을 모두 폐기한다. 성공은 `204`이며 새 암호로 다시 로그인한다. 기존 인증 DB와 계정을 사용한다.

## 스택 범위와 실측 구성

- 기존 `MGMT_STACKS_FILE`과 웹 등록 목록을 같은 스택 디렉터리에서 제공한다. 새 VM의 `GET /api/stacks`는 `{"stacks":[],"default_stack_id":null}`을 반환한다. 등록하면 VPC 생성 전에도 고정 `stack_id`로 선택한다. 미등록 ID는 `404`다. 기존 단일 프로젝트 환경변수와 Ansible의 `vpc_id` 전용 조회는 그대로 지원한다.
- 새 VPC는 리전과 `Project` 태그로 확인한다. 기존 VPC는 등록된 리전과 VPC ID를 사용해 인벤토리와 ALB를 조회한다. 관측 성공은 `observed`, 아직 생성되지 않으면 `not_created`, 권한·연결 오류 또는 연결한 VPC를 찾을 수 없으면 `unavailable`이다.
- 스택 추가 화면은 `GET /api/stacks/vpc-regions?terraform_only=true`로 리전을 조회한다. 이전에 등록한 관측 전용 스택의 설정 화면은 `GET /api/stacks/templates`로 호환 구성을 찾는다.
- 동일 출처 `POST /api/stacks`는 `display_name`과 `region`을 받아 새 ID와 빈 state를 준비하고 201로 `vpc_mode=pending` 요약을 반환한다. 이전 클라이언트가 보내는 `new`와 `terraform`은 `configuration_id`와 함께 받는다. `vpc_mode=existing` 또는 `vpc_id`가 포함된 새 등록 요청은 AWS 조회나 파일 생성 전에 422로 거절한다.
- 미구성 스택의 `terraform/configurations` 응답은 `active_configuration_id=null`이다. 새 VPC와 일반 폴더만 나열한다. Plan 요청과 재선택은 등록부를 바꾸지 않는다. 첫 승인 때 서버가 저장한 폴더, 구성 유형, 계획 만료, 상태와 스택 소유권을 다시 확인하고 같은 ID에 폴더를 연결한다. 첫 승인 전에는 직접 적용과 삭제를 거절한다.
- `PATCH /api/stacks/{stack_id}`는 `display_name` 또는 관측 전용 VPC의 호환 `configuration_id`를 받는다. 요약에 `vpc_mode`, `configuration_id`, `terraform_available`을 제공한다. 이미 연결된 VPC나 호환되지 않는 구성은 409다.
- VPC 카드에서 설정을 저장할 때는 해당 카드의 `stack_id`로 요청한다. 표시 이름과 허용된 구성 연결을 한 요청으로 저장할 수 있다. 이름만 바꾸면 카드의 `display_name`만 갱신한다. Terraform state, AWS Project·VPC ID, Ansible 대상 및 S3 백업 연결은 같은 식별자를 사용한다. 저장 응답은 해당 스택을 가리키며 프런트는 목록을 다시 읽고 열어 둔 VPC 선택을 유지한다.
- 일반 Terraform 스택은 `vpc_mode=terraform`과 등록한 폴더 ID를 사용한다. `vpc_id` 없이 등록하고 `GET /api/stacks/vpc-regions?terraform_only=true`는 SDK의 로컬 리전 목록을 반환한다. 일반 구성에는 VPC 태그와 Albatross 입력을 강제하지 않는다. 다른 폴더와 state를 공유하지 않으며 승인한 Plan과 스택 잠금, 호스트 실행기는 VPC 스택과 동일하게 사용한다. 적용 직후와 부분 실패 시 저장한 구성으로 삭제한다.
- 이전에 등록한 관측 전용 VPC는 AWS 조회만 허용한다. 호환 구성에는 운영자가 `albatross-stack.json`의 `vpc_modes`에 `existing`을 표시한다. 웹 등록 스택은 별도 state를 사용한다. 구성은 `project`와 `aws_region`을 받고 기존 VPC 구성은 `existing_vpc_id`를 추가로 받는다. 기존 VPC와 주요 기본 리소스의 관리·삭제는 차단한다.
- 웹 스택 목록에서 이전에 등록한 VPC를 조회할 때 AWS의 VPC ID·소유 계정·리전·Project와 작업 폴더의 state를 대조한다. 일치하는 승인 경로가 하나이고 이전 웹 state가 비어 있을 때 원본 lineage를 같은 스택 ID에 연결한다. `configuration_id=worktree`의 계획·파일 조회는 연결한 원본 폴더를 사용하고, 계획과 승인 실행 시 스코프를 다시 검사한다. 후보가 중복되면 자동 연결하지 않으며 이 경로에서 웹 전체 삭제 권한을 부여하지 않는다.
- 홈 리소스 요약은 등록 리전에서 계정 단위로 EC2·ELBv2 Describe만 사용한다. 리전별 응답은 60초 동안 재사용하고, 조회 실패를 0건으로 표시하지 않는다.
- 운영 설치와 업데이트는 기존 무료 한도 스냅샷을 보존하며 테이블과 credit 열을 준비한다. 팀 로그인은 로컬 활성 프로필의 계정을 사용한다. 계정 확인에 실패하면 다른 계정으로 대체하지 않는다.
- 홈 무료 한도 GET은 AWS 호출 없이 관리 PostgreSQL의 등록 계정·UTC 현재 청구월 스냅샷을 읽는다. 새로고침 POST만 무료 AWS API로 계정과 모든 사용량 페이지를 확인한다. 같은 계정의 요청을 직렬화하며, 전체 페이지와 DB 저장이 성공한 경우에만 마지막 정상 자료를 갱신한다. 0건 성공과 미조회를 구분하고 이전 청구월은 현재 월로 표시하지 않는다.
- 사용량 수집이 완료되면 같은 계정의 `GetAccountPlanState`에서 Free Tier 크레딧 잔액·통화를 읽고 수집 시각과 함께 같은 스냅샷에 저장한다. 크레딧 조회가 실패하거나 값이 없으면 `credit.status=unavailable`과 `null`을 저장하되 수집한 사용량은 제공한다. 선택 필드 `credit.reason`은 플랜 없음(`plan_not_found`), 접근 거부(`access_denied`), 잔액 정보 없음(`no_balance`), 일시 오류(`retry_later`)를 구분한다. 사유가 없는 기존 기록도 읽는다. 확인된 잔액 0과 미조회 상태를 구분한다. 사용된 크레딧 및 청구액은 AWS Billing 콘솔로 안내한다.
- AWS 인벤토리는 서브넷의 AZ와 유효 `route_table_id`, IPv4·IPv6 기본 경로의 대상 ID·타입·상태, IGW의 VPC 연결, NAT의 상태·소속 서브넷, EC2의 서브넷과 역할을 제공한다. 라우트 연결 전환 중 유효 경로가 불명확하면 해당 서브넷은 `unknown`으로 표시한다. 게이트웨이 수집 성공 후 빈 목록과 조회 불가를 `gateway_status`로 구분한다.
- NAT의 `availability_mode`는 AWS가 제공한 `zonal` 또는 `regional`이다. AWS 응답에 필드가 없으면 null을 제공한다.
- 스택의 선택 설정 `database_backup_schedule_file`은 DB EC2의 `albatross-db-backup.timer`에서 읽은 `vpc_id`, `source_instance_id`, `status`, `on_calendar`, `enabled`, `next_run_at`, `observed_at` JSON을 가리킨다. 같은 VPC와 검증된 기존 DB 또는 복제 DB의 기록만 허용한다. 관측이 없으면 워커가 등록한 동일 VPC의 배포 플레이북에서 일일 서울 시각을 읽어 `configured_on_calendar`로 제공한다. 설정으로 활성 여부와 다음 시각을 추정하지 않는다.
- ALB 상세의 `routing_for`는 실측 VPC 내 ALB ARN과 대조한다. 대상 그룹별 `load_balancing_algorithm`은 AWS 속성값이며 미조회·권한 부족·미지원 시 null이다. 공용 트래픽 관측값은 변경하지 않는다.
- ALB의 스킴·상태·서브넷·리스너 ARN과 대상 그룹·등록 대상은 선택 VPC의 AWS 응답으로 제공한다. 구성도는 배포 중 확인된 리소스와 연결선부터 채운다. 검증된 Terraform state의 ALB 대상 그룹과 EC2 등록 연결은 `alb_target_registration` 링크의 `from_key`(그룹)와 `to_key`(인스턴스)로 제공한다. 같은 VPC의 실제 등록 목록과 비교해 구성 진척을 확인한다. 서비스 준비는 대상 헬스와 HTTP 응답으로 확인한다.
- 노드 개요는 선택한 EC2 한 대의 동일 시각축에서 CPU·메모리 `%`와 RX/TX `B/s`를 제공한다. 측정값이 없으면 `null`이며 관측·누락·조회 불가 상태를 구분한다. 전체 탭은 이 노드의 CPU·메모리·같은 시각의 RX+TX를 겹쳐 표시한다. 네트워크 비율 기준은 실측 링크 용량이며, 용량 정보가 없으면 표시 구간 최고값을 썼음을 화면에 명시한다.
- Terraform 실행과 이벤트는 신뢰한 실행기의 공개용 자료를 관리 DB에 적재한다. 스택·외부 실행 식별자, 실행 UUID와 이벤트 시퀀스로 이력을 분리하고 재전송을 처리한다. FE는 진행을 5초마다 조회하고 새로고침 시 서버 이력에서 복원한다. 연결 오류 시 같은 스택·VPC의 마지막 정상 응답과 관측 시각을 표시한다.
- 기대 구성 파일이 없는 등록 AWS 실행기는 검증된 로컬 상태에서 화면이 대조할 리소스 ID와 서브넷의 라우팅 테이블 연결을 반환한다. ALB 단계는 ALB와 해당 유형의 대상 그룹을 대조한다. DB Writer NLB와 TCP 대상 그룹이 있어도 다른 구성도 항목을 정상 반환한다. 각 항목은 해당 스택과 검증한 state에 속한다. Terraform 상태 파일 원문, 출력값, 다른 속성은 응답에 포함하지 않는다.
- 대시보드 Apply가 성공하면 공유 잠금 안에서 읽은 적용 직후 state의 리비전을 실행 이력의 `result_revision`에 저장한다. `revision`은 기존대로 예약 당시 리비전이다. 이전 이력, 다른 실행 유형, 적용 결과 state의 읽기 실패에는 `result_revision`이 `null`이다. 화면은 일치하는 state 기반 기대 구성과 같은 VPC의 실제 AWS 관측을 사용한다.
- `GET /api/stacks/{stack_id}/terraform/execution`에서 실행기 등록·진행 상태, 삭제 가능 여부와 `variable_editing_enabled`를 조회한다. `preserves_database_backup: true`인 실행기는 웹 삭제에 등록 DB 백업을 보존한다. 운영 웹은 저장 Plan을 승인해 적용하고 삭제는 한 번에 요청한다.
- 허용 변수는 `ingress_desired_count` 정수 2~4이며 기본값은 2다. 등록된 루트와 state로 계획한다. 5분 안에 승인한 같은 저장 Plan을 적용한다. 확인 요청을 재전송하면 같은 실행이 반환된다. 성공한 변수 값은 기존 스택 실행 디렉터리에 남긴다.
- 구성 계획은 `planning`, `ready`, `failed`를 구분한다. 준비된 계획에는 만료 시각과 공개 가능한 리소스 주소·동작 목록을 제공한다. 변경 없는 계획은 빈 목록이며 명시적으로 확인할 수 있다. 계획 생성은 인프라 수정이나 실행 성공을 의미하지 않는다. 승인 후에는 반환된 실행 UUID로 기존 실행 이력과 콘솔을 조회한다.
- 구성 계획에 삭제, 교체, 리소스 이전이나 가져오기가 포함되면 실행을 막는다. 승인한 저장 Plan은 같은 스택의 상태를 확인한 뒤 적용한다. 삭제는 UI에서 스택 확인 후 바로 삭제를 요청한다. 실행 경로와 계획 원문은 API에서 제공하지 않는다.
- 미구성 스택에서만 `POST /api/stacks/{stack_id}/terraform/source`로 최상위 구성 폴더를 만든다. 등록된 출처와 실행 잠금을 확인하고 요청의 `configuration_id`를 구성 ID와 편집 경로 규칙으로 검증한다. 기존 경로와 예약 이름을 거부한다. 성공하면 빈 `main.tf`를 만들고 `201`과 구성 목록 항목을 반환한다. 스택 연결과 state는 유지한다.
- 원본 조회는 선택한 루트 아래의 `directories`와 `files`를 상대 경로로 반환한다. 일반 폴더와 기본 구성의 [지원 형식](../../terraform/README.md#웹에서-하위-폴더와-파일-편집)에 같은 읽기·쓰기 규칙을 적용한다. 숨김 경로, 링크, 개인 입력, state, Plan, 스택 연결 설정과 인증 정보는 제외한다. 첫 Plan 전에는 `initial_folders()` 범위로 제한하며 조회나 저장으로 바인딩을 바꾸지 않는다.

### 관리 VM과 AWS AZ별 모니터링

- 관리 VM 현재값 API는 기존 콘솔 세션을 확인하고 AWS 인증 및 스택 선택 없이 동작한다. Compose는 호스트 `/proc/stat`과 `/proc/meminfo`를 각각 API의 `/run/albatross-host/stat`과 `/run/albatross-host/meminfo`에 읽기 전용으로 마운트하고 `MGMT_HOST_PROC_DIR=/run/albatross-host`를 설정한다. 응답의 `status`는 `ready`, `warming_up`, `unavailable`이며 `observed_at`은 UTC다. 첫 CPU 구간은 `cpu_percent=null`이다. `memory_used_bytes`는 `MemTotal - MemAvailable`이고 `memory_total_bytes`와 함께 제공한다. 읽지 못한 항목과 전체 미확인 시각은 각각 `null`이다.
- AWS 인벤토리의 EC2 `state`는 AWS 수명주기다. `aws_status_checks`의 `system`과 `instance`는 AWS 검사 원값을 보존하고 `status`로 `observed`, `unavailable`, `permission_denied`, `not_applicable`을 구분한다. 서버는 확인한 VPC의 실행 중인 인스턴스 ID를 `ec2:DescribeInstanceStatus`로 조회한다. 검사 권한이 없어도 인벤토리와 수명주기는 제공한다.
- `MGMT_PROMETHEUS_SSM_DIR=/run/albatross-prometheus-ssm`을 설정하면 읽기 전용 디렉터리의 `status.json`과 등록 Unix 소켓을 사용한다. API는 선택 스택·리전·AWS 실측 VPC·노드의 전체 AZ를 대조하고 90초 이내의 등록을 받아들인다. 호스트 실행기는 스택 등록 파일의 리전과 Terraform 출력의 모니터링 AZ를 사용하며 AZ마다 소켓을 따로 연다. 이전 구성에서 모니터링 출력이 생략되면 각 리전의 A·C를 사용한다. 게시된 모니터링 AZ가 하나뿐이면 다른 AZ의 노드도 그 소켓으로 조회한다. etcd 감시자와 모니터링 범위 밖 노드는 `not_monitored`이며, 다른 스택이나 미등록 노드의 차트는 `404`다. 기존 단일 Prometheus URL은 이 변수가 비어 있을 때 사용한다.
- AZ 모드에서 노드 지표의 `monitoring`과 서비스 헬스의 `az_status`, `node_status`는 `observed`, `preparing`, `awaiting_samples`, `unavailable`, `permission_denied`, `not_monitored` 및 기계 판독용 `reason`을 제공한다. 확인된 VPC가 없으면 서비스 헬스는 빈 목록과 상태 맵을 반환한다. VPC를 조회할 수 없으면 기존 AWS 오류 응답을 사용한다. 연결 실패의 상태 응답은 지표를 비우며 서비스 결과는 성공한 AZ를 보존한다.
- 웹에서 등록한 VPC는 호스트 SSM 실행기가 등록 목록에서 자동으로 읽는다. 연결한 state의 모니터링 EC2 정보를 우선 사용하고, 관측 전용 VPC는 AWS가 반환한 같은 VPC·프로젝트의 모니터링 EC2를 사용한다. 지표·서비스 상태·Loki 조회 전에 발행된 모니터링 EC2가 요청 노드와 같은 VPC에서, 노드 AZ에 배정된 모니터링 AZ(모니터링이 한 대면 그 AZ)에서 실행 중인지 다시 대조한다.
- 팀 Amazon 대상은 Prometheus의 `job=telegraf`, `instance_id`, `az`를 사용한다. 프로젝트 라벨이 없는 표본은 AWS·SSM 범위 검증과 정확한 AZ/EC2 ID 대조가 끝난 뒤 해석한다. `service_health`는 최신 `up=1`인 같은 노드의 서비스 확인이며 `up` 자체는 Telegraf 수집기 확인이다. 배포·중지 여부는 기존 배포 상태에서 읽는다. 서비스 증거가 없으면 표본 대기 또는 조회 불가로 표시한다.
- 모니터링 EC2의 서비스 상태는 그 EC2가 있는 AZ Prometheus의 `up` 표본에서 검증된 EC2의 사설 IP·포트에 해당하는 Prometheus·Grafana·Loki만 읽는다. 프로세스 상주 메모리와 스크레이프 표본은 노드 지표의 선택형 `process_series`로 반환하며 EC2 호스트 지표와 구분한다.
- 요청 집계는 인증된 스택의 AWS 인벤토리에서 Web·API 노드를 고르고 AZ마다 해당 Loki에서 최신 1,000건까지 읽는다. AZ별 상한에 도달하면 해당 노드에 `truncated=true`를 표시한다. 노드별 `total`, `succeeded`, `last_request_at`, `last_status`를 제공하며 요청 원문과 URL, IP, 쿼리 값은 전달하지 않는다. 정상 조회 결과가 비면 0건이며 조회 불가·권한 부족·준비 중이면 건수는 null이다. 하나의 AZ가 실패해도 다른 AZ의 결과는 유지한다.
- Web은 Nginx 페이지 GET, API는 FastAPI 로그인·회원 가입·Items 요청만 집계한다. HTTP 2xx와 304가 성공이다. 정적 파일과 헬스체크는 제외한다. 자동 재조회도 요청에 포함되므로 방문자 수나 고유 작업 수로 해석하지 않는다.
- 노드 로그의 `include_health` 기본값은 true다. false이면 Web·API 노드에서 `/healthz`, `/nginx_status`, `/api/v1/utils/health-check`, `/api/v1/utils/db-readiness`의 GET·HEAD 2xx 응답을 Loki 단계에서 먼저 제외한다. 오류 응답과 본문에 경로가 등장하는 일반 로그는 보존한다.
- AWS 노드 로그는 같은 스택·VPC에서 노드 AZ에 배정된 Loki 소켓(모니터링이 한 대면 그 서버)에서 최근 30분 최대 200줄을 조회한다. 예시 서비스의 Telegraf는 Terraform 출력에서 연결한 사설 Loki(target-v2는 AZ B 한 대)에 로그를 전송하고 `instance_id`, `az`, `project`를 붙인다. API는 Albatross Telegraf가 전송한 로그 본문을 꺼내 기존 응답에 담는다. 수집 로그의 `instance_id`가 현재 EC2 ID와 일치해야 하며, `az` 또는 `project` 라벨이 있으면 인벤토리의 범위와 일치해야 한다. 성공한 빈 응답은 `observed`와 빈 `sources`, 연결 대기·조회 불가·권한 부족·범위 밖은 상태와 빈 `sources`로 반환한다. 미등록 또는 다른 스택의 노드는 404다. 새로고침도 같은 GET이며 VMware·ALB 스냅샷의 기존 계약을 유지한다.
- DB 두 노드의 Loki 응답은 선택한 EC2의 최근 45초 관측으로만 `database`를 채운다. 역할은 `primary`, `secondary`, `unavailable`이며, 상태가 오래됐거나 EC2가 실행 중이 아니면 `null`이다. `pending_bytes`는 수신 위치에서 적용 위치를 뺀 값이다. SQL은 실행 시각을 우선 사용한다. 상태 표본은 로그 본문에서 제외하고, `include_health=false`일 때는 반복 상태 문장만 숨겨 오류와 전환 기록을 남긴다.

### 호스트 Terraform 구성 폴더와 재실행 결과

- `GET .../terraform/configurations`는 VM의 `terraform/` 아래 구성과 기본 선택 ID를 반환한다. 파일 창과 인프라 구성에서 같은 선택지를 쓴다. 원문 GET은 `configuration_id` 쿼리를 받는다. PUT은 `{configuration_id,path,content,create}`를 받고 같은 원문 응답을 돌려준다. 기본 `kind`는 `file`이며 `create: true`는 새 파일, `false`는 기존 파일에만 허용한다. `kind: directory`는 `create: true`와 빈 `content`로 기존 부모 아래에 폴더 하나를 만든다. 파일을 쓰거나 폴더를 만들 때 같은 출처와 스택 실행 잠금을 확인한다. 등록 state와 자격 증명 및 비밀 입력은 파일 창의 범위 밖이다.
- `POST .../configuration-plans`는 `{configuration_id}`로 해당 스택의 현재 state와 AWS를 읽는 Plan을 만들고, `GET .../configuration-plans/{plan_id}`는 `planning`, `ready`, `no_changes`, `failed`와 공개용 주소·동작을 반환한다. `ready` 계획은 `POST .../configuration-plans/{plan_id}/confirm`에서 승인하며 같은 요청은 동일 실행을 반환한다.
- `failed/apply_destructive`인 구성 Plan은 `blocked_changes`에 차단한 리소스 주소와 `delete`, `replace`, `move`, `import`, `unsupported` 중 해당 동작을 반환한다. Terraform 문자열 인덱스는 `[*]`로 가리고 계획 값과 원문은 응답에서 제외한다. 한 리소스의 동작이 겹치면 삭제·교체, 이동, 가져오기 순서로 표시한다. 실패한 저장 Plan의 승인은 409로 거부한다.
- 서버가 Plan을 만든 구성 스냅샷과 등록 state 및 공유 잠금을 사용한다. 승인 요청은 같은 UUID의 저장 Plan을 적용한다. state 변경 충돌, 계획 만료, 구성 작업에서의 삭제·교체·가져오기·이동 차단을 유지한다. 삭제는 마지막 적용 구성과 등록 state로 `terraform destroy -auto-approve`를 실행한다. 마지막 웹 적용 구성이 없으면 해당 스택의 등록 루트에서 기존 의존성 잠금 파일을 읽고, 별도의 Terraform 데이터 디렉터리에서 공급자와 모듈을 초기화한다. 초기화 실패는 `configuration_init_failed`로 기록하며 DB 백업을 state에서 분리하기 전에 중단한다.
- 웹 삭제는 스택·리전에 맞는 복구 출력이나 등록 프로젝트의 표준 DB 백업 태그로 확인한 버킷을 보존한다. 공유 잠금 안에서 버킷과 같은 버킷에 속한 S3 설정·객체의 관리 연결만 등록 state에서 해제한다. 실행 이벤트 `retain_backup`은 `status=succeeded`, `evidence=backup_bucket_retained`, `aws_id=<버킷 이름>`을 제공한다. 관리 리소스가 모두 정리되거나 보존할 백업만 남았던 경우 삭제 실행은 정상 종료한다. 분리 뒤 삭제가 실패하고 같은 VPC·DB가 아직 state에 있으면 `database-backup`은 이 스택의 보존 이벤트와 일치하는 백업의 증거를 계속 조회한다. 삭제가 끝나 VPC와 DB가 정리되면 보존 버킷을 현재 VPC의 백업 대상으로 반환하지 않는다.
- 웹 삭제는 state나 출력에 `db_standby`가 있는 스택에서 공급자 초기화 뒤, 저장된 계획을 무효화하고 백업 버킷을 state에서 분리하기 전에 DB를 백업한다. 일부만 삭제되어 DB 한 대만 남은 state는 앞선 삭제 기록으로 구분한다. SSM `AWS-RunShellScript`로 두 DB의 `albatross-db-backup.service`를 실행하고 새 백업 ID의 매니페스트(project, 원본 EC2)와 덤프 크기를 S3에서 대조한다. 백업 뒤에는 state와 서비스 작업 여부를 다시 확인한다. 단일 DB 스택의 실행 이벤트와 동작은 바꾸지 않는다.
- 백업 결과는 실행 이벤트 `backup_database`에 남긴다. `succeeded`는 `aws_id=<백업 ID>`와 `evidence=backup_verified` 또는 `previous_backup_reused`, `skipped`는 `database_server_absent`, `database_not_installed`, `application_database_absent` 중 하나, `failed`는 실패 코드를 가진다. 실패한 실행의 마지막 이벤트에도 같은 코드가 있다. Terraform 삭제를 시작하면 `destroy` 이벤트에 `terraform_destroy_started`를 남긴다. `previous_backup_reused`는 새 백업이 실패했을 때, 직전 삭제가 백업을 확인하고 Terraform 삭제를 시작했으며 그 뒤 적용·서비스 가동·서버 복구가 없고 백업이 S3에 있을 때만 쓴다.
- DB가 모두 꺼져 있을 때는 마지막 서비스 중지의 `stop_backup` 이벤트에 있는 백업을 확인한다. 그 뒤 적용·서비스 가동·서버 복구·DB EC2 재시작이 없고 S3의 매니페스트와 덤프 크기가 맞으면 `backup_database` 이벤트에 `evidence=stop_backup_reused`, `aws_id=<백업 ID>`를 남기고 삭제한다.
- 백업 없이 삭제하려면 `POST .../terraform/destroy`에 `{"skip_backup":{"failed_run_id":"…","stack_name":"…"}}`를 보낸다. `failed_run_id`는 이 스택의 마지막 실행이자 백업 단계에서 실패한 삭제여야 하며, 그 뒤 서비스 가동이 있으면 `409 backup_skip_unavailable`로 거부한다. `stack_name`이 표시 이름과 다르면 `422 backup_skip_name_mismatch`다. 승인은 `skip_backup` 이벤트에 `evidence=<실패 코드>`, `aws_id=<실패한 실행 ID>`로 기록한다. 본문이 없으면 항상 백업부터 실행한다. `GET .../terraform/execution`의 `backs_up_database`는 삭제 전 백업 대상 여부다.
- V2 Amazon·Ubuntu의 구성 Plan은 state에 관리 중인 DB 백업 버킷이 없을 때 현재 백업 연결이나 같은 스택의 최근 `retain_backup` 성공 이벤트를 확인한다. AWS 계정과 리전이 일치하는 버킷이 있으면 같은 Plan에서 백업 대상으로 연결한다. 연결과 이력이 모두 없거나 버킷이 없어진 경우 새 버킷을 계획한다. 권한 오류나 범위 불일치가 있으면 Plan을 중단하고 콘솔에 사유를 남긴다. 적용 후 `database-backup`의 기존 버킷 표시는 `retained_database_backup_bucket` 출력과 현재 VPC·DB가 일치해야 한다.
- 웹 실행기는 VM의 설치 계정으로 Terraform을 실행한다. 기존 Unix 소켓에서 받은 작업 사본, state, Plan 교환 디렉터리와 캐시의 파일 식별자를 호스트 경로와 대조한다. 기존 표시용 로그와 실행 잠금을 유지하며 호스트 실행기에 연결할 수 없으면 `sandbox_unavailable`, AWS 인증 정보를 얻을 수 없으면 `sandbox_aws_unavailable`을 반환한다.
- 일반 폴더에서는 Terraform이 공급자, 모듈과 프로비저너를 검증한다. 원격 모듈, `local-exec`, `remote-exec`, `file`을 허용하고 로컬 파일의 확장자를 제한하지 않는다. 작업 폴더를 벗어나는 로컬 모듈·파일 경로와 state를 가리키는 로컬 파일은 `folder_source_unsupported`로 거절한다. Albatross 구성은 기존 공급자와 리소스 검사를 적용하며 미지원 구성은 `configuration_unsafe`로 차단한다.
- Apply가 상태를 쓰기 전에 실패하면 기존 적용 구성을 유지한다. 부분 적용으로 state가 바뀌면 해당 실행의 구성으로 삭제할 수 있도록 남긴다. API가 중단되면 다음에 같은 스택 잠금을 획득한 시점에 확인한다.
- `no_changes`와 삭제 대상 없음은 콘솔에 표시한다. 예시 서비스 가동 여부에 관계없이 새 구성 Plan을 만들 수 있으며, 삭제가 허용된 스택은 확인 후 바로 삭제할 수 있다. 같은 Terraform state 또는 Ansible 가동·중지 대기열에 작업이 있으면 `state_busy` 또는 `service_busy`를 반환한다. `GET /terraform/execution`은 공통 실행이 막혔을 때 `code`, 삭제만 막혔을 때 `destroy_code`를 안내 문구와 함께 제공한다. 실행과 콘솔을 기존 이력에서 조회한다.
- 팀 Compose의 `worktree`는 두 창이 공유하는 읽기·쓰기 마운트의 스택 폴더다. 웹에서 저장한 파일은 다음 Plan 생성 시 포함된다. 등록 변수와 state는 기존 운영 경로에서 읽는다.
- 개인 VM에서 Ansible 작업 트리를 명시적으로 켜면 같은 배포 엔드포인트가 요청할 때의 소스를 실행 기록에 고정한다. 호스트 워커는 일치하는 스냅샷으로 가동하고, 주기 점검은 설치된 커밋의 프로브를 사용한다. 고정 지문을 사용하는 기존 배포는 기존 흐름을 유지한다.

### 웹 스택의 DB 백업 수명

- `persistent`가 `database-backup`인 새 VPC 구성에서 DB 백업을 켠 경우에만 전용 백업 계획을 만든다. 별도 state를 사용하며 인프라 계획과 함께 승인받는다. 일반 Terraform에는 백업 리소스를 추가하지 않는다.
- 팀 Terraform 원본의 `persistent/database-backup/`에서 `main.tf`와 `.terraform.lock.hcl`을 읽는다. 웹의 구성 선택과 편집 대상에서 `persistent`를 제외한다. 보존 버킷을 가져오거나 삭제할 때는 기존 스택의 소유권과 별도 state를 대조한다. 원본이 없거나 승인 전에 바뀌면 실행을 중단한다.
- 인프라를 삭제할 때는 백업을 보존한다. 스택 삭제 시에는 미사용 상태 또는 마지막 인프라 삭제 성공 및 빈 state를 확인한다. 다른 스택이 참조하거나 소유권이 모호한 버킷은 삭제하지 않는다. AWS 조회만 재시도할 수 있으며 등록을 정리해도 원본과 기존 실행 이력은 유지한다.

### 모니터링 서버 생성 시 Telegram 설정

- V2 Amazon·Ubuntu의 루트 `aws_instance.monitoring` 생성이 포함된 구성 Plan에 VM 설정이 있으면 `telegram_sync: true`를 반환한다. 입력한 두 값은 API의 전용 파일에서만 읽고 Plan, 실행 환경, 실행 기록과 로그에 전달하지 않는다. Terraform은 `telegram_ssm_prefix` 경로를 `sensitive`로 표시한다.
- 승인한 구성과 상태를 확인한 다음 Terraform 실행 전에 같은 프로필과 리전으로 SSM 두 값을 비교해 달라진 값만 저장한다. 승인 뒤 설정이 바뀌면 재승인을 요구한다. 계획 확인, 변경 없음, 삭제, 다른 구성에서는 쓰지 않는다. 기존 SSM을 쓸 때는 API가 접근하지 않는다.
- 오류 코드는 `telegram_invalid`, `telegram_prefix_mismatch`, `telegram_changed`, `telegram_sync_failed`로 제한한다. 외부 예외 원문과 실제 경로는 사용자 응답에서 제외한다.

## Ansible 배포와 복원 진행

웹에서 신규 VPC를 구성하는 중이거나 구성에 성공한 뒤 2분 이내에 Ansible 실행 대상이 아직 등록되지 않았으면 배포 조회는 HTTP 200과 `lifecycle.code=worker_registering`을 반환한다. 이때 가동과 중지 요청은 거절한다. 등록 지연이 계속되면 기존 설정 오류를 표시한다.

### 등록 스택의 Ansible 서비스 배포

| 경로 (`/api/stacks/{stack_id}/ansible` 기준) | 계약 |
| --- | --- |
| `GET /deployments` | 스택의 등록 배포 버전 `source_revision`과 각 실행이 사용한 버전 및 단계 목록을 반환한다. |
| `POST /deployments` | 운영 세션에서 UUID `Idempotency-Key`와 선택적 `retry_of`를 보내면 서버 설정의 배포 버전을 고정해 실행을 등록한다. |
| `GET /deployments/{run_id}` | 스택에 속한 실행의 상태, 실행에 사용된 버전, 확인된 VPC와 순서가 있는 단계 이벤트를 반환한다. VPN을 사용했던 실행은 당시 엔드포인트도 반환한다. 이전 승인본의 실행도 당시 버전과 함께 조회할 수 있다. |

- 웹 원문 편집, 검증 및 승인 저장 API는 철회됐다. 변경 요청은 운영 세션, 동일 출처와 `X-Albatross-Ansible: 1`을 확인한다.
- 같은 스택의 같은 키와 요청 본문은 현재 배포 버전이 바뀌어도 기존 실행 ID를 반환한다. 같은 키에 다른 재시도 대상은 409다. 이전 실행을 재시도할 때는 같은 스택의 실패 ID와 새 키를 사용하며 현재 서버 버전을 실행한다.
- 실행기는 등록된 소스의 해시를 대조한 뒤 전체 `deploy.yml`을 실행한다. 같은 스택은 한 번에 하나만 실행하고 중단된 배포를 자동으로 다시 실행하지 않는다.
- 인프라 구성에서 Telegraf를 설치한다. Ansible 서비스 가동은 기존 Telegraf를 확인하고 배포 소스의 수집 설정만 적용한다. 모니터링 파일이 포함된 배포본은 해당 내용도 같은 해시에 포함한다.
- Terraform이 적용·삭제 중 `local-exec`로 실행한 Ansible의 작업명, 들여쓰기, 대상별 결과와 요약을 같은 스트림에 `tool=terraform`으로 기록한다. 실행 인자와 중복 오류 본문을 제외하고, 민감값과 문자열 인덱스는 저장 전에 가린다. 일반 셸의 표준 출력과 Plan 원문은 공개하지 않는다.
- `/api/stacks/{stack_id}/console/stream`은 Terraform의 진행 출력·stderr 진단과 `ansible-playbook -v`의 stdout·stderr를 실행 중 전달한다. 실행 UUID는 이벤트 메타데이터에 넣는다. 출력을 저장하기 전에 알려진 민감값과 Terraform이 인용한 입력 원문을 가린다. Terraform의 기계 판독용 Plan 본문은 승인 처리에 사용한다.
- 호스트 워커는 웹 등록을 다시 읽어 각 VPC의 원본 state·EC2·공유 실행 잠금을 사용한다. 관리 API는 워커의 최신 VPC·lineage와 상태 관측을 대조한 뒤 서비스 가동·중지를 허용하며 기존의 수동 스택 등록도 지원한다.

### 인프라와 서비스 수명 주기

- `GET /ansible/deployments?latest_only=true`는 같은 스택에서 최근 실행을 최대 한 건만 `runs`에 담는다. `previous_count`는 최근 20건 중 나머지 건수(0~19)다. 실행이 없으면 빈 배열과 0을 반환한다. 매개변수를 생략하면 기존 응답 형식과 최대 20건을 유지한다.
- `GET /ansible/deployments`는 기존 실행 이력과 함께 `lifecycle`의 상태, 확인 시각, VPC, 가동·중지 가능 여부와 근거를 반환한다. `start_block_code`와 `stop_block_code`는 작업별 차단 사유이며 실행할 수 있으면 null이다. `POST /ansible/deployments`는 `action=start|stop`을 받으며 이전 클라이언트의 기본값은 `start`다. 최신 관측 때문에 요청을 거절하면 기존 오류 외에 `detail.reason_code`를 제공한다. 멱등성은 스택, 요청 ID, 작업과 재시도 대상에 적용한다.
- 인증된 서비스 요청은 Terraform과 같은 스택 잠금에서 현재 state와 배포 대상의 관측을 확인한 뒤 예약한다. 실행 중이거나 대기 중인 작업이 있으면 같은 스택의 다른 변경을 거부한다.
- EC2 ID·프로젝트 태그·역할·사설 IP와 전원 상태를 따로 확인한다. 대조된 EC2 하나라도 중지돼 있으면 `ec2_stopped`로 가동을 막고 실행 중인 대상의 서비스 상태를 관측한다. 실제 대상이 다르면 `inventory_mismatch`로 가동·중지를 모두 막는다. EC2 상태가 전환 중이면 `ec2_state_changing`을 제공한다.
- 웹 등록 스택의 첫 가동에서 기존 Vault가 없으면 같은 스택 잠금에서 암호화된 Vault와 암호 파일을 함께 게시한다. Patroni 상태와 성공한 중지 기록은 이전 앱 배포의 근거로 쓰지 않는다. 기존 Vault와 암호 파일을 재사용하며, 하나만 남았거나 이전 가동 이력이 있는 스택에는 기존 자격 증명 복원을 요구한다.
- 중지는 선택 VPC의 검증된 실행 중 EC2에 SSM으로 연결해 서비스 유닛을 순서대로 중지하고 포트가 닫혔는지 확인한다. 전원이 꺼져 연결을 건너뛴 EC2는 완료 전 다시 확인한다. Patroni 스택은 FastAPI를 중지한 뒤 Patroni를 중지하기 전에 DB를 S3에 백업한다. 결과는 `stop_backup` 이벤트에 남기며 성공하면 `backup_id`와 `backup_at`을, 앞선 중지의 백업을 유지하면 `verified_at`도 포함한다. 백업 실패는 이벤트의 `failed` 상태와 코드로 알리고 중지는 계속한다. 백업의 공통 절차는 API와 호스트 워커가 함께 쓰는 `ansible_workflow.py`에 두고 표준 라이브러리만 사용한다. 배포 파일, 앱 Vault, Writer DNS 및 Loki 구성은 이 작업의 입력과 분리한다. 가동 실행에서 기존 서비스를 유지하며 수집기를 준비한 경우 `logs` 단계에 수집기의 로컬 준비 결과를 기록한다.
- Terraform 변경 요청과 삭제 실행 직전에는 같은 스택의 Ansible 가동·중지 대기열을 확인한다. 실행 대기 중이거나 실행 중인 작업이 있거나 대기열 조회가 실패하면 요청을 차단한다. 서비스 관측은 예시 서비스 상태 표시에 사용한다. 관리 리소스가 없는 state에서는 삭제 대상 없음 결과를 볼 수 있다. 실제 백업 버킷 `BucketNotEmpty` 오류는 버킷 이름과 함께 기록한다.

- `MGMT_ANSIBLE_PROGRESS_DIR`에서 Ansible이 원자적으로 갱신한 `<run_id>.json`을 읽는다. Compose의 경로는 `/etc/albatross/ansible-progress`이며 호스트의 `ops/inventory/ansible-progress`에 대응한다. 경로 설정, 디렉터리 또는 일치하는 실행이 없으면 `runs`는 빈 배열이다.
- 실행에는 `run_id`(UUID), `kind`(`deploy`, `recovery`), `vpc_id`, `inventory_set`(실제 프로젝트 식별자), `status`(`running`, `succeeded`, `failed`), `updated_at`, `incident_id`(ID 또는 `null`), `events`를 제공한다. VPC ID는 정확히 일치해야 하며 실행별 기록을 최신 갱신순으로 반환한다.
- 이벤트는 `seq`, `step`, `status`(`running`, `succeeded`, `failed`, `skipped`), `observed_at`, `node_id`, `evidence`를 제공한다. `node_id`와 `evidence`는 `null`일 수 있다. 시각은 RFC3339 UTC로 제공하고, 응답에는 정해진 필드와 콜백이 만든 증거만 포함한다. Ansible 원문 출력과 비밀값은 공개하지 않는다.
- 배포 단계는 `preflight`, `prepare_hosts`, `telegraf`, `postgresql`, `fastapi`, `nginx`, `initial_backup`이다. 복원 단계는 `prepare_hosts`, `postgresql`, `restore`다.
- 실제 복원 플레이북 실행 시 체크아웃에 진행 콜백이 있으면 기존 Ansible 환경에 추가한다. 확인한 VPC ID, 복구 EC2 ID, 프로젝트 식별자 기본값(`backup_project`), 해당 사고 ID를 전달한다. 별도 진행 경로 지정 없이 실행할 때는 인벤토리 옆 `ansible-progress`를 사용한다. 검증 전용 호출은 진행 이벤트를 기록하지 않는다.
- 진행 상태는 Ansible이 보고한 실행과 단계의 결과다. 실제 설정 변경 여부, DNS 전환과 앱 정상화는 기존 복구·사고 API에서 각 증거를 확인한다.

## 배포 콘솔

- 기존 대시보드 Terraform 실행기는 `plan`과 `apply`의 공개 가능한 진행 출력을 실행 중 전송한다. MGMT 호스트에서 운영자가 실행하는 Terraform·Ansible은 로컬 기록기로 같은 스트림에 기록할 수 있다. Ansible 고정 작업명과 호스트별 상태, Terraform 리소스 진행 줄과 종료 결과를 보여준다.
- 서비스 로그 조회는 수집기가 정리한 읽기 전용 JSON 스냅샷을 같은 스택·서비스에 한해 제공한다. 수집된 줄이 없는 소스는 빈 목록으로, 읽을 수 없는 스냅샷은 `503 SERVICE_LOGS_UNAVAILABLE`로 구분한다.
- 입력값·출력값과 모듈 결과 본문은 웹 기록에서 제외한다. 기존 콘솔에서 실행한 명령의 원문은 기존 터미널에서 확인할 수 있다.
- 첫 연결은 스택별 최근 200개 이벤트를 보여준다. `Last-Event-ID` 또는 `after`로 이어 받으며 보존 범위를 넘어가면 `reset` 뒤 최근 기록으로 갱신한다. 연결 유지를 위한 heartbeat를 보내고 스택당 최근 이벤트 10,000개를 보존한다.

## CCE 실행과 결과

- 관리 호스트는 등록 스택의 실제 VPC에서 실행 중이며 SSM으로 접속할 수 있는 EC2를 찾는다. API와 점검 워커는 같은 읽기 전용 대상 목록을 사용하고, 생성 시각과 스택·리전·VPC·EC2 범위를 검증한다. 호스트는 EC2별 SSM SSH 경로를 점검 시 열며 기존 수동 등록 경로도 지원한다.
- 등록된 Terraform state에서 VPC가 교체되면 CCE는 같은 state의 리전·계정·프로젝트를 대조해 새 VPC의 EC2를 조회한다. 다른 스택이 등록한 VPC는 해당 스택에서만 점검할 수 있다. 두 state가 같은 미등록 VPC를 가리키면 두 스택 모두 점검 대상이 비어 있다.

1. 관리 API가 시작되면 릴리스 이미지에 포함한 기본 점검 소스 또는 VM에 지정한 리비전을 준비한다. `GET /api/audit/catalog`는 로컬 카탈로그와 적용 버전을 읽는다. CCE 화면을 열거나 **다시 조회**를 누르면 `POST /api/audit/catalog/sync`에 `{}`를 보내 세 공개 저장소의 `main`을 조회한다. `{"repository":"unix","branch":"feature/unix"}`를 보내면 선택한 브랜치를 수동 반영한다.
   - 정상 조회한 브랜치는 실행할 스크립트가 0개여도 200으로 응답한다. `repositories[].source`에 적용한 브랜치와 커밋을 반환하고, 해당 범위의 `checks`는 0개다. 저장소 조회 실패는 `branch_status: unavailable`과 마지막 적용 버전으로 표시한다. 적용한 카탈로그를 읽을 수 없으면 503을 반환한다.
   - 새 점검에 사용할 목록은 관리 VM의 모든 스택이 공유한다. 동기화해도 이미 접수한 작업은 저장된 실행 버전을 유지한다. `main`에서 같은 커밋의 `check/`와 `fix/`를 함께 가져오고 조치 계약 v2를 검증한다. 다른 브랜치에서는 점검만 허용한다.
2. `POST /api/audit/runs`는 노드 ID와 선택 범위를 검증하고 접수 시점의 `revision`을 노드별 작업에 저장한다. 요청에 포함된 `revision`이 현재 버전과 다르면 409를 반환한다. 선택 범위에 실행할 항목이 없으면 409를 반환한다. 자동 범위에서는 실행 목록이 있는 범위를 대상으로 호스트의 OS와 서비스를 확인한다. 워커가 스크립트 전송, 점검 및 결과 수집의 진행 상황을 저장한다.
3. `GET /api/audit/runs`와 `GET /api/audit/runs/{run_id}`로 작업 상태, 항목별 증적, 판정 방식과 점검 시각을 읽는다. `POST /api/audit/runs/{run_id}/recheck`는 해당 보고서의 실행 버전과 범위를 다시 사용한다.
   - 보고서의 `report.source_revisions`에 세 저장소의 원본 커밋을 기록한다. 미리보기, 조치와 재점검은 저장된 실행 버전을 사용한다. 롤백은 해당 백업을 만든 버전을 사용한다. 실행본이 사라진 경우 `snapshot_available: false`로 표시하고 기존 보고서 조회만 허용한다.
   - 이전 보고서도 조회 시 폐기한 외부 검사 결과를 제외한다. 사고 보고서의 CCE 집계에는 KISA Unix, Web, DBMS 중 해당되는 항목만 넣는다. 감사 서비스 상태와 조치 권한은 유지한다.
   - 항목에는 `verdict_reason`(판정 이유 한 문장, 없으면 `null`)과 `observations`(최대 30행, 없으면 `[]`)가 있다. 각 행은 `target`, `current`, `expected`, `ok`, `decisive`, `note`만 가진다. 지금은 CCE-DBMS 항목만 값을 보낸다. 관리 DB 스키마는 바꾸지 않고 기존 `report` jsonb에 함께 저장한다.
   - 항목에는 `fix_snippet`(고칠 줄만 담은 조각, 없으면 `null`)도 있다. 형식은 `{"language": "sql"|"ini"|"json"|"shell", "title": 문자열(1~200자), "lines": [문자열...](1~20줄, 줄당 200자, 줄바꿈 없음)}`이다. CCE-DBMS가 양호·수집 실패에서는 `null`을 보낸다. 노드와 API 모두 형식이 틀리거나 조각 어디든 비밀값 패턴(`SECRET_PATTERNS`와 SQL 비밀번호 상수 `PASSWORD '…'`)이 보이면 값을 가리지 않고 조각 전체를 `null`로 두며, 점검 결과와 보고서는 거부하지 않는다. 저장된 보고서도 조회할 때 같은 검사를 다시 거친다.
   - 보고서의 `dbms_role`은 DBMS 점검 시점의 역할(`writer`, `streaming`)이며 확인하지 못하면 `null`이다. DBMS가 아닌 범위만 다시 점검하면 직전 DBMS 점검의 역할을 유지한다.
   - 저장과 응답 전에 비밀번호 해시, 접속 문자열, `password=`·`PGPASSWORD=`·`sslkey=`의 값, 키 블록은 값만 `(값 숨김)`으로 바꾼다. 워커 로그에는 결과 내용을 남기지 않는다.
   - `GET /api/audit/catalog`의 `targets[].instance_id`는 SSM 경로로 등록한 노드의 EC2 ID다. SSH로 등록한 노드는 `null`이다.
4. WEB-04·16·18·19는 항목별 조치 API로 계획을 확인하고 적용한다. 적용과 롤백 후 같은 노드에서 해당 항목과 관련 설정을 재점검한다. auditd 조치는 별도 승인된 노드에 적용한다.
   - 서로 다른 노드는 최대 3대까지 병렬 처리한다. 대기 순서는 조치, 후속 점검, 일반 점검 순이며 각 그룹에서는 먼저 접수한 작업을 먼저 실행한다. `queue_position`은 아직 실행하지 않은 요청 중 현재 순서다.
   - 조치 단계는 `stage`로, 후속 점검은 `recheck_id`와 `recheck_state`로 구분한다. 계획 재확인, 대상 대조, 동의 확인을 통과해야 적용한다. 조치에 성공해도 후속 점검이 실패하면 마지막 보고서를 유지한다.
5. 현재 결과는 등록 노드의 실제 ID·등록 정보로 매칭한다. 새 EC2가 이전 EC2와 같은 이름을 써도 새 ID의 결과를 수집한 뒤 표시한다.

## 사고와 복구 판정

- 서비스 복구 시연과 연결한 실행은 `evidence`에 `drill_id`, `incident_at`, `origin=simulation`과 함께 요청 시각 `drill_requested_at`을 저장한다. 워커가 기록한 같은 중지 시각의 표본에 `service=false`가 있어야 `service_stop_confirmed`가 참이다. 이 값은 EC2 중지, 부하 점검, 일반 장애의 근거로 사용하지 않는다. 이전 버전은 두 필드를 생략할 수 있다.

- 종료·중지 감지, 복원 시작과 검증, DNS 전환, 앱 정상화를 같은 사고에 기록한다. 최종 앱 정상화는 전환 이후 FastAPI 요청이 실제 복구 DB를 읽은 증거에 근거한다.
- 실제 복구 시간은 장애 시각에서 앱 정상화까지 계산한다. 장애 시각이 확인되지 않은 경우 감지 시각을 시작점으로 쓴다.
- 백업 기준 손실 추정치는 복구에 사용한 백업 시각에서 장애 또는 감지 시각까지의 차이다. 목표 RTO와 RPO는 사고 생성 시 저장된 설정값을 응답에 포함한다.
- 자료가 없거나 수집에 실패한 경우 원인과 관측 시각을 반환해 화면에서 정상이나 0과 구별할 수 있게 한다.

## 환경과 완료 기준

- `dev`는 `/api/demo/environment`와 `/api/demo/metrics/{node_id}`에서 시드된 관리 DB를 읽는다. 사고 역시 dev 시드에서 읽는다.
- `prod`는 AWS, Prometheus, 실제 등록 인벤토리와 운영 관리 DB 기록을 읽는다. 연결·권한·등록 오류가 생겼을 때 프런트가 대기 또는 오류를 구체적으로 표시할 수 있어야 한다.
- 같은 이름의 새 EC2, 수집기 단절, 재점검 전후, 잘못된 복구 대상 ID, 전환 이전 DB 응답으로 각각 확인한다. 등록 ID가 바뀐 경우 이전 판정이 묶이지 않고 전환 이후 증거를 확인했을 때 사고가 정상화로 끝나야 한다.
- 배포와 복원 중 같은 실행 ID에서 관측 이벤트가 늘어나는지 확인한다. 두 OS 프로젝트의 VPC, 동일 VPC의 여러 실행, 진행 파일이 없는 VPC를 조회해 범위를 검증한다. 복원 진행 성공 뒤에도 DNS와 앱 검증이 기존 API의 증거에 따라 갱신되어야 한다.

실행과 요청 예시는 [README](../../api/README.md), CCE 작업 인터페이스는 [audit_api.py](../../api/app/audit_api.py), 사고 시각 계산과 저장은 [incidents.py](../../api/app/incidents.py)에 있다.

## 실습 VPC 장애·복구 시연

- `GET /api/stacks/{stack_id}/failover-demo`는 `vpc_id`, `node_id`, `workload`를 함께 받는다. 가능 여부와 관계없이 정상 응답의 `scope`에 요청 범위를 돌려준다. `workloads[workload]`는 검증한 대상·대기 DB, `autonomous_recovery: true`, `service_enabled`·`ec2_enabled`, 각각의 차단 사유 `message`·`ec2_message`를 포함한다. 이전 수동 등록과 범위가 일치하면 기존 설정도 쓸 수 있다.
- DB 조회는 선택 대상과 별도로 `workloads.db.primary`를 반환한다. 같은 VPC의 Writer 대상 중 실행 중이고 `/primary`가 정상인 한 대만 표시한다. 불명확할 때는 `null`이다. 대기 DB를 선택해도 리더를 자동으로 중지 대상으로 바꾸지 않는다.
- 자동 대상은 등록한 Terraform state, 해당 리전에서 조회한 AWS VPC 소유권, 같은 VPC에서 실제 관측한 EC2의 ID와 역할로 확인한다. HTTPS 프로브는 확인한 AWS ALB로 연결한다. 별도 주소와 공개 도메인이 없으면 같은 state의 ALB용 실습 인증서와 호스트 이름을 검증한다. Terraform이 관리하는 FIS 템플릿은 해당 ID로 AWS에서 읽어 VPC·EC2 태그, 대상 한 대의 ARN과 중지 동작을 대조한다. 자동 기동 예약을 포함한 템플릿을 거부한다. 선택한 노드와 확인창에 표시한 DB Standby가 달라졌으면 시작 요청은 409를 반환한다.
- 시작 `POST`는 관리 세션·동일 출처, `Idempotency-Key`, 선택한 VPC·EC2와 서비스·작업 종류를 확인한다. 같은 VPC 또는 스택에서 한 시연만 진행하고 Terraform 및 예시 서비스 작업과 함께 실행하지 않는다.
- 관리 API는 요청을 보내기 직전에 복구 조건과 대체 경로를 확인한다. 서비스 시연은 고정한 SSM 문서에서 한 서비스의 비정상 종료만 유발한다. Web과 FastAPI는 systemd 재시작을, DB는 Patroni의 복구와 역할을 관측한다. EC2 시연은 모니터링 서버(AZ B 한 대)의 최신 복구 지표와 `AutoRecover` 태그를 확인한 뒤 AWS FIS로 한 대만 중지한다. 관리 API에는 복구 실행 경로를 두지 않는다.
- `GET .../runs/{run_id}`와 `GET .../timeline`은 실제로 관측한 종료, 대체 응답, systemd 재시작 또는 모니터링 서버의 시작 요청, EC2 실행 상태와 원래 노드 응답을 구분한다. DB 전환에는 승격과 Writer 쓰기·롤백, 기존 노드의 복제 재합류가 필요하다. 원래 Primary가 계속 쓰기를 처리하면 별도 기록한다. 전환이나 복구 주체를 확인하지 못한 실행은 `unverified`로 남긴다. 이전 시연의 기록은 유지한다.

## VPC 목록 표시 설정

`PATCH /api/stacks/{stack_id}/visibility`는 관리 세션과 동일 출처에서 `{"hidden": true}` 또는 `{"hidden": false}`를 받는다. `GET /api/stacks`는 표시 중인 `stacks`와 숨긴 항목이 있을 때의 `hidden_stacks`를 반환한다. 숨김 설정은 관리 VM의 VPC 목록에 적용한다. Terraform 등록과 실행 이력은 기존 스택 ID로 조회한다.

## 예시 앱 자동 배포

관리 API의 기존 Ansible 배포 조회에 워커가 등록한 VPC의 delivery를 포함한다. apps는 web과 api의 활성 여부, 설정 버전, 최근 적용·이전·최신 빌드와 대기 사유를 담고 history는 같은 스택과 VPC의 최근 앱 작업 10건만 담는다.

로그인과 동일 출처 확인을 거친 POST /api/stacks/{stack_id}/ansible/releases는 vpc_id, role, operation(enable, disable, rollback), version만 받는다. 저장소·명령·호스트·커밋은 클라이언트가 정하지 않는다. Web과 FastAPI 자동 배포는 기본으로 켜진다. 워커가 가동을 확인한 스택·VPC에만 누락된 정책을 추가한다. 수동 해제와 롤백 설정은 유지하고 새 VPC에는 이전 정책을 복사하지 않는다. 기존 Terraform·서비스·복구 작업과 겹치지 않게 큐와 실행 잠금을 공유한다. 중지한 서비스나 DB를 변경하지 않는다. 배포 실패 시 같은 커밋을 반복 실행하지 않는다.

## 관리 콘솔 버전

로그인이 필요한 `GET /api/management/releases`는 이 VM에서 호스트 워커가 확인한 팀 릴리스 최대 20건을 최신순으로 제공한다. 응답은 버전, 소스 커밋, 확인 시각과 관리 웹·API·워커·Ansible 실행기의 공개 이미지로 제한한다. 설치 경로, 계정, 환경 설정을 노출하지 않는다.

### EC2와 서비스 장애 관측

등록된 스택에서 관리 API가 EC2 상태와 두 상태 검사를 직접 읽는다. 모니터링 서버에 접근하지 못해도 EC2 관측을 저장한다. 서비스와 부하 표본은 같은 VPC의 AZ별 수집 경로에서 읽는다. 복구 여부와 관계없이 장애를 먼저 저장하고 같은 대상에서 정상 상태를 확인하면 기존 사건을 갱신한다. GET `/api/stacks/{stack_id}/observed-incidents`는 스택과 선택한 `vpc_id`의 최근 200건, 마지막 조회 시각과 이전 기록 존재 여부를 반환한다.

### 워크로드 수집·전송 설정

AWS 인벤토리의 선택 필드 `monitoring_intervals`는 스택의 Terraform 계보와 구성 ID가 일치하는 마지막 적용본만 읽는다. `collection`은 Telegraf의 `agent.interval`을 쓴다. `loki_flush`는 Loki 출력의 `flush_interval`이 없을 때만 에이전트 설정을 따른다. `prometheus_scrape`는 Telegraf 작업의 `scrape_interval`을 우선하고 없으면 전역 설정을 따른다. 값을 읽지 못하면 해당 필드를 비워 두고 인벤토리를 반환한다. 추가 AWS 호출은 하지 않는다.
