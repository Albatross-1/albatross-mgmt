import { scopedApi } from './stackScope'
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

export type MetricsSnapshot = {
  source: 'prometheus' | 'demo'
  collected_at: string
  series: MetricSeries[]
  limited: boolean
  network_capacity_bytes_per_second?: number | null
  demo_note?: string
}

export type MetricsLoader = (nodeId: string, signal: AbortSignal) => Promise<MetricsSnapshot>

export async function fetchNodeMetrics(nodeId: string, signal: AbortSignal): Promise<MetricsSnapshot> {
  const response = await fetch(scopedApi(`/api/metrics/nodes/${encodeURIComponent(nodeId)}`), { signal, cache: 'no-store' })
  const payload = await response.json().catch(() => null)
  if (!response.ok) {
    const message = payload?.detail?.message
    throw new Error(typeof message === 'string' ? message : '관리 API에서 지표를 가져오지 못했습니다.')
  }
  if (payload?.source !== 'prometheus' || !Array.isArray(payload.series)) {
    throw new Error('관리 API의 지표 응답 형식을 확인하세요.')
  }
  return payload
}
