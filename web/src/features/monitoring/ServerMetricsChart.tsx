import { BarChart, LineChart } from 'echarts/charts' /* 지표 그래프에 필요한 charts 모듈을 불러온다 */
import type { BarSeriesOption, LineSeriesOption } from 'echarts/charts' /* charts에서 타입 정보만 가져온다 */
import { GridComponent } from 'echarts/components' /* 지표 그래프에 필요한 components 모듈을 불러온다 */
import type { GridComponentOption } from 'echarts/components' /* components에서 타입 정보만 가져온다 */
import { init, use } from 'echarts/core' /* 지표 그래프에 필요한 core 모듈을 불러온다 */
import type { ComposeOption, EChartsType } from 'echarts/core' /* core에서 타입 정보만 가져온다 */
import { SVGRenderer } from 'echarts/renderers' /* 지표 그래프에 필요한 renderers 모듈을 불러온다 */
import { ChartColumn, ChartLine } from 'lucide-react' /* 지표 그래프에 쓸 아이콘을 선택한다 */
import { useEffect, useMemo, useRef, useState } from 'react' /* 지표 그래프에 필요한 React 기능을 불러온다 */
import type { MouseEvent } from 'react' /* react에서 타입 정보만 가져온다 */
import { formatMetric } from './metricFormat' /* 지표 그래프에 필요한 metricFormat 모듈을 불러온다 */
import type { MetricsSnapshot, MetricSeries } from '../../observations/metricsData' /* metricsData에서 타입 정보만 가져온다 */
import { networkChartLimit } from './networkChartScale' /* 지표 그래프에 필요한 networkChartScale 모듈을 불러온다 */
import { formatTime } from '../../utils/time' /* 지표 그래프에 필요한 time 모듈을 불러온다 */

use([LineChart, BarChart, GridComponent, SVGRenderer]) /* 지표 그래프에서 use를 호출한다 */
type ChartOptions = ComposeOption<LineSeriesOption | BarSeriesOption | GridComponentOption> /* 지표 그래프에서 사용할 ChartOptions 타입을 정의한다 */
const views = { all: '전체', cpu: 'CPU 사용률', memory: '메모리 사용률', network: '네트워크 송수신' } as const /* 지표 그래프의 views을 정한다 */
type View = keyof typeof views /* 지표 그래프에서 사용할 View 타입을 정의한다 */
type SeriesId = 'cpu' | 'memory' | 'network' | 'rx' | 'tx' /* 지표 그래프에서 사용할 SeriesId 타입을 정의한다 */
const display = { /* 지표 그래프의 표시를 정한다 */
  cpu: { label: 'CPU', color: '#0f62fe' }, memory: { label: '메모리', color: '#7655a5' }, /* CPU 값에 표시할 문구를 연결한다 */
  network: { label: '네트워크', color: '#007b68' }, rx: { label: '수신', color: '#007b68' }, tx: { label: '송신', color: '#a15519' }, /* 네트워크 값에 표시할 문구를 연결한다 */
} /* 지표 그래프의 처리 범위를 닫는다 */
const shown: Record<View, SeriesId[]> = { all: ['cpu', 'memory', 'network'], cpu: ['cpu'], memory: ['memory'], network: ['rx', 'tx'] } /* 지표 그래프의 shown을 정한다 */
const decimal = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 1 }) /* 지표 그래프의 decimal을 정한다 */

function byMetric(series: MetricSeries[], id: 'cpu' | 'memory', fallback: string) { /* series, ID를 받아 지표 그래프의 byMetric 작업을 처리한다 */
  return series.find((metric) => metric.id === 'overview.' + id) /* find 호출 결과를 반환한다 */
    ?? series.find((metric) => metric.unit === '%' && (metric.labels.__name__ === fallback || metric.name === views[id])) /* 지표 그래프 조건이 참일 때 사용할 값을 정한다 */
} /* byMetric의 처리 범위를 닫는다 */

function framesFor(snapshot: MetricsSnapshot) { /* 스냅샷을 받아 지표 그래프의 framesFor 작업을 처리한다 */
  const { series } = snapshot /* 지표 그래프의 series을 정한다 */
  const matches = { /* 지표 그래프의 matches을 정한다 */
    cpu: byMetric(series, 'cpu', 'cpu_usage_active'), memory: byMetric(series, 'memory', 'mem_used_percent'), /* CPU 항목에 대응하는 값을 지정한다 */
    rx: series.find(({ id }) => id === 'overview.rx'), tx: series.find(({ id }) => id === 'overview.tx'), /* rx 항목에 대응하는 값을 지정한다 */
  } /* framesFor의 처리 범위를 닫는다 */
  const maps = Object.values(matches).map((metric) => new Map(metric?.points.map(({ at, value }) => [at, value]))) /* maps 항목을 키별로 관리한다 */
  const timestamps = [...new Set(maps.flatMap((map) => [...map.keys()]))].sort((a, b) => a - b) /* timestamps 항목의 중복을 없앤다 */
  return timestamps.map((at) => { /* map 호출 결과를 반환한다 */
    const [cpu, memory, rx, tx] = maps.map((map) => map.get(at) ?? null) /* 각 항목을 변환해 CPU를 만든다 */
    return { at, cpu, memory, rx, tx, network: rx === null || tx === null ? null : rx + tx } /* 지표 그래프의 조건 충족 여부를 반환한다 */
  }) /* framesFor의 처리 범위를 닫는다 */
} /* framesFor의 처리 범위를 닫는다 */

function valueLabel(id: SeriesId, value: number | null) { /* ID, 값을 받아 지표 그래프의 valueLabel 작업을 처리한다 */
  return id === 'cpu' || id === 'memory' ? formatMetric(value, '%') : value === null ? '—' : decimal.format(value / 1000) + ' KB/s' /* 지표 그래프의 조건 충족 여부를 반환한다 */
} /* valueLabel의 처리 범위를 닫는다 */

export default function ServerMetricsChart({ snapshot, onReloadIssue }: { snapshot: MetricsSnapshot; onReloadIssue?: string }) { /* 지표 그래프의 ServerMetricsChart을 화면에 구성한다 */
  const [view, setView] = useState<View>('all') /* 화면을 화면 상태로 두고 갱신 함수를 받는다 */
  const [style, setStyle] = useState<'line' | 'bar'>('line') /* 스타일을 화면 상태로 두고 갱신 함수를 받는다 */
  const [hover, setHover] = useState<{ id: SeriesId; at: number; x: number; y: number }>() /* hover을 화면 상태로 두고 갱신 함수를 받는다 */
  const element = useRef<HTMLDivElement>(null) /* 렌더링 사이에 element을 보관할 참조를 만든다 */
  const chart = useRef<EChartsType | null>(null) /* 렌더링 사이에 그래프를 보관할 참조를 만든다 */
  const transition = useRef<Animation | undefined>(undefined) /* 렌더링 사이에 transition을 보관할 참조를 만든다 */
  const frames = useMemo(() => framesFor(snapshot), [snapshot]) /* frames 계산 결과를 의존 값이 바뀔 때까지 재사용한다 */
  const ids = shown[view] /* 지정한 위치에서 ID 목록을 읽는다 */
  const last = frames.at(-1) /* at 호출 결과를 마지막 값으로 사용한다 */
  const measuredCapacity = snapshot.network_capacity_bytes_per_second /* 지표 그래프의 measuredCapacity를 정한다 */
  const hasLinkCapacity = typeof measuredCapacity === 'number' && Number.isFinite(measuredCapacity) && measuredCapacity > 0 /* hasLinkCapacity 값을 결정할 조건을 비교한다 */
  const networkPeak = Math.max(0, ...frames.map(({ network, rx, tx }) => /* 각 항목을 변환해 networkPeak을 만든다 */
    view === 'network' ? Math.max(rx ?? 0, tx ?? 0) : network ?? 0)) /* 지표 그래프 값과 기대값을 비교한다 */
  const networkLimit = networkChartLimit(networkPeak) /* networkChartLimit 호출 결과를 네트워크 한도 값으로 사용한다 */
  const networkScale = hasLinkCapacity ? measuredCapacity : networkLimit /* 조건에 맞춰 networkScale를 선택한다 */
  const values = useMemo(() => Object.fromEntries(ids.map((id) => [id, frames.map((frame) => /* 값 목록 계산 결과를 의존 값이 바뀔 때까지 재사용한다 */
    [frame.at, id === 'network' && frame[id] !== null ? frame[id] * 100 / networkScale : frame[id]])])) as Record<SeriesId, [number, number | null][]>, /* 지표 그래프 값과 기대값을 비교한다 */
  [frames, ids, networkScale]) /* frames을 ServerMetricsChart 처리에 사용한다 */
  const hasSamples = ids.some((id) => values[id].some(([, value]) => value !== null)) /* hasSamples 조건을 만족하는 항목을 찾는다 */
  const hoverFrame = hover && frames.find(({ at }) => hover.at === at) /* hoverFrame 조건을 만족하는 항목을 찾는다 */

  useEffect(() => { /* 지표 그래프 상태와 외부 동작을 동기화한다 */
    if (!element.current || !hasSamples) return /* element.current 조건이 성립하지 않는 경우를 처리한다 */
    const instance = init(element.current, undefined, { renderer: 'svg' }) /* init 호출 결과를 인스턴스 값으로 사용한다 */
    chart.current = instance /* 지표 그래프의 chart.current을 정한다 */
    const observer = new ResizeObserver(() => instance.resize()) /* observer 값을 결정할 조건을 비교한다 */
    observer.observe(element.current) /* 지표 그래프에서 observe를 호출한다 */
    return () => { observer.disconnect(); transition.current?.cancel(); instance.dispose(); chart.current = null } /* 지표 그래프 의존 값이 바뀌거나 화면을 떠날 때 정리한다 */
  }, [hasSamples]) /* 지표 그래프에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useEffect(() => { /* 지표 그래프 상태와 외부 동작을 동기화한다 */
    if (!chart.current || !last) return /* chart.current 조건이 성립하지 않는 경우를 처리한다 */
    const color = getComputedStyle(document.documentElement) /* getComputedStyle 호출 결과를 색상 값으로 사용한다 */
    const line = color.getPropertyValue('--line').trim() /* getPropertyValue 호출 결과를 한 줄 값으로 사용한다 */
    const muted = color.getPropertyValue('--muted').trim() /* getPropertyValue 호출 결과를 muted 값으로 사용한다 */
    const label = { color: muted, fontSize: 10 } /* 지표 그래프의 라벨을 정한다 */
    const percent = view !== 'network' /* percent 값을 결정할 조건을 비교한다 */
    const yMax = percent ? Math.max(100, ...ids.flatMap((id) => values[id].map(([, value]) => value ?? 0))) : networkLimit /* 각 항목을 변환해 yMax을 만든다 */
    const options: ChartOptions = { /* 지표 그래프의 옵션을 정한다 */
      animation: false, /* animation 항목에 대응하는 값을 지정한다 */
      grid: { left: 44, right: 14, top: 12, bottom: 24 }, /* grid 항목에 대응하는 값을 지정한다 */
      xAxis: { type: 'time', min: frames[0].at === last.at ? last.at - 30_000 : frames[0].at, max: last.at, /* xAxis 항목에 대응하는 값을 지정한다 */
        axisLabel: { ...label, hideOverlap: true, formatter: (at: number) => formatTime(at).slice(0, 5) }, /* axisLabel 항목에 대응하는 값을 지정한다 */
        splitNumber: 4, axisTick: { show: false }, splitLine: { show: false } }, /* splitNumber 항목에 대응하는 값을 지정한다 */
      yAxis: { type: 'value', min: 0, max: yMax, /* yAxis 항목에 대응하는 값을 지정한다 */
        splitNumber: 4, axisLabel: { ...label, formatter: (value: number) => percent ? formatMetric(value, '%') : decimal.format(value / 1000) }, /* splitNumber 항목에 대응하는 값을 지정한다 */
        splitLine: { lineStyle: { color: line } } }, /* splitLine 항목에 대응하는 값을 지정한다 */
      series: ids.map((id): LineSeriesOption | BarSeriesOption => { /* series 항목에 대응하는 값을 지정한다 */
        const opacity = hover && hover.id !== id ? .27 : 1 /* opacity 값을 결정할 조건을 비교한다 */
        return style === 'bar' /* 지표 그래프의 조건 충족 여부를 반환한다 */
          ? { id, type: 'bar', data: values[id], barMaxWidth: 12, silent: true, itemStyle: { color: display[id].color, opacity, borderRadius: [2, 2, 0, 0] } } /* 지표 그래프 조건이 참일 때 사용할 값을 정한다 */
          : { id, type: 'line', data: values[id], connectNulls: false, silent: true, /* 지표 그래프 조건이 거짓일 때 사용할 값을 정한다 */
            showSymbol: values[id].filter(([, value]) => value !== null).length < 3, symbolSize: 5, /* showSymbol 항목에 대응하는 값을 지정한다 */
            lineStyle: { color: display[id].color, opacity, width: hover?.id === id ? 3.6 : 2.1 }, /* 한 줄 스타일 항목에 대응하는 값을 지정한다 */
            itemStyle: { color: display[id].color } } /* 항목 스타일 항목에 대응하는 값을 지정한다 */
      }), /* ServerMetricsChart의 처리 범위를 닫는다 */
    } /* ServerMetricsChart의 처리 범위를 닫는다 */
    chart.current.setOption(options, { replaceMerge: ['series'] }) /* 지표 그래프에서 setOption을 호출한다 */
  }, [frames, hasSamples, hover?.id, ids, last, networkLimit, style, values, view]) /* 지표 그래프에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  function choose(next: View) { /* 다음을 받아 지표 그래프의 choose 작업을 처리한다 */
    if (view === next) return /* 화면 값이 비교 기준과 일치하는지 확인한다 */
    setView(next) /* 화면을 새 상태로 갱신한다 */
    setStyle('line') /* 스타일을 새 상태로 갱신한다 */
    setHover(undefined) /* Hover을 새 상태로 갱신한다 */
    transition.current?.cancel() /* transition을 choose 처리에 사용한다 */
    if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) { /* window.matchMedia 조건이 성립하지 않는 경우를 처리한다 */
      transition.current = element.current?.animate([{ opacity: .55, transform: 'translateY(4px)' }, { opacity: 1, transform: 'none' }], /* 지표 그래프의 transition.current을 정한다 */
        { duration: 190, easing: 'ease-out' }) /* 경과 시간을 choose 처리에 사용한다 */
    } /* choose의 처리 범위를 닫는다 */
  } /* choose의 처리 범위를 닫는다 */

  function locate(event: MouseEvent<HTMLDivElement>) { /* 이벤트를 받아 지표 그래프의 locate 작업을 처리한다 */
    const instance = chart.current /* 지표 그래프의 인스턴스를 정한다 */
    if (!instance || !element.current || style !== 'line') return /* 인스턴스 값이 비교 기준과 일치하는지 확인한다 */
    const area = element.current.getBoundingClientRect() /* getBoundingClientRect 호출 결과를 영역 값으로 사용한다 */
    const x = event.clientX - area.left /* 지표 그래프의 x을 정한다 */
    const y = event.clientY - area.top /* 지표 그래프의 y를 정한다 */
    if (!instance.containPixel({ gridIndex: 0 }, [x, y])) return /* instance.containPixel 조건이 성립하지 않는 경우를 처리한다 */
    const time = Number(instance.convertFromPixel({ xAxisIndex: 0 }, x)) /* Number 호출 결과를 시각 값으로 사용한다 */
    const right = frames.findIndex(({ at }) => at >= time) /* 오른쪽 값을 결정할 조건을 비교한다 */
    const upper = right < 0 ? frames.length - 1 : right /* upper 값을 결정할 조건을 비교한다 */
    const lower = Math.max(0, upper - 1) /* max 호출 결과를 lower 값으로 사용한다 */
    const distanceTo = (index: number) => Math.abs(frames[index].at - time) /* 지표 그래프에서 사용할 distanceTo 함수를 정의한다 */
    const nearestAt = frames[distanceTo(lower) < distanceTo(upper) ? lower : upper].at /* nearestAt 값을 결정할 조건을 비교한다 */
    const span = frames[upper].at - frames[lower].at /* 지표 그래프의 span을 정한다 */
    let nearest: SeriesId | undefined /* let을 locate 처리에 사용한다 */
    let distance = 12 /* 지표 그래프의 distance를 정한다 */
    for (const id of ids) { /* 지표 그래프에서 ID를 하나씩 처리한다 */
      const [, start] = values[id][lower] /* 지표 그래프 값을 계산한다 */
      const [, end] = values[id][upper] /* 지표 그래프 값을 계산한다 */
      if (start === null || end === null) continue /* 시작 값이 있는지 확인한다 */
      const reading = span === 0 ? end : start + (end - start) * (time - frames[lower].at) / span /* reading 값을 결정할 조건을 비교한다 */
      const difference = Math.abs(Number(instance.convertToPixel({ yAxisIndex: 0 }, reading)) - y) /* abs 호출 결과를 difference 값으로 사용한다 */
      if (difference < distance) { /* difference 조건에 따라 지표 그래프 처리를 나눈다 */
        distance = difference /* 지표 그래프의 distance를 정한다 */
        nearest = id /* 지표 그래프의 nearest을 정한다 */
      } /* locate의 처리 범위를 닫는다 */
    } /* locate의 처리 범위를 닫는다 */
    return nearest ? { id: nearest, at: nearestAt, x: Math.min(area.width - 80, Math.max(80, x)), y } : undefined /* 지표 그래프 처리 결과를 호출부에 반환한다 */
  } /* locate의 처리 범위를 닫는다 */

  return <>{/* 지표 그래프에 표시할 요소를 반환한다 */}
    <div className="console-metric-tabs" role="group" aria-label="지표 보기">{/* 지표 그래프 영역을 배치한다 */}
      {(Object.keys(views) as View[]).map((item) => <button key={item} type="button" aria-pressed={item === view} onClick={() => choose(item)}>{views[item]}</button>)}{/* 지표 그래프 값과 기대값을 비교한다 */}
    </div>{/* 지표 그래프 영역을 닫는다 */}
    <div className="console-metric-key">{/* 지표 그래프 영역을 배치한다 */}
      <ul>{ids.map((id) => <li key={id} style={{ color: display[id].color }}><i aria-hidden="true" />{display[id].label}<strong>{valueLabel(id, last?.[id] ?? null)}</strong></li>)}</ul>{/* 지표 그래프의 장식 요소를 화면 읽기 순서에서 뺀다 */}
      {view !== 'all' && <div role="group" aria-label="그래프 유형">{/* 표시 조건에 맞는 지표 그래프 내용만 렌더링한다 */}
        <button type="button" aria-pressed={style === 'line'} aria-label="선 그래프" onClick={() => setStyle('line')}><ChartLine size={14} /></button>{/* 지표 그래프 작업 버튼을 화면에 배치한다 */}
        <button type="button" aria-pressed={style === 'bar'} aria-label="막대 그래프" onClick={() => { setHover(undefined); setStyle('bar') }}><ChartColumn size={14} /></button>{/* 지표 그래프 작업 버튼을 화면에 배치한다 */}
      </div>}{/* 지표 그래프 영역을 닫는다 */}
    </div>{/* 지표 그래프 영역을 닫는다 */}
    {hasSamples ? <>{/* 표시 조건에 맞는 지표 그래프 내용만 렌더링한다 */}
      {view === 'network' && <span className="console-metric-note">KB/s</span>}{/* 표시 조건에 맞는 지표 그래프 내용만 렌더링한다 */}
      <div className="console-metric-chart" role="img" aria-label={views[view] + ' 추이'} data-hover={hover?.id} /* 지표 그래프 영역을 배치한다 */
        onMouseMove={(event) => setHover(locate(event))} onMouseLeave={() => setHover(undefined)} /* onMouseMove를 하위 컴포넌트에 전달한다 */
        onClick={(event) => { /* 지표 그래프에서 클릭할 때 처리할 작업을 연결한다 */
          const hit = locate(event)?.id /* locate 호출 결과를 hit 값으로 사용한다 */
          if (view === 'all' && (hit === 'cpu' || hit === 'memory' || hit === 'network')) choose(hit) /* 화면 값이 비교 기준과 일치하는지 확인한다 */
        }}>{/* ServerMetricsChart의 처리 범위를 닫는다 */}
        <div className="console-metric-plot" ref={element} aria-hidden="true" />{/* 지표 그래프의 장식 요소를 화면 읽기 순서에서 뺀다 */}
        {hover && hoverFrame && <div className="console-metric-tooltip" aria-hidden="true" style={{ left: hover.x, top: hover.y }}>{/* 표시 조건에 맞는 지표 그래프 내용만 렌더링한다 */}
          <time>{formatTime(hover.at)} KST</time>{/* 지표 그래프 시각을 배치한다 */}
          <strong>{display[hover.id].label} {valueLabel(hover.id, hoverFrame[hover.id])}</strong>{/* 지표 그래프 강조 문구를 배치한다 */}
          {hover.id === 'network' && <small>수신 {valueLabel('rx', hoverFrame.rx)} · 송신 {valueLabel('tx', hoverFrame.tx)}</small>}{/* 표시 조건에 맞는 지표 그래프 내용만 렌더링한다 */}
        </div>}{/* 지표 그래프 영역을 닫는다 */}
      </div>{/* 지표 그래프 영역을 닫는다 */}
      {view === 'all' && values.network.some(([, value]) => value !== null) && /* 표시 조건에 맞는 지표 그래프 내용만 렌더링한다 */
        <p className="console-metric-note">{hasLinkCapacity /* 지표 그래프 문단을 배치한다 */
          ? `네트워크 100% = 링크 용량 ${valueLabel('network', networkScale)}` /* 지표 그래프 조건이 참일 때 사용할 값을 정한다 */
          : `네트워크 100% = 그래프 기준 ${valueLabel('network', networkScale)}`}</p>}{/* 지표 그래프 조건이 거짓일 때 사용할 값을 정한다 */}
      <details className="detail-disclosure"><summary>최근 샘플 보기</summary>{/* ‘최근 샘플 보기’ 상세 영역을 표시한다 */}
        <dl className="console-resource-facts">{/* 지표 그래프 설명 목록을 배치한다 */}
          {frames.slice(-8).reverse().map((frame) => <div key={frame.at}><dt>{formatTime(frame.at)} KST</dt>{/* 지표 그래프에서 사용할 콜백의 입력과 동작을 지정한다 */}
            <dd>{ids.map((id) => display[id].label + ' ' + valueLabel(id, frame[id])).join(' · ')}</dd></div>)}{/* 지표 그래프 항목값을 배치한다 */}
        </dl>{/* 지표 그래프 설명 목록을 닫는다 */}
      </details>{/* 지표 그래프 상세 영역을 닫는다 */}
    </> : <p className="console-inline-empty">수집된 지표 없음</p>}{/* 지표 그래프에서 여러 요소를 추가 태그 없이 묶는다 */}
    {snapshot.source === 'demo' && snapshot.demo_note && (view === 'all' || view === 'network') && <p className="console-metric-note">{snapshot.demo_note}</p>}{/* 표시 조건에 맞는 지표 그래프 내용만 렌더링한다 */}
    {onReloadIssue && <p className="console-metric-note" role="status">업데이트 끊김 · {onReloadIssue}</p>}{/* 표시 조건에 맞는 지표 그래프 내용만 렌더링한다 */}
    <time className="console-metric-time" dateTime={snapshot.collected_at}>{formatTime(Date.parse(snapshot.collected_at))} KST</time>{/* 지표 그래프 시각을 배치한다 */}
  </> /* 지표 그래프에서 여러 요소를 추가 태그 없이 묶는다 */
} /* ServerMetricsChart의 처리 범위를 닫는다 */
