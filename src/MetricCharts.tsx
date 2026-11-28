import { BarChart, LineChart, PieChart } from 'echarts/charts'
import type { BarSeriesOption, LineSeriesOption, PieSeriesOption } from 'echarts/charts'
import { GridComponent, TooltipComponent } from 'echarts/components'
import type { GridComponentOption, TooltipComponentOption } from 'echarts/components'
import { init, use } from 'echarts/core'
import type { ComposeOption, EChartsType } from 'echarts/core'
import { SVGRenderer } from 'echarts/renderers'
import { useEffect, useRef } from 'react'
import type { MetricSeries } from './metricsData'
import { formatTime } from './time'

use([LineChart, BarChart, PieChart, GridComponent, TooltipComponent, SVGRenderer])

type Option = ComposeOption<LineSeriesOption | BarSeriesOption | PieSeriesOption | GridComponentOption | TooltipComponentOption>
type MetricChartProps = {
  label: string
} & (
  | { kind: 'line' | 'bar' | 'samples'; metric: MetricSeries; compact?: boolean; range?: readonly [number, number] }
  | { kind: 'donut'; percentage: number; center: string }
)

export const recentSampleCount = 8
const number = new Intl.NumberFormat('ko-KR', { maximumSignificantDigits: 8 })
const axisNumber = new Intl.NumberFormat('ko-KR', { notation: 'compact', maximumFractionDigits: 1 })
const percentNumber = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 2 })
const axisTime = new Intl.DateTimeFormat('ko-KR', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23', timeZone: 'Asia/Seoul' }).format

export function formatMetric(value: number | null, unit: string | null, compact = false) {
  if (value === null) return '—'
  if (unit === '%') return percentNumber.format(value) + '%'
  return (compact ? axisNumber : number).format(value) + (unit ? ` ${unit}` : '')
}

function options(props: MetricChartProps, style: CSSStyleDeclaration): Option {
  const color = (token: string) => style.getPropertyValue(token).trim()
  const accent = color('--blue')
  const axisColor = color('--muted')
  const line = color('--line')
  if (props.kind === 'donut') {
    return {
      animation: false,
      series: [{
        type: 'pie', silent: true, radius: ['74%', '96%'], label: { show: false },
        data: [
          { value: props.percentage, itemStyle: { color: accent } },
          { value: 100 - props.percentage, itemStyle: { color: color('--raised') } },
        ],
      }],
    }
  }

  const { metric, kind, compact, range } = props
  const isTrend = kind === 'line'
  const isRecent = kind === 'samples'
  const points = isRecent ? metric.points.slice(-recentSampleCount) : metric.points
  const span = range ? range[1] - range[0] : (points.at(-1)?.at ?? 0) - (points[0]?.at ?? 0)
  const timeLabel = isRecent || span < 5 * 60_000 ? formatTime : axisTime
  const tooltip: TooltipComponentOption = {
    trigger: 'axis', renderMode: 'richText', confine: true,
    backgroundColor: color('--paper'), borderColor: line,
    textStyle: { color: color('--ink'), fontSize: 12 },
    axisPointer: { type: 'line' },
    formatter: (params) => {
      const value = (Array.isArray(params) ? params[0] : params)?.value
      if (!Array.isArray(value) || typeof value[0] !== 'number' || typeof value[1] !== 'number') return ''
      return `${formatTime(value[0])} KST\n${formatMetric(value[1], metric.unit)}`
    },
  }
  const axis = { axisLabel: { color: axisColor, fontSize: 11, fontFamily: color('--mono') }, axisTick: { show: false }, axisLine: { show: false } }
  const latest = points.filter(({ value }) => value !== null).at(-1)
  const mutedBar = color('--blue-border')
  return {
    animation: false, tooltip,
    grid: { left: compact ? 36 : 44, right: compact ? 8 : 16, top: 12, bottom: 24 },
    xAxis: {
      ...axis, type: 'time', min: range?.[0], max: range?.[1], splitNumber: isRecent || compact ? 3 : 5,
      axisLabel: { ...axis.axisLabel, formatter: timeLabel, hideOverlap: true },
      splitLine: { show: false },
    },
    yAxis: {
      ...axis, type: 'value', scale: isTrend, splitNumber: isRecent || compact ? 2 : 4,
      axisLabel: { ...axis.axisLabel, formatter: (value: number) => formatMetric(value, metric.unit === '%' ? '%' : null, true) },
      splitLine: { lineStyle: { color: line } },
    },
    series: [isTrend ? {
      type: 'line', name: metric.name, data: points.map(({ at, value }) => [at, value]),
      showSymbol: metric.points.filter(({ value }) => value !== null).length < 4, symbolSize: 5,
      connectNulls: false, lineStyle: { color: accent, width: 2 },
      itemStyle: { color: accent }, areaStyle: { color: accent, opacity: .06 },
    } : {
      type: 'bar', name: metric.name, barMaxWidth: isRecent ? 32 : 20,
      data: points.map((point) => ({ value: [point.at, point.value], itemStyle: { color: point === latest ? accent : mutedBar } })),
      itemStyle: { borderRadius: [2, 2, 0, 0] },
    }],
  }
}

export function MetricChart(props: MetricChartProps) {
  const element = useRef<HTMLDivElement>(null)
  const chart = useRef<EChartsType | null>(null)
  const canPlot = props.kind === 'donut'
    || (props.kind === 'samples' ? props.metric.points.slice(-recentSampleCount) : props.metric.points).some(({ value }) => value !== null)

  useEffect(() => {
    if (!element.current) return
    const instance = init(element.current, undefined, { renderer: 'svg' })
    chart.current = instance
    const observer = new ResizeObserver(() => instance.resize())
    observer.observe(element.current)
    return () => { observer.disconnect(); instance.dispose(); chart.current = null }
  }, [canPlot])

  useEffect(() => {
    chart.current?.setOption(options(props, getComputedStyle(document.documentElement)), { notMerge: true })
  }, [props])

  return (
    <div className={`metric-chart-box metric-chart-${props.kind}${props.kind !== 'donut' && props.compact ? ' metric-chart-compact' : ''}`} role="img" aria-label={canPlot ? props.label : `${props.label}, 수집값 없음`}>
      {canPlot ? <div ref={element} className="metric-chart-canvas" aria-hidden="true" /> : <span className="metric-chart-empty">수집값 없음</span>}
      {props.kind === 'donut' && <strong className="metric-donut-value mono" aria-hidden="true">{props.center}</strong>}
    </div>
  )
}
