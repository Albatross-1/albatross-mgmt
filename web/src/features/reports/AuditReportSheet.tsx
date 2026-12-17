import type { ColDef } from 'ag-grid-community'
import type { CustomCellRendererProps } from 'ag-grid-react'
import { ChevronRight, CircleAlert, Clipboard, ClipboardCheck, FileText, ListChecks, Search, Server, Wrench, X } from 'lucide-react'
import { useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { RecordPager } from '../../components/RecordPager'
import { paginate } from '../../components/pagination'
import { Dialog } from '../../components/Dialog'
import { DataGrid } from '../../components/DataGrid'
import type { Verdict } from '../audit/auditApi'
import { assessmentLabels, counts, displayedVerdict, findingSummary, isWeb16, itemAction, itemAssessment, itemCategory, itemCode, itemMethod, itemRecheck, itemSource, remedyCommand, reportGroups, verdicts } from './reportDocument'
import type { ReportDocument, ReportRow } from './reportDocument'
import { formatDateTime } from '../../utils/time'
import { StatusMark } from '../../components/visuals'
import { CheckObservations } from './CheckObservations.tsx'
import { observationScope } from './checkObservations'
import type { NodeReport, NodeScope, PeerFailure } from './checkObservations'
import '../../reportSheet.css'

function VerdictBadge({ row }: { row: ReportRow }) {
  const { label, tone } = displayedVerdict(row)
  return <span className={`badge tag ${tone}`}><StatusMark tone={tone} />{label}</span>
}

const resultColumns: ColDef<ReportRow>[] = [
  { headerName: '코드', width: 108, minWidth: 98, cellClass: 'mono', valueGetter: ({ data }) => data && itemCode(data) },
  { field: 'title', headerName: '점검 항목', flex: 1, minWidth: 160 },
  { headerName: '중요도', width: 80, minWidth: 74, valueGetter: ({ data }) => data?.guide?.severity ?? '—' },
  {
    headerName: '판정', width: 126, minWidth: 122, valueGetter: ({ data }) => data && displayedVerdict(data).label,
    cellRenderer: ({ data }: CustomCellRendererProps<ReportRow>) => data ? <VerdictBadge row={data} /> : null,
  },
  {
    headerName: '', width: 95, sortable: false, resizable: false,
    cellRenderer: ({ data }: CustomCellRendererProps<ReportRow>) => data &&
      <span className="report-open-detail">상세 보기<ChevronRight size={15} aria-hidden="true" /></span>,
  },
]

const mobilePageSize = 5

const sheets = [
  { id: 'summary', label: '종합 결과', icon: FileText },
  { id: 'assets', label: '자산목록', icon: Server },
  { id: 'details', label: '상세 결과', icon: ListChecks },
] as const
type Sheet = typeof sheets[number]['id']
type ReportFilter = Verdict | 'all' | 'not_applicable'

const filters: { id: ReportFilter; label: string }[] = [
  { id: 'all', label: '전체 항목' },
  { id: 'pass', label: verdicts.pass.label },
  { id: 'fail', label: verdicts.fail.label },
  { id: 'unknown', label: verdicts.unknown.label },
  { id: 'not_applicable', label: assessmentLabels.not_applicable },
]

function ReportDetail({ row, assetName, fixAction, observations, onClose }: {
  onClose: () => void
  row: ReportRow; assetName?: string; fixAction?: ReactNode; observations?: NodeScope
}) {
  const summary = findingSummary(row)
  const dialog = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  useLayoutEffect(() => {
    dialog.current?.showModal()
  }, [])
  const EvidenceIcon = row.status === 'fail' ? CircleAlert : FileText
  const [copied, setCopied] = useState<'plan' | 'apply'>()
  const [copyFailed, setCopyFailed] = useState(false)
  const plan = row.status === 'fail' && !fixAction ? remedyCommand(row) : undefined
  const apply = row.status === 'fail' && !fixAction ? remedyCommand(row, true) : undefined

  async function copy(command: string, kind: 'plan' | 'apply') {
    setCopyFailed(false)
    try {
      await navigator.clipboard.writeText(command)
      setCopied(kind)
    } catch {
      setCopyFailed(true)
    }
  }

  return (
    <Dialog ref={dialog} className="report-detail" aria-labelledby={titleId}
      onClose={(event) => { if (event.target === event.currentTarget) onClose() }}>
      <header className="report-detail-head">
        <div className="report-detail-top">
          <div className="report-detail-meta">
            <VerdictBadge row={row} />
            <code className="report-control">{itemCode(row)}</code>
            {row.guide?.severity && <span className="report-severity">중요도 {row.guide.severity}</span>}
          </div>
          <button type="button" className="btn btn-text ops-button report-detail-close" autoFocus
            onClick={() => dialog.current?.close()} aria-label="상세 결과 닫기"><X size={20} aria-hidden="true" /></button>
        </div>
        <h3 id={titleId}>{row.title}</h3>
        {assetName && <span className="report-detail-asset">{assetName}</span>}
      </header>
      <div className="report-reading">
        <dl className="report-facts">
          <div className={'report-finding ' + displayedVerdict(row).tone}>
            <dt><EvidenceIcon size={16} aria-hidden="true" />{summary.label}</dt>
            <dd className="report-observation">{summary.evidence}</dd>
          </div>
        </dl>
        <CheckObservations scope={observations} />
        <dl className="report-facts report-facts-after">
          {summary.remedy && <div>
            <dt><Wrench size={16} aria-hidden="true" />조치 방법</dt>
            <dd>{summary.remedy}</dd>
          </div>}
          {summary.check && <div>
            <dt><ClipboardCheck size={16} aria-hidden="true" />확인 방법</dt>
            <dd>{summary.check}</dd>
          </div>}
        </dl>
        <details className="report-more">
          <summary>점검 기준과 출처</summary>
          <dl className="report-extra">
            <div><dt>점검 범위</dt><dd>{row.scope} · {itemCategory(row)}</dd></div>
            {itemAssessment(row) && <div><dt>판정 방식</dt><dd>{itemMethod(row)}</dd></div>}
            {row.guide && !summary.check && <div><dt>점검 기준</dt><dd>{row.guide.check}</dd></div>}
            {row.guide && !summary.remedy && <div><dt>취약 시 조치</dt><dd>{row.guide.remediation}</dd></div>}
            {row.status === 'fail' && row.guide && <>
              <div><dt>조치 방식</dt><dd>{itemAction(row)}</dd></div>
              <div><dt>재점검</dt><dd>{itemRecheck(row)}</dd></div>
            </>}
            {(row.guide || row.cce) && <div><dt>출처</dt><dd>{itemSource(row)}</dd></div>}
          </dl>
        </details>
      </div>
      <footer className="report-detail-footer">
        {fixAction}
        {row.checked_at && <time dateTime={row.checked_at}>점검 {formatDateTime(Date.parse(row.checked_at))} KST</time>}
      </footer>
      {plan && apply && (
        <details className="report-command">
          <summary>항목별 Ansible 명령</summary>
          {([['plan', '변경 계획', plan], ['apply', '조치 실행', apply]] as const).map(([kind, label, command]) => (
            <div className="report-command-row" key={kind}>
              <div><strong>{label}</strong><button type="button" className="btn btn-text ops-button" onClick={() => void copy(command, kind)}>
                {copied === kind ? <ClipboardCheck size={16} aria-hidden="true" /> : <Clipboard size={16} aria-hidden="true" />}
                {copied === kind ? '복사됨' : '복사'}
              </button></div>
              <code>{command}</code>
            </div>
          ))}
          {copyFailed && <p role="status">명령을 선택해 직접 복사할 수 있습니다.</p>}
        </details>
      )}
    </Dialog>
  )
}

export function AuditReportSheet({ report, highlightWeb16, renderWeb16, renderFix, peers, failedPeers, peersPending }: {
  report: ReportDocument; highlightWeb16?: boolean; renderWeb16?: (row: ReportRow) => ReactNode
  renderFix?: (row: ReportRow) => ReactNode
  /** 같은 항목을 점검했을 수 있는 다른 노드의 최신 보고서. DBMS 항목 상세의 '다른 DB 노드 비교'에 쓴다. */
  peers?: NodeReport[]
  /** 보고서를 불러오지 못한 다른 DB 노드. 비교 줄에 '불러오지 못함'으로 표시한다. */
  failedPeers?: PeerFailure[]
  peersPending?: boolean
}) {
  const [sheet, setSheet] = useState<Sheet>('details')
  const [filter, setFilter] = useState<ReportFilter>('all')
  const [scope, setScope] = useState('')
  const [method, setMethod] = useState('')
  const [query, setQuery] = useState('')
  const [activeId, setActiveId] = useState<string>()
  const [detailId, setDetailId] = useState<string>()
  const totals = counts(report.rows)
  const scopes = [...new Set(report.rows.map(({ scope }) => scope))]
  const names = new Map(report.assets.map((asset) => [asset.id, asset.name]))
  const rows = useMemo(() => {
    const search = query.trim().toLowerCase()
    return report.rows.filter((row) => (filter === 'all' || filter === (itemAssessment(row) === 'not_applicable' ? 'not_applicable' : row.status)) &&
      (!method || itemAssessment(row) === method) && (!scope || row.scope === scope) &&
      (!search || `${itemCode(row)} ${row.title} ${itemCategory(row)}`.toLowerCase().includes(search)))
  }, [report.rows, filter, scope, method, query])
  // The inspection stays on this exact finding even if a recheck changes its verdict and the filter hides it.
  const inspecting = detailId ? report.rows.find((row) => row.id === detailId) : undefined
  if (detailId && !inspecting) setDetailId(undefined)
  const active = rows.find((row) => row.id === activeId) ?? (highlightWeb16 ? rows.find(isWeb16) : undefined) ?? rows.find((row) => row.status === 'fail') ?? rows[0]
  const activeIndex = rows.findIndex((row) => row.id === active?.id)
  const mobile = paginate(rows, Math.floor(activeIndex / mobilePageSize), mobilePageSize)
  const filtered = filter !== 'all' || Boolean(scope) || Boolean(method) || Boolean(query.trim())
  const name = report.assets.length === 1 ? report.assets[0].name : `자산 ${report.assets.length}대`
  const assetReports = useMemo(() => report.assets.map((asset): NodeReport => ({
    id: asset.id, name: asset.name, role: asset.role, instanceId: asset.instanceId,
    findings: report.rows.filter(({ assetId }) => assetId === asset.id),
  })), [report])
  const activeAsset = inspecting && assetReports.find(({ id }) => id === inspecting.assetId)
  const observations = inspecting && activeAsset
    ? observationScope(activeAsset, inspecting.code, inspecting.scope, [...assetReports, ...(peers ?? [])], failedPeers, peersPending)
    : undefined

  function inspect(row: ReportRow) {
    setActiveId(row.id)
    setDetailId(row.id)
  }

  function filterBy(value: ReportFilter) {
    setFilter(value)
    setSheet('details')
  }

  return (
    <section className="report-file" aria-label="취약점 상세 결과 보고서">
      <header className="report-cover">
        <div>
          <div className="report-cover-label"><FileText size={16} aria-hidden="true" />취약점 상세 결과{report.demo && <span>데모</span>}</div>
          <h2>{name}</h2>
          <div className="report-cover-meta">
            <time dateTime={new Date(report.createdAt).toISOString()}>{formatDateTime(report.createdAt)} KST</time>
            <span>최근 점검 범위 · {report.scope}</span>
            {report.assets.length === 1 && <span>{report.assets[0].platform}</span>}
          </div>
        </div>
        <div className="report-edition">
          <dl>
            <div><dt>보고서</dt><dd><code title={report.id}>{report.id.slice(0, 12)}</code></dd></div>
            <div><dt>점검 버전</dt><dd><code title={report.revision}>{report.revision.slice(0, 12)}</code></dd></div>
          </dl>
        </div>
      </header>
      <div className={`report-counts${totals.not_applicable ? ' report-counts-with-na' : ''}`} aria-label="항목별 판정 집계">
        {filters.filter(({ id }) => id !== 'not_applicable' || totals.not_applicable > 0).map(({ id, label }) => (
          <button key={id} className={`report-count report-count-${id}`} type="button" aria-pressed={sheet === 'details' && filter === id}
            onClick={() => filterBy(id)}>
            <span>{label}</span><strong>{id === 'all' ? totals.total : totals[id]}</strong>
          </button>
        ))}
      </div>
      {totals.total > 0 && <div className="report-balance" aria-hidden="true">
        {(['pass', 'fail', 'unknown', 'not_applicable'] as const).map((status) => <span key={status} className={`balance-${status}`} style={{ flex: totals[status] }} />)}
      </div>}
      <nav className="report-sheets" aria-label="보고서 양식">
        {sheets.map(({ id, label, icon: Icon }) => (
          <button type="button" key={id} aria-pressed={sheet === id} onClick={() => setSheet(id)}><Icon size={16} aria-hidden="true" />{label}</button>
        ))}
      </nav>
      {sheet === 'summary' && (
        <div className="report-table-scroll">
          <table className="report-summary-table">
            <thead><tr>{['범위', '분류', '전체', '양호', '취약', '미확인', '해당 없음'].map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
            <tbody>{reportGroups(report.rows).map(({ scope, category, total, pass, fail, unknown, not_applicable }) => (
              <tr key={`${scope}-${category}`}><td>{scope}</td><td>{category}</td><td>{total}</td><td>{pass}</td><td>{fail}</td><td>{unknown}</td><td>{not_applicable}</td></tr>
            ))}</tbody>
          </table>
        </div>
      )}
      {sheet === 'assets' && (
        <div className="report-table-scroll">
          <table className="report-assets-table">
            <thead><tr>{['호스트명', '자산 ID', 'IP 주소', '운영체제', '발견한 서비스'].map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
            <tbody>{report.assets.map((asset) => <tr key={asset.id}>
              <th scope="row">{asset.name}</th><td><code>{asset.id}</code></td><td><code>{asset.address ?? '—'}</code></td>
              <td>{asset.platform}</td><td>{asset.services.join(', ') || '—'}</td>
            </tr>)}</tbody>
          </table>
        </div>
      )}
      {sheet === 'details' && (
        <div className="report-inspector">
          <div className="report-list">
            <div className="report-list-filters">
              <label className="report-search"><Search size={16} aria-hidden="true" /><span className="visually-hidden">점검 항목 검색</span>
                <input className="form-control" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="코드 또는 항목 검색" />
              </label>
              {scopes.length > 1 && <label>
                <span className="visually-hidden">점검 범위 필터</span>
                <select className="form-select" value={scope} onChange={(event) => setScope(event.target.value)}>
                  <option value="">모든 범위</option>{scopes.map((name) => <option key={name}>{name}</option>)}
                </select>
              </label>}
              <label>
                <span className="visually-hidden">판정 방식 필터</span>
                <select className="form-select" value={method} onChange={(event) => setMethod(event.target.value)}>
                  <option value="">모든 판정 방식</option>
                  {Object.entries(assessmentLabels).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
                </select>
              </label>
            </div>
            <div className="report-list-head"><h3>점검 항목</h3><span>{rows.length}건</span>
              {filtered && <button className="btn btn-text ops-button" type="button" onClick={() => { setQuery(''); setScope(''); setMethod(''); setFilter('all') }}>필터 초기화</button>}
            </div>
            <div className="report-desktop-grid">
              <DataGrid rows={rows} columns={resultColumns} label="항목별 판정" height={Math.min(548, Math.max(128, rows.length * 42 + 46))}
                onActivate={inspect} activeId={active?.id} />
            </div>
            {rows.length > 0 && <div className="report-mobile-results">
              <RecordPager label="점검 항목" page={mobile.page} pages={mobile.pages}
                onPage={(page) => setActiveId(rows[page * mobilePageSize]?.id)} />
              <ul className="report-mobile-list" aria-label="항목별 판정">
                {mobile.items.map((row) => <li key={row.id}><button type="button" aria-haspopup="dialog" data-current={row.id === active?.id} onClick={() => inspect(row)}>
                  <span><code>{itemCode(row)}</code><strong>{row.title}</strong></span><VerdictBadge row={row} /><ChevronRight size={16} aria-hidden="true" />
                </button></li>)}
              </ul>
            </div>}
          </div>
          {inspecting && <ReportDetail key={inspecting.id} row={inspecting} assetName={names.get(inspecting.assetId)}
            onClose={() => setDetailId(undefined)} observations={observations}
            fixAction={renderWeb16 && isWeb16(inspecting) && inspecting.status === 'fail' ? renderWeb16(inspecting) : renderFix?.(inspecting)} />}
          {!rows.length && <p className="report-empty" role="status">조건에 맞는 점검 항목이 없습니다.</p>}
        </div>
      )}
    </section>
  )
}
