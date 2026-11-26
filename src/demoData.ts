import environmentUrl from '../fixtures/environment.json?url'
import metricsUrl from '../fixtures/metrics.json?url'
import type { DemoEnvironment } from './demo'
import type { MetricsSnapshot } from './metricsData'

async function readFixture<T>(url: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(url, { signal })
  if (!response.ok) throw new Error('데모 데이터를 불러오지 못했습니다.')
  return response.json()
}

export function loadDemoEnvironment(signal: AbortSignal) {
  return readFixture<DemoEnvironment>(environmentUrl, signal)
}

export async function loadDemoMetrics(nodeId: string, signal: AbortSignal) {
  const data = await readFixture<Record<string, MetricsSnapshot>>(metricsUrl, signal)
  if (!Object.hasOwn(data, nodeId)) throw new Error('이 노드의 데모 지표가 없습니다.')
  return data[nodeId]
}
