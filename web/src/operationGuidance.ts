export type OperationGuidance = { reason: string; next: string } /* 작업 안내에서 사용할 OperationGuidance 타입을 정의한다 */

const wait: OperationGuidance = { reason: '실행 가능 여부를 확인하는 중입니다.', next: '잠시 뒤 같은 버튼을 다시 누르세요.' } /* 작업 안내의 대기를 정한다 */
const busy: OperationGuidance = { reason: '이 VPC에서 다른 작업이 진행 중입니다.', next: '인프라 콘솔 로그에서 진행 상황을 확인하고 작업이 끝난 뒤 다시 시도하세요.' } /* 작업 안내의 작업 진행 여부를 정한다 */
const serviceBusy: OperationGuidance = { ...busy, reason: '이 VPC에서 서비스 가동 또는 중지가 진행 중입니다.' } /* 작업 안내의 서비스 작업 진행 여부를 정한다 */
const unavailable: OperationGuidance = { reason: '실행 상태를 불러오지 못했습니다.', next: '관리 화면의 연결을 확인하고 잠시 뒤 다시 시도하세요.' } /* 작업 안내의 unavailable를 정한다 */
const login: OperationGuidance = { reason: 'AWS 연결이 끊겨 요청을 진행할 수 없습니다.', next: '화면 위쪽의 AWS 로그인에서 연결한 뒤 다시 시도하세요.' } /* 작업 안내의 login을 정한다 */
const register: OperationGuidance = { reason: '선택한 스택이 없습니다.', next: '위에서 스택을 선택하거나 스택 추가로 등록하세요.' } /* 작업 안내의 register을 정한다 */

const guidance: Record<string, OperationGuidance> = { /* 작업 안내의 guidance를 정한다 */
  loading: wait, /* 로딩 여부 항목에 대응하는 값을 지정한다 */
  directory_unavailable: { reason: '등록된 VPC 목록을 불러오지 못했습니다.', next: '화면 위쪽에서 다시 불러오기를 누르세요.' }, /* directory_unavailable 값에 표시할 문구를 연결한다 */
  stack_unselected: register, /* stack_unselected 항목에 대응하는 값을 지정한다 */
  aws_login_required: login, /* aws_login_required 항목에 대응하는 값을 지정한다 */
  aws_check_failed: { reason: 'AWS 연결 상태를 확인하지 못했습니다.', next: '화면 위쪽에서 AWS 연결을 다시 확인하세요.' }, /* AWS 검사 실패 값에 표시할 문구를 연결한다 */
  auth_required: { reason: '관리 화면 로그인 세션을 확인할 수 없습니다.', next: 'Albatross 관리 화면에 다시 로그인하세요.' }, /* auth_required 값에 표시할 문구를 연결한다 */
  permission_denied: { reason: '이 작업을 요청할 권한이 없습니다.', next: '접속한 관리 주소와 계정의 권한을 확인하세요.' }, /* permission_denied 값에 표시할 문구를 연결한다 */
  origin_conflict: { reason: '로그인과 실행기의 콘솔 주소가 다릅니다.', next: '관리 VM에서 로그인과 실행기에 같은 브라우저 주소를 지정하세요.' }, /* origin_conflict 값에 표시할 문구를 연결한다 */
  origin_invalid: { reason: '실행기에 등록된 콘솔 주소를 사용할 수 없습니다.', next: '관리 VM에서 포트를 포함한 로컬 접속 주소를 확인하세요.' }, /* 출처 유효하지 않은 값에 표시할 문구를 연결한다 */
  origin_denied: { reason: '현재 주소에서 보낸 요청이 거부됐습니다.', next: '팀에 등록된 관리 화면 주소로 접속한 뒤 다시 시도하세요.' }, /* origin_denied 값에 표시할 문구를 연결한다 */
  state_busy: busy, /* 상태 작업 진행 여부 항목에 대응하는 값을 지정한다 */
  service_busy: serviceBusy, /* 서비스 작업 진행 여부 항목에 대응하는 값을 지정한다 */
  failover_demo_busy: { reason: '이 VPC에서 모의 장애가 진행 중입니다.', next: '시연한 서버의 상세에서 복구를 확인한 뒤 다시 누르세요.' }, /* 장애 전환 모의 장애 작업 진행 여부 값에 표시할 문구를 연결한다 */
  deployment_busy: serviceBusy, /* 배포 작업 진행 여부 항목에 대응하는 값을 지정한다 */
  telegram_invalid: { reason: 'Telegram 설정을 읽지 못했습니다.', next: '관리 VM의 deploy/.env에 봇 토큰과 숫자 채팅 ID를 함께 입력하거나 둘 다 비운 뒤 update를 실행하세요.' }, /* telegram_invalid 값에 표시할 문구를 연결한다 */
  telegram_prefix_mismatch: { reason: 'Telegram 설정을 저장할 SSM 경로가 다릅니다.', next: 'deploy/.env의 TELEGRAM_SSM_PREFIX와 Terraform의 telegram_ssm_prefix를 맞춰 주세요.' }, /* telegram_prefix_mismatch 항목에 대응하는 값을 지정한다 */
  terraform_running: { ...busy, reason: '이 VPC에서 Terraform 작업이 진행 중입니다.' }, /* Terraform 실행 중인 값에 표시할 문구를 연결한다 */
  plan_running: { ...busy, reason: '이 VPC에서 인프라 구성 계획을 처리하고 있습니다.' }, /* 계획 실행 중인 값에 표시할 문구를 연결한다 */
  submitting: { reason: '앞서 보낸 요청을 처리하고 있습니다.', next: '실행 결과가 표시될 때까지 기다려 주세요.' }, /* submitting 값에 표시할 문구를 연결한다 */
  stack_observation_only: { reason: '이 VPC는 관측 전용입니다.', next: 'VPC 카드의 연필 메뉴에서 호환되는 Terraform 구성을 연결하세요.' }, /* stack_observation_only 값에 표시할 문구를 연결한다 */
  connected_vpc_destroy_protected: { reason: '외부에서 만든 VPC의 삭제가 보호되어 있습니다.', next: '삭제가 필요한 경우 소유자에게 원래 인프라에서 삭제 대상을 확인해 달라고 요청하세요.' }, /* connected_vpc_destroy_protected 값에 표시할 문구를 연결한다 */
  backup_skip_unavailable: { reason: '백업 없이 삭제할 수 있는 실패 기록이 아닙니다.', next: '인프라 삭제를 다시 실행해 DB 백업을 시도하세요.' }, /* backup_skip_unavailable 값에 표시할 문구를 연결한다 */
  backup_skip_name_mismatch: { reason: '입력한 이름이 선택한 스택의 이름과 다릅니다.', next: '확인창에 표시된 스택 이름을 그대로 입력하세요.' }, /* backup_skip_name_mismatch 값에 표시할 문구를 연결한다 */
  target_unregistered: { reason: '이 VPC의 Terraform 실행 대상이 등록되지 않았습니다.', next: '관리 VM에서 해당 VPC의 Terraform 실행 대상을 등록하세요.' }, /* target_unregistered 값에 표시할 문구를 연결한다 */
  runner_disabled: { reason: 'Terraform 실행기가 설정되지 않았습니다.', next: '관리 VM의 Terraform 실행기 설정을 확인하세요.' }, /* 실행기 비활성 상태 값에 표시할 문구를 연결한다 */
  runner_error: { reason: 'Terraform 실행기에 연결하지 못했습니다.', next: '관리 VM에서 Terraform 실행기와 관리 DB 상태를 확인하세요.' }, /* 실행기 오류 값에 표시할 문구를 연결한다 */
  sandbox_unavailable: { reason: 'Terraform 실행기가 작업 환경을 준비하지 못했습니다.', next: '관리 VM의 Terraform 실행기 설정을 확인하세요.' }, /* sandbox_unavailable 값에 표시할 문구를 연결한다 */
  sandbox_aws_unavailable: { reason: login.reason, next: '홈에서 AWS 계정을 연결한 뒤 다시 시도하세요.' }, /* sandbox_aws_unavailable 값에 표시할 문구를 연결한다 */
  aws_credentials: login, /* AWS 자격 증명 항목에 대응하는 값을 지정한다 */
  configuration_required: { reason: '아직 연결된 Terraform 폴더가 없습니다.', next: '인프라 구성에서 폴더를 선택하고 계획을 확인하세요.' }, /* 미구성 스택에서는 삭제할 리소스가 없다 */
  configuration_changed: { reason: '등록된 Terraform 구성과 현재 파일이 일치하지 않습니다.', next: '인프라 구성에서 선택한 구성과 관리 VM의 파일을 확인하세요.' }, /* 구성 변경된 값에 표시할 문구를 연결한다 */
  external_backend_unsupported: { reason: '이 폴더에는 별도 Terraform backend 설정이 있습니다.', next: '일반 스택은 자체 state를 사용합니다. 기존 원격 state를 쓰는 구성은 원래 환경에서 관리하세요.' }, /* external_backend_unsupported 값에 표시할 문구를 연결한다 */
  folder_region_mismatch: { reason: '계획의 리전이 스택과 다릅니다.', next: 'AWS 공급자의 region과 스택에 선택한 리전을 확인하세요.' }, /* folder_region_mismatch 값에 표시할 문구를 연결한다 */
  folder_source_unsupported: { reason: '웹에서 실행할 수 없는 Terraform 설정이 있습니다.', next: '모듈과 파일 출력 경로를 확인하세요. 일반 폴더에서는 local-exec를 사용할 수 있습니다.' }, /* folder_source_unsupported 값에 표시할 문구를 연결한다 */
  configuration_unavailable: { reason: 'Terraform 구성이나 상태 파일을 읽지 못했습니다.', next: '관리 VM의 구성 폴더와 Terraform 상태 설정을 확인하세요.' }, /* configuration_unavailable 값에 표시할 문구를 연결한다 */
  configuration_scope: { reason: '등록한 프로젝트 또는 리전이 실제 VPC와 일치하지 않습니다.', next: 'VPC 설정과 Terraform의 프로젝트 태그 및 리전을 확인하세요.' }, /* 구성 범위 값에 표시할 문구를 연결한다 */
  service_stop_required: { reason: '서비스 중지를 먼저 확인해야 합니다.', next: '예시 서비스에서 서비스를 중지한 뒤 인프라 삭제를 다시 요청하세요.' }, /* service_stop_required 값에 표시할 문구를 연결한다 */
  service_state_unavailable: { reason: '서비스 작업 상태를 확인하지 못했습니다.', next: '관리 VM의 Ansible 실행기와 작업 기록을 확인하세요.' }, /* service_state_unavailable 값에 표시할 문구를 연결한다 */
  worker_disabled: { reason: 'Ansible 실행기의 작업 폴더가 설정되지 않았습니다.', next: '관리 VM의 Ansible 실행기 설정과 마운트를 확인하세요.' }, /* 워커 비활성 상태 값에 표시할 문구를 연결한다 */
  worker_index_missing: { reason: 'Ansible 실행기가 아직 배포 목록을 만들지 않았습니다.', next: '잠시 뒤 다시 시도하세요. 계속되면 실행기 상태와 공유 폴더를 확인하세요.' }, /* 워커 순번 누락된 값에 표시할 문구를 연결한다 */
  worker_index_invalid: { reason: 'Ansible 배포 목록을 읽을 수 없습니다.', next: '관리 VM의 실행기 로그와 시스템 시각을 확인하세요.' }, /* 워커 순번 유효하지 않은 값에 표시할 문구를 연결한다 */
  worker_stale: { reason: 'Ansible 배포 목록이 1분 넘게 갱신되지 않았습니다.', next: '관리 VM에서 Ansible 실행기 상태와 최근 로그를 확인하세요.' }, /* 워커 오래된 값에 표시할 문구를 연결한다 */
  worker_registering: { reason: 'Ansible이 새 서버를 등록하고 있습니다.', next: '준비가 끝나면 자동으로 갱신됩니다.' },
  worker_unregistered: { reason: 'Ansible 배포 목록에 이 스택이 없습니다.', next: '선택한 VPC의 Terraform 상태와 실행기의 등록 기록을 확인하세요.' }, /* worker_unregistered 값에 표시할 문구를 연결한다 */
  worker_scope_changed: { reason: '배포 대상과 현재 VPC의 Terraform 상태가 다릅니다.', next: 'VPC를 새로고침하고 실행기에 등록된 대상을 확인하세요.' }, /* 워커 범위 변경된 값에 표시할 문구를 연결한다 */
  state_changed: { reason: '확인하는 동안 배포 대상이나 버전이 바뀌었습니다.', next: '새로고침한 뒤 대상을 다시 확인하세요.' }, /* 상태 변경된 값에 표시할 문구를 연결한다 */
  workflow_disabled: { reason: '이 VPC에 Ansible 배포 버전이나 실행기가 설정되지 않았습니다.', next: '관리 VM의 Ansible 설정과 실행기 상태를 확인하세요.' }, /* 작업 절차 비활성 상태 값에 표시할 문구를 연결한다 */
  source_unavailable: { reason: '등록한 Ansible 파일을 읽을 수 없습니다.', next: '관리 VM의 Ansible 폴더와 deploy.yml을 확인하세요.' }, /* source_unavailable 값에 표시할 문구를 연결한다 */
  credentials_missing: { reason: '이 VPC에 배포할 SSH 키 또는 Vault 설정이 준비되지 않았습니다.', next: '관리 VM에 이 VPC의 SSH 키가 있는지 확인하세요. Vault는 처음 가동할 때만 자동으로 만들며, 이미 배포한 스택이나 파일이 하나만 남은 경우에는 기존 Vault와 암호 파일을 복원하세요.' }, /* 자격 증명 누락된 값에 표시할 문구를 연결한다 */
  inventory_mismatch: { reason: '등록된 서버 정보가 현재 AWS와 일치하지 않습니다.', next: '관리 VM의 인벤토리에서 EC2 ID, 역할, 사설 IP를 현재 VPC의 Terraform 출력과 대조하세요.' }, /* inventory_mismatch 값에 표시할 문구를 연결한다 */
  inventory_configuration_invalid: { reason: 'Terraform의 배포 인벤토리 설정이 올바르지 않습니다.', next: '관리 VM에서 배포 대상의 역할 그룹과 사설 SSH 설정을 확인하세요.' }, /* 인벤토리 구성 유효하지 않은 값에 표시할 문구를 연결한다 */
  ec2_stopped: { reason: '중지된 EC2가 있어 서비스를 가동할 수 없습니다.', next: 'AWS에서 해당 EC2를 시작한 뒤 서비스 가동을 다시 누르세요.' }, /* ec2_stopped 값에 표시할 문구를 연결한다 */
  ec2_stopped_for_stop: { reason: '중지할 수 있는 실행 중인 EC2를 확인하지 못했습니다.', next: '선택한 VPC의 EC2 상태를 확인하세요.' }, /* ec2_stopped_for_stop 값에 표시할 문구를 연결한다 */
  ec2_state_changing: { reason: 'EC2 상태가 바뀌는 중입니다.', next: 'EC2의 시작이나 중지가 끝난 뒤 다시 시도하세요.' }, /* ec2_state_changing 항목에 대응하는 값을 지정한다 */
  no_workload_targets: { reason: '이 VPC에 가동할 예시 서비스의 EC2가 없습니다.', next: '스택을 확인하고 인프라 구성이 끝난 뒤 다시 시도하세요.' }, /* no_workload_targets 값에 표시할 문구를 연결한다 */
  terraform_outputs_missing: { reason: '이 VPC의 Terraform 출력을 읽을 수 없습니다.', next: '해당 스택의 인프라 구성과 Terraform 출력을 확인하세요.' }, /* Terraform 출력값 누락된 값에 표시할 문구를 연결한다 */
  awaiting_observation: { reason: '예시 서비스를 실행할 대상의 상태를 확인하는 중입니다.', next: '인프라 구성이 끝났는지 확인하고 잠시 뒤 다시 시도하세요.' }, /* awaiting_observation 값에 표시할 문구를 연결한다 */
  observation_failed: { reason: '등록된 서버의 서비스 상태를 확인하지 못했습니다.', next: '관리 VM의 Ansible 실행기와 이 VPC의 서버 연결을 확인하세요.' }, /* 관측 실패 값에 표시할 문구를 연결한다 */
  observe_verification_failed: { reason: '서버의 서비스 또는 포트 상태를 확인하지 못했습니다.', next: '인프라 콘솔 로그에서 서버 연결과 최근 확인 결과를 확인하세요.' }, /* observe_verification_failed 값에 표시할 문구를 연결한다 */
  service_not_ready: { reason: '예시 서비스를 실행할 준비가 되지 않았습니다.', next: 'Terraform 구성과 등록된 서버 상태를 확인한 뒤 다시 시도하세요.' }, /* 서비스 미확인 준비 여부 값에 표시할 문구를 연결한다 */
  deletion_unavailable: { reason: '서버에서 이 VPC의 삭제를 허용하지 않았습니다.', next: 'Terraform 실행기 설정과 선택한 VPC의 등록 상태를 확인하세요.' }, /* deletion_unavailable 값에 표시할 문구를 연결한다 */
} /* 작업 안내의 처리 범위를 닫는다 */

export function operationGuidance(code?: string | null, message?: string | null, status?: number, fallback = unavailable): OperationGuidance { /* 코드, 메시지를 받아 작업 안내의 operationGuidance 작업을 처리한다 */
  if (code && Object.hasOwn(guidance, code)) return guidance[code] /* 코드 조건에 해당하면 여기서 결과를 반환한다 */
  if (status === 401) return guidance.auth_required /* 상태 조건에 해당하면 여기서 결과를 반환한다 */
  if (status === 403) return { ...guidance.permission_denied, reason: message || guidance.permission_denied.reason } /* 상태 조건에 해당하면 여기서 결과를 반환한다 */
  return message && message !== code ? { ...fallback, reason: message } : fallback /* 작업 안내의 조건 충족 여부를 반환한다 */
} /* operationGuidance의 처리 범위를 닫는다 */
