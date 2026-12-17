import { useEffect, useState } from 'react' /* 실제 장애에 필요한 React 기능을 불러온다 */
import { Activity, Check, CircleAlert } from 'lucide-react' /* 실제 장애에 쓸 아이콘을 선택한다 */
import { managementFetch } from '../../api/client' /* 실제 장애에 필요한 client 모듈을 불러온다 */
import { startPolling } from '../../observations/polling' /* 실제 장애에 필요한 polling 모듈을 불러온다 */
import { DownloadButtons } from '../reports/ReportDownloadButtons' /* 실제 장애에 필요한 ReportDownloadButtons 모듈을 불러온다 */
import { downloadFile, downloadHtml } from '../reports/reportDownload' /* 실제 장애에 필요한 reportDownload 모듈을 불러온다 */
import { reportSheet, reportTable } from '../reports/reportExports' /* 실제 장애에 필요한 reportExports 모듈을 불러온다 */
import { describe, observedNames, observedRows, reason, time, validHistory } from './observedIncident' /* 실제 장애에 필요한 observedIncident 모듈을 불러온다 */
import type { ObservedHistory, ObservedRecord } from './observedIncident' /* observedIncident에서 타입 정보만 가져온다 */

const empty: ObservedHistory = { records: [] } /* 실제 장애의 비어 있는을 정한다 */
export function useObservedIncidents(stackId: string | undefined, vpc: string | null, revision: number): ObservedHistory { /* 실제 장애에서 관측 사고 목록을 관리한다 */
  const scope = JSON.stringify([stackId, vpc]) /* stringify 호출 결과를 범위 값으로 사용한다 */
  const [result, setResult] = useState<ObservedHistory & { scope: string }>() /* 결과를 화면 상태로 두고 갱신 함수를 받는다 */
  useEffect(() => { /* 실제 장애 상태와 외부 동작을 동기화한다 */
    if (!stackId) return /* 실제 장애의 스택 식별자 조건을 검사한다 */
    const path = '/api/stacks/' + encodeURIComponent(stackId) + '/observed-incidents' /* 경로를 현재 값에 맞춰 구성한다 */
      + (vpc ? '?' + new URLSearchParams({ vpc_id: vpc }) : '') /* VPC를 useObservedIncidents 처리에 사용한다 */
    return startPolling(async signal => { /* startPolling 호출 결과를 반환한다 */
      try { /* 실제 장애 작업 중 발생할 예외를 이 범위에서 처리한다 */
        const response = await managementFetch(path, { signal: AbortSignal.any([signal, AbortSignal.timeout(8000)]) }) /* 비동기 작업을 마친 뒤 응답을 받는다 */
        if (!response.ok) throw new Error('Observation history unavailable') /* HTTP 응답이 성공 범위인지 확인한다 */
        const data = await response.json() /* 비동기 작업을 마친 뒤 데이터를 받는다 */
        if (!validHistory(data, stackId, vpc)) throw new Error('Invalid observation history') /* 실제 장애의 스택 식별자 조건을 검사한다 */
        if (!signal.aborted) setResult({ ...data, scope }) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } catch { /* 실제 장애에서 처리 중 발생한 오류를 받아 처리한다 */
        if (!signal.aborted) setResult(old => ({ ...(old?.scope === scope ? old : empty), scope, error: true })) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } /* useObservedIncidents의 처리 범위를 닫는다 */
      return 10_000 /* 10_000를 호출부에 반환한다 */
    }).stop /* useObservedIncidents의 처리 단계를 마친다 */
  }, [scope, stackId, vpc, revision]) /* 실제 장애에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
  return result?.scope === scope ? result : stackId ? { records: [], loading: true } : empty /* 실제 장애의 조건 충족 여부를 반환한다 */
} /* useObservedIncidents의 처리 범위를 닫는다 */

const headers = ['항목 · KST', '내용'] /* 실제 장애의 헤더를 정한다 */
function exportHtml(item: ObservedRecord) { /* 실제 장애에서 HTML을 내보낸다 */
  downloadHtml('incident-' + item.id + '.html', '<!doctype html><html lang="ko"><meta charset="utf-8">' /* 실제 장애에서 downloadHtml을 호출한다 */
    + '<title>장애 관측 보고서</title><style>body{font:16px/1.65 system-ui;margin:32px}td,th{border-bottom:1px solid #ccd5df;text-align:left;padding:8px}</style>' /* ‘장애 관측 보고서’ 문구를 실제 장애에 포함한다 */
    + '<h1>장애 관측 보고서</h1>' + reportTable(headers, observedRows(item)) + '</html>') /* ‘장애 관측 보고서’ 문구를 실제 장애에 포함한다 */
} /* exportHtml의 처리 범위를 닫는다 */

async function exportSheet(item: ObservedRecord) { /* 실제 장애에서 sheet을 내보낸다 */
  const { default: writeExcel } = await import('write-excel-file/universal') /* 비동기 작업을 마친 뒤 default: writeExcel을 받는다 */
  const sheet = reportSheet('장애 관측', [headers, ...observedRows(item)], [32, 78]) /* reportSheet 호출 결과를 sheet 값으로 사용한다 */
  downloadFile('incident-' + item.id + '.xlsx', await writeExcel([sheet], { fontSize: 10 }).toBlob()) /* 실제 장애에서 downloadFile를 호출한다 */
} /* exportSheet의 처리 범위를 닫는다 */

export function ObservedRow({ item, report }: { item: ObservedRecord; report: boolean }) { /* 실제 장애의 ObservedRow를 화면에 구성한다 */
  const { title, state, usage, suspected, cause } = describe(item) /* describe 호출 결과를 제목 값으로 사용한다 */
  const recovered = item.phase === 'recovered' /* recovered 값을 결정할 조건을 비교한다 */
  const tone = recovered ? 'good' : item.category === 'incident' ? 'bad' : 'blue' /* 상태 색상 값을 결정할 조건을 비교한다 */
  const Icon = recovered ? Check : item.category === 'planned' ? Activity : CircleAlert /* 아이콘 값을 결정할 조건을 비교한다 */
  return <li className="availability-row observed-row">{/* 실제 장애 목록 항목을 배치한다 */}
    <span className={'alert-icon ' + tone}><Icon size={16} aria-hidden="true" /></span>{/* 실제 장애의 장식 요소를 화면 읽기 순서에서 뺀다 */}
    <details className="availability-event">{/* 실제 장애 상세 영역을 배치한다 */}
      <summary>{/* 실제 장애 펼침 제목을 배치한다 */}
        <span className="availability-event-title">{/* 실제 장애 문구를 배치한다 */}
          <strong>{title}</strong><span className={'badge tag ' + tone}>{observedNames[item.category]}</span>{/* 제목을 강조 문구에 표시한다 */}
          {suspected && <span className="badge tag bad">{suspected}</span>}{/* 표시 조건에 맞는 실제 장애 내용만 렌더링한다 */}
        </span>{/* 실제 장애 문구를 닫는다 */}
        <small>{item.name} · {item.az || item.region} · {state}</small>{/* item.name를 보조 설명에 표시한다 */}
      </summary>{/* 실제 장애 펼침 제목을 닫는다 */}
      <div className="observed-evidence">{/* 실제 장애 영역을 배치한다 */}
        <small>{item.instance_id} · {item.vpc_id}</small>{/* item.instance_id를 보조 설명에 표시한다 */}
        {item.events.map(event => <div key={event.at}>{/* item.events을 순서대로 화면에 표시한다 */}
          <time dateTime={event.at} className="mono">{time(event.at)}</time>{/* 실제 장애 시각을 배치한다 */}
          <span>{reason(event)} · {event.source}</span>{/* 실제 장애 문구를 배치한다 */}
        </div>)}{/* 실제 장애 영역을 닫는다 */}
        {cause && <small>{cause}</small>}{/* 표시 조건에 맞는 실제 장애 내용만 렌더링한다 */}
        {item.category === 'incident' && <small>직전 90초 · {usage || '사용률 자료 없음'}</small>}{/* 표시 조건에 맞는 실제 장애 내용만 렌더링한다 */}
        {suspected && <small>90% 이상 3회 연속 관측{!cause && ' · 장애 원인은 추가 확인이 필요합니다.'}</small>}{/* 표시 조건에 맞는 실제 장애 내용만 렌더링한다 */}
        {report && <div><DownloadButtons onHtml={() => exportHtml(item)} onXlsx={() => exportSheet(item)} /></div>}{/* 표시 조건에 맞는 실제 장애 내용만 렌더링한다 */}
      </div>{/* 실제 장애 영역을 닫는다 */}
    </details>{/* 실제 장애 상세 영역을 닫는다 */}
    <time className="mono" dateTime={item.updated_at}>{time(item.updated_at)}</time>{/* 실제 장애 시각을 배치한다 */}
  </li> /* 실제 장애 목록 항목을 닫는다 */
} /* ObservedRow의 처리 범위를 닫는다 */
