import { lazy, Suspense, useEffect, useState } from 'react'
import type { MetricsLoader, MetricsSnapshot } from './metricsData'
import { ResourceMark } from './visuals'
import { monitoringStatus } from './monitoringStatus'
import type { ResourceStatus } from './visuals'

const ServerMetricsChart = lazy(() => import('./ServerMetricsChart'))

function MetricsLoading() {
  return <p className="console-inline-empty" role="status"><ResourceMark status={{ label: '불러오는 중', tone: 'blue' }} />서버 지표를 불러오는 중</p>
}

function MetricsStatus({ status, detail }: { status: ResourceStatus; detail?: string }) {
  return <p className="console-inline-empty" role="status" title={detail}>
    <span aria-hidden="true"><ResourceMark status={status} /></span>{status.label}
  </p>
}

export function ServerMetrics({ nodeId, load, refreshMs, paused, availabilityZone }: {
  nodeId: string; load: MetricsLoader; refreshMs?: number; paused?: boolean; availabilityZone?: string | null
}) {
  const [result, setResult] = useState<{ snapshot?: MetricsSnapshot; error?: string }>({})
  useEffect(() => {
    if (paused) return
    const controller = new AbortController()
    let timer: number | undefined
    async function update() {
      try {
        const snapshot = await load(nodeId, controller.signal)
        if (availabilityZone && snapshot.monitoring && snapshot.monitoring.availability_zone !== availabilityZone) {
          throw new Error('선택한 서버와 응답의 가용 영역이 일치하지 않습니다.')
        }
        if (!controller.signal.aborted) setResult({ snapshot })
      } catch (error) {
        if (!controller.signal.aborted) setResult((current) => ({ ...current, error: error instanceof Error ? error.message : '지표를 불러오지 못했습니다.' }))
      }
      if (refreshMs && !controller.signal.aborted) timer = window.setTimeout(update, refreshMs)
    }
    void update()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [availabilityZone, load, nodeId, paused, refreshMs])

  const snapshot = result.snapshot
  const state = snapshot?.monitoring?.status
  const regionFailure = availabilityZone && result.error
  const chartAvailable = snapshot && (!state || state === 'observed') && !regionFailure
  return <section className="console-node-metrics" aria-label="선택한 서버 지표">
    <h3>서버 지표{availabilityZone && <code className="console-metric-zone">{availabilityZone}</code>}</h3>
    {paused ? <p className="console-inline-empty">수집된 지표 없음</p>
      : regionFailure ? <MetricsStatus status={monitoringStatus.unavailable} detail={result.error} />
      : chartAvailable ? <Suspense fallback={<MetricsLoading />}>
      <ServerMetricsChart snapshot={snapshot} onReloadIssue={result.error} />
    </Suspense>
      : state ? <MetricsStatus status={monitoringStatus[state]} />
      : result.error ? <p className="console-inline-empty" role="alert">{result.error}</p>
      : <MetricsLoading />}
  </section>
}
