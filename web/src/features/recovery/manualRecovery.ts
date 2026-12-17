import { jsonPost, requestJson } from '../../api/client.ts'

export type RecoveryAction = 'start_ec2' | 'restart_nginx' | 'restart_fastapi' | 'start_patroni'
export type RecoveryRun = {
  run_id: string
  instance_id: string
  role: 'web' | 'api' | 'db' | 'db_standby'
  vpc: string
  action: RecoveryAction
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'verification_required'
  code: string
  created_at: string
  updated_at: string
  evidence?: {
    origin?: 'simulation' | 'maintenance'
    incident_at?: string
    drill_id?: string
    drill_requested_at?: string
    service_stop_confirmed?: boolean
    ec2_state?: string
    server_name?: string
    observed_at?: string
    first_observed_at?: string
    service_state?: string
    target_states?: string[]
  }
  trigger_kind?: 'manual' | 'automatic'
}

export type RecoveryPolicy = {
  auto_restart: boolean
  maintenance: boolean
  revision: number
  automatic_available: boolean
}

export type RecoveryTarget = {
  instance_id: string
  vpc: string
  action: RecoveryAction | null
  reason: string | null
  runs: RecoveryRun[]
  manual_demo_id?: string | null
  manual_until?: string | null
  server_mode?: 'automatic' | 'manual' | 'custom' | null
  server_counts?: { automatic: number; manual: number }
  counts?: { automatic: number; manual: number }
  policy?: RecoveryPolicy
}

export const recoveryActions: Record<RecoveryAction, string> = {
  start_ec2: 'EC2 시작',
  start_patroni: 'PostgreSQL 복구',
  restart_nginx: 'Nginx 재시작',
  restart_fastapi: 'FastAPI 재시작',
}

export function recoveryActionForDetails(role: string | null | undefined, state: string): RecoveryAction | undefined {
  if (role === 'web') return state === 'stopped' ? 'start_ec2' : 'restart_nginx'
  if (role === 'api') return state === 'stopped' ? 'start_ec2' : 'restart_fastapi'
  if (role === 'db' || role === 'db_standby') return state === 'stopped' ? 'start_ec2' : 'start_patroni'
}

const reasons: Record<string, string> = {
  already_healthy: '서비스 장애가 관측되지 않았습니다.',
  deployment_busy: '서비스 가동·중지 또는 복구 작업이 진행 중입니다.',
  failover_demo_busy: '장애 시연이 진행 중입니다.',
  state_busy: 'Terraform 작업이 진행 중입니다.',
  ec2_state_changing: 'EC2가 전환 중이거나 현재 상태에서 조치할 수 없습니다.',
  ec2_already_running: '이미 실행 중인 EC2입니다.',
  intent_stopped: '서비스 중지가 요청된 스택입니다.',
  intent_unknown: '이 VPC의 서비스 가동 기록을 확인하지 못했습니다.',
  manual_start_disabled: '자동 복구 대상이거나 수동 시작이 등록되지 않은 EC2입니다.',
  monitoring_unavailable: '최신 장애 근거를 확인하지 못했습니다.',
  recovery_unavailable: '호스트 복구 워커에 연결할 수 없습니다.',
  target_health_unavailable: '해당 노드의 ALB 대상 상태를 확인하지 못했습니다.',
  ec2_checks_unhealthy: 'EC2 상태 검사를 먼저 확인하세요.',
}

const runMessages: Record<string, string> = {
  patroni_check: 'Patroni 실행과 대기 DB의 스트리밍 복제 확인 중',
  db_not_ready: 'DB 리더, 복제 및 etcd 상태를 확인하세요.',
  service_down: '서비스 중지 확인 · 복구 대기',
  external_recovery: '서비스 정상 응답 확인 · 복구 방법 미확인',
  incident: '서비스 중지 또는 이상 확인',
  queued: '접수됨',
  credentials_missing: '대상 서버의 SSH 키를 확인하세요.',
  ssh_or_os_unverified: '대상 서버의 접속 정보와 운영체제를 확인하세요.',
  target_unregistered: '스택에 등록된 대상 정보를 확인하세요.',
  service_result_unknown: '명령 실행 후 상태를 확인하지 못했습니다.',
  observation_failed: 'AWS 또는 워커 상태를 확인하지 못했습니다.',
  ansible_timeout: '실행 시간이 초과되었습니다. 대상 상태를 확인하세요.',
  preflight: '대상과 작업 상태 확인 중',
  connecting: '대상에 연결 중',
  ec2_start_requested: 'EC2 시작 요청 중',
  ec2_checks_pending: 'EC2 상태 검사 대기 중',
  service_check: '서비스 상태 확인 및 복구 중',
  target_health_pending: '해당 노드의 ALB 정상 복귀 확인 중',
  monitor_start: '모니터링 서버가 EC2 시작을 요청했습니다.',
  ec2_running: 'EC2 실행 상태 확인',
  ec2_recovered: '기존 EC2 재기동 및 해당 노드의 HTTP 200 응답 확인',
  ec2_started: 'EC2 기동 및 상태 검사 완료',
  ec2_already_starting: '기동 중인 EC2의 상태 검사 완료',
  service_recovered: '서비스와 해당 노드의 ALB 상태 정상',
  already_healthy: '서비스와 해당 노드의 ALB 상태 정상 확인',
  database_not_ready: 'FastAPI의 DB 연결 확인 실패',
  nginx_config_invalid: 'Nginx 설정 검사 실패',
  service_http_failed: '서비스 HTTP 응답 확인 실패',
  service_command_failed: '서비스 시작·재시작 실패',
  unit_unavailable: '등록된 systemd 서비스를 확인하지 못했습니다.',
  service_state_changing: '서비스 상태가 전환 중입니다.',
  ec2_checks_timeout: 'EC2 상태 검사 결과를 확인해야 합니다.',
  target_health_timeout: '해당 노드의 ALB 복귀를 확인해야 합니다.',
  worker_interrupted: '워커가 중단됐습니다. 실제 대상 상태를 확인하세요.',
  queue_expired: '워커가 제한 시간 내에 요청을 가져가지 못했습니다.',
  target_changed: '접수 후 연결 상태나 배포 대상이 바뀌어 복구를 중단했습니다.',
  intent_changed: '접수 뒤 운영 의도가 변경됐습니다.',
  maintenance_active: '점검 모드에서 자동 재시작을 보류했습니다.',
  auto_policy_changed: '자동 재시작 설정이 변경됐습니다.',
}

export function recoveryReason(reason: string | null) {
  return reason ? (reasons[reason] ?? '대상과 복구 조건을 다시 확인하세요.') : ''
}

export function recoveryRunMessage(run: Pick<RecoveryRun, 'code' | 'status'> & Partial<Pick<RecoveryRun, 'role' | 'action'>>) {
  if (run.role === 'db' || run.role === 'db_standby') {
    if (run.code === 'service_recovered' || run.code === 'already_healthy') return 'Patroni와 스트리밍 복제 정상'
    if (run.code === 'ec2_recovered') return 'EC2 재기동 및 DB 복제 재합류 확인'
  }
  return runMessages[run.code] ?? reasons[run.code]
    ?? (run.status === 'verification_required' ? '실제 대상 상태를 확인해야 합니다.' : '복구 작업을 완료하지 못했습니다.')
}

export function recoveryRunLabel(run: RecoveryRun) {
  const action = recoveryActions[run.action]
  const origin = run.evidence?.origin
  const prefix = origin === 'simulation' ? '모의 장애 · ' : origin === 'maintenance' ? '점검 중 장애 · ' : ''
  if (run.code === 'service_down') return prefix + '복구 대기'
  if (run.code === 'external_recovery') return prefix + '응답 정상화'
  return prefix + (run.trigger_kind === 'automatic' ? `자동 · ${action}` : `수동 · ${action}`)
}

export function recoveryPath(stackId: string) {
  return '/api/stacks/' + encodeURIComponent(stackId) + '/recovery'
}

export function recoveryRequest<T>(url: string, options: RequestInit = {}) {
  return requestJson<T>(url, '복구 작업 정보를 조회하지 못했습니다.', {
    ...options,
    invalidResponse: '복구 응답을 읽을 수 없습니다. 최근 작업을 확인하세요.',
  })
}

export function canStartEc2(target: RecoveryTarget | undefined, blocked: boolean, demoOnly: boolean) {
  if (target?.action !== 'start_ec2' || target.reason) return false
  if (!target.manual_demo_id) return !blocked
  return target.server_mode === 'manual' && (!blocked || demoOnly)
}

export function submitRecovery(stackId: string, instanceId: string, action: RecoveryAction, request: string, demoId?: string) {
  return recoveryRequest<RecoveryRun>(recoveryPath(stackId) + '/runs',
    jsonPost({ instance_id: instanceId, action, ...(demoId && { demo_id: demoId }) }, request))
}

export function saveRecoveryPolicy(stackId: string, instanceId: string, vpc: string, policy: RecoveryPolicy) {
  const { auto_restart, maintenance, revision } = policy
  return recoveryRequest<RecoveryPolicy>(recoveryPath(stackId) + '/targets/' + encodeURIComponent(instanceId) + '/policy', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ vpc, auto_restart, maintenance, revision }),
  })
}

export function saveServerMode(stackId: string, instanceId: string, vpc: string, expected: 'automatic' | 'manual') {
  return recoveryRequest(recoveryPath(stackId) + '/targets/' + encodeURIComponent(instanceId) + '/server-policy', {
    method: 'PUT', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ vpc, expected, automatic: expected === 'manual' }),
  })
}
