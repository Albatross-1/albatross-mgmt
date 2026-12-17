import type { RecoveryRun } from './manualRecovery.ts'
import { atKst, seconds } from './recoveryReport.ts'

export const kinds = { fault: '모의 서비스 중지', cpu: 'CPU', memory: '메모리', combined: 'CPU + 메모리' }
export type Kind = keyof typeof kinds
export type Sample = {
  at: string; cpu: number; memory: number; service: boolean; alb: boolean; phase: string
}
export type Drill = {
  run_id: string; role: 'web' | 'api' | 'db' | 'db_standby'; instance_id: string; vpc: string; name: string; kind: Kind
  status: string; code: string; stop: number; created_at: string; updated_at: string
  incident_at?: string; recovery_id?: string; settings: { cpu: number; memory: number; seconds: number }
  samples: Sample[]
}
export type DrillHistory = { items: Drill[]; vpc: string; count: number }
export const activeDrill = (d: Drill) => ['queued', 'running'].includes(d.status)
const states: Record<string, string> = {
  queued: '접수', running: '진행 중', waiting: '복구 대기', recovered: '복구 확인', external: '외부 정상화 확인',
  completed: '점검 완료', stopped: '중지됨', failed: '실행 실패', verification_required: '확인 필요', safety: '안전 종료',
}
export const drillState = (d: Drill) => d.stop && activeDrill(d) ? '중지 요청됨' : states[d.status] ?? '미확인'
export const sampleHealth = (value?: boolean) => value === true ? '정상' : value === false ? '이상' : '미확인'
export const phases: Record<string, string> = {
  started: '시작 전', running: '측정', finished: '부하 종료', stopped: '종료 후', safety: '안전 종료',
  service_failed: '서비스 응답 실패',
}

function faultEvidence(d: Drill) {
  return {
    drill_requested_at: d.created_at,
    service_stop_confirmed: Array.isArray(d.samples) && d.samples.some(s => s.at === d.incident_at && s.service === false),
  }
}

function unlinkedFault(d: Drill): RecoveryRun {
  const recovered = d.status === 'external'
  return {
    run_id: d.run_id, created_at: d.incident_at!, updated_at: d.updated_at, vpc: d.vpc,
    role: d.role, instance_id: d.instance_id, status: recovered ? 'succeeded' : 'running',
    code: recovered ? 'external_recovery' : 'service_down',
    action: d.role === 'web' ? 'restart_nginx' : d.role === 'api' ? 'restart_fastapi' : 'start_patroni',
    evidence: { server_name: d.name, incident_at: d.incident_at, origin: 'simulation', drill_id: d.run_id, ...faultEvidence(d) },
  }
}

export function recoveryHistoryRuns(runs: RecoveryRun[], items: Drill[], vpc: string): RecoveryRun[] {
  const faults = items.filter(d => d.kind === 'fault' && d.vpc === vpc && d.incident_at)
  const linked = new Set<string>()
  const history = runs.filter(r => r.vpc === vpc).map(run => {
    const evidence = run.evidence
    if (run.action === 'start_ec2' || evidence?.origin !== 'simulation' || !evidence.drill_id) return run
    const d = faults.find(item => item.run_id === evidence.drill_id && item.role === run.role
      && item.instance_id === run.instance_id && item.incident_at === evidence.incident_at
      && (!item.recovery_id || item.recovery_id === run.run_id))
    if (!d) return run
    linked.add(d.run_id)
    // Older runners did not save the request and stop sample with the recovery.
    return { ...run, evidence: { ...faultEvidence(d), ...evidence } }
  })
  for (const d of faults) {
    if (!d.recovery_id && !linked.has(d.run_id) && (d.status === 'waiting' || d.status === 'external')) {
      history.push(unlinkedFault(d))
    }
  }
  return history.sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))
}

export function loadReport(d: Drill, stack: string) {
  const end = !activeDrill(d)
  const { cpu, memory, seconds: planned } = d.settings
  const last = d.samples.at(-1)
  const measured = d.samples.length ? seconds(d.samples[0].at, last!.at) : null
  const duration = end ? (seconds(d.created_at, d.updated_at) ?? '—') + '초' : '진행 중'
  const normalized = ['completed', 'safety', 'stopped'].includes(d.status) && last?.phase === 'stopped'
  const details: [string, string | number][] = [
    ['작업', kinds[d.kind]], ['실행 방식', '점검 모드'], ['서버 이름', d.name], ['대상 EC2', d.instance_id],
    ['스택', stack], ['VPC', d.vpc], ['상태', drillState(d)], ['작업 결과', d.code],
    ['점검 ID', d.run_id], ['접수 (KST)', atKst(d.created_at)], ['마지막 갱신 (KST)', atKst(d.updated_at)],
    ['CPU 목표 (%)', cpu || '—'], ['메모리 목표 (%)', memory || '—'], ['설정 시간 (초)', planned],
    ['최고 CPU (%)', d.samples.length ? Math.max(...d.samples.map(s => s.cpu)) : '—'],
    ['최고 메모리 (%)', d.samples.length ? Math.max(...d.samples.map(s => s.memory)) : '—'],
    ['관측 구간 (초)', measured ?? '—'], ['자원 정상화', normalized ? '확인' : '미확인'],
    ['이상 관측 (KST)', atKst(d.incident_at)], ['연결된 복구 ID', d.recovery_id ?? '—'],
  ]
  const headers = ['관측 시각 (KST)', '단계', 'CPU (%)', '메모리 (%)', '서비스', d.role.startsWith('db') ? 'Writer' : 'ALB']
  const rows = d.samples.map(s => [atKst(s.at), phases[s.phase] ?? s.phase, s.cpu, s.memory,
    sampleHealth(s.service), sampleHealth(s.alb)])
  return { maintenance: true, name: d.name, details, headers, rows, duration, elapsed: normalized ? '확인' : '미확인',
    observedLabel: '자원 정상화', note: '사용률은 서버 전체 측정값입니다. 관측 구간에는 종료 후 확인 시간도 포함됩니다.' }
}
