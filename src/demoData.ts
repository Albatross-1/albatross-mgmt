import type { DemoEnvironment } from './demo'
import type { MetricsSnapshot } from './metricsData'

async function readDemoData<T>(url: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(url, { signal, cache: 'no-store' })
  if (response.status === 404) throw new Error('이 노드의 데모 지표가 없습니다.')
  if (!response.ok) throw new Error('데모 데이터를 불러오지 못했습니다.')
  return response.json()
}

export function loadDemoEnvironment(signal: AbortSignal) {
  return readDemoData<DemoEnvironment>('/api/demo/environment', signal)
}

export function loadDemoMetrics(nodeId: string, signal: AbortSignal) {
  return readDemoData<MetricsSnapshot>('/api/demo/metrics/' + encodeURIComponent(nodeId), signal)
}
