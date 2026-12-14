import { managementFetch } from '../../api/client.ts'
import { scopedApi } from '../stacks/stackScope'
export const incidentStages = {
  outage: { label: '장애 발생', interval: '장애 발생' },
  detected: { label: '장애 감지', interval: '감지' },
  restore_started: { label: '백업 복원 시작', interval: '복원 준비' },
  restore_verified: { label: '백업 복원 확인', interval: '백업 복원' },
  dns_started: { label: 'DNS 전환 시작', interval: '전환 준비' },
  dns_confirmed: { label: 'DNS 전환 확인', interval: 'DNS 전환' },
  app_verified: { label: '앱 정상화 확인', interval: '앱 확인' },
  failed: { label: '복구 작업 실패', interval: '실패 발생까지' },
} as const

type Stage = keyof typeof incidentStages

export type Incident = {
  id: string
  environment: 'dev' | 'prod'
  project: string
  region: string
  vpc_id: string
  primary_id: string
  target_id: string
  outage_at: string | null
  detected_at: string
  target_rto_seconds: number | null
  target_rpo_seconds: number | null
  backup_id: string | null
  backup_created_at: string | null
  phase: Exclude<Stage, 'outage'>
  dns_ready_at: string | null
  recovered_at: string | null
  recovery_seconds: number | null
  estimated_loss_seconds: number | null
}

export type IncidentEvent = {
  id: number
  kind: Stage
  occurred_at: string
  source: string
  subject: string
  evidence: string | null
}

export type IncidentDetail = {
  incident: Incident
  events: IncidentEvent[]
  cce: { node_id: string; checked_at: string; passed: number; failed: number; unknown: number } | null
  cce_unavailable: boolean
}

export function incidentHref(report: boolean, id?: string | null) {
  const base = report ? '#reports/incident' : '#incidents'
  return id ? `${base}/${encodeURIComponent(id)}` : base
}

async function readIncidents<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await managementFetch(scopedApi(path), { signal })
  if (response.status === 404) throw new Error('사고 기록을 찾지 못했습니다.')
  if (!response.ok) {
    const error = await response.json().catch(() => undefined)
    const message = error?.detail?.message ?? error?.detail
    throw new Error(typeof message === 'string' ? message : '사고 기록을 조회하지 못했습니다.')
  }
  return response.json()
}

function incidentVpcQuery(vpcId?: string) {
  return vpcId ? '?' + new URLSearchParams({ vpc_id: vpcId }) : ''
}

export function listIncidents(signal: AbortSignal, vpcId?: string) {
  return readIncidents<Incident[]>('/api/incidents' + incidentVpcQuery(vpcId), signal)
}

export function getIncident(id: string, signal: AbortSignal, vpcId?: string) {
  return readIncidents<IncidentDetail>(`/api/incidents/${encodeURIComponent(id)}` + incidentVpcQuery(vpcId), signal)
}

export function duration(seconds: number | null) {
  if (seconds === null) return '—'
  const rounded = Math.ceil(seconds)
  const hours = Math.floor(rounded / 3600)
  const minutes = Math.floor((rounded % 3600) / 60)
  const rest = rounded % 60
  return [hours ? `${hours}시간` : '', minutes ? `${minutes}분` : '', rest || !rounded ? `${rest}초` : ''].filter(Boolean).join(' ')
}

const kst = new Intl.DateTimeFormat('ko-KR', {
  year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit',
  hourCycle: 'h23', timeZone: 'Asia/Seoul',
})

export function incidentDate(at: string | null) {
  return at ? kst.format(Date.parse(at)) : '—'
}

export function incidentState({ phase }: Incident) {
  if (phase === 'app_verified') return { label: '복구 완료', tone: 'good' } as const
  if (phase === 'failed') return { label: '복구 실패', tone: 'bad' } as const
  if (phase === 'dns_confirmed') return { label: '앱 확인 대기', tone: 'blue' } as const
  return { label: '복구 진행 중', tone: 'blue' } as const
}

export function objectiveStatus(measured: number | null, target: number | null) {
  if (target === null) return { label: '목표 미설정', tone: 'muted' } as const
  if (measured === null) return { label: '미확인', tone: 'muted' } as const
  return measured <= target ? { label: '목표 달성', tone: 'good' } as const : { label: '목표 초과', tone: 'bad' } as const
}

export function eventDurations(events: IncidentEvent[]) {
  return events.map((event, index) => ({
    event,
    seconds: index ? (Date.parse(event.occurred_at) - Date.parse(events[index - 1].occurred_at)) / 1000 : null,
  }))
}

export function cceUnavailable(detail: IncidentDetail) {
  return detail.cce_unavailable ? '현재 CCE 결과를 조회할 수 없습니다.' : '복구 EC2의 점검 결과가 없습니다.'
}
