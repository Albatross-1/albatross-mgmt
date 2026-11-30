import { lazy, Suspense, useEffect, useState } from 'react'
import type { MetricsLoader, MetricsSnapshot } from './metricsData'
import { ResourceMark } from './visuals'

const ServerMetricsChart = lazy(() => import('./ServerMetricsChart'))

function MetricsLoading() {
  return <p className="console-inline-empty" role="status"><ResourceMark status={{ label: '불러오는 중', tone: 'blue' }} />서버 지표를 불러오는 중</p>
}

export function ServerMetrics({ nodeId, load, refreshMs, paused }: { nodeId: string; load: MetricsLoader; refreshMs?: number; paused?: boolean }) {
  const [result, setResult] = useState<{ snapshot?: MetricsSnapshot; error?: string }>({})
  useEffect(() => {
    if (paused) return
    const controller = new AbortController()
    let timer: number | undefined
    async function update() {
      try {
        const snapshot = await load(nodeId, controller.signal)
        if (!controller.signal.aborted) setResult({ snapshot })
      } catch (error) {
        if (!controller.signal.aborted) setResult((current) => ({ ...current, error: error instanceof Error ? error.message : '지표를 불러오지 못했습니다.' }))
      }
      if (refreshMs && !controller.signal.aborted) timer = window.setTimeout(update, refreshMs)
    }
    void update()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [load, nodeId, paused, refreshMs])

  return <section className="console-node-metrics" aria-label="선택한 서버 지표">
    <h3>서버 지표</h3>
    {paused ? <p className="console-inline-empty">수집된 지표 없음</p> : result.snapshot ? <Suspense fallback={<MetricsLoading />}>
      <ServerMetricsChart snapshot={result.snapshot} onReloadIssue={result.error} />
    </Suspense>
      : result.error ? <p className="console-inline-empty" role="alert">{result.error}</p>
      : <MetricsLoading />}
  </section>
}
