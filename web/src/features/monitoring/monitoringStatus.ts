import { Check, CircleStop, Clock3, Link2, LoaderCircle, LockKeyhole, Trash2, Unplug } from 'lucide-react'
import type { AwsInstance } from '../../observations/awsInventory'
import type { ServiceObservation } from '../../observations/serviceHealth'
import type { ResourceStatus } from '../../components/visuals'

export type MonitoringStatus = 'observed' | 'preparing' | 'awaiting_samples' | 'unavailable' | 'permission_denied' | 'not_monitored'
export type MonitoringObservation = { status: MonitoringStatus; reason?: string | null }
export type NodeMonitoring = MonitoringObservation & { availability_zone: string | null }
export type NodeStatus = Omit<ResourceStatus, 'tone'> & { tone: ResourceStatus['tone'] | 'warning' }
export type NodeStatuses = { compute: NodeStatus; service?: NodeStatus; primary?: boolean; observed?: { label: string; at: string } }
export type DeploymentObservation = { state: string; vpc_id: string | null; observed_at: string | null }

export const monitoringStatus: Record<MonitoringStatus, ResourceStatus> = {
  observed: { label: '수집 확인', tone: 'good', icon: Check },
  preparing: { label: '모니터링 준비 중', tone: 'blue', icon: LoaderCircle },
  awaiting_samples: { label: '첫 수집 대기', tone: 'blue', icon: LoaderCircle },
  unavailable: { label: '조회 불가', tone: 'muted' },
  permission_denied: { label: '조회 불가 · 권한 필요', tone: 'muted' },
  not_monitored: { label: '수집 대상 아님', tone: 'muted' },
}

export function monitoringConnectionStatus({ status, reason }: MonitoringObservation): ResourceStatus {
  if (status === 'observed' || status === 'awaiting_samples' || reason === 'scrape_failed') {
    return { label: '모니터링 연결 확인', tone: 'good', icon: Link2 }
  }
  if (status === 'preparing') return { label: '모니터링 연결 준비 중', tone: 'blue', icon: Link2 }
  if (status === 'permission_denied') return { label: '모니터링 연결 확인 권한 필요', tone: 'muted', icon: LockKeyhole }
  if (status === 'not_monitored') return { label: '모니터링 연결 대상 아님', tone: 'muted', icon: Link2 }
  return { label: '모니터링 연결 미확인', tone: 'muted', icon: Unplug }
}

const zoneOrder: Record<string, number> = { a: 0, c: 1, b: 2 }
export function compareAvailabilityZones(left: string, right: string) {
  return (zoneOrder[left.slice(-1)] ?? 3) - (zoneOrder[right.slice(-1)] ?? 3) || left.localeCompare(right)
}

export function isMonitoringWitness(node: AwsInstance) {
  // The target-v2 inventory uses Role=etcd only for the dedicated voting instance.
  return node.role === 'etcd'
}

export function parseMonitoring(value: unknown): MonitoringObservation | undefined {
  if (!value || typeof value !== 'object' || !('status' in value) || typeof value.status !== 'string'
    || !Object.hasOwn(monitoringStatus, value.status)) return
  const reason = 'reason' in value && typeof value.reason === 'string' ? value.reason : undefined
  return { status: value.status as MonitoringStatus, reason }
}

export function parseNodeMonitoring(value: unknown): NodeMonitoring | undefined {
  const observation = parseMonitoring(value)
  if (!observation || !value || typeof value !== 'object' || !('availability_zone' in value)) return
  const zone = value.availability_zone
  if (zone !== null && typeof zone !== 'string') return
  return { ...observation, availability_zone: zone }
}

export function monitoringUnavailable(observation?: MonitoringObservation): observation is MonitoringObservation & { status: 'unavailable' | 'permission_denied' } {
  return observation?.status === 'unavailable' || observation?.status === 'permission_denied'
}

export function monitoringForNode(node: AwsInstance, byNode: ReadonlyMap<string, NodeMonitoring>, byZone: ReadonlyMap<string, MonitoringObservation>): MonitoringObservation | undefined {
  const zoneState = byZone.get(node.availability_zone ?? '')
  if (monitoringUnavailable(zoneState)) return zoneState
  const entry = byNode.get(node.id)
  if (!entry) return zoneState
  return entry.availability_zone === node.availability_zone ? entry : { status: 'unavailable' }
}

const instanceStates: Record<string, NodeStatus> = {
  registered: { label: '등록됨', tone: 'muted' },
  running: { label: '실행 중', tone: 'muted' },
  stopped: { label: '중지됨', tone: 'bad', icon: CircleStop },
  stopping: { label: '중지 중', tone: 'warning', icon: Clock3 },
  pending: { label: '시작 중', tone: 'blue' },
  'shutting-down': { label: '삭제 중', tone: 'warning', icon: Trash2 },
  terminated: { label: '삭제됨', tone: 'bad', icon: Trash2 },
}

export function computeStatus(node: AwsInstance): NodeStatus {
  const state = instanceStates[node.state] ?? { label: '확인 대기', tone: 'muted' }
  if (node.state !== 'running') return state
  const checks = node.aws_status_checks
  if (checks?.status === 'permission_denied') return { label: '실행 중 · 검사 권한 필요', tone: 'muted' }
  if (checks?.status === 'unavailable') return { label: '실행 중 · 검사 조회 불가', tone: 'muted' }
  if (checks?.status !== 'observed') return state
  const values = [checks.system, checks.instance]
  if (values.includes('impaired')) return { label: '실행 중 · 검사 이상', tone: 'bad' }
  if (values.every((check) => check === 'ok')) return { label: '실행 중 · 검사 통과', tone: 'good' }
  return { label: '실행 중 · 검사 확인 대기', tone: 'muted' }
}

function workloadStopStatus(node: AwsInstance, lifecycle?: DeploymentObservation): NodeStatus | undefined {
  if (!['web', 'api', 'db', 'db_standby'].includes(node.role ?? '')) return
  if (lifecycle?.state === 'stopping') return { label: '중지 실행 중', tone: 'warning', icon: Clock3 }
  if (lifecycle?.state === 'stopped' && lifecycle.observed_at) return { label: '중지 확인', tone: 'bad', icon: CircleStop }
}

function canRespond(node: AwsInstance) {
  return node.state === 'running' || node.state === 'registered'
}

export function serviceObservationsForDisplay(node: AwsInstance, observations: ServiceObservation[],
  monitoring?: MonitoringObservation, lifecycle?: DeploymentObservation): ServiceObservation[] {
  if (isMonitoringWitness(node) || !canRespond(node)) return []
  const unavailable = monitoringUnavailable(monitoring)
  if (unavailable && monitoring.reason !== 'scrape_failed') return []
  if (unavailable || workloadStopStatus(node, lifecycle)) {
    return observations.filter(({ kind }) => kind === 'collector')
  }
  return observations
}

export function serviceStatus(node: AwsInstance, observations: ServiceObservation[], monitoring?: MonitoringObservation, lifecycle?: DeploymentObservation): NodeStatus | undefined {
  if (isMonitoringWitness(node)) return
  // An older healthy sample cannot prove availability after EC2 has stopped.
  if (!canRespond(node)) return instanceStates[node.state] ?? { label: '확인 대기', tone: 'muted' }
  const stop = workloadStopStatus(node, lifecycle)
  if (stop) return stop
  const checks = observations.filter(({ kind }) => kind === 'service')
  if (!monitoringUnavailable(monitoring)) {
    if (checks.some(({ state }) => state === 'unhealthy')) return { label: '응답 실패', tone: 'bad' }
    if (checks.length > 0 && checks.every(({ state }) => state === 'healthy')) return { label: '응답 확인', tone: 'good' }
  }
  if (['web', 'api', 'db'].includes(node.role ?? '')) {
    if (lifecycle?.state === 'not_deployed') return { label: '미배포', tone: 'muted' }
  }
  if (monitoring && monitoring.status !== 'observed') return monitoringStatus[monitoring.status]
  return { label: '확인 대기', tone: 'muted' }
}
