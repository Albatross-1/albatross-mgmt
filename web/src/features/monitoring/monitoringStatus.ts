import { Check, CircleStop, Clock3, Link2, LoaderCircle, LockKeyhole, Trash2, Unplug } from 'lucide-react' /* 수집 상태에 쓸 아이콘을 선택한다 */
import type { AwsInstance } from '../../observations/awsInventory' /* awsInventory에서 타입 정보만 가져온다 */
import type { ServiceObservation } from '../../observations/serviceHealth' /* serviceHealth에서 타입 정보만 가져온다 */
import type { ResourceStatus } from '../../components/visuals' /* visuals에서 타입 정보만 가져온다 */

export type MonitoringStatus = 'observed' | 'preparing' | 'awaiting_samples' | 'unavailable' | 'permission_denied' | 'not_monitored' /* 수집 상태에서 사용할 MonitoringStatus 타입을 정의한다 */
export type MonitoringObservation = { status: MonitoringStatus; reason?: string | null } /* 수집 상태에서 사용할 MonitoringObservation 타입을 정의한다 */
export type NodeMonitoring = MonitoringObservation & { availability_zone: string | null } /* 수집 상태에서 사용할 NodeMonitoring 타입을 정의한다 */
export type NodeStatus = Omit<ResourceStatus, 'tone'> & { tone: ResourceStatus['tone'] | 'warning' } /* 수집 상태에서 사용할 NodeStatus 타입을 정의한다 */
export type NodeStatuses = { compute: NodeStatus; service?: NodeStatus; primary?: boolean; observed?: { label: string; at: string } } /* 수집 상태에서 사용할 NodeStatuses 타입을 정의한다 */
export type DeploymentObservation = { state: string; vpc_id: string | null; observed_at: string | null } /* 수집 상태에서 사용할 DeploymentObservation 타입을 정의한다 */

export const monitoringStatus: Record<MonitoringStatus, ResourceStatus> = { /* 수집 상태의 모니터링 상태를 정한다 */
  observed: { label: '수집 확인', tone: 'good', icon: Check }, /* 관측 값에 표시할 문구를 연결한다 */
  preparing: { label: '모니터링 준비 중', tone: 'blue', icon: LoaderCircle }, /* preparing 값에 표시할 문구를 연결한다 */
  awaiting_samples: { label: '첫 수집 대기', tone: 'blue', icon: LoaderCircle }, /* awaiting_samples 값에 표시할 문구를 연결한다 */
  unavailable: { label: '조회 불가', tone: 'muted' }, /* unavailable 값에 표시할 문구를 연결한다 */
  permission_denied: { label: '조회 불가 · 권한 필요', tone: 'muted' }, /* permission_denied 값에 표시할 문구를 연결한다 */
  not_monitored: { label: '수집 대상 아님', tone: 'muted' }, /* not_monitored 값에 표시할 문구를 연결한다 */
} /* 수집 상태의 처리 범위를 닫는다 */

export const collectorStates = { /* 지표 제목과 헬스체크 상세에서 같은 응답 문구를 쓴다 */
  healthy: { label: '응답 확인', tone: 'good' }, /* 수집기가 정상적으로 응답했다 */
  unhealthy: { label: '연결 실패', tone: 'bad' }, /* 수집기 연결 검사에 실패했다 */
  unknown: { label: '미확인', tone: 'muted' }, /* 응답이 없을 때 성공으로 추정하지 않는다 */
} satisfies Record<ServiceObservation['state'], ResourceStatus> /* 모든 수집 상태에 표시할 문구와 색을 지정한다 */

export function collectorHealthStatus(observations: readonly ServiceObservation[]): ResourceStatus { /* 선택한 서버의 수집기 상태를 표시한다 */
  const checks = observations.filter(({ kind }) => kind === 'collector') /* 같은 서버의 앱이나 DB 응답은 집계에서 뺀다 */
  if (checks.some(({ state }) => state === 'unhealthy')) return collectorStates.unhealthy /* 수집기가 여러 개면 실패를 우선 알린다 */
  if (!checks.length || checks.some(({ state }) => state !== 'healthy')) return collectorStates.unknown /* 누락되거나 미확인인 응답은 회색으로 남긴다 */
  return collectorStates.healthy /* 모든 수집기가 응답했을 때만 초록 체크를 표시한다 */
} /* 차트에 남아 있는 과거 시계열은 판정에 쓰지 않는다 */

export function monitoringConnectionStatus({ status, reason }: MonitoringObservation): ResourceStatus { /* 사유를 받아 수집 상태의 monitoringConnectionStatus 작업을 처리한다 */
  if (status === 'observed' || status === 'awaiting_samples' || reason === 'scrape_failed') { /* 상태 값이 비교 기준과 일치하는지 확인한다 */
    return { label: '모니터링 연결 확인', tone: 'good', icon: Link2 } /* 수집 상태 처리 결과를 호출부에 반환한다 */
  } /* monitoringConnectionStatus의 처리 범위를 닫는다 */
  if (status === 'preparing') return { label: '모니터링 연결 준비 중', tone: 'blue', icon: Link2 } /* 상태 조건에 해당하면 여기서 결과를 반환한다 */
  if (status === 'permission_denied') return { label: '모니터링 연결 확인 권한 필요', tone: 'muted', icon: LockKeyhole } /* 상태 조건에 해당하면 여기서 결과를 반환한다 */
  if (status === 'not_monitored') return { label: '모니터링 연결 대상 아님', tone: 'muted', icon: Link2 } /* 상태 조건에 해당하면 여기서 결과를 반환한다 */
  return { label: '모니터링 연결 미확인', tone: 'muted', icon: Unplug } /* 수집 상태 처리 결과를 호출부에 반환한다 */
} /* monitoringConnectionStatus의 처리 범위를 닫는다 */

const zoneOrder: Record<string, number> = { a: 0, c: 1, b: 2 } /* 수집 상태의 zoneOrder을 정한다 */
export function compareAvailabilityZones(left: string, right: string) { /* 수집 상태에서 가용 영역 목록을 비교한다 */
  return (zoneOrder[left.slice(-1)] ?? 3) - (zoneOrder[right.slice(-1)] ?? 3) || left.localeCompare(right) /* 수집 상태 처리 결과를 호출부에 반환한다 */
} /* compareAvailabilityZones의 처리 범위를 닫는다 */

export function isMonitoringWitness(node: AwsInstance) { /* 수집 상태에서 monitoring_witness 조건을 확인한다 */
  // The target-v2 inventory uses Role=etcd only for the dedicated voting instance.
  return node.role === 'etcd' /* 수집 상태의 조건 충족 여부를 반환한다 */
} /* isMonitoringWitness의 처리 범위를 닫는다 */

export function parseMonitoring(value: unknown): MonitoringObservation | undefined { /* 수집 상태에서 모니터링을 해석한다 */
  if (!value || typeof value !== 'object' || !('status' in value) || typeof value.status !== 'string' /* 수집 상태 값의 자료형을 검사한다 */
    || !Object.hasOwn(monitoringStatus, value.status)) return /* 앞 조건이 거짓이면 이 조건도 검사한다 */
  const reason = 'reason' in value && typeof value.reason === 'string' ? value.reason : undefined /* 사유 값을 결정할 조건을 비교한다 */
  return { status: value.status as MonitoringStatus, reason } /* 수집 상태 처리 결과를 호출부에 반환한다 */
} /* parseMonitoring의 처리 범위를 닫는다 */

export function parseNodeMonitoring(value: unknown): NodeMonitoring | undefined { /* 수집 상태에서 노드 모니터링을 해석한다 */
  const observation = parseMonitoring(value) /* parseMonitoring 호출 결과를 관측 값으로 사용한다 */
  if (!observation || !value || typeof value !== 'object' || !('availability_zone' in value)) return /* 수집 상태 값의 자료형을 검사한다 */
  const zone = value.availability_zone /* 수집 상태의 영역을 정한다 */
  if (zone !== null && typeof zone !== 'string') return /* 수집 상태 값의 자료형을 검사한다 */
  return { ...observation, availability_zone: zone } /* 수집 상태 처리 결과를 호출부에 반환한다 */
} /* parseNodeMonitoring의 처리 범위를 닫는다 */

export function monitoringUnavailable(observation?: MonitoringObservation): observation is MonitoringObservation & { status: 'unavailable' | 'permission_denied' } { /* 관측을 받아 수집 상태의 monitoringUnavailable 작업을 처리한다 */
  return observation?.status === 'unavailable' || observation?.status === 'permission_denied' /* 수집 상태의 조건 충족 여부를 반환한다 */
} /* monitoringUnavailable의 처리 범위를 닫는다 */

export function monitoringForNode(node: AwsInstance, byNode: ReadonlyMap<string, NodeMonitoring>, byZone: ReadonlyMap<string, MonitoringObservation>): MonitoringObservation | undefined { /* 노드, byNode를 받아 수집 상태의 monitoringForNode 작업을 처리한다 */
  const zoneState = byZone.get(node.availability_zone ?? '') /* get 호출 결과를 영역 상태 값으로 사용한다 */
  if (monitoringUnavailable(zoneState)) return zoneState /* monitoringUnavailable 조건에 해당하면 여기서 결과를 반환한다 */
  const entry = byNode.get(node.id) /* get 호출 결과를 항목 값으로 사용한다 */
  if (!entry) return zoneState /* 항목 조건에 해당하면 여기서 결과를 반환한다 */
  return entry.availability_zone === node.availability_zone ? entry : { status: 'unavailable' } /* 수집 상태의 조건 충족 여부를 반환한다 */
} /* monitoringForNode의 처리 범위를 닫는다 */

const instanceStates: Record<string, NodeStatus> = { /* 수집 상태의 instanceStates을 정한다 */
  registered: { label: '등록됨', tone: 'muted' }, /* 등록된 값에 표시할 문구를 연결한다 */
  running: { label: '실행 중', tone: 'muted' }, /* 실행 중인 값에 표시할 문구를 연결한다 */
  stopped: { label: '중지됨', tone: 'bad', icon: CircleStop }, /* stopped 값에 표시할 문구를 연결한다 */
  stopping: { label: '중지 중', tone: 'warning', icon: Clock3 }, /* stopping 값에 표시할 문구를 연결한다 */
  pending: { label: '시작 중', tone: 'blue' }, /* 대기 중인 값에 표시할 문구를 연결한다 */
  'shutting-down': { label: '삭제 중', tone: 'warning', icon: Trash2 }, /* shutting-down 값에 표시할 문구를 연결한다 */
  terminated: { label: '삭제됨', tone: 'bad', icon: Trash2 }, /* terminated 값에 표시할 문구를 연결한다 */
} /* 수집 상태의 처리 범위를 닫는다 */

export function computeStatus(node: AwsInstance): NodeStatus { /* 노드를 받아 수집 상태의 computeStatus 작업을 처리한다 */
  const state = instanceStates[node.state] ?? { label: '확인 대기', tone: 'muted' } /* 수집 상태의 상태를 정한다 */
  if (node.state !== 'running') return state /* node.state 조건에 해당하면 여기서 결과를 반환한다 */
  const checks = node.aws_status_checks /* 수집 상태의 검사 목록을 정한다 */
  if (checks?.status === 'permission_denied') return { label: '실행 중 · 검사 권한 필요', tone: 'muted' } /* 검사 목록 조건에 해당하면 여기서 결과를 반환한다 */
  if (checks?.status === 'unavailable') return { label: '실행 중 · 검사 조회 불가', tone: 'muted' } /* 검사 목록 조건에 해당하면 여기서 결과를 반환한다 */
  if (checks?.status !== 'observed') return state /* 검사 목록 조건에 해당하면 여기서 결과를 반환한다 */
  const values = [checks.system, checks.instance] /* 수집 상태의 값 목록을 정한다 */
  if (values.includes('impaired')) return { label: '실행 중 · 검사 이상', tone: 'bad' } /* values.includes 조건에 해당하면 여기서 결과를 반환한다 */
  if (values.every((check) => check === 'ok')) return { label: '실행 중 · 검사 통과', tone: 'good' } /* values.every 조건에 해당하면 여기서 결과를 반환한다 */
  return { label: '실행 중 · 검사 확인 대기', tone: 'muted' } /* 수집 상태 처리 결과를 호출부에 반환한다 */
} /* computeStatus의 처리 범위를 닫는다 */

function workloadStopStatus(node: AwsInstance, lifecycle?: DeploymentObservation): NodeStatus | undefined { /* 노드, lifecycle를 받아 수집 상태의 workloadStopStatus 작업을 처리한다 */
  if (!['web', 'api', 'db', 'db_standby'].includes(node.role ?? '')) return /* Web 조건이 성립하지 않는 경우를 처리한다 */
  if (lifecycle?.state === 'stopping') return { label: '중지 실행 중', tone: 'warning', icon: Clock3 } /* lifecycle 조건에 해당하면 여기서 결과를 반환한다 */
  if (lifecycle?.state === 'stopped' && lifecycle.observed_at) return { label: '중지 확인', tone: 'bad', icon: CircleStop } /* lifecycle 조건에 해당하면 여기서 결과를 반환한다 */
} /* workloadStopStatus의 처리 범위를 닫는다 */

function canRespond(node: AwsInstance) { /* 수집 상태에서 respond 조건을 확인한다 */
  return node.state === 'running' || node.state === 'registered' /* 수집 상태의 조건 충족 여부를 반환한다 */
} /* canRespond의 처리 범위를 닫는다 */

export function serviceObservationsForDisplay(node: AwsInstance, observations: ServiceObservation[], /* 노드, 관측 목록을 받아 수집 상태의 serviceObservationsForDisplay 작업을 처리한다 */
  monitoring?: MonitoringObservation, lifecycle?: DeploymentObservation): ServiceObservation[] { /* 모니터링 항목에 대응하는 값을 지정한다 */
  if (isMonitoringWitness(node) || !canRespond(node)) return [] /* isMonitoringWitness 조건에 해당하면 여기서 결과를 반환한다 */
  const unavailable = monitoringUnavailable(monitoring) /* monitoringUnavailable 호출 결과를 unavailable 값으로 사용한다 */
  if (unavailable && monitoring.reason !== 'scrape_failed') return [] /* scrape_failed 조건에 해당하면 여기서 결과를 반환한다 */
  if (unavailable || workloadStopStatus(node, lifecycle)) { /* unavailable 조건에 따라 수집 상태 처리를 나눈다 */
    return observations.filter(({ kind }) => kind === 'collector') /* filter 호출 결과를 반환한다 */
  } /* serviceObservationsForDisplay의 처리 범위를 닫는다 */
  return observations /* 관측 목록을 호출부에 반환한다 */
} /* serviceObservationsForDisplay의 처리 범위를 닫는다 */

export function serviceStatus(node: AwsInstance, observations: ServiceObservation[], monitoring?: MonitoringObservation, lifecycle?: DeploymentObservation): NodeStatus | undefined { /* 노드, 관측 목록을 받아 수집 상태의 serviceStatus 작업을 처리한다 */
  if (isMonitoringWitness(node)) return /* isMonitoringWitness 조건에 따라 수집 상태 처리를 나눈다 */
  // An older healthy sample cannot prove availability after EC2 has stopped.
  if (!canRespond(node)) return instanceStates[node.state] ?? { label: '확인 대기', tone: 'muted' } /* canRespond 조건에 해당하면 여기서 결과를 반환한다 */
  const stop = workloadStopStatus(node, lifecycle) /* workloadStopStatus 호출 결과를 stop 값으로 사용한다 */
  if (stop) return stop /* stop 조건에 해당하면 여기서 결과를 반환한다 */
  const checks = observations.filter(({ kind }) => kind === 'service') /* 검사 목록 조건에 맞는 항목만 남긴다 */
  if (!monitoringUnavailable(monitoring)) { /* monitoringUnavailable 조건이 성립하지 않는 경우를 처리한다 */
    if (checks.some(({ state }) => state === 'unhealthy')) return { label: '응답 실패', tone: 'bad' } /* checks.some 조건에 해당하면 여기서 결과를 반환한다 */
    if (checks.length > 0 && checks.every(({ state }) => state === 'healthy')) return { label: '응답 확인', tone: 'good' } /* checks.length 조건에 해당하면 여기서 결과를 반환한다 */
  } /* serviceStatus의 처리 범위를 닫는다 */
  if (['web', 'api', 'db'].includes(node.role ?? '')) { /* Web 조건에 따라 수집 상태 처리를 나눈다 */
    if (lifecycle?.state === 'not_deployed') return { label: '미배포', tone: 'muted' } /* lifecycle 조건에 해당하면 여기서 결과를 반환한다 */
  } /* serviceStatus의 처리 범위를 닫는다 */
  if (monitoring && monitoring.status !== 'observed') return monitoringStatus[monitoring.status] /* 관측 조건에 해당하면 여기서 결과를 반환한다 */
  return { label: '확인 대기', tone: 'muted' } /* 수집 상태 처리 결과를 호출부에 반환한다 */
} /* serviceStatus의 처리 범위를 닫는다 */
