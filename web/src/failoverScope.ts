export type Workload = 'web' | 'api' | 'db'

export type FailoverScope = {
  vpc_id: string
  node_id: string
  workload: Workload
}

export type DemoAction = 'service' | 'ec2'

export function canStartDemo(scope: FailoverScope, action: DemoAction, candidate?: {
  target: { id: string } | null
  standby?: { id: string } | null
  autonomous_recovery?: boolean
  service_enabled: boolean
  ec2_enabled: boolean
}) {
  if (candidate?.autonomous_recovery !== true || candidate.target?.id !== scope.node_id) return false
  if (scope.workload === 'db' && (!candidate.standby?.id || candidate.standby.id === scope.node_id)) return false
  return action === 'service' ? candidate.service_enabled === true : candidate.ec2_enabled === true
}

export function sameFailoverScope(checked: FailoverScope | null | undefined, selected: FailoverScope) {
  return checked?.vpc_id === selected.vpc_id && checked.node_id === selected.node_id
    && checked.workload === selected.workload
}

type RecoveryObservation = {
  kind: DemoAction
  target: { id: string }
  outage_at: string | null
  monitor_start_at?: string | null
  ec2_running_at?: string | null
  systemd_restart_at?: string | null
  db_primary_returned_at?: string | null
  db_replica_rejoined_at?: string | null
  db_promoted_at?: string | null
  standby?: { id: string } | null
  other_response?: { node: { id: string }; requested_at: string } | null
  recovered_response?: { requested_at: string } | null
}

// Scope is checked before the caller supplies the run. These labels report
// recorded observations; they never replace the current service health.
export function nodeObservation(run: RecoveryObservation, nodeId: string) {
  if (run.other_response?.node.id === nodeId) return { label: '대체 응답', at: run.other_response.requested_at }
  if (run.standby?.id === nodeId && run.db_promoted_at) return { label: 'Primary 승격', at: run.db_promoted_at }
  if (run.target.id !== nodeId || !run.outage_at) return
  if (run.db_replica_rejoined_at) return { label: '복제 재합류', at: run.db_replica_rejoined_at }
  if (run.db_primary_returned_at) return { label: '기존 Primary 복귀', at: run.db_primary_returned_at }
  if (run.recovered_response) return { label: '응답 복귀', at: run.recovered_response.requested_at }
  if (run.ec2_running_at) return { label: 'EC2 실행 확인', at: run.ec2_running_at }
  if (run.monitor_start_at) return { label: 'EC2 시작 요청', at: run.monitor_start_at }
  if (run.systemd_restart_at) return { label: 'systemd 재시작', at: run.systemd_restart_at }
  return { label: run.kind === 'ec2' ? 'EC2 중지 관측' : '서비스 중지 관측', at: run.outage_at }
}
