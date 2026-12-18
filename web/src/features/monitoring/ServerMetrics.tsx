import { lazy, Suspense, useEffect, useState } from 'react' /* 서버 지표에 필요한 React 기능을 불러온다 */
import type { MetricsLoader, MetricsSnapshot, ProcessMetric } from '../../observations/metricsData' /* metricsData에서 타입 정보만 가져온다 */
import { formatMetric } from './metricFormat' /* 서버 지표에 필요한 metricFormat 모듈을 불러온다 */
import { startPolling } from '../../observations/polling' /* 서버 지표에 필요한 polling 모듈을 불러온다 */
import { ResourceMark } from '../../components/visuals' /* 서버 지표에 필요한 visuals 모듈을 불러온다 */
import { IntervalBadge } from './IntervalBadge'
import type { MonitoringIntervals } from './monitoringIntervals'
import { monitoringStatus } from './monitoringStatus' /* 서버 지표에 필요한 monitoringStatus 모듈을 불러온다 */
import type { ResourceStatus } from '../../components/visuals' /* visuals에서 타입 정보만 가져온다 */

const loadChart = () => import('./ServerMetricsChart') /* 서버 지표에서 사용할 loadChart 함수를 정의한다 */
const ServerMetricsChart = lazy(loadChart) /* lazy 호출 결과를 서버 지표 목록 그래프 값으로 사용한다 */

function MetricsLoading() { /* 서버 지표의 MetricsLoading을 화면에 구성한다 */
  return <p className="console-inline-empty" role="status"><ResourceMark status={{ label: '불러오는 중', tone: 'blue' }} />서버 지표를 불러오는 중</p> /* ‘서버 지표를 불러오는 중’ 문단을 표시한다 */
} /* MetricsLoading의 처리 범위를 닫는다 */

function MetricsStatus({ status, detail }: { status: ResourceStatus; detail?: string }) { /* 서버 지표의 MetricsStatus을 화면에 구성한다 */
  return <p className="console-inline-empty" role="status" title={detail}>{/* 서버 지표 문단을 배치한다 */}
    <span aria-hidden="true"><ResourceMark status={status} /></span>{status.label}{/* 서버 지표의 장식 요소를 화면 읽기 순서에서 뺀다 */}
  </p> /* 서버 지표 문단을 닫는다 */
} /* MetricsStatus의 처리 범위를 닫는다 */

function formatProcessMetric({ latest, unit }: ProcessMetric) { /* 서버 지표에서 프로세스 지표를 표시 형식에 맞춘다 */
  return latest !== null && unit === 'bytes' /* 서버 지표의 조건 충족 여부를 반환한다 */
    ? formatMetric(Number((latest / 2 ** 20).toFixed(2)), 'MiB') : formatMetric(latest, unit) /* 서버 지표 조건이 참일 때 사용할 값을 정한다 */
} /* formatProcessMetric의 처리 범위를 닫는다 */

export function ServerMetrics({ nodeId, load, refreshMs, paused, availabilityZone, monitoringNode, collectorStatus, intervals }: {
  intervals?: MonitoringIntervals /* 서버 지표의 ServerMetrics을 화면에 구성한다 */
  collectorStatus?: ResourceStatus /* 선택한 서버에서 실제로 확인한 수집기 상태만 받는다 */
  nodeId: string; load: MetricsLoader; refreshMs?: number; paused?: boolean; availabilityZone?: string | null; monitoringNode?: boolean /* 노드 ID 항목에 대응하는 값을 지정한다 */
}) { /* ServerMetrics의 처리 단계를 마친다 */
  const [result, setResult] = useState<{ snapshot?: MetricsSnapshot; error?: string }>({}) /* 결과를 화면 상태로 두고 갱신 함수를 받는다 */
  useEffect(() => { /* 서버 지표 상태와 외부 동작을 동기화한다 */
    if (paused) return /* paused 조건에 따라 서버 지표 처리를 나눈다 */
    if (!monitoringNode) void loadChart().catch(() => {}) /* 모니터링 노드 조건이 성립하지 않는 경우를 처리한다 */
    return startPolling(async (signal) => { /* startPolling 호출 결과를 반환한다 */
      try { /* 서버 지표 작업 중 발생할 예외를 이 범위에서 처리한다 */
        const snapshot = await load(nodeId, AbortSignal.any([signal, AbortSignal.timeout(15_000)])) /* 비동기 작업을 마친 뒤 스냅샷을 받는다 */
        if (availabilityZone && snapshot.monitoring && snapshot.monitoring.availability_zone !== availabilityZone) { /* 가용 영역 값이 비교 기준과 일치하는지 확인한다 */
          throw new Error('선택한 서버와 응답의 가용 영역이 일치하지 않습니다.') /* 서버 지표 오류를 호출한 곳에 전달한다 */
        } /* ServerMetrics의 처리 범위를 닫는다 */
        if (!signal.aborted) setResult({ snapshot }) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } catch (error) { /* 서버 지표에서 처리 중 발생한 오류를 받아 처리한다 */
        if (!signal.aborted) setResult((current) => ({ ...current, error: error instanceof Error ? error.message : '지표를 불러오지 못했습니다.' })) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } /* ServerMetrics의 처리 범위를 닫는다 */
      return refreshMs || undefined /* 서버 지표 처리 결과를 호출부에 반환한다 */
    }).stop /* ServerMetrics의 처리 단계를 마친다 */
  }, [availabilityZone, load, monitoringNode, nodeId, paused, refreshMs]) /* 서버 지표에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  const snapshot = result.snapshot /* 서버 지표의 스냅샷을 정한다 */
  const state = snapshot?.monitoring?.status /* 서버 지표의 상태를 정한다 */
  const regionFailure = availabilityZone && result.error /* 리전 실패 값을 결정할 조건을 비교한다 */
  const chartAvailable = snapshot && (!state || state === 'observed') && !regionFailure /* 그래프 가용 값을 결정할 조건을 비교한다 */
  const processMetrics = monitoringNode && !paused && !regionFailure ? snapshot?.process_series ?? [] : [] /* 프로세스 지표 목록 값을 결정할 조건을 비교한다 */
  const hostStatus = state === 'not_monitored' && snapshot?.monitoring?.reason === 'no_host_exporter' /* 호스트 상태 값을 결정할 조건을 비교한다 */
    ? { ...monitoringStatus.not_monitored, label: '호스트 지표 수집 대상 아님' } : state && monitoringStatus[state] /* 서버 지표 조건이 참일 때 사용할 값을 정한다 */
  return <section className="console-node-metrics" aria-label="선택한 서버 지표">{/* 서버 지표 구역을 배치한다 */}
    <header className="inspector-metric-heading">{/* 지표 제목과 수집기 상태를 한 줄에 배치한다 */}
      <h3>{monitoringNode ? '호스트 지표' : '서버 지표'}<IntervalBadge kind="metrics" intervals={intervals} />{availabilityZone && <code className="console-metric-zone">{availabilityZone}</code>}</h3>{/* 지표가 수집된 가용 영역을 표시한다 */}
      {collectorStatus && <span className="inspector-collector">지표 수집기<ResourceMark status={collectorStatus} /></span>}{/* 차트에 값이 남아 있어도 실제 응답 상태를 표시한다 */}
    </header>{/* 차트가 로드되기 전에도 수집기 상태를 확인할 수 있다 */}
    {paused ? <p className="console-inline-empty">수집된 지표 없음</p> /* 표시 조건에 맞는 서버 지표 내용만 렌더링한다 */
      : regionFailure ? <MetricsStatus status={monitoringStatus.unavailable} detail={result.error} /> /* 서버 지표 조건이 거짓일 때 사용할 값을 정한다 */
      : chartAvailable ? <Suspense fallback={<MetricsLoading />}>{/* 서버 지표 조건이 거짓일 때 사용할 값을 정한다 */}
      <ServerMetricsChart snapshot={snapshot} onReloadIssue={result.error} />{/* 서버 지표에서 ServerMetricsChart을 렌더링한다 */}
    </Suspense> /* 서버 지표 Suspense를 닫는다 */
      : hostStatus ? <MetricsStatus status={hostStatus} /> /* 서버 지표 조건이 거짓일 때 사용할 값을 정한다 */
      : result.error ? <p className="console-inline-empty" role="alert">{result.error}</p> /* 서버 지표 조건이 거짓일 때 사용할 값을 정한다 */
      : <MetricsLoading />}{/* 서버 지표 조건이 거짓일 때 사용할 값을 정한다 */}
    {processMetrics.length > 0 && <section className="console-process-metrics" aria-label="모니터링 프로세스 지표">{/* 표시 조건에 맞는 서버 지표 내용만 렌더링한다 */}
      <h4>모니터링 프로세스 지표 <small className="subtle">Prometheus</small></h4>{/* ‘모니터링 프로세스 지표’ 세부 제목을 표시한다 */}
      <dl className="console-resource-facts">{processMetrics.map((metric) => /* 서버 지표 설명 목록을 배치한다 */
        <div key={metric.id}><dt>{metric.name}</dt><dd className="mono">{formatProcessMetric(metric)}</dd></div>)}</dl>{/* 서버 지표 영역을 배치한다 */}
    </section>}{/* 서버 지표 구역을 닫는다 */}
  </section> /* 서버 지표 구역을 닫는다 */
} /* ServerMetrics의 처리 범위를 닫는다 */
