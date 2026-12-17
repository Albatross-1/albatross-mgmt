import type { DemoRun } from './FailoverDemo'

const phases = {
  requested: '요청 확인 중', running: '시연 중', restoring: '복구 확인 중',
  completed: '전환·복구 확인', unverified: '결과 확인 필요', failed: '시연 실패',
}

// A returning node alone doesn't prove that traffic switched to another AZ.
export function resultLabel(run: DemoRun): string {
  if (run.kind === 'ec2' && run.manual_start && run.phase === 'restoring' && run.outage_at && !run.ec2_running_at) {
    return run.restore_requested_at ? '수동 시작 접수 · 상태 확인 중' : '수동 복구 대기 · EC2 시작을 누르세요'
  }
  if (run.phase === 'running' && run.accepted_at && !run.outage_at) return '중지 접수 · 상태 확인 중'
  if (run.phase === 'unverified' && run.outage_at) {
    if (run.workload === 'db') {
      if (run.db_primary_returned_at && !run.db_promoted_at) return '기존 Primary 복귀 · 전환 미확인'
    } else if (run.recovered_response && !run.other_response) {
      return '응답 복귀 · 다른 AZ 응답 미확인'
    }
  }
  return phases[run.phase]
}

export function resultSteps(run: DemoRun) {
  const steps: { at: string; label: string; note?: string }[] = []
  function step(at: string | null | undefined, label: string, note?: string) {
    if (at) steps.push({ at, label, note })
  }
  step(run.outage_at, '중지 관측', run.target.name)
  if (run.manual_start) step(run.restore_requested_at, '운영자가 EC2 시작 요청', run.target.name)
  step(run.monitor_start_at, '모니터링 서버의 EC2 시작 요청', run.monitor_zone ?? undefined)
  step(run.ec2_running_at, 'EC2 재기동', run.target.name)
  step(run.systemd_restart_at, 'systemd 재시작')
  if (run.standby) step(run.db_promoted_at, 'Primary 승격', run.standby.name)
  if (run.db_write) step(run.db_write.observed_at, '쓰기 확인', run.db_write.node.name + ' · ' + run.db_write.via.name + ' 경유')
  step(run.db_primary_returned_at, '기존 Primary 쓰기·복제 확인', run.target.name)
  step(run.db_replica_rejoined_at, '복제 재합류', run.target.name)
  for (const [label, response] of [['다른 AZ 응답', run.other_response], ['응답 복귀', run.recovered_response]] as const) {
    if (response) step(response.requested_at, label, response.node.name + ' · ' + response.node.zone + ' · HTTP ' + response.http_status)
  }
  return steps.sort((a, b) => Date.parse(a.at) - Date.parse(b.at))
}
