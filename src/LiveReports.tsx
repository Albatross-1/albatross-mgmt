import { ChevronDown, RefreshCw, Wrench } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { AuditReportSheet } from './AuditReportSheet'
import { auditScopeLabel, coversLinux, getAuditReport, getCatalog, pendingRun, requestRecheck, requestRepair, useAuditHistory } from './auditApi'
import type { AuditDetail, AuditScope, Catalog } from './auditApi'
import { ReportDownloadButtons } from './ReportDownloadButtons'
import { savedReport } from './reportDocument'
import { formatDateTime } from './time'

export function LiveReports({ preferredId, onSelect, onAuditRequested }: {
  preferredId?: string
  onSelect: (id: string) => void
  onAuditRequested: (nodeId: string, scope?: AuditScope) => void
}) {
  const history = useAuditHistory()
  const runs = history.runs ?? []
  const reports = runs.filter((run) => run.state === 'succeeded')
  const selectedId = preferredId ?? reports[0]?.id
  const [detail, setDetail] = useState<AuditDetail>()
  const [catalog, setCatalog] = useState<Catalog>()
  const [loadError, setLoadError] = useState<string>()
  const [action, setAction] = useState<'repair' | 'recheck'>()
  const [actionError, setActionError] = useState<string>()
  const dialog = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    if (!selectedId) return
    const controller = new AbortController()
    setLoadError(undefined)
    setActionError(undefined)
    getAuditReport(selectedId, controller.signal)
      .then((data) => { if (!controller.signal.aborted) setDetail(data) })
      .catch((error) => { if (!controller.signal.aborted) setLoadError(error.message) })
    return () => controller.abort()
  }, [selectedId])

  useEffect(() => {
    const controller = new AbortController()
    getCatalog(controller.signal)
      .then((result) => { if (!controller.signal.aborted) setCatalog(result) })
      .catch(() => {})
    return () => controller.abort()
  }, [])

  const selected = detail?.id === selectedId ? detail : undefined
  const currentForNode = reports.find((run) => run.node_id === selected?.node_id && coversLinux(run))
  const report = selected && savedReport(selected, auditScopeLabel(catalog, selected.audit_scope))
  const hasPendingRun = runs.some((run) => run.node_id === selected?.node_id && pendingRun(run))
  const target = catalog?.targets.find(({ id }) => id === selected?.node_id)
  const canRecheck = selected && target && catalog?.ready && catalog.revision === selected.revision && !hasPendingRun
  const canRepair = canRecheck && selected.id === currentForNode?.id && target.allow_auditd_repair &&
    selected.report?.findings.some(({ status, remedy }) => status === 'fail' && remedy === 'enable_auditd')
  const selectedInList = reports.some((run) => run.id === selectedId)

  async function submit(kind: 'repair' | 'recheck') {
    if (!selected) return
    setAction(kind)
    setActionError(undefined)
    dialog.current?.close()
    try {
      const request = kind === 'repair' ? requestRepair : requestRecheck
      const run = await request(selected.id)
      onAuditRequested(run.node_id, run.audit_scope)
    } catch (error) {
      setActionError(error instanceof Error ? error.message : '점검 작업을 요청하지 못했습니다.')
    } finally {
      setAction(undefined)
    }
  }

  return (
    <div className="page report-page">
      <header className="page-heading"><h1 tabIndex={-1}>점검 보고서</h1></header>
      {(history.error || loadError || actionError) && <p className="subtle" role="alert">{actionError ?? loadError ?? history.error}</p>}
      {(reports.length > 0 || selected) && <div className="report-toolbar">
        <label className="report-select"><span>보고서 선택</span>
          <span className="select-wrap"><select className="form-control" value={selectedId ?? ''} onChange={(event) => onSelect(event.target.value)}>
            {selected && !selectedInList && <option value={selected.id}>{selected.node_name} · {selected.id.slice(0, 8)}</option>}
            {reports.map((run) => <option value={run.id} key={run.id}>{run.node_name} · {formatDateTime(Date.parse(run.finished_at ?? run.requested_at))}</option>)}
          </select><ChevronDown size={16} aria-hidden="true" /></span>
        </label>
        {report && <div className="button-group">
          <ReportDownloadButtons key={report.id} report={report} />
          <button className={`btn ${canRepair ? 'btn-outline' : 'btn-solid'} ops-button`} type="button" disabled={!canRecheck || Boolean(action)}
            onClick={() => void submit('recheck')}><RefreshCw size={16} aria-hidden="true" />같은 범위 재점검</button>
          {canRepair && <button className="btn btn-solid ops-button" type="button" disabled={Boolean(action)} onClick={() => dialog.current?.showModal()}><Wrench size={16} aria-hidden="true" />auditd 조치 후 재점검</button>}
        </div>}
      </div>}
      {report ? <AuditReportSheet key={report.id} report={report} onPrevious={onSelect} /> : !loadError && (
        <section className="card panel"><p className="panel-body subtle" role="status">
          {selectedId ? '점검 결과 조회 중' : history.runs ? '저장된 보고서 없음' : '보고서 조회 중'}
        </p></section>
      )}
        <dialog ref={dialog} aria-labelledby="live-repair-title">
          <h2 id="live-repair-title">감사 서비스 조치 및 재점검</h2>
          <p><strong>{selected?.node_name}</strong>의 auditd가 없으면 설치합니다. 서비스를 활성화하고 시작한 뒤 재점검합니다.</p>
          <form method="dialog" className="button-group">
            <button className="btn btn-outline ops-button" autoFocus>취소</button>
            <button className="btn btn-solid ops-button" type="button" onClick={() => void submit('repair')}>조치 실행</button>
          </form>
        </dialog>
    </div>
  )
}
