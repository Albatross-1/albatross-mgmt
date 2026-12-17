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
export function recoveryReport(run: RecoveryRun, events: RecoveryEvent[] | undefined, stackName: string) {
  const done = !['queued', 'running'].includes(run.status)
  const origin = run.evidence?.origin
  const incident = run.evidence?.incident_at
  const waiting = run.code === 'service_down'
  const mode = waiting ? '복구 대기' : run.trigger_kind === 'automatic' ? '자동' : '수동'
  const name = run.evidence?.server_name || '이름 미기록'
  const total = done ? seconds(run.created_at, run.updated_at) : null
  const duration = total === null ? (done ? '확인 불가' : '진행 중') : total + '초'
  const first = run.evidence?.first_observed_at
  const observation = first ?? run.evidence?.observed_at
  const observed = incident ?? observation
  const observedLabel = incident ? (origin === 'simulation' ? '장애 발생 (중지 확인)' : '점검 중 이상 관측') : first ? '첫 장애 관측' : '접수 전 상태 확인'
  const detected = atKst(observed)
  const wait = observed ? seconds(observed, run.created_at) : null
  const span = wait !== null && total !== null && run.status === 'succeeded' ? wait + total : null
  const elapsed = span === null ? (done ? '—' : '진행 중') : span + '초'
  const details: [string, string | number][] = [
    ['작업', recoveryActions[run.action]], ['실행 방식', mode], ['서버 이름', name], ['대상 EC2', run.instance_id],
    ['스택', stackName], ['VPC', run.vpc], ['상태', statusText[run.status]], ['작업 결과', recoveryRunMessage(run)],
    [observedLabel + ' (KST)', detected], ['접수 시각 (KST)', atKst(run.created_at)],
    ['종료 시각 (KST)', done ? atKst(run.updated_at) : '진행 중'], ['처리 시간 (초)', total ?? duration],
    [incident ? '장애 확인부터 접수까지 (초)' : '관측부터 접수까지 (초)', wait ?? '—'],
    [incident ? '장애 확인부터 정상 확인까지 (초)' : '관측부터 정상 확인까지 (초)', span ?? elapsed],
    ['작업 ID', run.run_id],
    ['구분', origin === 'simulation' ? '모의 장애' : origin === 'maintenance' ? '점검 중 장애' : '일반 장애'],
    ...(run.evidence?.drill_id ? [['시연·점검 ID', run.evidence.drill_id] as [string, string]] : []),
  ]
  const evidence: [string, string][] = []
  if (run.action !== 'start_ec2') {
    evidence.push(['접수 당시 서비스', verdict(run.evidence?.service_state)])
    if (run.action !== 'start_patroni') evidence.push(
      ['접수 당시 ALB', run.evidence?.target_states?.map(verdict).join(', ') || '확인 불가'])
  }
  const recorded = waiting ? [{ at: run.created_at, code: 'service_down' }] : events?.length ? events : [{ at: run.updated_at, code: run.code }]
  const timeline = observed && wait !== null && ['queued', 'monitor_start'].includes(recorded[0].code)
    ? [{ at: observed, code: 'observed' }, ...recorded] : recorded
  if (timeline[0]?.code === 'observed' && incident && observation
      && seconds(incident, observation) !== null && seconds(observation, run.created_at) !== null) {
    timeline.splice(1, 0, { at: observation, code: 'detected' })
  }
  if (waiting) {
    details.splice(0, details.length, ['작업', '서비스 중지'], ['실행 방식', mode], ['서버 이름', name],
      ['대상 EC2', run.instance_id], ['스택', stackName], ['VPC', run.vpc], ['상태', '복구 대기'],
      ['작업 결과', '중지 확인'], ['시연 ID', run.run_id], ['구분', '모의 장애'], [observedLabel, detected])
    evidence.length = 0
  }
  const headers = ['단계', '시각 (KST)', '직전 단계부터 (초)', '내용']
  const rows = timeline.map((event, i) => [
    event.code === 'detected' ? (first ? '첫 장애 관측' : '접수 전 상태 확인')
      : event.code === 'observed' || event.code === 'service_down' ? observedLabel : steps[event.code] ?? (i === timeline.length - 1 ? statusText[run.status] : event.code),
    atKst(event.at), i ? (seconds(timeline[i - 1].at, event.at) ?? '—') : '—',
    event.code === 'observed' && incident ? (origin === 'simulation' ? (run.action === 'start_ec2' ? '모의 장애로 EC2 중지 확인' : '모의 장애로 서비스 중지 확인') : '부하 점검 중 이상 확인')
      : event.code === 'observed' || event.code === 'detected' ? (first ? (run.action === 'start_patroni' ? 'PostgreSQL 응답 실패' : '서비스와 ALB 응답 실패') : '작업 요청 시 대상 상태 확인')
      : recoveryRunMessage({ role: run.role, status: run.status, code: event.code }),
  ])
  return { details: [...details, ...evidence], evidence, timeline, rows, headers, name, mode, total, duration, detected, done, wait, span, elapsed, observedLabel }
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
