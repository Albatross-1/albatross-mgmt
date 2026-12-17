import type { AlbTarget } from '../../observations/trafficData' /* trafficData에서 타입 정보만 가져온다 */
import type { ResourceStatus } from '../../components/visuals' /* visuals에서 타입 정보만 가져온다 */

const targetLabels: Record<string, ResourceStatus> = { /* ALB 대상 상태의 대상 라벨 목록을 정한다 */
  initial: { label: '검사 중', tone: 'blue' }, /* 초기 값에 표시할 문구를 연결한다 */
  draining: { label: '연결 종료 중', tone: 'blue' }, /* draining 값에 표시할 문구를 연결한다 */
  unused: { label: '미사용', tone: 'muted' }, /* unused 값에 표시할 문구를 연결한다 */
  unavailable: { label: '미확인', tone: 'muted' }, /* unavailable 값에 표시할 문구를 연결한다 */
} /* ALB 대상 상태의 처리 범위를 닫는다 */

export function albStatus(target: AlbTarget): ResourceStatus { /* 대상을 받아 ALB 대상 상태의 albStatus 작업을 처리한다 */
  const { state } = target /* ALB 대상 상태의 상태를 정한다 */
  if (state === 'healthy') return { label: '정상', tone: 'good' } /* 상태 조건에 해당하면 여기서 결과를 반환한다 */
  if (state === 'unhealthy' || state === 'unhealthy.draining') return { label: '장애', tone: 'bad' } /* 상태 조건에 해당하면 여기서 결과를 반환한다 */
  if (state === 'unused' && target.reason === 'Target.InvalidState') return { label: 'EC2 요청 불가', tone: 'bad' } /* 상태 조건에 해당하면 여기서 결과를 반환한다 */
  return targetLabels[state] ?? { label: state, tone: 'muted' } /* ALB 대상 상태 처리 결과를 호출부에 반환한다 */
} /* albStatus의 처리 범위를 닫는다 */
