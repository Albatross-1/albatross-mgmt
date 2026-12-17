import { useEffect, useState } from 'react'
import { Activity, Check, CircleAlert } from 'lucide-react'
import { managementFetch } from '../../api/client'
import { startPolling } from '../../observations/polling'
import { DownloadButtons } from '../reports/ReportDownloadButtons'
import { downloadFile, downloadHtml } from '../reports/reportDownload'
import { reportSheet, reportTable } from '../reports/reportExports'
import { describe, observedNames, observedRows, reason, time, validHistory } from './observedIncident'
import type { ObservedHistory, ObservedRecord } from './observedIncident'

const empty: ObservedHistory = { records: [] }
export function useObservedIncidents(stackId: string | undefined, vpc: string | null, revision: number): ObservedHistory {
  const scope = JSON.stringify([stackId, vpc])
  const [result, setResult] = useState<ObservedHistory & { scope: string }>()
  useEffect(() => {
    if (!stackId) return
    const path = '/api/stacks/' + encodeURIComponent(stackId) + '/observed-incidents'
      + (vpc ? '?' + new URLSearchParams({ vpc_id: vpc }) : '')
    return startPolling(async signal => {
      try {
        const response = await managementFetch(path, { signal: AbortSignal.any([signal, AbortSignal.timeout(8000)]) })
        if (!response.ok) throw new Error('Observation history unavailable')
        const data = await response.json()
        if (!validHistory(data, stackId, vpc)) throw new Error('Invalid observation history')
        if (!signal.aborted) setResult({ ...data, scope })
      } catch {
        if (!signal.aborted) setResult(old => ({ ...(old?.scope === scope ? old : empty), scope, error: true }))
      }
      return 10_000
    }).stop
  }, [scope, stackId, vpc, revision])
  return result?.scope === scope ? result : stackId ? { records: [], loading: true } : empty
}

const headers = ['항목 · KST', '내용']
function exportHtml(item: ObservedRecord) {
  downloadHtml('incident-' + item.id + '.html', '<!doctype html><html lang="ko"><meta charset="utf-8">'
    + '<title>장애 관측 보고서</title><style>body{font:16px/1.65 system-ui;margin:32px}td,th{border-bottom:1px solid #ccd5df;text-align:left;padding:8px}</style>'
    + '<h1>장애 관측 보고서</h1>' + reportTable(headers, observedRows(item)) + '</html>')
}

async function exportSheet(item: ObservedRecord) {
  const { default: writeExcel } = await import('write-excel-file/universal')
  const sheet = reportSheet('장애 관측', [headers, ...observedRows(item)], [32, 78])
  downloadFile('incident-' + item.id + '.xlsx', await writeExcel([sheet], { fontSize: 10 }).toBlob())
}

export function ObservedRow({ item, report }: { item: ObservedRecord; report: boolean }) {
  const { title, state, usage, suspected, cause } = describe(item)
  const recovered = item.phase === 'recovered'
  const tone = recovered ? 'good' : item.category === 'incident' ? 'bad' : 'blue'
  const Icon = recovered ? Check : item.category === 'planned' ? Activity : CircleAlert
  return <li className="availability-row observed-row">
    <span className={'alert-icon ' + tone}><Icon size={16} aria-hidden="true" /></span>
    <details className="availability-event">
      <summary>
        <span className="availability-event-title">
          <strong>{title}</strong><span className={'badge tag ' + tone}>{observedNames[item.category]}</span>
          {suspected && <span className="badge tag bad">{suspected}</span>}
        </span>
        <small>{item.name} · {item.az || item.region} · {state}</small>
      </summary>
      <div className="observed-evidence">
        <small>{item.instance_id} · {item.vpc_id}</small>
        {item.events.map(event => <div key={event.at}>
          <time dateTime={event.at} className="mono">{time(event.at)}</time>
          <span>{reason(event)} · {event.source}</span>
        </div>)}
        {cause && <small>{cause}</small>}
        {item.category === 'incident' && <small>직전 90초 · {usage || '사용률 자료 없음'}</small>}
        {suspected && <small>90% 이상 3회 연속 관측{!cause && ' · 장애 원인은 추가 확인이 필요합니다.'}</small>}
        {report && <div><DownloadButtons onHtml={() => exportHtml(item)} onXlsx={() => exportSheet(item)} /></div>}
      </div>
    </details>
    <time className="mono" dateTime={item.updated_at}>{time(item.updated_at)}</time>
  </li>
}
