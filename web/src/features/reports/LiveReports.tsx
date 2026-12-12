import { ChevronDown, RefreshCw, Wrench } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { AuditReportSheet } from './AuditReportSheet'
import { ReportSections } from '../../AppShell'
import { auditScopeLabel, catalogHasChecks, getAuditReport, pendingRun, requestRecheck, requestRepair, useAuditCatalog, useAuditRuns } from '../audit/auditApi'
import type { AuditDetail, AuditScope } from '../audit/auditApi'
import { ReportDownloadButtons } from './ReportDownloadButtons'
import { savedReport } from './reportDocument'
import { LiveUnixFixAction, ManualFixAction } from '../audit/UnixFixAction'
import { LiveWeb16Action } from '../audit/Web16Action'

export function LiveReports({ preferredNodeId, onSelect, onAuditRequested }: {
  preferredNodeId?: string
  onSelect: (nodeId: string) => void
  onAuditRequested: (nodeId: string, scope?: AuditScope) => void
}) {
  const jobs = useAuditRuns()
  const runs = jobs.runs ?? []
  const reports = runs.filter((run) => run.state === 'succeeded')
  const selection = reports.find(({ node_id }) => node_id === preferredNodeId) ?? reports[0]
  const selectedId = selection?.id
  const { catalog } = useAuditCatalog(Boolean(selectedId), false, selectedId)
  const [detail, setDetail] = useState<AuditDetail>()
  const [loadError, setLoadError] = useState<string>()
  const [action, setAction] = useState<'repair' | 'recheck'>()
  const [actionError, setActionError] = useState<string>()
  const dialog = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    setLoadError(undefined)
    setActionError(undefined)
    if (!selectedId) return
    const controller = new AbortController()
    getAuditReport(selectedId, controller.signal)
      .then((data) => { if (!controller.signal.aborted) setDetail(data) })
      .catch((error) => { if (!controller.signal.aborted) setLoadError(error.message) })
    return () => controller.abort()
  }, [selectedId])

  const selected = detail?.node_id === selection?.node_id ? detail : undefined
  const report = selected && savedReport(selected, auditScopeLabel(catalog, selected.audit_scope))
  const latestAttempt = runs.find((run) => run.node_id === selection?.node_id)
  const hasPendingRun = latestAttempt && pendingRun(latestAttempt)
  const target = catalog?.targets.find(({ id }) => id === selected?.node_id)
  const currentCatalog = selected && selected.id === selectedId && target && catalog?.ready && catalog.revision === selected.revision && !hasPendingRun
  const canRecheck = currentCatalog && catalogHasChecks(catalog, selected.audit_scope)
  const canRepair = currentCatalog && target.allow_auditd_repair &&
    selected.report?.findings.some(({ status, remedy, guide }) => status === 'fail' && remedy === 'enable_auditd' && !guide?.fix)
  const canPlanWeb16 = target && catalog?.web16_ready && catalog.revision === selected?.revision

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
    <>
      <ReportSections />
      {(jobs.error || loadError || actionError) && <p className="subtle" role="alert">{actionError ?? loadError ?? jobs.error}</p>}
      {selection && <div className="report-toolbar">
        <label className="report-select"><span>점검 서버</span>
          <span className="select-wrap"><select className="form-control" value={selection.node_id} onChange={(event) => onSelect(event.target.value)}>
            {reports.map((run) => <option value={run.node_id} key={run.node_id}>{run.node_name} · {run.node_id}</option>)}
          </select><ChevronDown size={16} aria-hidden="true" /></span>
        </label>
        {report && <div className="button-group">
          <ReportDownloadButtons key={report.id} report={report} />
          <button className={`btn ${canRepair ? 'btn-outline' : 'btn-solid'} ops-button`} type="button" disabled={!canRecheck || Boolean(action)}
            onClick={() => void submit('recheck')}><RefreshCw size={16} aria-hidden="true" />같은 범위 재점검</button>
          {canRepair && <button className="btn btn-solid ops-button" type="button" disabled={Boolean(action)} onClick={() => dialog.current?.showModal()}><Wrench size={16} aria-hidden="true" />auditd 조치 후 재점검</button>}
        </div>}
      </div>}
      {report && latestAttempt?.state === 'failed' && <p className="subtle" role="status">
        실행 오류 · {latestAttempt.error ?? '마지막으로 완료한 결과를 표시합니다.'}
      </p>}
      {report && selected?.web16_plan_id && <p className="subtle" role="status">WEB-16 재점검 완료 · 현재 보고서 갱신</p>}
      {report && selected ? <AuditReportSheet key={selected.node_id} report={report} highlightWeb16={selected.audit_scope === 'nginx'}
        renderFix={(row) => {
          const fix = row.guide?.fix
          if (!fix || !row.guide?.fix_revision) return undefined
          if (fix.mode === 'manual') return row.status === 'fail' ? <ManualFixAction fix={fix} candidates={row.fix_candidates} /> : undefined
          if (catalog?.revision !== selected.revision || !target || (row.code === 'linux.auditd.service' && !target.allow_auditd_repair)) return undefined
          return <LiveUnixFixAction row={row} fix={fix} reportId={report.id} nodeName={selected.node_name}
            busy={Boolean(hasPendingRun || action || selected.id !== selectedId)} reloadRuns={jobs.reload} />
        }}
        renderWeb16={(row) => row.guide?.remediable && canPlanWeb16 ? <LiveWeb16Action reportId={report.id}
          nodeName={selected.node_name} evidence={row.evidence} busy={Boolean(hasPendingRun || action)} latestAttempt={latestAttempt} reloadRuns={jobs.reload} /> : undefined} /> : !loadError && (
        <section className="card panel"><p className="panel-body subtle" role="status">
          {selectedId ? '점검 결과 조회 중' : jobs.runs ? '완료된 점검 없음' : '보고서 조회 중'}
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
    </>
  )
}
