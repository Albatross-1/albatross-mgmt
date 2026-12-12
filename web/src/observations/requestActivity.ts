const requestStatuses = ['observed', 'preparing', 'unavailable', 'permission_denied', 'not_monitored'] as const

type ActivityStatus = typeof requestStatuses[number]
type RequestActivityNode = {
  node_id: string
  availability_zone: string | null
  status: ActivityStatus
  total: number | null
  succeeded: number | null
  last_request_at: string | null
  last_status: number | null
  truncated: boolean
}
export type RequestActivitySnapshot = { collectedAt: number; nodes: Map<string, RequestActivityNode> }

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isCount(value: unknown): value is number | null {
  return value === null || (typeof value === 'number' && Number.isSafeInteger(value) && value >= 0)
}

function isNode(node: unknown): node is RequestActivityNode {
  return isRecord(node) && typeof node.node_id === 'string' && node.node_id.length > 0
    && (node.availability_zone === null || typeof node.availability_zone === 'string')
    && requestStatuses.includes(node.status as ActivityStatus)
    && isCount(node.total) && isCount(node.succeeded)
    && (node.total === null || node.succeeded === null || node.succeeded <= node.total)
    && (node.last_request_at === null || typeof node.last_request_at === 'string' && Number.isFinite(Date.parse(node.last_request_at)))
    && (node.last_status === null || isCount(node.last_status) && node.last_status >= 100 && node.last_status <= 599)
    && typeof node.truncated === 'boolean'
}

export function parseRequestActivity(value: unknown, stackId: string, vpcId: string): RequestActivitySnapshot | undefined {
  if (!isRecord(value) || value.stack_id !== stackId || value.vpc_id !== vpcId || value.window_seconds !== 300
    || typeof value.collected_at !== 'string' || !Array.isArray(value.nodes)) return
  const collectedAt = Date.parse(value.collected_at)
  if (!Number.isFinite(collectedAt)) return

  const nodes = new Map<string, RequestActivityNode>()
  for (const node of value.nodes) {
    if (!isNode(node) || nodes.has(node.node_id)) return
    nodes.set(node.node_id, node)
  }
  return { collectedAt, nodes }
}

export type NodeRequestActivity = { label: string; value: string; description: string; recentRequest?: string }

const requestMessages = {
  preparing: '수집 대기',
  unavailable: '조회 불가',
  permission_denied: '조회 권한 필요',
  not_monitored: '수집 대상 아님',
} satisfies Record<Exclude<ActivityStatus, 'observed'>, string>

export function nodeRequestActivity(snapshot: RequestActivitySnapshot | undefined, node: {
  id: string; role?: string | null; availability_zone?: string | null
}, recentNodes?: ReadonlySet<string>, failed = false): NodeRequestActivity | undefined {
  if (node.role !== 'web' && node.role !== 'api') return
  const label = node.role === 'web' ? '웹 페이지 조회' : '로그인·가입·항목 요청'
  if (failed) return { label, value: requestMessages.unavailable, description: `최근 5분 ${label} · 조회 불가` }
  const recorded = snapshot?.nodes.get(node.id)
  if (!recorded || recorded.availability_zone !== node.availability_zone) return
  const { status, total, succeeded, truncated } = recorded
  const suffix = truncated ? ' · 일부' : ''
  const value = status !== 'observed' ? requestMessages[status]
    : total === null || succeeded === null || (truncated && total === 0) ? '집계 확인 불가' + suffix
      : total === 0 ? '없음' : `${succeeded}/${total}건${suffix}`
  const detail = status === 'observed' && total !== null && total > 0 && succeeded !== null
    ? `성공 ${succeeded}건, 전체 ${total}건${truncated ? ', 일부 로그 집계' : ''}` : value
  return { label, value, description: `최근 5분 ${label} · ${detail}`,
    recentRequest: status === 'observed' && recentNodes?.has(node.id) ? recorded.last_request_at ?? undefined : undefined }
}

export function newlyObservedRequests(next: RequestActivitySnapshot, previous?: RequestActivitySnapshot) {
  const recent = new Set<string>()
  for (const [id, node] of next.nodes) {
    if (node.status !== 'observed' || !node.last_request_at) continue
    const requestAt = Date.parse(node.last_request_at)
    const previousAt = previous?.nodes.get(id)?.last_request_at
    if (previousAt && requestAt <= Date.parse(previousAt)) continue
    const age = next.collectedAt - requestAt
    if (age >= 0 && age <= 12_000) recent.add(id)
  }
  return recent
}
