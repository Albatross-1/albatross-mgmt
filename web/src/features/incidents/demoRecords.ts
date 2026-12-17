import type { DemoNode, DemoWrite, Workload } from './FailoverDemo'
import type { RecoveryRun } from '../recovery/manualRecovery'
import { atKst, seconds, statusText } from '../recovery/recoveryReport.ts'

export const titles = {
  requested: '시연 요청', accepted: 'AWS 요청 접수 확인', service_down: '서비스 중지 관측', ec2_down: 'EC2 중지 관측',
  manual_request: '운영자가 EC2 시작 요청', monitor_start: '모니터링 서버가 EC2 시작 요청', systemd_restart: 'systemd 재시작 확인',
  db_primary_returned: '기존 Primary 쓰기·복제 확인', ec2_running: 'EC2 재기동 확인', other_response: '다른 AZ HTTP 응답 확인', restore_requested: '조기 복구 요청',
  service_up: '서비스 복구 확인', web_rejoined: '재기동한 EC2의 Web 응답 확인', api_rejoined: '재기동한 EC2의 FastAPI 응답 확인',
  db_promoted: '새 PostgreSQL Primary 승격', db_writer_verified: '예시 앱의 Writer 쓰기 확인',
  db_replica_rejoined: '기존 PostgreSQL 노드 복제 재합류', completed: '시연 완료',
  unverified: '시연 관측 결과 확인 필요', failed: '시연 요청 또는 실행 실패',
}

export type DemoEvent = {
  manual_start?: boolean; replica_target?: boolean
  run_id: string; kind: keyof typeof titles; action: 'service' | 'ec2'; workload?: Workload; observed_at: string
  target: DemoNode; response: { node: DemoNode; http_status: number } | null; message: string | null
  standby?: DemoNode | null; db_write?: DemoWrite | null; vpc_id?: string; monitor_zone?: string | null
}

export const categoryNames = {
  service: '서비스 복구', ec2: 'EC2 복구', nginx: 'Nginx 자동 복구', database: 'PostgreSQL 장애',
  demoService: '서비스 복구 시연', demoServer: '서버 복구 시연',
}
export type Category = keyof typeof categoryNames
export type DemoRecovery = {
  run_id: string
  instance_id: string
  vpc: string
  created_at: string
  status: RecoveryRun['status']
  evidence: { server_name: string }
  linkedRecovery?: string
  manual?: boolean
  manualStatus?: RecoveryRun['status']
  events: DemoEvent[]
  category: 'demoService' | 'demoServer'
}

export type RecoveryRecord = RecoveryRun | DemoRecovery
export function recordCategory(record: RecoveryRecord) {
  if ('events' in record) return record.category
  if (record.evidence?.origin === 'simulation') return record.action === 'start_ec2' ? 'demoServer' : 'demoService'
  return record.action === 'start_ec2' ? 'ec2' : 'service'
}

export function demoKey(event: DemoEvent) {
  return JSON.stringify([event.vpc_id ?? '', event.run_id, event.target.id, event.action, event.workload ?? 'web'])
}

const finalStatuses = { completed: 'succeeded', failed: 'failed', unverified: 'verification_required' } as const
const order = Object.keys(titles)
const final = (event: DemoEvent): event is DemoEvent & { kind: keyof typeof finalStatuses } =>
  Object.hasOwn(finalStatuses, event.kind)

// The timeline is newest first and may start midway through the oldest run.
// Only an explicit terminal event determines the outcome. HTTP 200 alone is not a failover.
export function groupDemos(events: readonly DemoEvent[]): DemoRecovery[] {
  const groups = new Map<string, DemoEvent[]>()
  for (const event of events) {
    const key = demoKey(event)
    const steps = groups.get(key)
    if (steps) steps.push(event)
    else groups.set(key, [event])
  }
  return Array.from(groups, ([key, steps]): DemoRecovery => {
    steps.sort((a, b) => Date.parse(a.observed_at) - Date.parse(b.observed_at) || order.indexOf(a.kind) - order.indexOf(b.kind))
    const first = steps[0]
    const end = steps.find(final)
    return {
      run_id: key, vpc: first.vpc_id ?? '', instance_id: first.target.id, evidence: { server_name: first.target.name },
      manual: first.manual_start === true && steps.some(step => step.kind === 'manual_request'),
      category: first.action === 'ec2' ? 'demoServer' : 'demoService',
      created_at: first.observed_at, events: steps,
      status: end ? finalStatuses[end.kind] : 'running',
    }
  })
}

// A confirmed EC2 recovery and the FIS observations describe one incident.
export function combineRecords(runs: RecoveryRun[], demos: DemoRecovery[]): RecoveryRecord[] {
  const linked = new Set<string>()
  const details = demos.map(demo => {
    if (demo.category !== 'demoServer') return demo
    const manual = demo.events[0].manual_start === true
    const match = runs.find(run => run.action === 'start_ec2'
      && (manual ? run.trigger_kind === 'manual' && (run.status !== 'succeeded' || run.code === 'ec2_started')
        : run.status === 'succeeded' && run.code === 'ec2_recovered' && run.trigger_kind === 'automatic') && run.vpc === demo.vpc && run.instance_id === demo.instance_id
      && run.evidence?.origin === 'simulation' && run.evidence.drill_id === demo.events[0].run_id)
    if (!match) return demo
    linked.add(match.run_id)
    const events = [...demo.events]
    if (manual && match.created_at && !events.some(step => step.kind === 'manual_request')) {
      events.push({ ...events[0], kind: 'manual_request', observed_at: match.created_at,
        standby: null, response: null, db_write: null, message: null, monitor_zone: null })
      events.sort((a, b) => Date.parse(a.observed_at) - Date.parse(b.observed_at))
    }
    return { ...demo, events, linkedRecovery: match.run_id, manual, manualStatus: manual ? match.status : undefined }
  })
  return [...runs.filter(run => !linked.has(run.run_id)), ...details]
}

export function categoryCounts(records: RecoveryRecord[], nginx: number, database: number) {
  const counts = { service: 0, ec2: 0, demoService: 0, demoServer: 0, nginx, database }
  for (const record of records) counts[recordCategory(record)]++
  return counts
}

function notes(event: DemoEvent) {
  const node = event.response?.node ?? event.standby ?? event.db_write?.node ?? event.target
  return [node.name, node.zone, event.response && 'HTTP ' + event.response.http_status,
    event.db_write && event.db_write.via.name + ' 경유 · 임시 쓰기와 롤백', event.monitor_zone !== node.zone && event.monitor_zone, event.message].filter(Boolean).join(' · ')
}

export function demoReport(run: DemoRecovery, stackName: string) {
  const events = run.events
  const first = events[0]
  const name = run.evidence.server_name
  const workload = first.workload ?? 'web'
  const service = ({ web: 'Nginx', api: 'FastAPI', db: 'PostgreSQL' })[workload]
  const task = categoryNames[run.category] + ' · ' + service
  const find = (...kinds: DemoEvent['kind'][]) => events.find(event => kinds.includes(event.kind))
  const requested = find('requested')
  const end = events.find(final)
  const down = find('service_down', 'ec2_down')
  const restored = workload === 'db' ? find('db_replica_rejoined', 'db_primary_returned') : find('service_up', 'web_rejoined', 'api_rejoined')
  const peer = workload === 'db' ? find('db_writer_verified') : find('other_response')
  const span = (a?: DemoEvent, b?: DemoEvent) => {
    const value = a && b ? seconds(a.observed_at, b.observed_at) : null
    return value === null ? '—' : value + '초'
  }
  const duration = span(requested, end)
  const elapsed = span(down, restored)
  const peerLabel = workload === 'db' ? 'Writer 쓰기' : '다른 AZ 응답'
  const restoredLabel = workload === 'db' ? '기존 DB 복귀' : '원래 서버 응답'
  const result = end?.message || titles[(end ?? events[events.length - 1]).kind]
  const detail = run.manualStatus ? result + ' · EC2 시작 ' + statusText[run.manualStatus] : result
  const details: [string, string | number][] = [
    ['작업', task], ['실행 방식', run.manual ? '모의 사고 · 서버 수동 복구' : run.linkedRecovery ? '모의 사고 · 서버 자동 복구' : '모의 사고'], ['서버 이름', name], ['대상 EC2', first.target.id],
    ['스택', stackName], ['VPC', run.vpc || '미확인'], ['상태', statusText[run.status]], ['작업 결과', detail],
    ['요청 시각 (KST)', atKst(requested?.observed_at)], ['종료 시각 (KST)', atKst(end?.observed_at)],
    [restoredLabel, restored ? notes(restored) : '미확인'], [peerLabel, peer ? notes(peer) : '미확인'], ['작업 ID', first.run_id],
  ]
  const cause = run.category === 'demoService' && down?.kind === 'service_down'
    ? '모의 장애 시연 중 ' + service + ' 서비스 중지를 확인했습니다.' : undefined
  const restart = find('systemd_restart')
  const recovery = cause && down && restart && seconds(down.observed_at, restart.observed_at) !== null
    ? '프로세스 중지 관측 → ' + span(down, restart) + ' 후 systemd 재시작 확인' : undefined
  if (cause) details.push(['중단 원인', cause])
  if (recovery) details.push(['복구 근거', recovery])
  const headers = ['단계', '시각 (KST)', '간격 (초)', '관측 기록']
  const rows = events.map((event, i) => [titles[event.kind], atKst(event.observed_at),
    i ? seconds(events[i - 1].observed_at, event.observed_at) ?? '—' : '—', notes(event)])
  const note = '모의 사고의 요청과 결과, 중지와 복구를 각각 관측한 시각을 기준으로 합니다. 기록이 부족한 구간은 —로 표시합니다.'
  return { name, task, detail, cause, recovery, headers, details, rows, duration, elapsed, note, observedLabel: '중지 관측',
    restoredLabel, peerLabel, peer, restored, filename: 'demo-' + first.run_id }
}
