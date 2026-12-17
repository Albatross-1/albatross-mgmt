import type { DemoRun } from './FailoverDemo' /* FailoverDemo에서 타입 정보만 가져온다 */

const phases = { /* 장애 관측 결과의 phases을 정한다 */
  requested: '요청 확인 중', running: '시연 중', restoring: '복구 확인 중', /* 요청 값에 표시할 문구를 연결한다 */
  completed: '전환·복구 확인', unverified: '결과 확인 필요', failed: '시연 실패', /* 완료 값에 표시할 문구를 연결한다 */
} /* 장애 관측 결과의 처리 범위를 닫는다 */

// A returning node alone doesn't prove that traffic switched to another AZ.
export function resultLabel(run: DemoRun): string { /* 실행을 받아 장애 관측 결과의 resultLabel 작업을 처리한다 */
  if (run.kind === 'ec2' && run.manual_start && run.phase === 'restoring' && run.outage_at && !run.ec2_running_at) { /* run.kind 값이 비교 기준과 일치하는지 확인한다 */
    return run.restore_requested_at ? '수동 시작 접수 · 상태 확인 중' : '수동 복구 대기 · EC2 시작을 누르세요' /* 장애 관측 결과 처리 결과를 호출부에 반환한다 */
  } /* resultLabel의 처리 범위를 닫는다 */
  if (run.phase === 'running' && run.accepted_at && !run.outage_at) return '중지 접수 · 상태 확인 중' /* run.phase 조건에 해당하면 여기서 결과를 반환한다 */
  if (run.phase === 'unverified' && run.outage_at) { /* run.phase 값이 비교 기준과 일치하는지 확인한다 */
    if (run.workload === 'db') { /* run.workload 값이 비교 기준과 일치하는지 확인한다 */
      if (run.db_primary_returned_at && !run.db_promoted_at) return '기존 Primary 복귀 · 전환 미확인' /* run.db_primary_returned_at 조건에 해당하면 여기서 결과를 반환한다 */
    } else if (run.recovered_response && !run.other_response) { /* run.recovered_response 조건에 따라 장애 관측 결과 처리를 나눈다 */
      return '응답 복귀 · 다른 AZ 응답 미확인' /* 장애 관측 결과 처리 결과를 호출부에 반환한다 */
    } /* resultLabel의 처리 범위를 닫는다 */
  } /* resultLabel의 처리 범위를 닫는다 */
  return phases[run.phase] /* 장애 관측 결과 처리 결과를 호출부에 반환한다 */
} /* resultLabel의 처리 범위를 닫는다 */

export function resultSteps(run: DemoRun) { /* 실행을 받아 장애 관측 결과의 resultSteps 작업을 처리한다 */
  const steps: { at: string; label: string; note?: string }[] = [] /* 단계 목록 항목을 모을 빈 공간을 준비한다 */
  function step(at: string | null | undefined, label: string, note?: string) { /* 시각, 라벨을 받아 장애 관측 결과의 step 작업을 처리한다 */
    if (at) steps.push({ at, label, note }) /* 시각 조건에 따라 장애 관측 결과 처리를 나눈다 */
  } /* step의 처리 범위를 닫는다 */
  step(run.outage_at, '중지 관측', run.target.name) /* 장애 관측 결과에서 step을 호출한다 */
  if (run.manual_start) step(run.restore_requested_at, '운영자가 EC2 시작 요청', run.target.name) /* run.manual_start 조건에 따라 장애 관측 결과 처리를 나눈다 */
  step(run.monitor_start_at, '모니터링 서버의 EC2 시작 요청', run.monitor_zone ?? undefined) /* 장애 관측 결과에서 step을 호출한다 */
  step(run.ec2_running_at, 'EC2 재기동', run.target.name) /* 장애 관측 결과에서 step을 호출한다 */
  step(run.systemd_restart_at, 'systemd 재시작') /* 장애 관측 결과에서 step을 호출한다 */
  if (run.standby) step(run.db_promoted_at, 'Primary 승격', run.standby.name) /* run.standby 조건에 따라 장애 관측 결과 처리를 나눈다 */
  if (run.db_write) step(run.db_write.observed_at, '쓰기 확인', run.db_write.node.name + ' · ' + run.db_write.via.name + ' 경유') /* run.db_write 조건에 따라 장애 관측 결과 처리를 나눈다 */
  step(run.db_primary_returned_at, '기존 Primary 쓰기·복제 확인', run.target.name) /* 장애 관측 결과에서 step을 호출한다 */
  step(run.db_replica_rejoined_at, '복제 재합류', run.target.name) /* 장애 관측 결과에서 step을 호출한다 */
  for (const [label, response] of [['다른 AZ 응답', run.other_response], ['응답 복귀', run.recovered_response]] as const) { /* 장애 관측 결과에서 [label, response]를 하나씩 처리한다 */
    if (response) step(response.requested_at, label, response.node.name + ' · ' + response.node.zone + ' · HTTP ' + response.http_status) /* 응답 조건에 따라 장애 관측 결과 처리를 나눈다 */
  } /* resultSteps의 처리 범위를 닫는다 */
  return steps.sort((a, b) => Date.parse(a.at) - Date.parse(b.at)) /* sort 호출 결과를 반환한다 */
} /* resultSteps의 처리 범위를 닫는다 */
