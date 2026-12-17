import { recoveryActions, recoveryRunMessage } from './manualRecovery.ts'
import type { RecoveryRun } from './manualRecovery.ts'

export type RecoveryEvent = { at: string; code: string }
export type RecoverySummary = {
  total: number; succeeded: number; failed: number; unverified: number; mean_seconds: number | null
}
export function summaryFigures(summary: RecoverySummary) {
  const { total, succeeded, failed, unverified, mean_seconds } = summary
  const closed = succeeded + failed + unverified
  return {
    pending: total - closed,
    rate: closed ? (100 * succeeded / closed).toFixed(1) + '%' : '—',
    mean: mean_seconds === null ? '—' : Number(mean_seconds.toFixed(1)) + '초',
  }
}
export type History = { vpc: string; summary?: RecoverySummary; runs: RecoveryRun[]; events: Record<string, RecoveryEvent[]> }
export const statusText = {
  queued: '접수', running: '진행 중', succeeded: '정상 확인', failed: '실패', verification_required: '확인 필요',
}
export const steps: Record<string, string> = {
  drill_requested: '모의 중지 요청', confirmed: '연속 실패 확인', external_recovery: '정상 응답 확인',
  queued: '복구 접수', preflight: '대상 검증', connecting: 'SSM 연결', service_check: '서비스 확인',
  patroni_check: '복제 확인', target_health_pending: 'ALB 검사', monitor_start: '자동 기동 요청', ec2_running: 'EC2 재기동', ec2_start_requested: '기동 요청', ec2_checks_pending: '상태 검사',
}
const kst = new Intl.DateTimeFormat('ko-KR', {
  year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
  second: '2-digit', timeZone: 'Asia/Seoul', hourCycle: 'h23',
})
export function atKst(value?: string) {
  return value && Number.isFinite(Date.parse(value)) ? kst.format(Date.parse(value)) : '기록 없음'
}

// Subtract displayed whole-second timestamps. Rounding each interval separately adds phantom seconds.
export function seconds(start: string, end: string) {
  const value = Math.floor(Date.parse(end) / 1000) - Math.floor(Date.parse(start) / 1000)
  return Number.isFinite(value) && value >= 0 ? value : null
}
function verdict(value?: string) {
  return value === 'unhealthy' ? '응답 실패' : value === 'healthy' ? '정상' : '확인 불가'
}
const services = {
  restart_nginx: { name: 'Nginx', unit: 'nginx.service' },
  restart_fastapi: { name: 'FastAPI', unit: 'fastapi.service' },
  start_patroni: { name: 'PostgreSQL', unit: 'patroni.service' },
}

export function serviceCause(run: RecoveryRun) {
  if (run.action === 'start_ec2') return
  const evidence = run.evidence
  const name = services[run.action]?.name ?? '서비스'
  if (evidence?.origin === 'simulation' && evidence.incident_at) return '모의 중지 요청으로 ' + name + ' 서비스가 멈췄습니다.'
  if (evidence?.origin === 'maintenance' && evidence.incident_at) return '부하 점검 중 이상 감지 · 원인 미확정'
  if (evidence?.service_state === 'unhealthy') return name + ' 응답 실패 · 원인 미확정'
}

function stopEvidence(run: RecoveryRun) {
  const evidence = run.evidence
  if (run.action === 'start_ec2' || evidence?.origin !== 'simulation' || !evidence.incident_at || !evidence.service_stop_confirmed) return
  const unit = services[run.action]?.unit
  if (unit) return '정상 응답 확인 → systemctl stop ' + unit + ' → 중지 확인(inactive)'
}

function historySteps(run: RecoveryRun, events: RecoveryEvent[] | undefined) {
  const evidence = run.evidence
  const incident = evidence?.incident_at
  const unlinked = run.code === 'service_down' || run.code === 'external_recovery'
  const timeline: RecoveryEvent[] = []
  if (incident && seconds(incident, run.created_at) !== null) {
    if (run.action !== 'start_ec2' && evidence.origin === 'simulation' && evidence.drill_requested_at
        && seconds(evidence.drill_requested_at, incident) !== null) {
      timeline.push({ at: evidence.drill_requested_at, code: 'drill_requested' })
    }
    timeline.push({ at: incident, code: unlinked ? 'service_down' : 'observed' })
  }
  if (unlinked) {
    if (run.code === 'external_recovery') timeline.push({ at: run.updated_at, code: run.code })
    return timeline
  }
  const first = evidence?.first_observed_at
  const sample = first ?? evidence?.observed_at
  if (sample && (!incident || seconds(incident, sample) !== null) && seconds(sample, run.created_at) !== null) {
    timeline.push({ at: sample, code: incident ? 'detected' : 'observed' })
    if (first && evidence?.observed_at && run.trigger_kind === 'automatic' && run.action !== 'start_ec2'
        && evidence.service_state === 'unhealthy' && Date.parse(evidence.observed_at) > Date.parse(first)
        && seconds(evidence.observed_at, run.created_at) !== null) {
      timeline.push({ at: evidence.observed_at, code: 'confirmed' })
    }
  }
  return timeline.concat(events?.length ? events : [{ at: run.updated_at, code: run.code }])
}

export function recoveryReport(run: RecoveryRun, events: RecoveryEvent[] | undefined, stackName: string) {
  const done = !['queued', 'running'].includes(run.status)
  const origin = run.evidence?.origin
  const incident = run.evidence?.incident_at
  const waiting = run.code === 'service_down'
  const external = run.code === 'external_recovery'
  const unlinked = waiting || external
  const mode = waiting ? '복구 대기' : external ? '복구 방법 미확인' : run.trigger_kind === 'automatic' ? '자동' : '수동'
  const name = run.evidence?.server_name || '이름 미기록'
  const total = done && !external ? seconds(run.created_at, run.updated_at) : null
  const duration = external ? '—' : total === null ? (done ? '확인 불가' : '진행 중') : total + '초'
  const first = run.evidence?.first_observed_at
  const observation = first ?? run.evidence?.observed_at
  const observed = incident ?? observation
  const observedLabel = incident ? (origin === 'simulation' ? '장애 발생 (중지 확인)' : '점검 중 이상 관측') : first ? '첫 장애 관측' : '접수 전 상태 확인'
  const detected = atKst(observed)
  const wait = !unlinked && observed ? seconds(observed, run.created_at) : null
  const span = external && incident ? seconds(incident, run.updated_at)
    : wait !== null && total !== null && run.status === 'succeeded' ? wait + total : null
  const elapsed = span === null ? (done ? '—' : '진행 중') : span + '초'
  const cause = serviceCause(run)
  const stop = stopEvidence(run)
  const evidence: [string, string][] = []
  const details: [string, string | number][] = [
    ['작업', unlinked ? '서비스 중지' : recoveryActions[run.action]], ['실행 방식', mode],
    ['서버 이름', name], ['대상 EC2', run.instance_id], ['스택', stackName], ['VPC', run.vpc],
    ['상태', waiting ? '복구 대기' : statusText[run.status]], ['작업 결과', recoveryRunMessage(run)],
    [observedLabel + ' (KST)', detected],
    ['구분', origin === 'simulation' ? '모의 장애' : origin === 'maintenance' ? '점검 중 장애' : '일반 장애'],
  ]
  if (unlinked) {
    details.push(['시연 ID', run.run_id])
    if (external) details.push(['정상 확인 (KST)', atKst(run.updated_at)], ['중지부터 정상 확인까지', elapsed])
  } else {
    details.push(['접수 시각 (KST)', atKst(run.created_at)], ['종료 시각 (KST)', done ? atKst(run.updated_at) : '진행 중'],
      ['처리 시간 (초)', total ?? duration],
      [incident ? '장애 확인부터 접수까지 (초)' : '관측부터 접수까지 (초)', wait ?? '—'],
      [incident ? '장애 확인부터 정상 확인까지 (초)' : '관측부터 정상 확인까지 (초)', span ?? elapsed],
      ['작업 ID', run.run_id])
    if (run.evidence?.drill_id) details.push(['시연·점검 ID', run.evidence.drill_id])
  }
  if (!unlinked && run.action !== 'start_ec2') {
    const state = run.evidence?.ec2_state
    if (state) evidence.push(['접수 당시 EC2', state === 'running' ? '실행 중' : state])
    evidence.push(['접수 당시 서비스', verdict(run.evidence?.service_state)])
    if (run.action !== 'start_patroni') evidence.push(
      ['접수 당시 ALB', run.evidence?.target_states?.map(verdict).join(', ') || '확인 불가'])
  }
  if (cause) details.push(['중단 원인', cause])
  if (stop) details.push(['중지 근거', stop])
  const timeline = historySteps(run, events)
  function explanation(code: string) {
    if (code === 'drill_requested') return '선택한 서버의 서비스 중지 요청'
    if ((code === 'observed' || code === 'service_down') && incident) {
      if (origin === 'maintenance') return '부하 점검 중 이상 확인'
      if (run.action === 'start_ec2') return '모의 장애로 EC2 중지 확인'
      return stop ?? cause ?? '서비스 중지 확인'
    }
    if (code === 'observed' || code === 'detected' || code === 'confirmed') {
      if (!first) return '작업 요청 시 대상 상태 확인'
      if (run.action === 'start_patroni') return 'PostgreSQL 응답 실패'
      return run.evidence?.target_states?.includes('unhealthy') ? '서비스와 ALB 대상 응답 실패' : '서비스 응답 실패'
    }
    return recoveryRunMessage({ role: run.role, status: run.status, code })
  }
  const headers = ['단계', '시각 (KST)', '직전 단계부터 (초)', '내용']
  const rows = timeline.map((event, i) => [
    event.code === 'detected' ? (first ? '첫 장애 관측' : '접수 전 상태 확인')
      : event.code === 'observed' || event.code === 'service_down' ? observedLabel : steps[event.code] ?? (i === timeline.length - 1 ? statusText[run.status] : event.code),
    atKst(event.at), i ? (seconds(timeline[i - 1].at, event.at) ?? '—') : '—',
    explanation(event.code),
  ])
  return { cause, stop, details: [...details, ...evidence], evidence, timeline, rows, headers, name, mode, total, duration, detected, done, wait, span, elapsed, observedLabel }
}

export function recoveryRunsByServer<T extends Pick<RecoveryRun, 'instance_id' | 'vpc' | 'evidence' | 'status' | 'created_at'>>(runs: T[]) {
  const servers = new Map<string, { id: string; vpc: string; name: string; runs: T[]; failed: number }>()
  for (const run of [...runs].sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))) {
    const key = JSON.stringify([run.vpc, run.instance_id])
    const server = servers.get(key) ?? { id: run.instance_id, vpc: run.vpc, name: run.instance_id, runs: [], failed: 0 }
    if (server.name === server.id && run.evidence?.server_name) server.name = run.evidence.server_name
    server.runs.push(run)
    if (run.status === 'failed') server.failed += 1
    servers.set(key, server)
  }
  return [...servers.values()]
}
