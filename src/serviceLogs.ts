export type ServiceLogKind = 'web' | 'api' | 'db' | 'proxy'
export type ServiceLogLine = { timestamp: string | null; message: string }
export type ServiceLogSource = { node: string; stream: string; status: 'ok' | 'unavailable'; lines: ServiceLogLine[] }
export type ServiceLogs = { stack_id: string; service: ServiceLogKind; collected_at: string; sources: ServiceLogSource[] }

export function serviceLogExpiry(collectedAt: string) {
  return Date.parse(collectedAt) + 45_000
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isLine(value: unknown): value is ServiceLogLine {
  return isRecord(value) && (value.timestamp === null || typeof value.timestamp === 'string') && typeof value.message === 'string'
}

function isSource(value: unknown): value is ServiceLogSource {
  return isRecord(value) && typeof value.node === 'string' && typeof value.stream === 'string'
    && (value.status === 'ok' || value.status === 'unavailable') && Array.isArray(value.lines) && value.lines.every(isLine)
}

export function parseServiceLogs(value: unknown, stackId: string, service: ServiceLogKind): ServiceLogs | undefined {
  if (!isRecord(value) || value.stack_id !== stackId || value.service !== service || typeof value.collected_at !== 'string'
    || !Number.isFinite(Date.parse(value.collected_at)) || !Array.isArray(value.sources) || !value.sources.every(isSource)) return
  return { stack_id: stackId, service, collected_at: value.collected_at, sources: value.sources }
}
