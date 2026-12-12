export type ServiceLogKind = 'web' | 'api' | 'db' | 'proxy'
export type ServiceLogLine = { id?: string | null; timestamp: string | null; message: string }
export type ServiceLogSource = { node: string; node_id?: string | null; stream: string; status: 'ok' | 'unavailable'; lines: ServiceLogLine[] }
export type LogSnapshot = { collected_at: string; sources: ServiceLogSource[] }
export type ServiceLogs = LogSnapshot & { stack_id: string; service: ServiceLogKind }
export type NodeLogStatus = 'observed' | 'preparing' | 'unavailable' | 'permission_denied' | 'not_monitored'
export type NodeLogs = LogSnapshot & {
  stack_id: string; node_id: string; availability_zone: string | null
  source: 'loki'; status: NodeLogStatus; reason: string | null
}
export type ServiceLogNode = { id: string; name?: string | null }
export type ServiceLogRow = ServiceLogLine & { key: string; position: number; node: string; stream: string }
export type ServiceLogHistory = { rows: ServiceLogRow[]; snapshotKeys: ReadonlySet<string> }

const nameKinds = new Map<string, ServiceLogKind>([['nginx', 'web'], ['fastapi', 'api'], ['postgresql', 'db'], ['haproxy', 'proxy']])
const historyLimit = 2400
const nodeLogStatuses: readonly NodeLogStatus[] = ['observed', 'preparing', 'unavailable', 'permission_denied', 'not_monitored']

export function nodeLogServices(confirmedNames: readonly string[]) {
  const kinds = new Set<ServiceLogKind>()
  for (const name of confirmedNames) {
    const kind = nameKinds.get(name.trim().toLowerCase())
    if (kind) kinds.add(kind)
  }
  return [...kinds]
}

export function sourcesForNode(sources: ServiceLogSource[], node?: ServiceLogNode) {
  if (!node) return sources
  return sources.filter((source) => source.node_id ? source.node_id === node.id
    : source.node === node.id || source.node === node.name)
}

export function mergeServiceLogHistory(history: ServiceLogHistory, sources: ServiceLogSource[]): ServiceLogHistory {
  const known = new Set(history.snapshotKeys)
  for (const row of history.rows) known.add(row.key)
  const snapshotKeys = new Set<string>()
  const occurrences = new Map<string, number>()
  const rows = [...history.rows]
  let position = rows.at(-1)?.position ?? 0
  for (const { node, node_id, stream, lines } of sources) {
    const source = node_id || node
    for (const line of lines) {
      let key: string
      if (line.id) {
        key = JSON.stringify([source, stream, 'id', line.id])
      } else {
        const signature = JSON.stringify([source, stream, line.timestamp, line.message])
        const occurrence = (occurrences.get(signature) ?? 0) + 1
        occurrences.set(signature, occurrence)
        key = JSON.stringify([signature, occurrence])
      }
      snapshotKeys.add(key)
      if (known.has(key)) continue
      known.add(key)
      rows.push({ ...line, key, position: ++position, node, stream })
    }
  }
  return { rows: rows.length === history.rows.length ? history.rows : rows.slice(-historyLimit), snapshotKeys }
}

const probePaths = new Set(['/healthz', '/nginx_status', '/api/v1/utils/health-check', '/api/v1/utils/db-readiness'])
const probeAccessLine = /^(?:\S+ \S+ \S+ \[[^\]\r\n]+\] |(?:INFO:\s+)?\S+ - )"(?:GET|HEAD) (\S+) HTTP\/\d+(?:\.\d+)?" 2\d{2}(?=\s|$)/

export function withoutSuccessfulHealthChecks(sources: ServiceLogSource[]): ServiceLogSource[] {
  return sources.map((source) => ({
    ...source,
    lines: source.lines.filter(({ message }) => {
      const match = probeAccessLine.exec(message)
      return !match || !probePaths.has(match[1].split('?')[0].replace(/\/$/, ''))
    }),
  }))
}

export function serviceLogExpiry(collectedAt: string) {
  return Date.parse(collectedAt) + 45_000
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isLine(value: unknown): value is ServiceLogLine {
  return isRecord(value) && (value.id == null || typeof value.id === 'string')
    && (value.timestamp === null || typeof value.timestamp === 'string') && typeof value.message === 'string'
}

function isSource(value: unknown, requireLineId = false): value is ServiceLogSource {
  return isRecord(value) && typeof value.node === 'string' && (value.node_id == null || typeof value.node_id === 'string') && typeof value.stream === 'string'
    && (value.status === 'ok' || value.status === 'unavailable') && Array.isArray(value.lines)
    && value.lines.every((line) => isLine(line) && (!requireLineId || typeof line.id === 'string' && line.id.length > 0))
}

export function parseServiceLogs(value: unknown, stackId: string, service: ServiceLogKind): ServiceLogs | undefined {
  if (!isRecord(value) || value.stack_id !== stackId || value.service !== service || typeof value.collected_at !== 'string'
    || !Number.isFinite(Date.parse(value.collected_at)) || !Array.isArray(value.sources) || !value.sources.every((source) => isSource(source))) return
  return { stack_id: stackId, service, collected_at: value.collected_at, sources: value.sources }
}

export function parseNodeLogs(value: unknown, stackId: string, nodeId: string, availabilityZone: string | null): NodeLogs | undefined {
  if (!isRecord(value) || value.source !== 'loki' || value.stack_id !== stackId || value.node_id !== nodeId
    || value.availability_zone !== availabilityZone || !nodeLogStatuses.includes(value.status as NodeLogStatus)
    || (value.reason !== null && typeof value.reason !== 'string')
    || typeof value.collected_at !== 'string' || !Number.isFinite(Date.parse(value.collected_at))
    || !Array.isArray(value.sources) || !value.sources.every((entry) =>
      isSource(entry, true) && entry.node_id === nodeId)) return
  return { stack_id: stackId, node_id: nodeId, availability_zone: availabilityZone, source: 'loki',
    status: value.status as NodeLogStatus, reason: value.reason, collected_at: value.collected_at, sources: value.sources }
}
