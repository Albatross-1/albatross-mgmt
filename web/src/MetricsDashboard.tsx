import type { ColDef } from 'ag-grid-community'
import { ChartColumn, ChartLine, ChartNoAxesCombined, ChevronDown, Network } from 'lucide-react'
import { lazy, Suspense, useEffect, useState } from 'react'
import { MetricChart, recentSampleCount } from './MetricCharts'
import { formatMetric } from './metricFormat'
import type { MetricSeries, MetricsLoader, MetricsSnapshot } from './observations/metricsData'
import { formatTime } from './time'

const MetricGrid = lazy(async () => ({ default: (await import('./DataGrid')).DataGrid<MetricSeries> }))

function labelText(metric: MetricSeries) {
  return Object.entries(metric.labels)
    .filter(([key]) => key !== '__name__' && key !== 'job' && key !== 'instance')
    .map(([key, value]) => `${key}=${value}`).join(' · ')
}

function seriesLabels(metric: MetricSeries) {
  return [metric.name, labelText(metric)].filter(Boolean).join(' · ')
}

function metricName(metric: MetricSeries) {
  return metric.labels.__name__ ?? metric.name
}

function timelineRange(series: MetricSeries[]): readonly [number, number] | undefined {
  let start = Infinity
  let end = -Infinity
  for (const { points } of series) {
    start = Math.min(start, points[0]?.at ?? Infinity)
    end = Math.max(end, points.at(-1)?.at ?? -Infinity)
  }
  if (start < end) return [start, end]
}

function returnToTopology() {
  const node = document.querySelector<HTMLButtonElement>('.workbench-map .node-card[aria-pressed="true"]')
  node?.scrollIntoView({ block: 'center' })
  node?.focus({ preventScroll: true })
}

const columns: ColDef<MetricSeries>[] = [
  { colId: 'name', headerName: '지표', flex: 1, minWidth: 160, valueGetter: ({ data }) => data && metricName(data) },
  {
    field: 'latest', headerName: '현재값', width: 132, minWidth: 106,
    headerClass: 'numeric-header', cellClass: 'numeric-cell mono',
    valueFormatter: ({ data }) => data ? formatMetric(data.latest, data.unit) : '—',
  },
  { colId: 'labels', headerName: '라벨', minWidth: 144, flex: .75, valueGetter: ({ data }) => data ? labelText(data) : '' },
]

export type MetricsProps = { nodeId: string; nodeName: string; load: MetricsLoader; refreshMs?: number }

export default function MetricsDashboard({ nodeId, nodeName, load, refreshMs }: MetricsProps) {
  const [snapshot, setSnapshot] = useState<MetricsSnapshot>()
  const [error, setError] = useState<string>()
  const [metricId, setMetricId] = useState<string>()
  const [chartKind, setChartKind] = useState<'line' | 'bar'>('line')
  const [showMore, setShowMore] = useState(false)
  const [showRaw, setShowRaw] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    let timer: number | undefined

    async function request() {
      try {
        const data = await load(nodeId, controller.signal)
        if (!controller.signal.aborted) { setSnapshot(data); setError(undefined) }
      } catch (reason) {
        if (!controller.signal.aborted) {
          setError(reason instanceof Error ? reason.message : '서버 지표를 불러오지 못했습니다.')
        }
      }
      if (!controller.signal.aborted && refreshMs) timer = window.setTimeout(request, refreshMs)
    }

    void request()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [load, nodeId, refreshMs])

  const series = snapshot?.series ?? []
  const nameCounts = new Map<string, number>()
  for (const { name } of series) nameCounts.set(name, (nameCounts.get(name) ?? 0) + 1)
  const current = series.filter(({ latest }) => latest !== null)
  const primary = series.find(({ panel }) => panel === 'trend')
    ?? current.find(({ unit }) => unit !== null)
    ?? current[0] ?? series[0]
  const selected = series.find(({ id }) => id === metricId) ?? primary
  const percentages = current.filter((item): item is MetricSeries & { latest: number } =>
    item.unit === '%' && item.latest !== null && item.latest >= 0 && item.latest <= 100,
  )
  const gauge = percentages.find(({ panel }) => panel === 'usage')
    ?? percentages.find(({ id }) => id !== primary?.id) ?? percentages[0]
  const comparison = (gauge ? percentages.filter(({ id }) => id !== gauge.id) : current).slice(0, 3)
  const featuredNames = new Set([primary, gauge].flatMap((item) => item ? [metricName(item)] : []))
  const sampleCandidates = series.filter((item) => !featuredNames.has(metricName(item))
    && item.points.slice(-recentSampleCount).some(({ value }) => value !== null))
  const samples = sampleCandidates.find(({ panel }) => panel === 'samples')
    ?? sampleCandidates.find(({ unit }) => unit && unit !== '%') ?? sampleCandidates[0]
  const range = timelineRange(series)
  const values = selected?.points.flatMap(({ value }) => value === null ? [] : [value]) ?? []
  const summary = values.length ? [
    ['최소', Math.min(...values)],
    ['평균', values.reduce((total, value) => total + value, 0) / values.length],
    ['최대', Math.max(...values)],
  ] as const : []
  const pictured = new Set([primary, samples].flatMap((item) => item ? [metricName(item)] : []))
  const trendCards: MetricSeries[] = []
  for (const item of [...percentages, ...current, ...series]) {
    const name = metricName(item)
    if (pictured.has(name) || !item.points.some(({ value }) => value !== null)) continue
    trendCards.push(item)
    pictured.add(name)
    if (trendCards.length >= (samples ? 2 : 3)) break
  }
  const comparisonCards = samples ? [...trendCards, samples] : trendCards

  return (
    <section className="card panel metrics-dashboard" aria-labelledby="node-metrics-title">
      <header className="panel-heading metrics-heading">
        <h2 id="node-metrics-title"><ChartNoAxesCombined size={18} aria-hidden="true" />서버 지표 <strong>{nodeName}</strong></h2>
        <div className="metrics-toolbar">
          {snapshot && <span className="metrics-source">{snapshot.source === 'prometheus' ? 'Prometheus' : '데모 지표'}<span aria-hidden="true">·</span><time className="mono" dateTime={snapshot.collected_at} title="최근 조회 시각">{formatTime(Date.parse(snapshot.collected_at))} KST</time></span>}
          <button className="btn btn-outline ops-button metric-map-link" type="button" onClick={returnToTopology}><Network size={16} aria-hidden="true" />구성도</button>
        </div>
      </header>
      {error && <p className="metrics-error" role="alert">{error}{snapshot && ' 마지막으로 받은 지표를 표시합니다.'}</p>}
      {!snapshot && !error && <p className="panel-body subtle metrics-loading" role="status">지표 조회 중</p>}
      {snapshot && !selected && <p className="panel-body subtle" role="status">수집된 지표 없음</p>}
      {selected && (
        <div className="metric-dashboard-body">
          <section className="metric-panel metric-panel-trend" aria-labelledby="metric-trend-title">
            <h3 id="metric-trend-title" className="visually-hidden">시간별 추이</h3>
            <div className="metric-trend-toolbar">
              <label className="select-wrap metric-picker">
                <span className="visually-hidden">차트 지표</span>
                <select className="form-control" title={seriesLabels(selected)} value={selected.id} onChange={(event) => setMetricId(event.target.value)}>
                  {series.map((item) => <option key={item.id} value={item.id}>{nameCounts.get(item.name) === 1 ? item.name : seriesLabels(item)}</option>)}
                </select>
                <ChevronDown size={16} aria-hidden="true" />
              </label>
              <div className="metric-chart-toggle" role="group" aria-label="추이 차트 유형">
                <button type="button" aria-label="선 그래프" aria-pressed={chartKind === 'line'} onClick={() => setChartKind('line')}><ChartLine size={16} aria-hidden="true" />선</button>
                <button type="button" aria-label="막대 그래프" aria-pressed={chartKind === 'bar'} onClick={() => setChartKind('bar')}><ChartColumn size={16} aria-hidden="true" />막대</button>
              </div>
            </div>
            <strong className="metric-value" title={formatMetric(selected.latest, selected.unit)}>{formatMetric(selected.latest, selected.unit, true)}</strong>
            <MetricChart kind={chartKind} metric={selected} range={range} label={`${selected.name} 추이 ${chartKind === 'line' ? '선 그래프' : '막대 그래프'}`} />
            {summary.length > 0 && <dl className="metric-period" aria-label="표시 기간 지표 요약">{summary.map(([label, value]) => (
              <div key={label}><dt>{label}</dt><dd className="mono" title={formatMetric(value, selected.unit)}>{formatMetric(value, selected.unit, true)}</dd></div>
            ))}</dl>}
          </section>
          <details className="metric-more" onToggle={(event) => {
            const open = event.currentTarget.open
            setShowMore(open)
            if (!open) setShowRaw(false)
          }}>
            <summary><span>추가 지표 <span className="subtle mono">{series.length}개</span></span><ChevronDown size={16} aria-hidden="true" /></summary>
            {showMore && <div className="metric-extra">
              {current.length > 0 && <section className="metric-panel metric-panel-usage" aria-labelledby="metric-usage-title">
                <div className="metric-panel-title"><h3 id="metric-usage-title">{gauge ? '현재 사용률' : '최근 수집값'}</h3></div>
                <div className={`metric-usage${gauge && comparison.length ? ' has-comparison' : ''}`}>
                  {gauge && <div className="metric-ring">
                    <MetricChart kind="donut" percentage={gauge.latest} center={formatMetric(gauge.latest, gauge.unit, true)} label={`${gauge.name} ${formatMetric(gauge.latest, gauge.unit)}`} />
                    <button type="button" className="metric-usage-button metric-ring-label" title={seriesLabels(gauge)} aria-pressed={selected.id === gauge.id} onClick={() => setMetricId(gauge.id)}>{gauge.name}</button>
                  </div>}
                  {comparison.length > 0 && <ul className="metric-comparison" aria-label={gauge ? '사용률 비교' : '현재값'}>{comparison.map((item) => (
                    <li key={item.id}>
                      <button type="button" className="metric-usage-button" title={seriesLabels(item)} aria-pressed={item.id === selected.id} onClick={() => setMetricId(item.id)}>
                        <span><span>{item.name}</span><strong className="mono">{formatMetric(item.latest, item.unit, true)}</strong></span>
                        {gauge && item.latest !== null && <meter min={0} max={100} value={item.latest} aria-hidden="true" />}
                      </button>
                    </li>
                  ))}</ul>}
                </div>
              </section>}
              {comparisonCards.length > 0 && <section className="metric-secondary" aria-labelledby="metric-comparison-title">
                <h3 id="metric-comparison-title">지표 비교</h3>
                <div className="metric-comparison-grid">{comparisonCards.map((item) => {
                  const recent = item.id === samples?.id
                  return (
                    <div className="metric-panel metric-preview" key={item.id}>
                      <button type="button" className="metric-usage-button metric-preview-button" aria-pressed={item.id === selected.id} title={seriesLabels(item)} onClick={() => setMetricId(item.id)}>
                        <span><span>{item.name}</span><strong className="mono" title={formatMetric(item.latest, item.unit)}>{formatMetric(item.latest, item.unit, true)}</strong></span>
                      </button>
                      <MetricChart kind={recent ? 'samples' : 'line'} metric={item} compact range={recent ? undefined : range} label={`${item.name} ${recent ? '최근 샘플 막대' : '시간별 추이'}`} />
                      {recent && <small className="metric-preview-note">최근 샘플</small>}
                    </div>
                  )
                })}</div>
              </section>}
              <details className="metric-raw" onToggle={(event) => setShowRaw(event.currentTarget.open)}>
                <summary><span>원본 지표 <span className="subtle mono">{series.length}개</span></span><ChevronDown size={16} aria-hidden="true" /></summary>
                {showRaw && <Suspense fallback={<p className="panel-body subtle" role="status">지표 표 준비 중</p>}>
                  <MetricGrid rows={series} columns={columns} label="서버 지표 표" height={Math.min(300, 48 + 42 * series.length)} />
                </Suspense>}
              </details>
            </div>}
          </details>
          {snapshot?.limited && <p className="metric-limit subtle">응답 한도를 초과해 일부 시계열만 표시합니다.</p>}
        </div>
      )}
    </section>
  )
}
