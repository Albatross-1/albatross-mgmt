export type ServiceLogKind = 'web' | 'api' | 'db' | 'proxy'
export type ServiceLogLine = { id?: string | null; timestamp: string | null; message: string }
export type ServiceLogSource = { node: string; node_id?: string | null; stream: string; status: 'ok' | 'unavailable'; lines: ServiceLogLine[] }
export type ServiceLogs = { stack_id: string; service: ServiceLogKind; collected_at: string; sources: ServiceLogSource[] }
export type ServiceLogNode = { id: string; name?: string | null }
export type ServiceLogRow = ServiceLogLine & { key: string; position: number; node: string; stream: string }
export type ServiceLogHistory = { rows: ServiceLogRow[]; snapshotKeys: ReadonlySet<string> }

const roleKinds = new Map<string, ServiceLogKind>([['web', 'web'], ['api', 'api'], ['db', 'db'], ['db_restore', 'db'],
  ['proxy', 'proxy'], ['haproxy', 'proxy']])
const nameKinds = new Map<string, ServiceLogKind>([['nginx', 'web'], ['fastapi', 'api'], ['postgresql', 'db'], ['haproxy', 'proxy']])
const historyLimit = 2400

export function nodeLogServices(role: string | null | undefined, observedNames: readonly string[]) {
  const declared = roleKinds.get(role?.toLowerCase() ?? '')
  const kinds = new Set<ServiceLogKind>()
  if (declared) kinds.add(declared)
  for (const name of observedNames) {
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
      const signature = JSON.stringify(line.id ? [source, stream, 'id', line.id] : [source, stream, line.timestamp, line.message])
      const occurrence = line.id ? 0 : (occurrences.get(signature) ?? 0) + 1
      occurrences.set(signature, occurrence)
      const key = JSON.stringify([signature, occurrence])
      snapshotKeys.add(key)
      if (known.has(key)) continue
      known.add(key)
      rows.push({ ...line, key, position: ++position, node, stream })
    }
  }
  return { rows: rows.slice(-historyLimit), snapshotKeys }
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

function isSource(value: unknown): value is ServiceLogSource {
  return isRecord(value) && typeof value.node === 'string' && (value.node_id == null || typeof value.node_id === 'string') && typeof value.stream === 'string'
    && (value.status === 'ok' || value.status === 'unavailable') && Array.isArray(value.lines) && value.lines.every(isLine)
}

export function parseServiceLogs(value: unknown, stackId: string, service: ServiceLogKind): ServiceLogs | undefined {
  if (!isRecord(value) || value.stack_id !== stackId || value.service !== service || typeof value.collected_at !== 'string'
    || !Number.isFinite(Date.parse(value.collected_at)) || !Array.isArray(value.sources) || !value.sources.every(isSource)) return
  return { stack_id: stackId, service, collected_at: value.collected_at, sources: value.sources }
}
