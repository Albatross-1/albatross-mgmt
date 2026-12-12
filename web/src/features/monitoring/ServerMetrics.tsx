import { lazy, Suspense, useEffect, useState } from 'react'
import type { MetricsLoader, MetricsSnapshot, ProcessMetric } from '../../observations/metricsData'
import { formatMetric } from './metricFormat'
import { startPolling } from '../../observations/polling'
import { ResourceMark } from '../../components/visuals'
import { monitoringStatus } from './monitoringStatus'
import type { ResourceStatus } from '../../components/visuals'

const loadChart = () => import('./ServerMetricsChart')
const ServerMetricsChart = lazy(loadChart)

function MetricsLoading() {
  return <p className="console-inline-empty" role="status"><ResourceMark status={{ label: '불러오는 중', tone: 'blue' }} />서버 지표를 불러오는 중</p>
}

function MetricsStatus({ status, detail }: { status: ResourceStatus; detail?: string }) {
  return <p className="console-inline-empty" role="status" title={detail}>
    <span aria-hidden="true"><ResourceMark status={status} /></span>{status.label}
  </p>
}

function formatProcessMetric({ latest, unit }: ProcessMetric) {
  return latest !== null && unit === 'bytes'
    ? formatMetric(Number((latest / 2 ** 20).toFixed(2)), 'MiB') : formatMetric(latest, unit)
}

export function ServerMetrics({ nodeId, load, refreshMs, paused, availabilityZone, monitoringNode }: {
  nodeId: string; load: MetricsLoader; refreshMs?: number; paused?: boolean; availabilityZone?: string | null; monitoringNode?: boolean
}) {
  const [result, setResult] = useState<{ snapshot?: MetricsSnapshot; error?: string }>({})
  useEffect(() => {
    if (paused) return
    if (!monitoringNode) void loadChart().catch(() => {})
    return startPolling(async (signal) => {
      try {
        const snapshot = await load(nodeId, AbortSignal.any([signal, AbortSignal.timeout(15_000)]))
        if (availabilityZone && snapshot.monitoring && snapshot.monitoring.availability_zone !== availabilityZone) {
          throw new Error('선택한 서버와 응답의 가용 영역이 일치하지 않습니다.')
        }
        if (!signal.aborted) setResult({ snapshot })
      } catch (error) {
        if (!signal.aborted) setResult((current) => ({ ...current, error: error instanceof Error ? error.message : '지표를 불러오지 못했습니다.' }))
      }
      return refreshMs || undefined
    }).stop
  }, [availabilityZone, load, monitoringNode, nodeId, paused, refreshMs])

  const snapshot = result.snapshot
  const state = snapshot?.monitoring?.status
  const regionFailure = availabilityZone && result.error
  const chartAvailable = snapshot && (!state || state === 'observed') && !regionFailure
  const processMetrics = monitoringNode && !paused && !regionFailure ? snapshot?.process_series ?? [] : []
  const hostStatus = state === 'not_monitored' && snapshot?.monitoring?.reason === 'no_host_exporter'
    ? { ...monitoringStatus.not_monitored, label: '호스트 지표 수집 대상 아님' } : state && monitoringStatus[state]
  return <section className="console-node-metrics" aria-label="선택한 서버 지표">
    <h3>{monitoringNode ? '호스트 지표' : '서버 지표'}{availabilityZone && <code className="console-metric-zone">{availabilityZone}</code>}</h3>
    {paused ? <p className="console-inline-empty">수집된 지표 없음</p>
      : regionFailure ? <MetricsStatus status={monitoringStatus.unavailable} detail={result.error} />
      : chartAvailable ? <Suspense fallback={<MetricsLoading />}>
      <ServerMetricsChart snapshot={snapshot} onReloadIssue={result.error} />
    </Suspense>
      : hostStatus ? <MetricsStatus status={hostStatus} />
      : result.error ? <p className="console-inline-empty" role="alert">{result.error}</p>
      : <MetricsLoading />}
    {processMetrics.length > 0 && <section className="console-process-metrics" aria-label="모니터링 프로세스 지표">
      <h4>모니터링 프로세스 지표 <small className="subtle">Prometheus</small></h4>
      <dl className="console-resource-facts">{processMetrics.map((metric) =>
        <div key={metric.id}><dt>{metric.name}</dt><dd className="mono">{formatProcessMetric(metric)}</dd></div>)}</dl>
    </section>}
  </section>
}
