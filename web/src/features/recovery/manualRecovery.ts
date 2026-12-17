import { jsonPost, requestJson } from '../../api/client.ts' /* 수동 복구에 필요한 client.ts 모듈을 불러온다 */

export type RecoveryAction = 'start_ec2' | 'restart_nginx' | 'restart_fastapi' | 'start_patroni' /* 수동 복구에서 사용할 RecoveryAction 타입을 정의한다 */
export type RecoveryRun = { /* 수동 복구에서 사용할 RecoveryRun 타입을 정의한다 */
  run_id: string /* 실행 ID 항목에 대응하는 값을 지정한다 */
  instance_id: string /* 인스턴스 ID 항목에 대응하는 값을 지정한다 */
  role: 'web' | 'api' | 'db' | 'db_standby' /* 역할 항목에 대응하는 값을 지정한다 */
  vpc: string /* VPC 항목에 대응하는 값을 지정한다 */
  action: RecoveryAction /* 작업 항목에 대응하는 값을 지정한다 */
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'verification_required' /* 상태 항목에 대응하는 값을 지정한다 */
  code: string /* 코드 항목에 대응하는 값을 지정한다 */
  created_at: string /* 생성 시각 항목에 대응하는 값을 지정한다 */
  updated_at: string /* 수정 시각 항목에 대응하는 값을 지정한다 */
  evidence?: { /* 판정 근거 항목에 대응하는 값을 지정한다 */
    origin?: 'simulation' | 'maintenance' /* 출처 항목에 대응하는 값을 지정한다 */
    incident_at?: string /* 사고 시각 항목에 대응하는 값을 지정한다 */
    drill_id?: string /* 훈련 ID 항목에 대응하는 값을 지정한다 */
    drill_requested_at?: string /* 훈련 요청 시각 항목에 대응하는 값을 지정한다 */
    service_stop_confirmed?: boolean /* service_stop_confirmed 항목에 대응하는 값을 지정한다 */
    ec2_state?: string /* EC2 상태 항목에 대응하는 값을 지정한다 */
    server_name?: string /* 서버 이름 항목에 대응하는 값을 지정한다 */
    observed_at?: string /* 관측 시각 항목에 대응하는 값을 지정한다 */
    first_observed_at?: string /* 첫 관측 시각 항목에 대응하는 값을 지정한다 */
    service_state?: string /* 서비스 상태 항목에 대응하는 값을 지정한다 */
    target_states?: string[] /* target_states 항목에 대응하는 값을 지정한다 */
  } /* RecoveryRun의 처리 범위를 닫는다 */
  trigger_kind?: 'manual' | 'automatic' /* 계기 유형 항목에 대응하는 값을 지정한다 */
} /* RecoveryRun의 처리 범위를 닫는다 */

export type RecoveryPolicy = { /* 수동 복구에서 사용할 RecoveryPolicy 타입을 정의한다 */
  auto_restart: boolean /* 자동 재시작 항목에 대응하는 값을 지정한다 */
  maintenance: boolean /* maintenance 항목에 대응하는 값을 지정한다 */
  revision: number /* 리비전 항목에 대응하는 값을 지정한다 */
  automatic_available: boolean /* 자동 가용 항목에 대응하는 값을 지정한다 */
} /* RecoveryPolicy의 처리 범위를 닫는다 */

export type RecoveryTarget = { /* 수동 복구에서 사용할 RecoveryTarget 타입을 정의한다 */
  instance_id: string /* 인스턴스 ID 항목에 대응하는 값을 지정한다 */
  vpc: string /* VPC 항목에 대응하는 값을 지정한다 */
  action: RecoveryAction | null /* 작업 항목에 대응하는 값을 지정한다 */
  reason: string | null /* 사유 항목에 대응하는 값을 지정한다 */
  runs: RecoveryRun[] /* 실행 목록 항목에 대응하는 값을 지정한다 */
  manual_demo_id?: string | null /* 수동 모의 장애 ID 항목에 대응하는 값을 지정한다 */
  manual_until?: string | null /* manual_until 항목에 대응하는 값을 지정한다 */
  server_mode?: 'automatic' | 'manual' | 'custom' | null /* 서버 실행 모드 항목에 대응하는 값을 지정한다 */
  server_counts?: { automatic: number; manual: number } /* 서버 집계 항목에 대응하는 값을 지정한다 */
  counts?: { automatic: number; manual: number } /* 집계 항목에 대응하는 값을 지정한다 */
  policy?: RecoveryPolicy /* 정책 항목에 대응하는 값을 지정한다 */
} /* RecoveryTarget의 처리 범위를 닫는다 */

export const recoveryActions: Record<RecoveryAction, string> = { /* 수동 복구의 복구 작업 목록을 정한다 */
  start_ec2: 'EC2 시작', /* 시작 EC2 항목에 대응하는 값을 지정한다 */
  start_patroni: 'PostgreSQL 복구', /* start_patroni 항목에 대응하는 값을 지정한다 */
  restart_nginx: 'Nginx 재시작', /* 재시작 Nginx 항목에 대응하는 값을 지정한다 */
  restart_fastapi: 'FastAPI 재시작', /* restart_fastapi 항목에 대응하는 값을 지정한다 */
} /* 수동 복구의 처리 범위를 닫는다 */

export function recoveryActionForDetails(role: string | null | undefined, state: string): RecoveryAction | undefined { /* 역할, 상태를 받아 수동 복구의 recoveryActionForDetails 작업을 처리한다 */
  if (role === 'web') return state === 'stopped' ? 'start_ec2' : 'restart_nginx' /* 역할 조건에 해당하면 여기서 결과를 반환한다 */
  if (role === 'api') return state === 'stopped' ? 'start_ec2' : 'restart_fastapi' /* 역할 조건에 해당하면 여기서 결과를 반환한다 */
  if (role === 'db' || role === 'db_standby') return state === 'stopped' ? 'start_ec2' : 'start_patroni' /* 역할 조건에 해당하면 여기서 결과를 반환한다 */
} /* recoveryActionForDetails의 처리 범위를 닫는다 */

const reasons: Record<string, string> = { /* 수동 복구의 reasons을 정한다 */
  already_healthy: '서비스 장애가 관측되지 않았습니다.', /* already_healthy 값에 표시할 문구를 연결한다 */
  deployment_busy: '서비스 가동·중지 또는 복구 작업이 진행 중입니다.', /* 배포 작업 진행 여부 값에 표시할 문구를 연결한다 */
  failover_demo_busy: '장애 시연이 진행 중입니다.', /* 장애 전환 모의 장애 작업 진행 여부 값에 표시할 문구를 연결한다 */
  state_busy: 'Terraform 작업이 진행 중입니다.', /* 상태 작업 진행 여부 항목에 대응하는 값을 지정한다 */
  ec2_state_changing: 'EC2가 전환 중이거나 현재 상태에서 조치할 수 없습니다.', /* ec2_state_changing 항목에 대응하는 값을 지정한다 */
  ec2_already_running: '이미 실행 중인 EC2입니다.', /* ec2_already_running 값에 표시할 문구를 연결한다 */
  intent_stopped: '서비스 중지가 요청된 스택입니다.', /* intent_stopped 값에 표시할 문구를 연결한다 */
  intent_unknown: '이 VPC의 서비스 가동 기록을 확인하지 못했습니다.', /* intent_unknown 값에 표시할 문구를 연결한다 */
  manual_start_disabled: '자동 복구 대상이거나 수동 시작이 등록되지 않은 EC2입니다.', /* 수동 시작 비활성 상태 값에 표시할 문구를 연결한다 */
  monitoring_unavailable: '최신 장애 근거를 확인하지 못했습니다.', /* monitoring_unavailable 값에 표시할 문구를 연결한다 */
  recovery_unavailable: '호스트 복구 워커에 연결할 수 없습니다.', /* recovery_unavailable 값에 표시할 문구를 연결한다 */
  target_health_unavailable: '해당 노드의 ALB 대상 상태를 확인하지 못했습니다.', /* target_health_unavailable 값에 표시할 문구를 연결한다 */
  ec2_checks_unhealthy: 'EC2 상태 검사를 먼저 확인하세요.', /* EC2 검사 목록 비정상 항목에 대응하는 값을 지정한다 */
} /* 수동 복구의 처리 범위를 닫는다 */

const runMessages: Record<string, string> = { /* 수동 복구의 runMessages을 정한다 */
  patroni_check: 'Patroni 실행과 대기 DB의 스트리밍 복제 확인 중', /* patroni_check 항목에 대응하는 값을 지정한다 */
  db_not_ready: 'DB 리더, 복제 및 etcd 상태를 확인하세요.', /* DB 미확인 준비 여부 항목에 대응하는 값을 지정한다 */
  service_down: '서비스 중지 확인 · 복구 대기', /* service_down 값에 표시할 문구를 연결한다 */
  external_recovery: '서비스 정상 응답 확인 · 복구 방법 미확인', /* external_recovery 값에 표시할 문구를 연결한다 */
  incident: '서비스 중지 또는 이상 확인', /* 사고 값에 표시할 문구를 연결한다 */
  queued: '접수됨', /* 대기 값에 표시할 문구를 연결한다 */
  credentials_missing: '대상 서버의 SSH 키를 확인하세요.', /* 자격 증명 누락된 값에 표시할 문구를 연결한다 */
  ssh_or_os_unverified: '대상 서버의 접속 정보와 운영체제를 확인하세요.', /* ssh_or_os_unverified 값에 표시할 문구를 연결한다 */
  target_unregistered: '스택에 등록된 대상 정보를 확인하세요.', /* target_unregistered 값에 표시할 문구를 연결한다 */
  service_result_unknown: '명령 실행 후 상태를 확인하지 못했습니다.', /* 서비스 결과 미확인 값에 표시할 문구를 연결한다 */
  observation_failed: 'AWS 또는 워커 상태를 확인하지 못했습니다.', /* 관측 실패 항목에 대응하는 값을 지정한다 */
  ansible_timeout: '실행 시간이 초과되었습니다. 대상 상태를 확인하세요.', /* Ansible 제한 시간 값에 표시할 문구를 연결한다 */
  preflight: '대상과 작업 상태 확인 중', /* preflight 값에 표시할 문구를 연결한다 */
  connecting: '대상에 연결 중', /* connecting 값에 표시할 문구를 연결한다 */
  ec2_start_requested: 'EC2 시작 요청 중', /* EC2 시작 요청 항목에 대응하는 값을 지정한다 */
  ec2_checks_pending: 'EC2 상태 검사 대기 중', /* EC2 검사 목록 대기 중인 항목에 대응하는 값을 지정한다 */
  service_check: '서비스 상태 확인 및 복구 중', /* 서비스 검사 값에 표시할 문구를 연결한다 */
  target_health_pending: '해당 노드의 ALB 정상 복귀 확인 중', /* 대상 상태 검사 대기 중인 값에 표시할 문구를 연결한다 */
  monitor_start: '모니터링 서버가 EC2 시작을 요청했습니다.', /* monitor_start 값에 표시할 문구를 연결한다 */
  ec2_running: 'EC2 실행 상태 확인', /* EC2 실행 중인 항목에 대응하는 값을 지정한다 */
  ec2_recovered: '기존 EC2 재기동 및 해당 노드의 HTTP 200 응답 확인', /* ec2_recovered 값에 표시할 문구를 연결한다 */
  ec2_started: 'EC2 기동 및 상태 검사 완료', /* EC2 시작 항목에 대응하는 값을 지정한다 */
  ec2_already_starting: '기동 중인 EC2의 상태 검사 완료', /* ec2_already_starting 값에 표시할 문구를 연결한다 */
  service_recovered: '서비스와 해당 노드의 ALB 상태 정상', /* service_recovered 값에 표시할 문구를 연결한다 */
  already_healthy: '서비스와 해당 노드의 ALB 상태 정상 확인', /* already_healthy 값에 표시할 문구를 연결한다 */
  database_not_ready: 'FastAPI의 DB 연결 확인 실패', /* 데이터베이스 미확인 준비 여부 항목에 대응하는 값을 지정한다 */
  nginx_config_invalid: 'Nginx 설정 검사 실패', /* Nginx 설정 유효하지 않은 항목에 대응하는 값을 지정한다 */
  service_http_failed: '서비스 HTTP 응답 확인 실패', /* 서비스 HTTP 실패 값에 표시할 문구를 연결한다 */
  service_command_failed: '서비스 시작·재시작 실패', /* 서비스 명령 실패 값에 표시할 문구를 연결한다 */
  unit_unavailable: '등록된 systemd 서비스를 확인하지 못했습니다.', /* unit_unavailable 값에 표시할 문구를 연결한다 */
  service_state_changing: '서비스 상태가 전환 중입니다.', /* service_state_changing 값에 표시할 문구를 연결한다 */
  ec2_checks_timeout: 'EC2 상태 검사 결과를 확인해야 합니다.', /* EC2 검사 목록 제한 시간 항목에 대응하는 값을 지정한다 */
  target_health_timeout: '해당 노드의 ALB 복귀를 확인해야 합니다.', /* 대상 상태 검사 제한 시간 값에 표시할 문구를 연결한다 */
  worker_interrupted: '워커가 중단됐습니다. 실제 대상 상태를 확인하세요.', /* worker_interrupted 값에 표시할 문구를 연결한다 */
  queue_expired: '워커가 제한 시간 내에 요청을 가져가지 못했습니다.', /* queue_expired 값에 표시할 문구를 연결한다 */
  target_changed: '접수 후 연결 상태나 배포 대상이 바뀌어 복구를 중단했습니다.', /* 대상 변경된 값에 표시할 문구를 연결한다 */
  intent_changed: '접수 뒤 운영 의도가 변경됐습니다.', /* intent_changed 값에 표시할 문구를 연결한다 */
  maintenance_active: '점검 모드에서 자동 재시작을 보류했습니다.', /* maintenance_active 값에 표시할 문구를 연결한다 */
  auto_policy_changed: '자동 재시작 설정이 변경됐습니다.', /* 자동 정책 변경된 값에 표시할 문구를 연결한다 */
} /* 수동 복구의 처리 범위를 닫는다 */

export function recoveryReason(reason: string | null) { /* 사유를 받아 수동 복구의 recoveryReason 작업을 처리한다 */
  return reason ? (reasons[reason] ?? '대상과 복구 조건을 다시 확인하세요.') : '' /* 수동 복구 처리 결과를 호출부에 반환한다 */
} /* recoveryReason의 처리 범위를 닫는다 */

export function recoveryRunMessage(run: Pick<RecoveryRun, 'code' | 'status'> & Partial<Pick<RecoveryRun, 'role' | 'action'>>) { /* 실행을 받아 수동 복구의 recoveryRunMessage 작업을 처리한다 */
  if (run.role === 'db' || run.role === 'db_standby') { /* run.role 값이 비교 기준과 일치하는지 확인한다 */
    if (run.code === 'service_recovered' || run.code === 'already_healthy') return 'Patroni와 스트리밍 복제 정상' /* run.code 조건에 해당하면 여기서 결과를 반환한다 */
    if (run.code === 'ec2_recovered') return 'EC2 재기동 및 DB 복제 재합류 확인' /* run.code 조건에 해당하면 여기서 결과를 반환한다 */
  } /* recoveryRunMessage의 처리 범위를 닫는다 */
  return runMessages[run.code] ?? reasons[run.code] /* 수동 복구 처리 결과를 호출부에 반환한다 */
    ?? (run.status === 'verification_required' ? '실제 대상 상태를 확인해야 합니다.' : '복구 작업을 완료하지 못했습니다.') /* 수동 복구 조건이 참일 때 사용할 값을 정한다 */
} /* recoveryRunMessage의 처리 범위를 닫는다 */

export function recoveryRunLabel(run: RecoveryRun) { /* 실행을 받아 수동 복구의 recoveryRunLabel 작업을 처리한다 */
  const action = recoveryActions[run.action] /* 지정한 위치에서 작업을 읽는다 */
  const origin = run.evidence?.origin /* 수동 복구의 출처를 정한다 */
  const prefix = origin === 'simulation' ? '모의 장애 · ' : origin === 'maintenance' ? '점검 중 장애 · ' : '' /* 접두사 값을 결정할 조건을 비교한다 */
  if (run.code === 'service_down') return prefix + '복구 대기' /* run.code 조건에 해당하면 여기서 결과를 반환한다 */
  if (run.code === 'external_recovery') return prefix + '응답 정상화' /* run.code 조건에 해당하면 여기서 결과를 반환한다 */
  return prefix + (run.trigger_kind === 'automatic' ? `자동 · ${action}` : `수동 · ${action}`) /* 수동 복구의 조건 충족 여부를 반환한다 */
} /* recoveryRunLabel의 처리 범위를 닫는다 */

export function recoveryPath(stackId: string) { /* 스택 ID를 받아 수동 복구의 recoveryPath 작업을 처리한다 */
  return '/api/stacks/' + encodeURIComponent(stackId) + '/recovery' /* 수동 복구 처리 결과를 호출부에 반환한다 */
} /* recoveryPath의 처리 범위를 닫는다 */

export function recoveryRequest<T>(url: string, options: RequestInit = {}) { /* URL, 옵션을 받아 수동 복구의 recoveryRequest 작업을 처리한다 */
  return requestJson<T>(url, '복구 작업 정보를 조회하지 못했습니다.', { /* 수동 복구 처리 결과를 호출부에 반환한다 */
    ...options, /* 수동 복구에서 앞 단계의 결과에 options, 처리를 이어 간다 */
    invalidResponse: '복구 응답을 읽을 수 없습니다. 최근 작업을 확인하세요.', /* 유효하지 않은 응답 값에 표시할 문구를 연결한다 */
  }) /* recoveryRequest의 처리 범위를 닫는다 */
} /* recoveryRequest의 처리 범위를 닫는다 */

export function canStartEc2(target: RecoveryTarget | undefined, blocked: boolean, demoOnly: boolean) { /* 수동 복구에서 start_ec2 조건을 확인한다 */
  if (target?.action !== 'start_ec2' || target.reason) return false /* 대상 조건에 해당하면 여기서 결과를 반환한다 */
  if (!target.manual_demo_id) return !blocked /* target.manual_demo_id 조건에 해당하면 여기서 결과를 반환한다 */
  return target.server_mode === 'manual' && (!blocked || demoOnly) /* 수동 복구의 조건 충족 여부를 반환한다 */
} /* canStartEc2의 처리 범위를 닫는다 */

export function submitRecovery(stackId: string, instanceId: string, action: RecoveryAction, request: string, demoId?: string) { /* 수동 복구에서 복구를 접수한다 */
  return recoveryRequest<RecoveryRun>(recoveryPath(stackId) + '/runs', /* 수동 복구 처리 결과를 호출부에 반환한다 */
    jsonPost({ instance_id: instanceId, action, ...(demoId && { demo_id: demoId }) }, request)) /* 수동 복구에서 jsonPost을 호출한다 */
} /* submitRecovery의 처리 범위를 닫는다 */

export function saveRecoveryPolicy(stackId: string, instanceId: string, vpc: string, policy: RecoveryPolicy) { /* 수동 복구에서 복구 정책을 저장한다 */
  const { auto_restart, maintenance, revision } = policy /* 수동 복구의 자동 재시작을 정한다 */
  return recoveryRequest<RecoveryPolicy>(recoveryPath(stackId) + '/targets/' + encodeURIComponent(instanceId) + '/policy', { /* 수동 복구 처리 결과를 호출부에 반환한다 */
    method: 'PUT', /* method 항목에 대응하는 값을 지정한다 */
    headers: { 'Content-Type': 'application/json' }, /* 헤더 항목에 대응하는 값을 지정한다 */
    body: JSON.stringify({ vpc, auto_restart, maintenance, revision }), /* 본문 항목에 대응하는 값을 지정한다 */
  }) /* saveRecoveryPolicy의 처리 범위를 닫는다 */
} /* saveRecoveryPolicy의 처리 범위를 닫는다 */

export function saveServerMode(stackId: string, instanceId: string, vpc: string, expected: 'automatic' | 'manual') { /* 수동 복구에서 서버 실행 모드를 저장한다 */
  return recoveryRequest(recoveryPath(stackId) + '/targets/' + encodeURIComponent(instanceId) + '/server-policy', { /* recoveryRequest 호출 결과를 반환한다 */
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, /* method 항목에 대응하는 값을 지정한다 */
    body: JSON.stringify({ vpc, expected, automatic: expected === 'manual' }), /* 본문 항목에 대응하는 값을 지정한다 */
  }) /* saveServerMode의 처리 범위를 닫는다 */
} /* saveServerMode의 처리 범위를 닫는다 */
