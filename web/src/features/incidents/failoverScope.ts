export type Workload = 'web' | 'api' | 'db' /* 선택한 장애 대상에서 사용할 Workload 타입을 정의한다 */

export type FailoverScope = { /* 선택한 장애 대상에서 사용할 FailoverScope 타입을 정의한다 */
  vpc_id: string /* VPC ID 항목에 대응하는 값을 지정한다 */
  node_id: string /* 노드 ID 항목에 대응하는 값을 지정한다 */
  workload: Workload /* 워크로드 항목에 대응하는 값을 지정한다 */
} /* FailoverScope의 처리 범위를 닫는다 */

export type DemoAction = 'service' | 'ec2' /* 선택한 장애 대상에서 사용할 DemoAction 타입을 정의한다 */

export function canStartDemo(scope: FailoverScope, action: DemoAction, candidate?: { /* 선택한 장애 대상에서 start_demo 조건을 확인한다 */
  target: { id: string } | null /* 대상 항목에 대응하는 값을 지정한다 */
  standby?: { id: string } | null /* Standby 항목에 대응하는 값을 지정한다 */
  autonomous_recovery?: boolean /* autonomous_recovery 항목에 대응하는 값을 지정한다 */
  service_enabled: boolean /* 서비스 사용 여부 항목에 대응하는 값을 지정한다 */
  ec2_enabled: boolean /* EC2 사용 여부 항목에 대응하는 값을 지정한다 */
}) { /* canStartDemo의 처리 단계를 마친다 */
  if (candidate?.autonomous_recovery !== true || candidate.target?.id !== scope.node_id) return false /* 후보 조건에 해당하면 여기서 결과를 반환한다 */
  if (scope.workload === 'db' && (!candidate.standby?.id || candidate.standby.id === scope.node_id)) return false /* scope.workload 조건에 해당하면 여기서 결과를 반환한다 */
  return action === 'service' ? candidate.service_enabled === true : candidate.ec2_enabled === true /* 선택한 장애 대상의 조건 충족 여부를 반환한다 */
} /* canStartDemo의 처리 범위를 닫는다 */

export function sameFailoverScope(checked: FailoverScope | null | undefined, selected: FailoverScope) { /* 확인, 선택한을 받아 선택한 장애 대상의 sameFailoverScope 작업을 처리한다 */
  return checked?.vpc_id === selected.vpc_id && checked.node_id === selected.node_id /* 선택한 장애 대상의 조건 충족 여부를 반환한다 */
    && checked.workload === selected.workload /* checked.workload 조건도 함께 만족해야 한다 */
} /* sameFailoverScope의 처리 범위를 닫는다 */

type RecoveryObservation = { /* 선택한 장애 대상에서 사용할 RecoveryObservation 타입을 정의한다 */
  kind: DemoAction /* 유형 항목에 대응하는 값을 지정한다 */
  target: { id: string } /* 대상 항목에 대응하는 값을 지정한다 */
  outage_at: string | null /* outage_at 항목에 대응하는 값을 지정한다 */
  monitor_start_at?: string | null /* monitor_start_at 항목에 대응하는 값을 지정한다 */
  ec2_running_at?: string | null /* EC2 실행 중인 시각 항목에 대응하는 값을 지정한다 */
  systemd_restart_at?: string | null /* systemd_restart_at 항목에 대응하는 값을 지정한다 */
  db_primary_returned_at?: string | null /* db_primary_returned_at 항목에 대응하는 값을 지정한다 */
  db_replica_rejoined_at?: string | null /* db_replica_rejoined_at 항목에 대응하는 값을 지정한다 */
  db_promoted_at?: string | null /* db_promoted_at 항목에 대응하는 값을 지정한다 */
  standby?: { id: string } | null /* Standby 항목에 대응하는 값을 지정한다 */
  other_response?: { node: { id: string }; requested_at: string } | null /* other_response 항목에 대응하는 값을 지정한다 */
  recovered_response?: { requested_at: string } | null /* recovered_response 항목에 대응하는 값을 지정한다 */
} /* RecoveryObservation의 처리 범위를 닫는다 */

// Scope is checked before the caller supplies the run. These labels report
// recorded observations; they never replace the current service health.
export function nodeObservation(run: RecoveryObservation, nodeId: string) { /* 실행, 노드 ID를 받아 선택한 장애 대상의 nodeObservation 작업을 처리한다 */
  if (run.other_response?.node.id === nodeId) return { label: '대체 응답', at: run.other_response.requested_at } /* run.other_response 조건에 해당하면 여기서 결과를 반환한다 */
  if (run.standby?.id === nodeId && run.db_promoted_at) return { label: 'Primary 승격', at: run.db_promoted_at } /* run.standby 조건에 해당하면 여기서 결과를 반환한다 */
  if (run.target.id !== nodeId || !run.outage_at) return /* run.target.id 값이 비교 기준과 일치하는지 확인한다 */
  if (run.db_replica_rejoined_at) return { label: '복제 재합류', at: run.db_replica_rejoined_at } /* run.db_replica_rejoined_at 조건에 해당하면 여기서 결과를 반환한다 */
  if (run.db_primary_returned_at) return { label: '기존 Primary 복귀', at: run.db_primary_returned_at } /* run.db_primary_returned_at 조건에 해당하면 여기서 결과를 반환한다 */
  if (run.recovered_response) return { label: '응답 복귀', at: run.recovered_response.requested_at } /* run.recovered_response 조건에 해당하면 여기서 결과를 반환한다 */
  if (run.ec2_running_at) return { label: 'EC2 실행 확인', at: run.ec2_running_at } /* run.ec2_running_at 조건에 해당하면 여기서 결과를 반환한다 */
  if (run.monitor_start_at) return { label: 'EC2 시작 요청', at: run.monitor_start_at } /* run.monitor_start_at 조건에 해당하면 여기서 결과를 반환한다 */
  if (run.systemd_restart_at) return { label: 'systemd 재시작', at: run.systemd_restart_at } /* run.systemd_restart_at 조건에 해당하면 여기서 결과를 반환한다 */
  return { label: run.kind === 'ec2' ? 'EC2 중지 관측' : '서비스 중지 관측', at: run.outage_at } /* 선택한 장애 대상의 조건 충족 여부를 반환한다 */
} /* nodeObservation의 처리 범위를 닫는다 */
