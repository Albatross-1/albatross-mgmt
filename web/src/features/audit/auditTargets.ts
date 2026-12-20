import type { ServiceObservation } from '../../observations/serviceHealth' /* serviceHealth에서 타입 정보만 가져온다 */
import type { AuditTarget, CceRepository, CceScope, ScanScope } from './auditApi' /* auditApi에서 타입 정보만 가져온다 */

export const repositoryScopes = { unix: 'linux', web: 'nginx', dbms: 'postgresql' } satisfies Record<CceRepository['id'], CceScope> /* 점검 대상의 repositoryScopes을 정한다 */

// 자동 선택에서는 세 저장소를 함께 사용하므로 일부만 최신인 상태에서 시작하지 않는다.
export function unavailableSources(repositories: CceRepository[], scope: ScanScope) {
  return repositories.filter((repo) => (scope === 'auto' || repositoryScopes[repo.id] === scope)
    && (repo.branch_status === 'unavailable' || !repo.source)).map((repo) => repo.name)
}

export function repositoryForScope(repositories: CceRepository[], scope: ScanScope) { /* repositories, 범위를 받아 점검 대상의 repositoryForScope 작업을 처리한다 */
  const match = repositories.find(({ id }) => repositoryScopes[id] === (scope === 'auto' ? 'linux' : scope)) /* 일치 결과 조건을 만족하는 항목을 찾는다 */
  return match ?? (scope === 'auto' ? repositories[0] : undefined) /* 점검 대상의 조건 충족 여부를 반환한다 */
} /* repositoryForScope의 처리 범위를 닫는다 */

export function auditTargetsForScope(targets: AuditTarget[], scope: ScanScope, roles: ReadonlyMap<string, string>, /* 대상 목록, 범위를 받아 점검 대상의 auditTargetsForScope 작업을 처리한다 */
  services: ReadonlyMap<string, ServiceObservation[]>) { /* 서비스 목록 항목에 대응하는 값을 지정한다 */
  if (scope === 'auto' || scope === 'linux') return targets /* 범위 조건에 해당하면 여기서 결과를 반환한다 */
  return targets.filter(({ id, instance_id }) => { /* filter 호출 결과를 반환한다 */
    // AWS inventory uses the instance ID. A catalog's execution ID can be a separate alias.
    const role = roles.get(instance_id || id) /* 역할 값을 결정할 조건을 비교한다 */
    if (role) return scope === 'nginx' ? role === 'web' : role === 'db' || role === 'db_standby' /* 역할 조건에 해당하면 여기서 결과를 반환한다 */
    const service = scope === 'nginx' ? 'Nginx' : 'PostgreSQL' /* 서비스 값을 결정할 조건을 비교한다 */
    return (services.get(instance_id || id) ?? services.get(id))?.some(({ name, kind }) => kind === 'service' && name === service) /* 점검 대상의 조건 충족 여부를 반환한다 */
  }) /* auditTargetsForScope의 처리 범위를 닫는다 */
} /* auditTargetsForScope의 처리 범위를 닫는다 */
