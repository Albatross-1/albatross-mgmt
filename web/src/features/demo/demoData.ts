import type { DemoEnvironment } from './demo'
import type { MetricsSnapshot } from '../../observations/metricsData'

async function readDemoData<T>(url: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(url, { signal, cache: 'no-store' })
  if (response.status === 404) throw new Error('이 노드의 데모 지표가 없습니다.')
  if (!response.ok) throw new Error('데모 데이터를 불러오지 못했습니다.')
  return response.json()
}

export function loadDemoEnvironment(signal: AbortSignal) {
  return readDemoData<DemoEnvironment>('/api/demo/environment', signal)
}

export async function loadDemoMetrics(nodeId: string, signal: AbortSignal) {
  const snapshot = await readDemoData<MetricsSnapshot>('/api/demo/metrics/' + encodeURIComponent(nodeId), signal)
  const legacyReceive = snapshot.series.find(({ id, unit }) => id === 'net_receive_kilobytes' && unit === 'KB/s')
  if (!legacyReceive || snapshot.series.some(({ id }) => id === 'overview.rx')) return snapshot

  const receive = { ...legacyReceive, id: 'overview.rx', unit: 'B/s',
    latest: legacyReceive.latest === null ? null : legacyReceive.latest * 1000,
    points: legacyReceive.points.map(({ at, value }) => ({ at, value: value === null ? null : value * 1000 })),
  }
  if (snapshot.series.some(({ id }) => id === 'overview.tx')) {
    return { ...snapshot, series: [...snapshot.series, receive] }
  }
  // The existing development fixture only has RX samples. TX here is labelled as simulated.
  const points = receive.points.map(({ at, value }, index) => ({
    at, value: value === null ? null : Math.round(value * (0.36 + (index % 8) * .043)),
  }))
  return { ...snapshot, demo_note: '네트워크 송신은 시연용 샘플입니다.', series: [
    ...snapshot.series, receive,
    { id: 'overview.tx', name: '네트워크 송신', unit: 'B/s', labels: {}, latest: points.at(-1)?.value ?? null, points },
  ] }
}
