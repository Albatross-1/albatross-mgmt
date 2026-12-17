import type { DemoEnvironment } from './demo' /* demo에서 타입 정보만 가져온다 */
import type { MetricsSnapshot } from '../../observations/metricsData' /* metricsData에서 타입 정보만 가져온다 */

async function readDemoData<T>(url: string, signal: AbortSignal): Promise<T> { /* 시연 자료에서 모의 장애 데이터를 읽는다 */
  const response = await fetch(url, { signal, cache: 'no-store' }) /* 비동기 작업을 마친 뒤 응답을 받는다 */
  if (response.status === 404) throw new Error('이 노드의 데모 지표가 없습니다.') /* response.status 값이 비교 기준과 일치하는지 확인한다 */
  if (!response.ok) throw new Error('데모 데이터를 불러오지 못했습니다.') /* HTTP 응답이 성공 범위인지 확인한다 */
  return response.json() /* json 호출 결과를 반환한다 */
} /* readDemoData의 처리 범위를 닫는다 */

export function loadDemoEnvironment(signal: AbortSignal) { /* 시연 자료에서 모의 장애 실행 환경을 불러온다 */
  return readDemoData<DemoEnvironment>('/api/demo/environment', signal) /* 시연 자료 처리 결과를 호출부에 반환한다 */
} /* loadDemoEnvironment의 처리 범위를 닫는다 */

export async function loadDemoMetrics(nodeId: string, signal: AbortSignal) { /* 시연 자료에서 모의 장애 지표 목록을 불러온다 */
  const snapshot = await readDemoData<MetricsSnapshot>('/api/demo/metrics/' + encodeURIComponent(nodeId), signal) /* 비동기 작업을 마친 뒤 스냅샷을 받는다 */
  const legacyReceive = snapshot.series.find(({ id, unit }) => id === 'net_receive_kilobytes' && unit === 'KB/s') /* legacyReceive 조건을 만족하는 항목을 찾는다 */
  if (!legacyReceive || snapshot.series.some(({ id }) => id === 'overview.rx')) return snapshot /* legacyReceive 조건에 해당하면 여기서 결과를 반환한다 */

  const receive = { ...legacyReceive, id: 'overview.rx', unit: 'B/s', /* 시연 자료의 receive를 정한다 */
    latest: legacyReceive.latest === null ? null : legacyReceive.latest * 1000, /* 최근 항목에 대응하는 값을 지정한다 */
    points: legacyReceive.points.map(({ at, value }) => ({ at, value: value === null ? null : value * 1000 })), /* 측정값 목록 항목에 대응하는 값을 지정한다 */
  } /* loadDemoMetrics의 처리 범위를 닫는다 */
  if (snapshot.series.some(({ id }) => id === 'overview.tx')) { /* snapshot.series.some 값이 비교 기준과 일치하는지 확인한다 */
    return { ...snapshot, series: [...snapshot.series, receive] } /* 시연 자료 처리 결과를 호출부에 반환한다 */
  } /* loadDemoMetrics의 처리 범위를 닫는다 */
  // The existing development fixture only has RX samples. TX here is labelled as simulated.
  const points = receive.points.map(({ at, value }, index) => ({ /* 각 항목을 변환해 측정값 목록을 만든다 */
    at, value: value === null ? null : Math.round(value * (0.36 + (index % 8) * .043)), /* 시각을 관련 항목에 포함한다 */
  })) /* loadDemoMetrics의 처리 범위를 닫는다 */
  return { ...snapshot, demo_note: '네트워크 송신은 시연용 샘플입니다.', series: [ /* 시연 자료 처리 결과를 호출부에 반환한다 */
    ...snapshot.series, receive, /* 시연 자료에서 앞 단계의 결과에 snapshot.series, 처리를 이어 간다 */
    { id: 'overview.tx', name: '네트워크 송신', unit: 'B/s', labels: {}, latest: points.at(-1)?.value ?? null, points }, /* 표시 조건에 맞는 시연 자료 내용만 렌더링한다 */
  ] } /* loadDemoMetrics의 처리 범위를 닫는다 */
} /* loadDemoMetrics의 처리 범위를 닫는다 */
