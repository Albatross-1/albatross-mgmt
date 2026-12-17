import { useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { recoveryIntervals, type RecoveryRow } from './recoveryIntervals'
import './recoveryStages.css'

type Props = { rows: RecoveryRow[]; headers: string[]; label: string; expanded?: boolean; children?: ReactNode; note?: string }

// 단계 번호를 기준으로 그래프와 표를 연결한다. 한 초에 여러 기록이 생겨도 각각 선택할 수 있다.
export function RecoveryStages({ rows, headers, label, expanded, children, note }: Props) {
  const viewport = useRef<HTMLDivElement>(null)
  const disclosure = useRef<HTMLDetailsElement>(null)
  const [selected, setSelected] = useState<number>()
  const [preview, setPreview] = useState<number>()
  const { stages, maximum, ticks, path } = recoveryIntervals(rows)
  const plot = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  const step = Math.max(1, Math.ceil(74 * (stages.length - 1) / Math.max(1, width)))
  const peak = stages.findIndex(({ seconds }) => seconds === maximum)
  useLayoutEffect(() => {
    const area = plot.current
    if (!area) return
    const observer = new ResizeObserver(() => setWidth(area.clientWidth))
    setWidth(area.clientWidth)
    observer.observe(area)
    return () => observer.disconnect()
  }, [stages.length])
  const active = preview ?? selected
  const shown = active !== undefined ? stages[active] : undefined

  function reveal(index: number) {
    setSelected(index)
    if (disclosure.current) disclosure.current.open = true
    const frame = viewport.current
    const row = frame?.querySelectorAll('tbody tr')[index]
    if (!frame || !row) return
    // 표 안에서만 이동해 페이지 전체의 스크롤 위치를 유지한다.
    const heading = frame.querySelector('thead')?.getBoundingClientRect().height ?? 0
    const delta = row.getBoundingClientRect().top - frame.getBoundingClientRect().top
    frame.scrollTop += delta - heading - Math.max(0, (frame.clientHeight - heading - row.clientHeight) / 2)
  }

  const table = <div ref={viewport} className="incident-table-wrap sr-demo-table sr-scroll" role="region" aria-label={label} tabIndex={0}>
    <table className="incident-table">
      <thead><tr>{headers.map(h => <th key={h} scope="col">{h}</th>)}</tr></thead>
      <tbody>{rows.map((row, index) => <tr key={index} data-active={active === index || undefined}>
        {row.map((cell, column) => <td key={column}>
          {!column && <span className="sr-index" aria-hidden="true">{index + 1}</span>}{cell}
        </td>)}
      </tr>)}</tbody>
    </table>
  </div>
  return <>
    {stages.length > 1 && <figure className="sr-chart" aria-label="복구 단계별 간격">
      <figcaption><strong>단계별 간격 <span>(초) · KST</span></strong>
        <span>{shown ? shown.name + ' · ' + shown.value + ' · ' + shown.clock
          : maximum > 0 ? '최장 ' + maximum + '초 · ' + stages[peak].name : '관측 시각 (KST)'}</span>
      </figcaption>
      <div className="sr-linegraph">
        <div className="sr-scale" aria-hidden="true">{ticks.map(n => <span key={n}>{n}</span>)}</div>
        <div className="sr-x-scroll">
          <div ref={plot} className="sr-plot" style={{ minWidth: 29 * (stages.length - 1) }}>
            <svg aria-hidden="true" viewBox="0 0 100 100" preserveAspectRatio="none">
              {ticks.map((n, i) => <line key={n} x1="0" x2="100" y1={25*i} y2={25*i} vectorEffect="non-scaling-stroke" />)}
              <path d={path} vectorEffect="non-scaling-stroke" fill="none" />
            </svg>
            {stages.map(({ x, y, value, clock, label: title }, index) =>
              <div className="sr-point" key={index} style={{ left: x + '%' }}>
                <button type="button" title={title} aria-label={title} aria-pressed={selected === index}
                  style={{ top: (y ?? 100) + '%' }} data-unknown={y === null || undefined}
                  onFocus={() => setPreview(index)} onBlur={() => setPreview(undefined)}
                  onMouseEnter={() => setPreview(index)} onMouseLeave={() => setPreview(undefined)}
                  onClick={() => reveal(index)}>
                  {((peak === index && maximum > 0 && active === undefined) || index === active) &&
                    <b aria-hidden="true">{value}</b>}
                </button>
                {(index === stages.length - 1 || index % step === 0 && stages.length - 1 - index >= step) &&
                  <span className="sr-tick">{clock}</span>}
              </div>)}
          </div>
        </div>
      </div>
    </figure>}
    {expanded === undefined ? table :
      <details className="sr-log" ref={disclosure} open={expanded}>
        <summary>이벤트 기록 ({rows.length})</summary>
        {children}{table}{note && <p>{note}</p>}
      </details>}
  </>
}
