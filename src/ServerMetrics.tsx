import { BarChart, LineChart } from 'echarts/charts'
import type { BarSeriesOption, LineSeriesOption } from 'echarts/charts'
import { GridComponent } from 'echarts/components'
import type { GridComponentOption } from 'echarts/components'
import { init, use } from 'echarts/core'
import type { ComposeOption, EChartsType } from 'echarts/core'
import { SVGRenderer } from 'echarts/renderers'
import { ChartColumn, ChartLine } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { MouseEvent } from 'react'
import { formatMetric } from './MetricCharts'
import type { MetricsLoader, MetricsSnapshot, MetricSeries } from './metricsData'
import { formatTime } from './time'
import { ResourceMark } from './ArchitectureMap'

use([LineChart, BarChart, GridComponent, SVGRenderer])
type ChartOptions = ComposeOption<LineSeriesOption | BarSeriesOption | GridComponentOption>
const views = { all: '전체', cpu: 'CPU 사용률', memory: '메모리 사용률', network: '네트워크 송수신' } as const
type View = keyof typeof views
type SeriesId = 'cpu' | 'memory' | 'network' | 'rx' | 'tx'
const display = {
  cpu: { label: 'CPU', color: '#0f62fe' }, memory: { label: '메모리', color: '#7655a5' },
  network: { label: '네트워크', color: '#007b68' }, rx: { label: '수신', color: '#007b68' }, tx: { label: '송신', color: '#a15519' },
}
const shown: Record<View, SeriesId[]> = { all: ['cpu', 'memory', 'network'], cpu: ['cpu'], memory: ['memory'], network: ['rx', 'tx'] }
const decimal = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 1 })

function byMetric(series: MetricSeries[], id: 'cpu' | 'memory', fallback: string) {
  return series.find((metric) => metric.id === 'overview.' + id)
    ?? series.find((metric) => metric.unit === '%' && (metric.labels.__name__ === fallback || metric.name === views[id]))
}

function framesFor(snapshot: MetricsSnapshot) {
  const { series } = snapshot
  const matches = {
    cpu: byMetric(series, 'cpu', 'cpu_usage_active'), memory: byMetric(series, 'memory', 'mem_used_percent'),
    rx: series.find(({ id }) => id === 'overview.rx'), tx: series.find(({ id }) => id === 'overview.tx'),
  }
  const maps = Object.values(matches).map((metric) => new Map(metric?.points.map(({ at, value }) => [at, value])))
  const timestamps = [...new Set(maps.flatMap((map) => [...map.keys()]))].sort((a, b) => a - b)
  return timestamps.map((at) => {
    const [cpu, memory, rx, tx] = maps.map((map) => map.get(at) ?? null)
    return { at, cpu, memory, rx, tx, network: rx === null || tx === null ? null : rx + tx }
  })
}

function valueLabel(id: SeriesId, value: number | null) {
  return id === 'cpu' || id === 'memory' ? formatMetric(value, '%') : value === null ? '—' : decimal.format(value / 1000) + ' KB/s'
}

function MetricsChart({ snapshot, onReloadIssue }: { snapshot: MetricsSnapshot; onReloadIssue?: string }) {
  const [view, setView] = useState<View>('all')
  const [style, setStyle] = useState<'line' | 'bar'>('line')
  const [hover, setHover] = useState<{ id: SeriesId; at: number; x: number; y: number }>()
  const element = useRef<HTMLDivElement>(null)
  const chart = useRef<EChartsType | null>(null)
  const transition = useRef<Animation | undefined>(undefined)
  const frames = useMemo(() => framesFor(snapshot), [snapshot])
  const ids = shown[view]
  const last = frames.at(-1)
  const measuredCapacity = snapshot.network_capacity_bytes_per_second
  const networkPeak = Math.max(1, ...frames.map(({ network }) => network ?? 0))
  const networkScale = measuredCapacity && measuredCapacity > 0 ? measuredCapacity : networkPeak
  const values = useMemo(() => Object.fromEntries(ids.map((id) => [id, frames.map((frame) =>
    [frame.at, id === 'network' && frame[id] !== null ? frame[id] * 100 / networkScale : frame[id]])])) as Record<SeriesId, [number, number | null][]>,
  [frames, ids, networkScale])
  const hasSamples = ids.some((id) => values[id].some(([, value]) => value !== null))
  const hoverFrame = hover && frames.find(({ at }) => hover.at === at)

  useEffect(() => {
    if (!element.current || !hasSamples) return
    const instance = init(element.current, undefined, { renderer: 'svg' })
    chart.current = instance
    const observer = new ResizeObserver(() => instance.resize())
    observer.observe(element.current)
    return () => { observer.disconnect(); transition.current?.cancel(); instance.dispose(); chart.current = null }
  }, [hasSamples])

  useEffect(() => {
    if (!chart.current || !last) return
    const color = getComputedStyle(document.documentElement)
    const line = color.getPropertyValue('--line').trim()
    const muted = color.getPropertyValue('--muted').trim()
    const label = { color: muted, fontSize: 10 }
    const percent = view !== 'network'
    const options: ChartOptions = {
      animation: false,
      grid: { left: 44, right: 14, top: 12, bottom: 24 },
      xAxis: { type: 'time', min: frames[0].at === last.at ? last.at - 30_000 : frames[0].at, max: last.at,
        axisLabel: { ...label, hideOverlap: true, formatter: (at: number) => formatTime(at).slice(0, 5) },
        splitNumber: 4, axisTick: { show: false }, splitLine: { show: false } },
      yAxis: { type: 'value', min: 0, max: percent ? Math.max(100, ...ids.flatMap((id) => values[id].map(([, value]) => value ?? 0))) : undefined,
        splitNumber: 4, axisLabel: { ...label, formatter: (value: number) => percent ? formatMetric(value, '%') : decimal.format(value / 1000) },
        splitLine: { lineStyle: { color: line } } },
      series: ids.map((id): LineSeriesOption | BarSeriesOption => {
        const opacity = hover && hover.id !== id ? .27 : 1
        return style === 'bar'
          ? { id, type: 'bar', data: values[id], barMaxWidth: 12, silent: true, itemStyle: { color: display[id].color, opacity, borderRadius: [2, 2, 0, 0] } }
          : { id, type: 'line', data: values[id], connectNulls: false, silent: true,
            showSymbol: values[id].filter(([, value]) => value !== null).length < 3, symbolSize: 5,
            lineStyle: { color: display[id].color, opacity, width: hover?.id === id ? 3.6 : 2.1 },
            itemStyle: { color: display[id].color } }
      }),
    }
    chart.current.setOption(options, { replaceMerge: ['series'] })
  }, [frames, hasSamples, hover?.id, ids, last, style, values, view])

  function choose(next: View) {
    if (view === next) return
    setView(next)
    setStyle('line')
    setHover(undefined)
    transition.current?.cancel()
    if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      transition.current = element.current?.animate([{ opacity: .55, transform: 'translateY(4px)' }, { opacity: 1, transform: 'none' }],
        { duration: 190, easing: 'ease-out' })
    }
  }

  function locate(event: MouseEvent<HTMLDivElement>) {
    const instance = chart.current
    if (!instance || !element.current || style !== 'line') return
    const area = element.current.getBoundingClientRect()
    const x = event.clientX - area.left
    const y = event.clientY - area.top
    if (!instance.containPixel({ gridIndex: 0 }, [x, y])) return
    const time = Number(instance.convertFromPixel({ xAxisIndex: 0 }, x))
    const right = frames.findIndex(({ at }) => at >= time)
    const upper = right < 0 ? frames.length - 1 : right
    const lower = Math.max(0, upper - 1)
    const distanceTo = (index: number) => Math.abs(frames[index].at - time)
    const nearestAt = frames[distanceTo(lower) < distanceTo(upper) ? lower : upper].at
    const span = frames[upper].at - frames[lower].at
    let nearest: SeriesId | undefined
    let distance = 12
    for (const id of ids) {
      const [, start] = values[id][lower]
      const [, end] = values[id][upper]
      if (start === null || end === null) continue
      const reading = span === 0 ? end : start + (end - start) * (time - frames[lower].at) / span
      const difference = Math.abs(Number(instance.convertToPixel({ yAxisIndex: 0 }, reading)) - y)
      if (difference < distance) {
        distance = difference
        nearest = id
      }
    }
    return nearest ? { id: nearest, at: nearestAt, x: Math.min(area.width - 80, Math.max(80, x)), y } : undefined
  }

  return <>
    <div className="console-metric-tabs" role="group" aria-label="지표 보기">
      {(Object.keys(views) as View[]).map((item) => <button key={item} type="button" aria-pressed={item === view} onClick={() => choose(item)}>{views[item]}</button>)}
    </div>
    <div className="console-metric-key">
      <ul>{ids.map((id) => <li key={id} style={{ color: display[id].color }}><i aria-hidden="true" />{display[id].label}<strong>{valueLabel(id, last?.[id] ?? null)}</strong></li>)}</ul>
      {view !== 'all' && <div role="group" aria-label="그래프 유형">
        <button type="button" aria-pressed={style === 'line'} aria-label="선 그래프" onClick={() => setStyle('line')}><ChartLine size={14} /></button>
        <button type="button" aria-pressed={style === 'bar'} aria-label="막대 그래프" onClick={() => { setHover(undefined); setStyle('bar') }}><ChartColumn size={14} /></button>
      </div>}
    </div>
    {hasSamples ? <>
      {view === 'network' && <span className="console-metric-note">KB/s</span>}
      <div className="console-metric-chart" role="img" aria-label={views[view] + ' 추이'} data-hover={hover?.id}
        onMouseMove={(event) => setHover(locate(event))} onMouseLeave={() => setHover(undefined)}
        onClick={(event) => {
          const hit = locate(event)?.id
          if (view === 'all' && (hit === 'cpu' || hit === 'memory' || hit === 'network')) choose(hit)
        }}>
        <div className="console-metric-plot" ref={element} aria-hidden="true" />
        {hover && hoverFrame && <div className="console-metric-tooltip" aria-hidden="true" style={{ left: hover.x, top: hover.y }}>
          <time>{formatTime(hover.at)} KST</time>
          <strong>{display[hover.id].label} {valueLabel(hover.id, hoverFrame[hover.id])}</strong>
          {hover.id === 'network' && <small>수신 {valueLabel('rx', hoverFrame.rx)} · 송신 {valueLabel('tx', hoverFrame.tx)}</small>}
        </div>}
      </div>
      {view === 'all' && values.network.some(([, value]) => value !== null) &&
        <p className="console-metric-note">네트워크는 {measuredCapacity && measuredCapacity > 0 ? '확인된 링크 용량' : '표시 구간 최고값'} 대비 비율</p>}
      <details className="detail-disclosure"><summary>최근 샘플 보기</summary>
        <dl className="console-resource-facts">
          {frames.slice(-8).reverse().map((frame) => <div key={frame.at}><dt>{formatTime(frame.at)} KST</dt>
            <dd>{ids.map((id) => display[id].label + ' ' + valueLabel(id, frame[id])).join(' · ')}</dd></div>)}
        </dl>
      </details>
    </> : <p className="console-inline-empty">수집된 지표 없음</p>}
    {snapshot.source === 'demo' && snapshot.demo_note && (view === 'all' || view === 'network') && <p className="console-metric-note">{snapshot.demo_note}</p>}
    {onReloadIssue && <p className="console-metric-note" role="status">업데이트 끊김 · {onReloadIssue}</p>}
    <time className="console-metric-time" dateTime={snapshot.collected_at}>{formatTime(Date.parse(snapshot.collected_at))} KST</time>
  </>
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
    {paused ? <p className="console-inline-empty">수집된 지표 없음</p> : result.snapshot ? <MetricsChart snapshot={result.snapshot} onReloadIssue={result.error} />
      : result.error ? <p className="console-inline-empty" role="alert">{result.error}</p>
      : <p className="console-inline-empty" role="status"><ResourceMark status={{ label: '불러오는 중', tone: 'blue' }} />서버 지표를 불러오는 중</p>}
  </section>
}
