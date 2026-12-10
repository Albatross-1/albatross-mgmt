import { albHealthState } from './availabilityTimeline'
import type { AlbTarget } from './observations/trafficData'
import type { ResourceStatus } from './visuals'

const targetLabels: Record<string, ResourceStatus> = {
  initial: { label: '검사 중', tone: 'blue' },
  draining: { label: '연결 종료 중', tone: 'blue' },
  unused: { label: '미사용', tone: 'muted' },
  unavailable: { label: '미확인', tone: 'muted' },
}

export function albStatus(target: AlbTarget): ResourceStatus {
  const { state } = target
  const verdict = albHealthState(target)
  if (verdict === 'healthy') return { label: '정상', tone: 'good' }
  if (verdict === 'unhealthy') return { label: state === 'unused' ? 'EC2 요청 불가' : '장애', tone: 'bad' }
  return targetLabels[state] ?? { label: state, tone: 'muted' }
}
