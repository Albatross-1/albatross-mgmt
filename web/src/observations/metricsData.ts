import { requestJson } from '../api/client.ts' /* 지표 조회에 필요한 client.ts 모듈을 불러온다 */
import { scopedApi } from '../features/stacks/stackScope' /* 지표 조회에 필요한 stackScope 모듈을 불러온다 */
import { parseNodeMonitoring } from '../features/monitoring/monitoringStatus' /* 지표 조회에 필요한 monitoringStatus 모듈을 불러온다 */
import type { NodeMonitoring } from '../features/monitoring/monitoringStatus' /* monitoringStatus에서 타입 정보만 가져온다 */
export type MetricPoint = { at: number; value: number | null } /* 지표 조회에서 사용할 MetricPoint 타입을 정의한다 */

export type MetricSeries = { /* 지표 조회에서 사용할 MetricSeries 타입을 정의한다 */
  id: string /* ID 항목에 대응하는 값을 지정한다 */
  name: string /* 이름 항목에 대응하는 값을 지정한다 */
  unit: string | null /* unit 항목에 대응하는 값을 지정한다 */
  labels: Record<string, string> /* 라벨 목록 항목에 대응하는 값을 지정한다 */
  latest: number | null /* 최근 항목에 대응하는 값을 지정한다 */
  points: MetricPoint[] /* 측정값 목록 항목에 대응하는 값을 지정한다 */
  panel?: 'trend' | 'usage' | 'samples' | null /* 패널 항목에 대응하는 값을 지정한다 */
} /* MetricSeries의 처리 범위를 닫는다 */
export type ProcessMetric = Pick<MetricSeries, 'id' | 'name' | 'unit' | 'latest'> /* 지표 조회에서 사용할 ProcessMetric 타입을 정의한다 */

export type MetricsSnapshot = { /* 지표 조회에서 사용할 MetricsSnapshot 타입을 정의한다 */
  source: 'prometheus' | 'demo' /* 원본 항목에 대응하는 값을 지정한다 */
  collected_at: string /* 수집 시각 항목에 대응하는 값을 지정한다 */
  series: MetricSeries[] /* series 항목에 대응하는 값을 지정한다 */
  limited: boolean /* limited 항목에 대응하는 값을 지정한다 */
  network_capacity_bytes_per_second?: number | null /* network_capacity_bytes_per_second 항목에 대응하는 값을 지정한다 */
  demo_note?: string /* demo_note 항목에 대응하는 값을 지정한다 */
  monitoring?: NodeMonitoring /* 모니터링 항목에 대응하는 값을 지정한다 */
  process_series?: ProcessMetric[] /* process_series 항목에 대응하는 값을 지정한다 */
} /* MetricsSnapshot의 처리 범위를 닫는다 */

export type MetricsLoader = (nodeId: string, signal: AbortSignal) => Promise<MetricsSnapshot> /* 지표 조회에서 사용할 MetricsLoader 타입을 정의한다 */

export async function fetchNodeOverview(nodeId: string, signal: AbortSignal, stackId?: string): Promise<MetricsSnapshot> { /* 지표 조회에서 node_overview를 조회한다 */
  const path = scopedApi(`/api/metrics/nodes/${encodeURIComponent(nodeId)}${stackId ? '?view=overview' : ''}`, stackId) /* 조건에 맞춰 경로를 선택한다 */
  const stack = new URL(path, window.location.origin).searchParams.get('stack_id') /* 스택 ID 항목을 읽어 스택 값으로 사용한다 */
  const payload = await requestJson<MetricsSnapshot & { stack_id?: string }>(path, /* 비동기 작업을 마친 뒤 전송 데이터를 받는다 */
    '관리 API에서 지표를 가져오지 못했습니다.', { signal }) /* ‘관리’ 문구를 지표 조회에 포함한다 */
  if (payload?.source !== 'prometheus' || !Array.isArray(payload.series)) { /* 전송 데이터 값이 비교 기준과 일치하는지 확인한다 */
    throw new Error('관리 API의 지표 응답 형식을 확인하세요.') /* 지표 조회 오류를 호출한 곳에 전달한다 */
  } /* fetchNodeOverview의 처리 범위를 닫는다 */
  if (stack && payload.stack_id != null && payload.stack_id !== stack) { /* 지표 조회의 스택 식별자 조건을 검사한다 */
    throw new Error('선택한 환경의 지표 응답과 일치하지 않습니다.') /* 지표 조회 오류를 호출한 곳에 전달한다 */
  } /* fetchNodeOverview의 처리 범위를 닫는다 */
  const monitoring = parseNodeMonitoring(payload.monitoring) /* parseNodeMonitoring 호출 결과를 모니터링 값으로 사용한다 */
  if (payload.monitoring != null && !monitoring) throw new Error('지표 수집 상태 응답을 확인하세요.') /* payload.monitoring 값이 비교 기준과 일치하는지 확인한다 */
  const process_series = Array.isArray(payload.process_series) ? payload.process_series.filter((entry: unknown): entry is ProcessMetric => { /* process_series 조건에 맞는 항목만 남긴다 */
    if (!entry || typeof entry !== 'object') return false /* 항목 조건에 해당하면 여기서 결과를 반환한다 */
    const { id, name, unit, latest } = entry as Partial<ProcessMetric> /* 지표 조회의 ID를 정한다 */
    return typeof id === 'string' && typeof name === 'string' && (unit === null || typeof unit === 'string') /* 지표 조회의 조건 충족 여부를 반환한다 */
      && (latest === null || typeof latest === 'number' && Number.isFinite(latest)) /* 최근 값이 있는지 확인한다 */
  }) : undefined /* fetchNodeOverview의 처리 단계를 마친다 */
  return { ...payload, monitoring, process_series } /* 지표 조회 처리 결과를 호출부에 반환한다 */
} /* fetchNodeOverview의 처리 범위를 닫는다 */
