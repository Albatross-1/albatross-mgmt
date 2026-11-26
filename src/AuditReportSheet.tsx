import type { ColDef } from 'ag-grid-community'
import type { CustomCellRendererProps } from 'ag-grid-react'
import { Clipboard, ClipboardCheck, FileText, ListChecks, Search, Server } from 'lucide-react'
import { useMemo, useState } from 'react'
import { DataGrid } from './DataGrid'
import type { Verdict } from './auditApi'
import { counts, itemAction, itemCategory, itemCode, itemMethod, itemRecheck, itemSource, remedyCommand, reportGroups, verdicts } from './reportDocument'
import type { ReportDocument, ReportRow } from './reportDocument'
import { formatDateTime } from './time'
import { StatusMark } from './visuals'
import './reportSheet.css'

function VerdictBadge({ status }: { status: Verdict }) {
  const { label, tone } = verdicts[status]
  return <span className={`badge tag ${tone}`}><StatusMark tone={tone} />{label}</span>
}

const resultColumns: ColDef<ReportRow>[] = [
  { headerName: '코드', width: 108, minWidth: 98, cellClass: 'mono', valueGetter: ({ data }) => data && itemCode(data) },
  { field: 'title', headerName: '점검 항목', flex: 1, minWidth: 160 },
  { headerName: '중요도', width: 80, minWidth: 74, valueGetter: ({ data }) => data?.guide?.severity ?? '—' },
  {
    headerName: '판정', width: 106, minWidth: 100, valueGetter: ({ data }) => data && verdicts[data.status].label,
    cellRenderer: ({ data }: CustomCellRendererProps<ReportRow>) => data ? <VerdictBadge status={data.status} /> : null,
  },
]

const sheets = [
  { id: 'summary', label: '종합 결과', icon: FileText },
  { id: 'assets', label: '자산목록', icon: Server },
  { id: 'details', label: '상세 결과', icon: ListChecks },
] as const
type Sheet = typeof sheets[number]['id']
type ReportFilter = Verdict | 'all'

const filters: { id: ReportFilter; label: string }[] = [
  { id: 'all', label: '전체 항목' },
  { id: 'pass', label: verdicts.pass.label },
  { id: 'fail', label: verdicts.fail.label },
  { id: 'unknown', label: verdicts.unknown.label },
]

function ReportDetail({ row, assetName }: { row: ReportRow; assetName?: string }) {
  const [copied, setCopied] = useState<'plan' | 'apply'>()
  const [copyFailed, setCopyFailed] = useState(false)
  const plan = row.status === 'fail' ? remedyCommand(row) : undefined
  const apply = row.status === 'fail' ? remedyCommand(row, true) : undefined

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
    <aside className="report-detail" aria-label="선택한 항목의 상세 결과">
      <header className="report-detail-head">
        <div className="report-detail-meta">
          <code className="report-control">{itemCode(row)}</code>
          {row.guide?.severity && <span className="report-severity">중요도 {row.guide.severity}</span>}
          <VerdictBadge status={row.status} />
        </div>
        <h3>{row.title}</h3>
        <p>{[assetName, row.scope, itemCategory(row)].filter(Boolean).join(' · ')}</p>
      </header>
      {row.previous && (
        <div className="report-comparison">
          <span>이전 <VerdictBadge status={row.previous} /></span>
          <span aria-hidden="true">→</span>
          <span>현재 <VerdictBadge status={row.status} /></span>
        </div>
      )}
      <dl className="report-evidence">
        {row.guide && <div><dt>점검 방법</dt><dd>{row.guide.check}</dd></div>}
        <div><dt>현황 · 근거</dt><dd className="report-observation">{row.evidence || '저장된 근거 없음'}</dd></div>
        {row.guide && <div className="report-remedy">
          <dt>조치 방법 <small>{itemAction(row)}</small></dt>
          <dd>{row.guide.remediation}</dd>
        </div>}
        {row.guide && <div>
          <dt>재점검</dt>
          <dd>{itemRecheck(row)}</dd>
        </div>}
      </dl>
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
      {row.guide && <footer className="report-reference">{itemSource(row)} · {itemMethod(row)}</footer>}
    </aside>
  )
}

export function AuditReportSheet({ report, onPrevious }: { report: ReportDocument; onPrevious: (id: string) => void }) {
  const [sheet, setSheet] = useState<Sheet>('details')
  const [filter, setFilter] = useState<ReportFilter>('all')
  const [scope, setScope] = useState('')
  const [query, setQuery] = useState('')
  const [activeId, setActiveId] = useState<string>()
  const totals = counts(report.rows)
  const scopes = [...new Set(report.rows.map(({ scope }) => scope))]
  const names = new Map(report.assets.map((asset) => [asset.id, asset.name]))
  const rows = useMemo(() => {
    const search = query.trim().toLowerCase()
    return report.rows.filter((row) => (filter === 'all' || filter === row.status) && (!scope || row.scope === scope) &&
      (!search || `${itemCode(row)} ${row.title} ${itemCategory(row)}`.toLowerCase().includes(search)))
  }, [report.rows, filter, scope, query])
  const active = rows.find((row) => row.id === activeId) ?? rows.find((row) => row.status === 'fail') ?? rows[0]
  const filtered = filter !== 'all' || Boolean(scope) || Boolean(query.trim())
  const name = report.assets.length === 1 ? report.assets[0].name : `자산 ${report.assets.length}대`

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
            <span>{report.scope}</span>
            {report.assets.length === 1 && <span>{report.assets[0].platform}</span>}
          </div>
        </div>
        <div className="report-edition">
          <dl>
            <div><dt>보고서</dt><dd><code title={report.id}>{report.id.slice(0, 12)}</code></dd></div>
            <div><dt>점검 버전</dt><dd><code title={report.revision}>{report.revision.slice(0, 12)}</code></dd></div>
          </dl>
          {report.previousId && <button className="btn btn-text ops-button" type="button" onClick={() => onPrevious(report.previousId!)}>이전 보고서</button>}
        </div>
      </header>
      <div className="report-counts" aria-label="항목별 판정 집계">
        {filters.map(({ id, label }) => (
          <button key={id} className={`report-count report-count-${id}`} type="button" aria-pressed={sheet === 'details' && filter === id}
            onClick={() => filterBy(id)}>
            <span>{label}</span><strong>{id === 'all' ? totals.total : totals[id]}</strong>
          </button>
        ))}
      </div>
      {totals.total > 0 && <div className="report-balance" aria-hidden="true">
        {(['pass', 'fail', 'unknown'] as const).map((status) => <span key={status} className={`balance-${status}`} style={{ flex: totals[status] }} />)}
      </div>}
      <nav className="report-sheets" aria-label="보고서 양식">
        {sheets.map(({ id, label, icon: Icon }) => (
          <button type="button" key={id} aria-pressed={sheet === id} onClick={() => setSheet(id)}><Icon size={16} aria-hidden="true" />{label}</button>
        ))}
        {totals.improved > 0 && <span className="report-improved"><StatusMark tone="good" />양호 전환 {totals.improved}건</span>}
      </nav>
      {sheet === 'summary' && (
        <div className="report-table-scroll">
          <table className="report-summary-table">
            <thead><tr>{['범위', '분류', '전체', '양호', '취약', '미확인'].map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
            <tbody>{reportGroups(report.rows).map(({ scope, category, total, pass, fail, unknown }) => (
              <tr key={`${scope}-${category}`}><td>{scope}</td><td>{category}</td><td>{total}</td><td>{pass}</td><td>{fail}</td><td>{unknown}</td></tr>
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
            </div>
            <div className="report-list-head"><h3>점검 항목</h3><span>{rows.length}건</span>
              {filtered && <button className="btn btn-text ops-button" type="button" onClick={() => { setQuery(''); setScope(''); setFilter('all') }}>필터 초기화</button>}
            </div>
            <div className="report-desktop-grid">
              <DataGrid rows={rows} columns={resultColumns} label="항목별 판정" height={Math.min(548, Math.max(128, rows.length * 42 + 46))}
                onActivate={(row) => setActiveId(row.id)} activeId={active?.id} />
            </div>
            <ul className="report-mobile-list" aria-label="항목별 판정">
              {rows.map((row) => <li key={row.id}><button type="button" aria-pressed={row.id === active?.id} onClick={() => setActiveId(row.id)}>
                <span><code>{itemCode(row)}</code><strong>{row.title}</strong></span><VerdictBadge status={row.status} />
              </button></li>)}
            </ul>
          </div>
          {active ? <ReportDetail key={active.id} row={active} assetName={report.assets.length > 1 ? names.get(active.assetId) : undefined} /> :
            <p className="report-empty" role="status">조건에 맞는 점검 항목이 없습니다.</p>}
        </div>
      )}
    </section>
  )
}
