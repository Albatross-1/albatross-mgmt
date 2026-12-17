import type { AwsInstance } from '../../observations/awsInventory' /* awsInventory에서 타입 정보만 가져온다 */
import type { RecoveryStatus } from '../incidents/recoveryStatus' /* recoveryStatus에서 타입 정보만 가져온다 */
import type { TrafficSnapshot } from '../../observations/trafficData' /* trafficData에서 타입 정보만 가져온다 */

type Connection = { app: AwsInstance; database: AwsInstance; at: string; state: 'connected' } /* DB 상태 근거에서 사용할 Connection 타입을 정의한다 */
type Check = Connection | { app: AwsInstance; at: string; state: 'unavailable' | 'unidentified' } /* DB 상태 근거에서 사용할 Check 타입을 정의한다 */

export type DatabaseEvidence = { checks: Check[]; connections: Connection[] } /* DB 상태 근거에서 사용할 DatabaseEvidence 타입을 정의한다 */

export function databaseEvidence(snapshot: TrafficSnapshot | undefined, instances: readonly AwsInstance[], recovery: RecoveryStatus | null | undefined): DatabaseEvidence { /* 스냅샷, 인스턴스 목록을 받아 DB 상태 근거의 databaseEvidence 작업을 처리한다 */
  const checks: Check[] = [] /* 검사 목록 항목을 모을 빈 공간을 준비한다 */
  if (!snapshot) return { checks, connections: [] } /* 스냅샷 조건에 해당하면 여기서 결과를 반환한다 */

  const byId = new Map(instances.map((node) => [node.id, node])) /* byId 항목을 키별로 관리한다 */
  const since = recovery ? Date.parse(recovery.updated_at) : -Infinity /* 조건에 맞춰 since를 선택한다 */
  for (const probe of snapshot.probes) { /* DB 상태 근거에서 응답 검사를 하나씩 처리한다 */
    const app = probe.node_id ? byId.get(probe.node_id) : undefined /* 조건에 맞춰 애플리케이션을 선택한다 */
    if (app?.role !== 'api' || probe.outcome !== 'observed' || !probe.database_state) continue /* 애플리케이션 값이 비교 기준과 일치하는지 확인한다 */

    const at = probe.started_at ?? (recovery ? '' : snapshot.collected_at) /* 조건에 맞춰 시각을 선택한다 */
    if (!(Date.parse(at) >= since)) continue /* Date.parse 조건이 성립하지 않는 경우를 처리한다 */

    const database = probe.database_node_id ? byId.get(probe.database_node_id) : undefined /* 조건에 맞춰 데이터베이스를 선택한다 */
    if (probe.database_state === 'connected' && probe.status_code === 200 && (database?.role === 'db' || database?.role === 'db_restore')) { /* probe.database_state 값이 비교 기준과 일치하는지 확인한다 */
      checks.push({ app, database, at, state: 'connected' }) /* 검사 목록에 항목을 추가한다 */
    } else { /* DB 상태 근거에서 앞 조건에 해당하지 않는 경우를 처리한다 */
      checks.push({ app, at, state: probe.database_state === 'unavailable' ? 'unavailable' : 'unidentified' }) /* 검사 목록에 항목을 추가한다 */
    } /* databaseEvidence의 처리 범위를 닫는다 */
  } /* databaseEvidence의 처리 범위를 닫는다 */

  const connections = checks.filter((check): check is Connection => check.state === 'connected' /* 연결 목록 조건에 맞는 항목만 남긴다 */
    && (check.database.role !== 'db_restore' /* check.database.role 조건도 함께 만족해야 한다 */
      || (check.database.id === recovery?.target_id && (recovery.phase === 'dns_active' || recovery.phase === 'dns_observed')))) /* 앞 조건이 거짓이면 이 조건도 검사한다 */
  return { checks, connections } /* DB 상태 근거 처리 결과를 호출부에 반환한다 */
} /* databaseEvidence의 처리 범위를 닫는다 */
