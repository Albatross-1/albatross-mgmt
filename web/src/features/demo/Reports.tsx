import { Dialog } from '../../components/Dialog'
import { ChevronDown, ShieldCheck, Wrench } from 'lucide-react'
import { useRef, useState } from 'react'
import { AuditReportSheet } from '../reports/AuditReportSheet'
import { ReportSections } from '../../AppShell'
import { demoDbmsNodes, demoScopeLabels, formatDateTime, osForNode } from './demo'
import type { DemoWeb16, Report, ServerNode } from './demo'
import { ReportDownloadButtons } from '../reports/ReportDownloadButtons'
import type { ReportDocument } from '../reports/reportDocument'
import { Web16Action } from '../audit/Web16Action'

type ReportsProps = {
  nodes: ServerNode[]
  remediationNodeId: string
  reports: Report[]
  selectedId: string
  onSelect: (id: string) => void
  busy: boolean
  labFixed: boolean
  onRecheck: (report: Report) => void
  onOpenAudit: () => void
  web16?: DemoWeb16
  web16Running: boolean
  onApplyWeb16: (report: Report, nodeId: string) => void
}

function demoReport(report: Report, nodes: ServerNode[]): ReportDocument {
  return {
    id: report.id,
    createdAt: report.createdAt,
    revision: report.revision.commit,
    scope: demoScopeLabels[report.scope],
    demo: true,
    assets: nodes.filter((node) => report.targetIds.includes(node.id)).map((node) => ({
      id: node.id, name: node.name ?? node.id, platform: osForNode(node), services: node.services.map(({ name }) => name),
      ...(demoDbmsNodes[node.id] ? { role: demoDbmsNodes[node.id].role, instanceId: demoDbmsNodes[node.id].instanceId } : {}),
    })),
    rows: report.findings.map((item) => ({
      assetId: item.nodeId, id: item.id, code: item.code ?? item.id, title: item.label, scope: item.scope,
      status: item.status, assessment: item.assessment, evidence: item.evidence, guide: item.guide,
      checked_at: new Date(item.checkedAt).toISOString(),
      ...(item.verdict_reason || item.observations ? { verdict_reason: item.verdict_reason, observations: item.observations } : {}),
      ...(item.fix_snippet ? { fix_snippet: item.fix_snippet } : {}),
    })),
  }
}

export function Reports({ nodes, remediationNodeId, reports, selectedId, onSelect, busy, labFixed, onRecheck, onOpenAudit,
  web16, web16Running, onApplyWeb16 }: ReportsProps) {
  const report = reports.find(({ id }) => id === selectedId) ?? reports[0]
  const sheet = report && demoReport(report, nodes)
  const dialog = useRef<HTMLDialogElement>(null)
  const [plannedReport, setPlannedReport] = useState<string>()
  const canRecheck = !labFixed && report?.findings.some((item) => item.nodeId === remediationNodeId &&
    item.code === 'linux.auditd.service' && item.status === 'fail')

  return (
    <div className="page report-page">
      <header className="page-heading">
        <h1 tabIndex={-1}>점검 보고서</h1>
        <button className="btn btn-outline ops-button" type="button" onClick={onOpenAudit}><ShieldCheck size={16} aria-hidden="true" />새 CCE 점검</button>
      </header>
      <ReportSections />
      {report && sheet ? (
        <>
          <div className="report-toolbar">
            <label className="report-select"><span>현재 보고서</span>
              <span className="select-wrap"><select className="form-control" value={report.id} onChange={(event) => onSelect(event.target.value)}>
                {reports.map((item) => <option key={item.id} value={item.id}>{item.targetIds.join(', ')} · {formatDateTime(item.createdAt)}</option>)}
              </select><ChevronDown size={16} aria-hidden="true" /></span>
            </label>
            <div className="button-group">
              <ReportDownloadButtons key={report.id} report={sheet} />
              {canRecheck && <button className="btn btn-solid ops-button" type="button" disabled={busy} onClick={() => dialog.current?.showModal()}>
                <Wrench size={16} aria-hidden="true" />조치 후 재점검
              </button>}
            </div>
          </div>
          {report.kind === 'web16' && <p className="subtle" role="status">WEB-16 재점검 완료 · 현재 보고서 갱신</p>}
          <AuditReportSheet key={report.id} report={sheet} highlightWeb16={report.scope === 'nginx'}
            renderWeb16={(row) => web16 && row.assetId === web16.nodeId ? <Web16Action
              nodeName={sheet.assets.find(({ id }) => id === row.assetId)?.name ?? row.assetId} evidence={row.evidence}
              change={plannedReport === report.id ? web16.plan : undefined} busy={busy}
              progress={web16Running ? 'WEB-16 적용 및 재점검 중' : undefined}
              onPlan={() => setPlannedReport(report.id)} onApply={() => onApplyWeb16(report, row.assetId)} /> : undefined} />
          <Dialog ref={dialog} className="report-action-dialog" aria-labelledby="demo-repair-title">
            <h2 id="demo-repair-title">조치 후 재점검</h2>
            <p><code>{remediationNodeId}</code>의 감사 서비스에 데모 조치를 적용하고 현재 점검 결과를 갱신합니다.</p>
            <form method="dialog" className="button-group">
              <button className="btn btn-outline ops-button" autoFocus>취소</button>
              <button className="btn btn-solid ops-button" type="button" onClick={() => { dialog.current?.close(); onRecheck(report) }}>데모 조치 실행</button>
            </form>
          </Dialog>
        </>
      ) : <section className="card panel"><p className="panel-body subtle">보고서 없음</p></section>}
    </div>
  )
}
