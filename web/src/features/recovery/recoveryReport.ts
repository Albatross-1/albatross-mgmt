import { recoveryActions, recoveryRunMessage } from './manualRecovery.ts' /* 복구 보고서에 필요한 manualRecovery.ts 모듈을 불러온다 */
import type { RecoveryRun } from './manualRecovery.ts' /* manualRecovery.ts에서 타입 정보만 가져온다 */

export type RecoveryEvent = { at: string; code: string } /* 복구 보고서에서 사용할 RecoveryEvent 타입을 정의한다 */
export type RecoverySummary = { /* 복구 보고서에서 사용할 RecoverySummary 타입을 정의한다 */
  total: number; succeeded: number; failed: number; unverified: number; mean_seconds: number | null /* 합계 항목에 대응하는 값을 지정한다 */
} /* RecoverySummary의 처리 범위를 닫는다 */
export function summaryFigures(summary: RecoverySummary) { /* 요약을 받아 복구 보고서의 summaryFigures 작업을 처리한다 */
  const { total, succeeded, failed, unverified, mean_seconds } = summary /* 복구 보고서의 합계를 정한다 */
  const closed = succeeded + failed + unverified /* 복구 보고서의 closed를 정한다 */
  return { /* 복구 보고서 처리 결과를 호출부에 반환한다 */
    pending: total - closed, /* 대기 중인 항목에 대응하는 값을 지정한다 */
    rate: closed ? (100 * succeeded / closed).toFixed(1) + '%' : '—', /* rate 항목에 대응하는 값을 지정한다 */
    mean: mean_seconds === null ? '—' : Number(mean_seconds.toFixed(1)) + '초', /* mean 값에 표시할 문구를 연결한다 */
  } /* summaryFigures의 처리 범위를 닫는다 */
} /* summaryFigures의 처리 범위를 닫는다 */
export type History = { vpc: string; summary?: RecoverySummary; runs: RecoveryRun[]; events: Record<string, RecoveryEvent[]> } /* 복구 보고서에서 사용할 History 타입을 정의한다 */
export const statusText = { /* 복구 보고서의 상태 문자열을 정한다 */
  queued: '접수', running: '진행 중', succeeded: '정상 확인', failed: '실패', verification_required: '확인 필요', /* 대기 값에 표시할 문구를 연결한다 */
} /* 복구 보고서의 처리 범위를 닫는다 */
export const steps: Record<string, string> = { /* 복구 보고서의 단계 목록을 정한다 */
  drill_requested: '모의 중지 요청', confirmed: '연속 실패 확인', external_recovery: '정상 응답 확인', /* 훈련 요청 값에 표시할 문구를 연결한다 */
  queued: '복구 접수', preflight: '대상 검증', connecting: 'SSM 연결', service_check: '서비스 확인', /* 대기 값에 표시할 문구를 연결한다 */
  patroni_check: '복제 확인', target_health_pending: 'ALB 검사', monitor_start: '자동 기동 요청', ec2_running: 'EC2 재기동', ec2_start_requested: '기동 요청', ec2_checks_pending: '상태 검사', /* patroni_check 값에 표시할 문구를 연결한다 */
} /* 복구 보고서의 처리 범위를 닫는다 */
const kst = new Intl.DateTimeFormat('ko-KR', { /* 복구 보고서의 kst을 정한다 */
  year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', /* year 항목에 대응하는 값을 지정한다 */
  second: '2-digit', timeZone: 'Asia/Seoul', hourCycle: 'h23', /* second 항목에 대응하는 값을 지정한다 */
}) /* 복구 보고서의 처리 범위를 닫는다 */
export function atKst(value?: string) { /* 값을 받아 복구 보고서의 atKst 작업을 처리한다 */
  return value && Number.isFinite(Date.parse(value)) ? kst.format(Date.parse(value)) : '기록 없음' /* 복구 보고서 처리 결과를 호출부에 반환한다 */
} /* atKst의 처리 범위를 닫는다 */

// Subtract displayed whole-second timestamps. Rounding each interval separately adds phantom seconds.
export function seconds(start: string, end: string) { /* 시작, 종료를 받아 복구 보고서의 seconds 작업을 처리한다 */
  const value = Math.floor(Date.parse(end) / 1000) - Math.floor(Date.parse(start) / 1000) /* floor 호출 결과를 값 값으로 사용한다 */
  return Number.isFinite(value) && value >= 0 ? value : null /* isFinite 호출 결과를 반환한다 */
} /* seconds의 처리 범위를 닫는다 */
function verdict(value?: string) { /* 값을 받아 복구 보고서의 verdict 작업을 처리한다 */
  return value === 'unhealthy' ? '응답 실패' : value === 'healthy' ? '정상' : '확인 불가' /* 복구 보고서의 조건 충족 여부를 반환한다 */
} /* verdict의 처리 범위를 닫는다 */
const services = { /* 복구 보고서의 서비스 목록을 정한다 */
  restart_nginx: { name: 'Nginx', unit: 'nginx.service' }, /* 재시작 Nginx 항목에 대응하는 값을 지정한다 */
  restart_fastapi: { name: 'FastAPI', unit: 'fastapi.service' }, /* restart_fastapi 항목에 대응하는 값을 지정한다 */
  start_patroni: { name: 'PostgreSQL', unit: 'patroni.service' }, /* start_patroni 항목에 대응하는 값을 지정한다 */
} /* 복구 보고서의 처리 범위를 닫는다 */

export function serviceCause(run: RecoveryRun) { /* 실행을 받아 복구 보고서의 serviceCause 작업을 처리한다 */
  if (run.action === 'start_ec2') return /* run.action 값이 비교 기준과 일치하는지 확인한다 */
  const evidence = run.evidence /* 복구 보고서의 판정 근거를 정한다 */
  const name = services[run.action]?.name ?? '서비스' /* 복구 보고서의 이름을 정한다 */
  if (evidence?.origin === 'simulation' && evidence.incident_at) return '모의 중지 요청으로 ' + name + ' 서비스가 멈췄습니다.' /* 판정 근거 조건에 해당하면 여기서 결과를 반환한다 */
  if (evidence?.origin === 'maintenance' && evidence.incident_at) return '부하 점검 중 이상 감지 · 원인 미확정' /* 판정 근거 조건에 해당하면 여기서 결과를 반환한다 */
  if (evidence?.service_state === 'unhealthy') return name + ' 응답 실패 · 원인 미확정' /* 판정 근거 조건에 해당하면 여기서 결과를 반환한다 */
} /* serviceCause의 처리 범위를 닫는다 */

function stopEvidence(run: RecoveryRun) { /* 복구 보고서에서 판정 근거를 중지한다 */
  const evidence = run.evidence /* 복구 보고서의 판정 근거를 정한다 */
  if (run.action === 'start_ec2' || evidence?.origin !== 'simulation' || !evidence.incident_at || !evidence.service_stop_confirmed) return /* run.action 값이 비교 기준과 일치하는지 확인한다 */
  const unit = services[run.action]?.unit /* 복구 보고서의 unit을 정한다 */
  if (unit) return '정상 응답 확인 → systemctl stop ' + unit + ' → 중지 확인(inactive)' /* unit 조건에 해당하면 여기서 결과를 반환한다 */
} /* stopEvidence의 처리 범위를 닫는다 */

function historySteps(run: RecoveryRun, events: RecoveryEvent[] | undefined) { /* 실행, 이벤트 목록을 받아 복구 보고서의 historySteps 작업을 처리한다 */
  const evidence = run.evidence /* 복구 보고서의 판정 근거를 정한다 */
  const incident = evidence?.incident_at /* 복구 보고서의 사고를 정한다 */
  const unlinked = run.code === 'service_down' || run.code === 'external_recovery' /* unlinked 값을 결정할 조건을 비교한다 */
  const timeline: RecoveryEvent[] = [] /* 타임라인 항목을 모을 빈 공간을 준비한다 */
  if (incident && seconds(incident, run.created_at) !== null) { /* 사고 값이 비교 기준과 일치하는지 확인한다 */
    if (run.action !== 'start_ec2' && evidence.origin === 'simulation' && evidence.drill_requested_at /* run.action 값이 비교 기준과 일치하는지 확인한다 */
        && seconds(evidence.drill_requested_at, incident) !== null) { /* 초 조건도 함께 만족해야 한다 */
      timeline.push({ at: evidence.drill_requested_at, code: 'drill_requested' }) /* 타임라인에 항목을 추가한다 */
    } /* historySteps의 처리 범위를 닫는다 */
    timeline.push({ at: incident, code: unlinked ? 'service_down' : 'observed' }) /* 타임라인에 항목을 추가한다 */
  } /* historySteps의 처리 범위를 닫는다 */
  if (unlinked) { /* unlinked 조건에 따라 복구 보고서 처리를 나눈다 */
    if (run.code === 'external_recovery') timeline.push({ at: run.updated_at, code: run.code }) /* run.code 값이 비교 기준과 일치하는지 확인한다 */
    return timeline /* 타임라인을 호출부에 반환한다 */
  } /* historySteps의 처리 범위를 닫는다 */
  const first = evidence?.first_observed_at /* 복구 보고서의 첫을 정한다 */
  const sample = first ?? evidence?.observed_at /* 복구 보고서의 측정값을 정한다 */
  if (sample && (!incident || seconds(incident, sample) !== null) && seconds(sample, run.created_at) !== null) { /* 측정값 값이 비교 기준과 일치하는지 확인한다 */
    timeline.push({ at: sample, code: incident ? 'detected' : 'observed' }) /* 타임라인에 항목을 추가한다 */
    if (first && evidence?.observed_at && run.trigger_kind === 'automatic' && run.action !== 'start_ec2' /* 첫 값이 비교 기준과 일치하는지 확인한다 */
        && evidence.service_state === 'unhealthy' && Date.parse(evidence.observed_at) > Date.parse(first) /* evidence.service_state 조건도 함께 만족해야 한다 */
        && seconds(evidence.observed_at, run.created_at) !== null) { /* 초 조건도 함께 만족해야 한다 */
      timeline.push({ at: evidence.observed_at, code: 'confirmed' }) /* 타임라인에 항목을 추가한다 */
    } /* historySteps의 처리 범위를 닫는다 */
  } /* historySteps의 처리 범위를 닫는다 */
  return timeline.concat(events?.length ? events : [{ at: run.updated_at, code: run.code }]) /* concat 호출 결과를 반환한다 */
} /* historySteps의 처리 범위를 닫는다 */

export function recoveryReport(run: RecoveryRun, events: RecoveryEvent[] | undefined, stackName: string) { /* 실행, 이벤트 목록을 받아 복구 보고서의 recoveryReport 작업을 처리한다 */
  const done = !['queued', 'running'].includes(run.status) /* 복구 보고서의 done를 정한다 */
  const origin = run.evidence?.origin /* 복구 보고서의 출처를 정한다 */
  const incident = run.evidence?.incident_at /* 복구 보고서의 사고를 정한다 */
  const waiting = run.code === 'service_down' /* waiting 값을 결정할 조건을 비교한다 */
  const external = run.code === 'external_recovery' /* external 값을 결정할 조건을 비교한다 */
  const unlinked = waiting || external /* unlinked 값을 결정할 조건을 비교한다 */
  const mode = waiting ? '복구 대기' : external ? '복구 방법 미확인' : run.trigger_kind === 'automatic' ? '자동' : '수동' /* 실행 모드 값을 결정할 조건을 비교한다 */
  const name = run.evidence?.server_name || '이름 미기록' /* 이름 값을 결정할 조건을 비교한다 */
  const total = done && !external ? seconds(run.created_at, run.updated_at) : null /* 합계 값을 결정할 조건을 비교한다 */
  const duration = external ? '—' : total === null ? (done ? '확인 불가' : '진행 중') : total + '초' /* 경과 시간 값을 결정할 조건을 비교한다 */
  const first = run.evidence?.first_observed_at /* 복구 보고서의 첫을 정한다 */
  const observation = first ?? run.evidence?.observed_at /* 복구 보고서의 관측을 정한다 */
  const observed = incident ?? observation /* 복구 보고서의 관측을 정한다 */
  const observedLabel = incident ? (origin === 'simulation' ? '장애 발생 (중지 확인)' : '점검 중 이상 관측') : first ? '첫 장애 관측' : '접수 전 상태 확인' /* 관측 라벨 값을 결정할 조건을 비교한다 */
  const detected = atKst(observed) /* atKst 호출 결과를 감지 값으로 사용한다 */
  const wait = !unlinked && observed ? seconds(observed, run.created_at) : null /* 대기 값을 결정할 조건을 비교한다 */
  const span = external && incident ? seconds(incident, run.updated_at) /* span 값을 결정할 조건을 비교한다 */
    : wait !== null && total !== null && run.status === 'succeeded' ? wait + total : null /* 복구 보고서 조건이 거짓일 때 사용할 값을 정한다 */
  const elapsed = span === null ? (done ? '—' : '진행 중') : span + '초' /* 경과 시간 값을 결정할 조건을 비교한다 */
  const cause = serviceCause(run) /* serviceCause 호출 결과를 cause 값으로 사용한다 */
  const stop = stopEvidence(run) /* stopEvidence 호출 결과를 stop 값으로 사용한다 */
  const evidence: [string, string][] = [] /* 판정 근거 항목을 모을 빈 공간을 준비한다 */
  const details: [string, string | number][] = [ /* 복구 보고서의 상세 내역을 정한다 */
    ['작업', unlinked ? '서비스 중지' : recoveryActions[run.action]], ['실행 방식', mode], /* ‘작업’ 문구를 복구 보고서에 포함한다 */
    ['서버 이름', name], ['대상 EC2', run.instance_id], ['스택', stackName], ['VPC', run.vpc], /* ‘서버 이름’ 문구를 복구 보고서에 포함한다 */
    ['상태', waiting ? '복구 대기' : statusText[run.status]], ['작업 결과', recoveryRunMessage(run)], /* ‘상태’ 문구를 복구 보고서에 포함한다 */
    [observedLabel + ' (KST)', detected], /* 관측 라벨을 recoveryReport 처리에 사용한다 */
    ['구분', origin === 'simulation' ? '모의 장애' : origin === 'maintenance' ? '점검 중 장애' : '일반 장애'], /* 복구 보고서 값과 기대값을 비교한다 */
  ] /* recoveryReport의 값 구성을 마친다 */
  if (unlinked) { /* unlinked 조건에 따라 복구 보고서 처리를 나눈다 */
    details.push(['시연 ID', run.run_id]) /* 상세 내역에 항목을 추가한다 */
    if (external) details.push(['정상 확인 (KST)', atKst(run.updated_at)], ['중지부터 정상 확인까지', elapsed]) /* external 조건에 따라 복구 보고서 처리를 나눈다 */
  } else { /* 복구 보고서에서 앞 조건에 해당하지 않는 경우를 처리한다 */
    details.push(['접수 시각 (KST)', atKst(run.created_at)], ['종료 시각 (KST)', done ? atKst(run.updated_at) : '진행 중'], /* 상세 내역에 항목을 추가한다 */
      ['처리 시간 (초)', total ?? duration], /* ‘처리 시간’ 문구를 복구 보고서에 포함한다 */
      [incident ? '장애 확인부터 접수까지 (초)' : '관측부터 접수까지 (초)', wait ?? '—'], /* ‘장애 확인부터 접수까지’ 문구를 복구 보고서에 포함한다 */
      [incident ? '장애 확인부터 정상 확인까지 (초)' : '관측부터 정상 확인까지 (초)', span ?? elapsed], /* ‘장애 확인부터 정상 확인까지’ 문구를 복구 보고서에 포함한다 */
      ['작업 ID', run.run_id]) /* ‘작업’ 문구를 복구 보고서에 포함한다 */
    if (run.evidence?.drill_id) details.push(['시연·점검 ID', run.evidence.drill_id]) /* run.evidence 조건에 따라 복구 보고서 처리를 나눈다 */
  } /* recoveryReport의 처리 범위를 닫는다 */
  if (!unlinked && run.action !== 'start_ec2') { /* unlinked 값이 비교 기준과 일치하는지 확인한다 */
    const state = run.evidence?.ec2_state /* 복구 보고서의 상태를 정한다 */
    if (state) evidence.push(['접수 당시 EC2', state === 'running' ? '실행 중' : state]) /* 실행 중인 값이 비교 기준과 일치하는지 확인한다 */
    evidence.push(['접수 당시 서비스', verdict(run.evidence?.service_state)]) /* 판정 근거에 항목을 추가한다 */
    if (run.action !== 'start_patroni') evidence.push( /* run.action 값이 비교 기준과 일치하는지 확인한다 */
      ['접수 당시 ALB', run.evidence?.target_states?.map(verdict).join(', ') || '확인 불가']) /* 복구 보고서의 각 항목을 조건에 맞춰 변환한다 */
  } /* recoveryReport의 처리 범위를 닫는다 */
  if (cause) details.push(['중단 원인', cause]) /* cause 조건에 따라 복구 보고서 처리를 나눈다 */
  if (stop) details.push(['중지 근거', stop]) /* stop 조건에 따라 복구 보고서 처리를 나눈다 */
  const timeline = historySteps(run, events) /* historySteps 호출 결과를 타임라인 값으로 사용한다 */
  function explanation(code: string) { /* 코드를 받아 복구 보고서의 explanation 작업을 처리한다 */
    if (code === 'drill_requested') return '선택한 서버의 서비스 중지 요청' /* 코드 조건에 해당하면 여기서 결과를 반환한다 */
    if ((code === 'observed' || code === 'service_down') && incident) { /* 코드 값이 비교 기준과 일치하는지 확인한다 */
      if (origin === 'maintenance') return '부하 점검 중 이상 확인' /* 출처 조건에 해당하면 여기서 결과를 반환한다 */
      if (run.action === 'start_ec2') return '모의 장애로 EC2 중지 확인' /* run.action 조건에 해당하면 여기서 결과를 반환한다 */
      return stop ?? cause ?? '서비스 중지 확인' /* 복구 보고서 처리 결과를 호출부에 반환한다 */
    } /* explanation의 처리 범위를 닫는다 */
    if (code === 'observed' || code === 'detected' || code === 'confirmed') { /* 코드 값이 비교 기준과 일치하는지 확인한다 */
      if (!first) return '작업 요청 시 대상 상태 확인' /* 첫 조건에 해당하면 여기서 결과를 반환한다 */
      if (run.action === 'start_patroni') return 'PostgreSQL 응답 실패' /* run.action 조건에 해당하면 여기서 결과를 반환한다 */
      return run.evidence?.target_states?.includes('unhealthy') ? '서비스와 ALB 대상 응답 실패' : '서비스 응답 실패' /* 복구 보고서 처리 결과를 호출부에 반환한다 */
    } /* explanation의 처리 범위를 닫는다 */
    return recoveryRunMessage({ role: run.role, status: run.status, code }) /* recoveryRunMessage 호출 결과를 반환한다 */
  } /* explanation의 처리 범위를 닫는다 */
  const headers = ['단계', '시각 (KST)', '직전 단계부터 (초)', '내용'] /* 복구 보고서의 헤더를 정한다 */
  const rows = timeline.map((event, i) => [ /* 각 항목을 변환해 조회한 행을 만든다 */
    event.code === 'detected' ? (first ? '첫 장애 관측' : '접수 전 상태 확인') /* 복구 보고서 값과 기대값을 비교한다 */
      : event.code === 'observed' || event.code === 'service_down' ? observedLabel : steps[event.code] ?? (i === timeline.length - 1 ? statusText[run.status] : event.code), /* 복구 보고서 조건이 거짓일 때 사용할 값을 정한다 */
    atKst(event.at), i ? (seconds(timeline[i - 1].at, event.at) ?? '—') : '—', /* 복구 보고서에서 atKst을 호출한다 */
    explanation(event.code), /* 복구 보고서에서 explanation을 호출한다 */
  ]) /* recoveryReport의 값 구성을 마친다 */
  return { cause, stop, details: [...details, ...evidence], evidence, timeline, rows, headers, name, mode, total, duration, detected, done, wait, span, elapsed, observedLabel } /* 복구 보고서 처리 결과를 호출부에 반환한다 */
} /* recoveryReport의 처리 범위를 닫는다 */

export function recoveryRunsByServer<T extends Pick<RecoveryRun, 'instance_id' | 'vpc' | 'evidence' | 'status' | 'created_at'>>(runs: T[]) { /* 실행 목록을 받아 복구 보고서의 recoveryRunsByServer 작업을 처리한다 */
  const servers = new Map<string, { id: string; vpc: string; name: string; runs: T[]; failed: number }>() /* 서버 목록 항목을 키별로 관리한다 */
  for (const run of [...runs].sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))) { /* 복구 보고서에서 실행을 하나씩 처리한다 */
    const key = JSON.stringify([run.vpc, run.instance_id]) /* stringify 호출 결과를 키 값으로 사용한다 */
    const server = servers.get(key) ?? { id: run.instance_id, vpc: run.vpc, name: run.instance_id, runs: [], failed: 0 } /* get 호출 결과를 서버 값으로 사용한다 */
    if (server.name === server.id && run.evidence?.server_name) server.name = run.evidence.server_name /* server.name 값이 비교 기준과 일치하는지 확인한다 */
    server.runs.push(run) /* server.runs에 항목을 추가한다 */
    if (run.status === 'failed') server.failed += 1 /* run.status 값이 비교 기준과 일치하는지 확인한다 */
    servers.set(key, server) /* 서버 목록을 저장한다 */
  } /* recoveryRunsByServer의 처리 범위를 닫는다 */
  return [...servers.values()] /* 복구 보고서 처리 결과를 호출부에 반환한다 */
} /* recoveryRunsByServer의 처리 범위를 닫는다 */
