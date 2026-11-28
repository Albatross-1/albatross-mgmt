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
    const { scrollPaddingTop, scrollPaddingBottom } = getComputedStyle(document.documentElement)
    const header = Number.parseFloat(scrollPaddingTop) || 0
    const footer = Number.parseFloat(scrollPaddingBottom) || 0
    if (top < header || top + 288 > window.innerHeight - footer) {
      section.scrollIntoView({ block: 'start' })
      section.focus({ preventScroll: true })
    }
  })
}
