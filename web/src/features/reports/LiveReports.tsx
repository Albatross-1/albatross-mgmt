import { ChevronDown, FileText, RefreshCw, Server, Wrench } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { AuditReportSheet } from './AuditReportSheet'
import { LoadingPanel } from '../../components/PanelLoading'
import { ReportSections } from '../../AppShell'
import { auditScopeLabel, catalogHasChecks, getAuditReport, pendingRun, requestRecheck, requestRepair, useAuditCatalog } from '../audit/auditApi'
import { useAuditRuns } from '../audit/AuditRunsProvider'
import type { AuditDetail, AuditScope } from '../audit/auditApi'
import { ReportDownloadButtons } from './ReportDownloadButtons'
import { itemAssessment, latestReportsByNode, savedReport } from './reportDocument'
import { FixAction } from '../audit/FixAction'
import { failedDbPeers, hasCheckObservations, nodeReport } from './checkObservations'
import type { NodeReport } from './checkObservations'

export function LiveReports({ preferredNodeId, onSelect, onAuditRequested }: {
  preferredNodeId?: string
  onSelect: (nodeId: string) => void
  onAuditRequested: (nodeId: string, scope?: AuditScope) => void
}) {
  const jobs = useAuditRuns()
  const runs = jobs.runs ?? []
  const reports = latestReportsByNode(runs)
  const [detail, setDetail] = useState<AuditDetail>()
  // A completed scan on another server must not replace the report being read.
  const selection = reports.find(({ node_id }) => node_id === (preferredNodeId ?? detail?.node_id)) ?? reports[0]
  const selectedId = selection?.id
  const nodeId = selection?.node_id
  const [retry, setRetry] = useState(0)
  const { catalog } = useAuditCatalog(Boolean(selectedId), false, selectedId)
  const [loadError, setLoadError] = useState<string>()
  const [action, setAction] = useState<'repair' | 'recheck'>()
  const [actionError, setActionError] = useState<string>()
  const dialog = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    dialog.current?.close()
    setLoadError(undefined)
    setActionError(undefined)
    if (!selectedId) return
    const controller = new AbortController()
    getAuditReport(selectedId, controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return
        if (data.id !== selectedId || data.node_id !== nodeId || !data.report) {
          throw new Error('선택한 서버의 점검 결과를 확인할 수 없습니다.')
        }
        setDetail(data)
      })
      .catch((error) => { if (!controller.signal.aborted) setLoadError(error.message) })
    return () => controller.abort()
  }, [selectedId, nodeId, retry])

  const selected = detail?.node_id === selection?.node_id ? detail : undefined
  const instanceIds = new Map(catalog?.targets.map(({ id, instance_id }) => [id, instance_id ?? null]))
  const report = selected && savedReport(selected, auditScopeLabel(catalog, selected.audit_scope), instanceIds.get(selected.node_id))
  // 현재 상태 표가 있는 보고서를 읽을 때만 다른 서버의 최신 보고서를 불러와 같은 DBMS 항목을 노드별로 보여 준다.
  const wantsPeers = Boolean(selected?.report?.findings.some(
    (item) => item.scope.toLowerCase() === 'postgresql' && hasCheckObservations(item),
  ))
  const peerRuns = wantsPeers ? reports.filter(({ node_id }) => node_id !== selected?.node_id) : []
  const peerKey = peerRuns.map(({ id }) => id).join(',')
  const [peerDetails, setPeerDetails] = useState<{ key: string; details: AuditDetail[] }>()
  useEffect(() => {
    if (!peerKey) return
    const controller = new AbortController()
    const ids = peerKey.split(',')
    Promise.allSettled(ids.map((id) => getAuditReport(id, controller.signal))).then((results) => {
      if (controller.signal.aborted) return
      const details = results.flatMap((result, index) => result.status === 'fulfilled' && result.value.id === ids[index] ? [result.value] : [])
      setPeerDetails({ key: peerKey, details })
    })
    return () => controller.abort()
  }, [peerKey])
  const loadedPeers = peerKey && peerDetails?.key === peerKey ? peerDetails : undefined
  const peers = loadedPeers?.details.flatMap((item) => nodeReport(item, instanceIds.get(item.node_id)) ?? []) as NodeReport[] | undefined
  const failedPeers = loadedPeers ? failedDbPeers(peerRuns, loadedPeers.details) : undefined
  const peersPending = Boolean(peerKey) && !loadedPeers
  const loadingRuns = !jobs.runs && !jobs.error
  const latestAttempt = runs.find((run) => run.node_id === selection?.node_id)
  const hasPendingRun = latestAttempt && pendingRun(latestAttempt)
  const target = catalog?.targets.find(({ id }) => id === selected?.node_id)
  const currentCatalog = selected && selected.id === selectedId && target && catalog?.ready && catalog.revision === selected.revision && !hasPendingRun
  const canRecheck = currentCatalog && catalogHasChecks(catalog, selected.audit_scope)
  const canRepair = currentCatalog && target.allow_auditd_repair &&
    selected.report?.findings.some(({ status, remedy, guide }) => status === 'fail' && remedy === 'enable_auditd' && !guide?.fix)

  function retryRead() {
    if (jobs.error) jobs.reload()
    if (loadError) setRetry((value) => value + 1)
  }

  async function submit(kind: 'repair' | 'recheck') {
    if (!selected || action || !(kind === 'repair' ? canRepair : canRecheck)) return
    setAction(kind)
    setActionError(undefined)
    dialog.current?.close()
    try {
      const request = kind === 'repair' ? requestRepair : requestRecheck
      const run = await request(selected.id)
      jobs.track([run])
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
      {(jobs.error || loadError || actionError) && <div className="report-read-error" role="alert">
        <span>{actionError ?? loadError ?? jobs.error}{report && loadError && ' 마지막으로 확인한 보고서를 표시합니다.'}</span>
        {(jobs.error || loadError) && <button type="button" className="btn btn-text ops-button" onClick={retryRead}>
          <RefreshCw size={15} aria-hidden="true" />다시 조회
        </button>}
      </div>}
      {(selection || loadingRuns) && <div className="card panel report-toolbar report-controls">
        <label className="report-select">
          <span className="report-select-heading"><Server size={16} aria-hidden="true" />점검 서버
            {selection && <small aria-hidden="true">{reports.length}대</small>}
          </span>
          <span className="select-wrap">
            <select className="form-control" value={nodeId ?? ''} disabled={!selection || Boolean(action)}
              onChange={(event) => onSelect(event.target.value)}>
              {loadingRuns && <option value="">서버 목록 조회 중</option>}
              {reports.map((run) => <option value={run.node_id} key={run.node_id}>{run.node_name} · {run.node_id}</option>)}
            </select>
            <ChevronDown size={16} aria-hidden="true" />
          </span>
        </label>
        {report ? <div className="report-options">
          <ReportDownloadButtons key={report.id} report={report} />
          <button className={`btn ${canRepair ? 'btn-outline' : 'btn-solid'} ops-button`} type="button" disabled={!canRecheck || Boolean(action)}
            onClick={() => void submit('recheck')}><RefreshCw size={16} aria-hidden="true" />같은 범위 재점검</button>
          {canRepair && <button className="btn btn-solid ops-button" type="button" disabled={Boolean(action)} onClick={() => dialog.current?.showModal()}><Wrench size={16} aria-hidden="true" />auditd 조치 후 재점검</button>}
        </div> : !loadError && <div className="report-options report-options-loading" aria-hidden="true"><i /><i /><i /></div>}
      </div>}
      {report && latestAttempt?.state === 'failed' && <p className="subtle" role="status">
        최근 점검 실패{latestAttempt.error && ' · ' + latestAttempt.error} — 마지막으로 완료한 보고서입니다.
      </p>}
      {report && selected?.id !== selectedId && !loadError && <p className="subtle" role="status">새 결과를 불러오는 동안 이전 보고서를 표시합니다.</p>}
      {report && selected?.web16_plan_id && selected.id === selectedId && <p className="subtle" role="status">WEB-16 재점검 완료 · 현재 보고서 갱신</p>}
      {report && selected ? <AuditReportSheet key={selected.node_id} report={report} highlightWeb16={selected.audit_scope === 'nginx'}
        peers={peers} failedPeers={failedPeers} peersPending={peersPending}
        renderFix={(row) => {
          const fix = row.guide?.fix
          if (!fix) return undefined
          if (row.status === 'unknown' && itemAssessment(row) !== 'manual') return undefined
          if (row.status === 'pass' && fix.mode === 'manual') return undefined
          const executable = row.guide?.fix_revision && catalog?.revision === selected.revision && target &&
            (row.code !== 'linux.auditd.service' || target.allow_auditd_repair)
          if (row.status === 'pass' && !executable) return undefined
          return <FixAction executable={Boolean(executable)} row={row} fix={fix} reportId={report.id} nodeName={selected.node_name}
            onRecheck={canRecheck ? () => void submit('recheck') : undefined}
            busy={Boolean(hasPendingRun || action || selected.id !== selectedId)} onReportRefresh={jobs.followReport} />
        }} /> : !loadError && (
        selectedId || loadingRuns
          ? <LoadingPanel label={selectedId ? '점검 결과 조회 중' : '보고서 조회 중'} count={13} />
          : jobs.runs && <section className="card panel report-no-results" role="status">
            <FileText size={22} aria-hidden="true" />
            <strong>{runs.some(pendingRun) ? '점검을 마치면 보고서가 표시됩니다.' : '아직 완료된 점검이 없습니다.'}</strong>
            <a href="#audit">CCE 점검 보기</a>
          </section>
      )}
        <dialog ref={dialog} className="report-action-dialog" aria-labelledby="live-repair-title">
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
