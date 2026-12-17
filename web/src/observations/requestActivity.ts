const requestStatuses = ['observed', 'preparing', 'unavailable', 'permission_denied', 'not_monitored'] as const /* 사용자 요청의 requestStatuses을 정한다 */

type ActivityStatus = typeof requestStatuses[number] /* 사용자 요청에서 사용할 ActivityStatus 타입을 정의한다 */
type RequestActivityNode = { /* 사용자 요청에서 사용할 RequestActivityNode 타입을 정의한다 */
  node_id: string /* 노드 ID 항목에 대응하는 값을 지정한다 */
  availability_zone: string | null /* 가용 영역 항목에 대응하는 값을 지정한다 */
  status: ActivityStatus /* 상태 항목에 대응하는 값을 지정한다 */
  total: number | null /* 합계 항목에 대응하는 값을 지정한다 */
  succeeded: number | null /* succeeded 항목에 대응하는 값을 지정한다 */
  last_request_at: string | null /* 마지막 요청 시각 항목에 대응하는 값을 지정한다 */
  last_status: number | null /* 마지막 상태 항목에 대응하는 값을 지정한다 */
  truncated: boolean /* truncated 항목에 대응하는 값을 지정한다 */
} /* RequestActivityNode의 처리 범위를 닫는다 */
export type RequestActivitySnapshot = { collectedAt: number; nodes: Map<string, RequestActivityNode> } /* 사용자 요청에서 사용할 RequestActivitySnapshot 타입을 정의한다 */

function isRecord(value: unknown): value is Record<string, unknown> { /* 사용자 요청에서 record 조건을 확인한다 */
  return typeof value === 'object' && value !== null && !Array.isArray(value) /* 사용자 요청의 조건 충족 여부를 반환한다 */
} /* isRecord의 처리 범위를 닫는다 */

function isCount(value: unknown): value is number | null { /* 사용자 요청에서 count 조건을 확인한다 */
  return value === null || (typeof value === 'number' && Number.isSafeInteger(value) && value >= 0) /* 사용자 요청의 조건 충족 여부를 반환한다 */
} /* isCount의 처리 범위를 닫는다 */

function isNode(node: unknown): node is RequestActivityNode { /* 사용자 요청에서 node 조건을 확인한다 */
  return isRecord(node) && typeof node.node_id === 'string' && node.node_id.length > 0 /* isRecord 호출 결과를 반환한다 */
    && (node.availability_zone === null || typeof node.availability_zone === 'string') /* node.availability_zone 값이 있는지 확인한다 */
    && requestStatuses.includes(node.status as ActivityStatus) /* requestStatuses.includes 조건도 함께 만족해야 한다 */
    && isCount(node.total) && isCount(node.succeeded) /* isCount 조건도 함께 만족해야 한다 */
    && (node.total === null || node.succeeded === null || node.succeeded <= node.total) /* node.total 값이 있는지 확인한다 */
    && (node.last_request_at === null || typeof node.last_request_at === 'string' && Number.isFinite(Date.parse(node.last_request_at))) /* node.last_request_at 값이 있는지 확인한다 */
    && (node.last_status === null || isCount(node.last_status) && node.last_status >= 100 && node.last_status <= 599) /* node.last_status 값이 있는지 확인한다 */
    && typeof node.truncated === 'boolean' /* typeof 조건도 함께 만족해야 한다 */
} /* isNode의 처리 범위를 닫는다 */

export function parseRequestActivity(value: unknown, stackId: string, vpcId: string): RequestActivitySnapshot | undefined { /* 사용자 요청에서 request_activity를 해석한다 */
  if (!isRecord(value) || value.stack_id !== stackId || value.vpc_id !== vpcId || value.window_seconds !== 300 /* 사용자 요청의 VPC 식별자 조건을 검사한다 */
    || typeof value.collected_at !== 'string' || !Array.isArray(value.nodes)) return /* 앞 조건이 거짓이면 이 조건도 검사한다 */
  const collectedAt = Date.parse(value.collected_at) /* parse 호출 결과를 수집 시각 값으로 사용한다 */
  if (!Number.isFinite(collectedAt)) return /* Number.isFinite 조건이 성립하지 않는 경우를 처리한다 */

  const nodes = new Map<string, RequestActivityNode>() /* 노드 목록 항목을 키별로 관리한다 */
  for (const node of value.nodes) { /* 사용자 요청에서 노드를 하나씩 처리한다 */
    if (!isNode(node) || nodes.has(node.node_id)) return /* isNode 조건이 성립하지 않는 경우를 처리한다 */
    nodes.set(node.node_id, node) /* 노드 목록을 저장한다 */
  } /* parseRequestActivity의 처리 범위를 닫는다 */
  return { collectedAt, nodes } /* 사용자 요청 처리 결과를 호출부에 반환한다 */
} /* parseRequestActivity의 처리 범위를 닫는다 */

export type NodeRequestActivity = { label: string; value: string; description: string; recentRequest?: string } /* 사용자 요청에서 사용할 NodeRequestActivity 타입을 정의한다 */

const requestMessages = { /* 사용자 요청의 requestMessages을 정한다 */
  preparing: '수집 대기', /* preparing 값에 표시할 문구를 연결한다 */
  unavailable: '조회 불가', /* unavailable 값에 표시할 문구를 연결한다 */
  permission_denied: '조회 권한 필요', /* permission_denied 값에 표시할 문구를 연결한다 */
  not_monitored: '수집 대상 아님', /* not_monitored 값에 표시할 문구를 연결한다 */
} satisfies Record<Exclude<ActivityStatus, 'observed'>, string> /* 사용자 요청의 처리 단계를 마친다 */

export function nodeRequestActivity(snapshot: RequestActivitySnapshot | undefined, node: { /* 스냅샷, 노드를 받아 사용자 요청의 nodeRequestActivity 작업을 처리한다 */
  id: string; role?: string | null; availability_zone?: string | null /* ID 항목에 대응하는 값을 지정한다 */
}, recentNodes?: ReadonlySet<string>, failed = false): NodeRequestActivity | undefined { /* nodeRequestActivity의 처리 단계를 마친다 */
  if (node.role !== 'web' && node.role !== 'api') return /* node.role 값이 비교 기준과 일치하는지 확인한다 */
  const label = node.role === 'web' ? '웹 페이지 조회' : '로그인·가입·항목 요청' /* 라벨 값을 결정할 조건을 비교한다 */
  if (failed) return { label, value: requestMessages.unavailable, description: `최근 5분 ${label} · 조회 불가` } /* 실패 조건에 해당하면 여기서 결과를 반환한다 */
  const recorded = snapshot?.nodes.get(node.id) /* 사용자 요청의 recorded를 정한다 */
  if (!recorded || recorded.availability_zone !== node.availability_zone) return /* recorded 값이 비교 기준과 일치하는지 확인한다 */
  const { status, total, succeeded, truncated } = recorded /* 사용자 요청의 상태를 정한다 */
  const suffix = truncated ? ' · 일부' : '' /* 조건에 맞춰 접미사를 선택한다 */
  const value = status !== 'observed' ? requestMessages[status] /* 값 값을 결정할 조건을 비교한다 */
    : total === null || succeeded === null || (truncated && total === 0) ? '집계 확인 불가' + suffix /* 사용자 요청 조건이 거짓일 때 사용할 값을 정한다 */
      : total === 0 ? '없음' : `${succeeded}/${total}건${suffix}` /* 사용자 요청 조건이 거짓일 때 사용할 값을 정한다 */
  const detail = status === 'observed' && total !== null && total > 0 && succeeded !== null /* 상세 정보 값을 결정할 조건을 비교한다 */
    ? `성공 ${succeeded}건, 전체 ${total}건${truncated ? ', 일부 로그 집계' : ''}` : value /* 사용자 요청 조건이 참일 때 사용할 값을 정한다 */
  return { label, value, description: `최근 5분 ${label} · ${detail}`, /* 사용자 요청 처리 결과를 호출부에 반환한다 */
    recentRequest: status === 'observed' && recentNodes?.has(node.id) ? recorded.last_request_at ?? undefined : undefined } /* recentRequest 항목에 대응하는 값을 지정한다 */
} /* nodeRequestActivity의 처리 범위를 닫는다 */

export function newlyObservedRequests(next: RequestActivitySnapshot, previous?: RequestActivitySnapshot) { /* 다음, 이전을 받아 사용자 요청의 newlyObservedRequests 작업을 처리한다 */
  const recent = new Set<string>() /* recent 항목의 중복을 없앤다 */
  for (const [id, node] of next.nodes) { /* 사용자 요청에서 [id, node]를 하나씩 처리한다 */
    if (node.status !== 'observed' || !node.last_request_at) continue /* node.status 값이 비교 기준과 일치하는지 확인한다 */
    const requestAt = Date.parse(node.last_request_at) /* parse 호출 결과를 요청 시각 값으로 사용한다 */
    const previousAt = previous?.nodes.get(id)?.last_request_at /* 사용자 요청의 이전 시각을 정한다 */
    if (previousAt && requestAt <= Date.parse(previousAt)) continue /* 이전 시각 조건에 따라 사용자 요청 처리를 나눈다 */
    const age = next.collectedAt - requestAt /* 사용자 요청의 age를 정한다 */
    if (age >= 0 && age <= 12_000) recent.add(id) /* age 조건에 따라 사용자 요청 처리를 나눈다 */
  } /* newlyObservedRequests의 처리 범위를 닫는다 */
  return recent /* recent을 호출부에 반환한다 */
} /* newlyObservedRequests의 처리 범위를 닫는다 */
