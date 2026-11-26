import { lazy, Suspense } from 'react'
import type { MetricsProps } from './MetricsDashboard'

const MetricsDashboard = lazy(() => import('./MetricsDashboard'))

export function NodeMetrics(props: MetricsProps) {
  return (
    <div id="node-metrics" tabIndex={-1} role="group" aria-label={`${props.nodeName} 서버 지표`}>
      <span className="visually-hidden" role="status">{props.nodeName} 서버 지표</span>
      <Suspense fallback={<p className="card panel panel-body subtle metrics-loading" role="status">지표 화면 준비 중</p>}>
        <MetricsDashboard key={props.nodeId} {...props} />
      </Suspense>
    </div>
  )
}

export function revealMetrics() {
  window.requestAnimationFrame(() => {
    const section = document.getElementById('node-metrics')
    if (!section) return
    const { top } = section.getBoundingClientRect()
    if (top < 0 || top + 288 > window.innerHeight) {
      section.scrollIntoView({ block: 'start' })
      section.focus({ preventScroll: true })
    }
  })
}
