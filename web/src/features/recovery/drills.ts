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
export const activeDrill = (drill: Drill) => ['queued', 'running'].includes(drill.status)
const states: Record<string, string> = {
  queued: '접수', running: '진행 중', waiting: '복구 대기', recovered: '복구 확인', external: '외부 정상화 확인',
  completed: '점검 완료', stopped: '중지됨', failed: '실행 실패', verification_required: '확인 필요', safety: '안전 종료',
}
export const drillState = (drill: Drill) => drill.stop && activeDrill(drill) ? '중지 요청됨' : states[drill.status] ?? '미확인'
export const sampleHealth = (value?: boolean) => value === true ? '정상' : value === false ? '이상' : '미확인'
export const phases: Record<string, string> = {
  started: '시작 전', running: '측정', finished: '부하 종료', stopped: '종료 후', safety: '안전 종료',
  service_failed: '서비스 응답 실패',
}

function faultEvidence(drill: Drill) {
  return {
    drill_requested_at: drill.created_at,
    service_stop_confirmed: Array.isArray(drill.samples) && drill.samples.some(sample => sample.at === drill.incident_at && sample.service === false),
  }
}

function unlinkedFault(drill: Drill): RecoveryRun {
  const recovered = drill.status === 'external'
  return {
    run_id: drill.run_id, created_at: drill.incident_at!, updated_at: drill.updated_at, vpc: drill.vpc,
    role: drill.role, instance_id: drill.instance_id, status: recovered ? 'succeeded' : 'running',
    code: recovered ? 'external_recovery' : 'service_down',
    action: drill.role === 'web' ? 'restart_nginx' : drill.role === 'api' ? 'restart_fastapi' : 'start_patroni',
    evidence: { server_name: drill.name, incident_at: drill.incident_at, origin: 'simulation', drill_id: drill.run_id, ...faultEvidence(drill) },
  }
}

export function recoveryHistoryRuns(runs: RecoveryRun[], items: Drill[], vpc: string): RecoveryRun[] {
  const faults = items.filter(drill => drill.kind === 'fault' && drill.vpc === vpc && drill.incident_at)
  const linked = new Set<string>()
  const history = runs.filter(r => r.vpc === vpc).map(run => {
    const evidence = run.evidence
    if (run.action === 'start_ec2' || evidence?.origin !== 'simulation' || !evidence.drill_id) return run
    const drill = faults.find(item => item.run_id === evidence.drill_id && item.role === run.role
      && item.instance_id === run.instance_id && item.incident_at === evidence.incident_at
      && (!item.recovery_id || item.recovery_id === run.run_id))
    if (!drill) return run
    linked.add(drill.run_id)
    // Older runners did not save the request and stop sample with the recovery.
    return { ...run, evidence: { ...faultEvidence(drill), ...evidence } }
  })
  for (const drill of faults) {
    if (!drill.recovery_id && !linked.has(drill.run_id) && (drill.status === 'waiting' || drill.status === 'external')) {
      history.push(unlinkedFault(drill))
    }
  }
  return history.sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))
}

export function loadReport(drill: Drill, stack: string) {
  const end = !activeDrill(drill)
  const { cpu, memory, seconds: planned } = drill.settings
  const last = drill.samples.at(-1)
  const measured = drill.samples.length ? seconds(drill.samples[0].at, last!.at) : null
  const duration = end ? (seconds(drill.created_at, drill.updated_at) ?? '—') + '초' : '진행 중'
  const normalized = ['completed', 'safety', 'stopped'].includes(drill.status) && last?.phase === 'stopped'
  const details: [string, string | number][] = [
    ['작업', kinds[drill.kind]], ['실행 방식', '점검 모드'], ['서버 이름', drill.name], ['대상 EC2', drill.instance_id],
    ['스택', stack], ['VPC', drill.vpc], ['상태', drillState(drill)], ['작업 결과', drill.code],
    ['점검 ID', drill.run_id], ['접수 (KST)', atKst(drill.created_at)], ['마지막 갱신 (KST)', atKst(drill.updated_at)],
    ['CPU 목표 (%)', cpu || '—'], ['메모리 목표 (%)', memory || '—'], ['설정 시간 (초)', planned],
    ['최고 CPU (%)', drill.samples.length ? Math.max(...drill.samples.map(sample => sample.cpu)) : '—'],
    ['최고 메모리 (%)', drill.samples.length ? Math.max(...drill.samples.map(sample => sample.memory)) : '—'],
    ['관측 구간 (초)', measured ?? '—'], ['자원 정상화', normalized ? '확인' : '미확인'],
    ['이상 관측 (KST)', atKst(drill.incident_at)], ['연결된 복구 ID', drill.recovery_id ?? '—'],
  ]
  const headers = ['관측 시각 (KST)', '단계', 'CPU (%)', '메모리 (%)', '서비스', drill.role.startsWith('db') ? 'Writer' : 'ALB']
  const rows = drill.samples.map(sample => [atKst(sample.at), phases[sample.phase] ?? sample.phase, sample.cpu, sample.memory,
    sampleHealth(sample.service), sampleHealth(sample.alb)])
  return { maintenance: true, name: drill.name, details, headers, rows, duration, elapsed: normalized ? '확인' : '미확인',
    observedLabel: '자원 정상화', note: '사용률은 서버 전체 측정값입니다. 관측 구간에는 종료 후 확인 시간도 포함됩니다.' }
}
