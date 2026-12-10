import { scopedApi } from '../stackScope'
import { parseNodeMonitoring } from '../monitoringStatus'
import type { NodeMonitoring } from '../monitoringStatus'
export type MetricPoint = { at: number; value: number | null }

export type MetricSeries = {
  id: string
  name: string
  unit: string | null
  labels: Record<string, string>
  latest: number | null
  points: MetricPoint[]
  panel?: 'trend' | 'usage' | 'samples' | null
}
export type ProcessMetric = Pick<MetricSeries, 'id' | 'name' | 'unit' | 'latest'>

export type MetricsSnapshot = {
  source: 'prometheus' | 'demo'
  collected_at: string
  series: MetricSeries[]
  limited: boolean
  network_capacity_bytes_per_second?: number | null
  demo_note?: string
  monitoring?: NodeMonitoring
  process_series?: ProcessMetric[]
}

export type MetricsLoader = (nodeId: string, signal: AbortSignal) => Promise<MetricsSnapshot>

export async function fetchNodeOverview(nodeId: string, signal: AbortSignal, stackId?: string): Promise<MetricsSnapshot> {
  const path = scopedApi(`/api/metrics/nodes/${encodeURIComponent(nodeId)}${stackId ? '?view=overview' : ''}`, stackId)
  const stack = new URL(path, window.location.origin).searchParams.get('stack_id')
  const response = await fetch(path, { signal, cache: 'no-store' })
  const payload = await response.json().catch(() => null)
  if (!response.ok) {
    const message = payload?.detail?.message
    throw new Error(typeof message === 'string' ? message : '관리 API에서 지표를 가져오지 못했습니다.')
  }
  if (payload?.source !== 'prometheus' || !Array.isArray(payload.series)) {
    throw new Error('관리 API의 지표 응답 형식을 확인하세요.')
  }
  if (stack && payload.stack_id != null && payload.stack_id !== stack) {
    throw new Error('선택한 환경의 지표 응답과 일치하지 않습니다.')
  }
  const monitoring = parseNodeMonitoring(payload.monitoring)
  if (payload.monitoring != null && !monitoring) throw new Error('지표 수집 상태 응답을 확인하세요.')
  const process_series = Array.isArray(payload.process_series) ? payload.process_series.filter((entry: unknown): entry is ProcessMetric => {
    if (!entry || typeof entry !== 'object') return false
    const { id, name, unit, latest } = entry as Partial<ProcessMetric>
    return typeof id === 'string' && typeof name === 'string' && (unit === null || typeof unit === 'string')
      && (latest === null || typeof latest === 'number' && Number.isFinite(latest))
  }) : undefined
  return { ...payload, monitoring, process_series }
}
