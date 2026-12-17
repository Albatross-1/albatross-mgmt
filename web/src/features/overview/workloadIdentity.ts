import type { AwsInstance } from '../../observations/awsInventory' /* awsInventory에서 타입 정보만 가져온다 */
import type { ServiceObservation } from '../../observations/serviceHealth' /* serviceHealth에서 타입 정보만 가져온다 */

const knownNames = new Map([ /* knownNames 항목을 키별로 관리한다 */
  ['nginx', 'NGINX'], ['fastapi', 'FastAPI'], ['postgresql', 'PostgreSQL'], /* Nginx을 서비스 식별 처리에 사용한다 */
  ['prometheus', 'Prometheus'], ['grafana', 'Grafana'], ['loki', 'Loki'], /* prometheus을 서비스 식별 처리에 사용한다 */
]) /* 서비스 식별의 값 구성을 마친다 */

export function serviceNames(names: readonly string[]) { /* 이름 목록을 받아 서비스 식별의 serviceNames 작업을 처리한다 */
  const unique = new Map<string, string>() /* unique 항목을 키별로 관리한다 */
  for (const name of names) { /* 서비스 식별에서 이름을 하나씩 처리한다 */
    const label = name.trim() /* trim 호출 결과를 라벨 값으로 사용한다 */
    const key = label.toLowerCase() /* toLowerCase 호출 결과를 키 값으로 사용한다 */
    if (label && !unique.has(key)) unique.set(key, knownNames.get(key) ?? label) /* 라벨 조건에 따라 서비스 식별 처리를 나눈다 */
  } /* serviceNames의 처리 범위를 닫는다 */
  return [...unique.values()] /* 서비스 식별 처리 결과를 호출부에 반환한다 */
} /* serviceNames의 처리 범위를 닫는다 */

export function runningServiceNames(node: Pick<AwsInstance, 'id' | 'state'>, observations: readonly ServiceObservation[] = []) { /* 노드, 관측 목록을 받아 서비스 식별의 runningServiceNames 작업을 처리한다 */
  if (node.state !== 'running' && node.state !== 'registered') return [] /* 실행 중인 조건에 해당하면 여기서 결과를 반환한다 */
  return serviceNames(observations.filter(({ node_id, kind, state }) => node_id === node.id && kind === 'service' && state === 'healthy') /* serviceNames 호출 결과를 반환한다 */
    .map(({ name }) => name)) /* 서비스 식별에서 map을 호출한다 */
} /* runningServiceNames의 처리 범위를 닫는다 */

export function webNodesFirst<T extends Pick<AwsInstance, 'id'>>(nodes: readonly T[], services: ReadonlyMap<string, readonly string[]>) { /* 노드 목록, 서비스 목록을 받아 서비스 식별의 webNodesFirst 작업을 처리한다 */
  const web = (node: T) => Number(services.get(node.id)?.includes('NGINX') ?? false) /* Nginx 항목을 읽어 Web 값으로 사용한다 */
  return [...nodes].sort((first, second) => web(second) - web(first)) /* 서비스 식별 처리 결과를 호출부에 반환한다 */
} /* webNodesFirst의 처리 범위를 닫는다 */
