import { ChevronDown, ShieldCheck, Wrench } from 'lucide-react'
import { useRef } from 'react'
import { AuditReportSheet } from './AuditReportSheet'
import { formatDateTime, osForNode } from './demo'
import type { Report, ServerNode } from './demo'
import { ReportDownloadButtons } from './ReportDownloadButtons'
import type { ReportDocument } from './reportDocument'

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
}

function demoReport(report: Report, prior: Report | undefined, nodes: ServerNode[]): ReportDocument {
  const previous = new Map(prior?.findings.map((item) => [item.id, item.passed]))
  return {
    id: report.id,
    createdAt: report.createdAt,
    revision: report.revision.commit,
    scope: '운영체제와 발견한 서비스',
    demo: true,
    previousId: report.basedOn,
    assets: nodes.filter((node) => report.targetIds.includes(node.id)).map((node) => ({
      id: node.id, name: node.name ?? node.id, platform: osForNode(node), services: node.services.map(({ name }) => name),
    })),
    rows: report.findings.map((item) => ({
      assetId: item.nodeId, id: item.id, code: item.code ?? item.id, title: item.label, scope: item.scope,
      status: item.passed ? 'pass' : 'fail', evidence: item.evidence, guide: item.guide,
      previous: previous.has(item.id) ? previous.get(item.id) ? 'pass' : 'fail' : undefined,
    })),
  }
}

export function Reports({ nodes, remediationNodeId, reports, selectedId, onSelect, busy, labFixed, onRecheck, onOpenAudit }: ReportsProps) {
  const report = reports.find(({ id }) => id === selectedId) ?? reports[0]
  const prior = reports.find(({ id }) => id === report?.basedOn)
  const sheet = report && demoReport(report, prior, nodes)
  const dialog = useRef<HTMLDialogElement>(null)
  const canRecheck = !labFixed && report?.findings.some((item) => item.nodeId === remediationNodeId && !item.passed)

  return (
    <div className="page report-page">
      <header className="page-heading">
        <h1 tabIndex={-1}>점검 보고서</h1>
        <button className="btn btn-outline ops-button" type="button" onClick={onOpenAudit}><ShieldCheck size={16} aria-hidden="true" />새 CCE 점검</button>
      </header>
      {report && sheet ? (
        <>
          <div className="report-toolbar">
            <label className="report-select"><span>보고서 선택</span>
              <span className="select-wrap"><select className="form-control" value={report.id} onChange={(event) => onSelect(event.target.value)}>
                {reports.map((item) => <option key={item.id} value={item.id}>{item.id} · {formatDateTime(item.createdAt)} · {item.basedOn ? '재점검' : '설정 점검'}</option>)}
              </select><ChevronDown size={16} aria-hidden="true" /></span>
            </label>
            <div className="button-group">
              <ReportDownloadButtons key={report.id} report={sheet} />
              {canRecheck && <button className="btn btn-solid ops-button" type="button" disabled={busy} onClick={() => dialog.current?.showModal()}>
                <Wrench size={16} aria-hidden="true" />조치 후 재점검
              </button>}
            </div>
          </div>
          <AuditReportSheet key={report.id} report={sheet} onPrevious={onSelect} />
          <dialog ref={dialog} aria-labelledby="demo-repair-title">
            <h2 id="demo-repair-title">조치 후 재점검</h2>
            <p><code>{remediationNodeId}</code>의 감사 서비스에 데모 조치를 적용하고 {report.id}와 판정을 비교합니다.</p>
            <form method="dialog" className="button-group">
              <button className="btn btn-outline ops-button" autoFocus>취소</button>
              <button className="btn btn-solid ops-button" type="button" onClick={() => { dialog.current?.close(); onRecheck(report) }}>데모 조치 실행</button>
            </form>
          </dialog>
        </>
      ) : <section className="card panel"><p className="panel-body subtle">보고서 없음</p></section>}
    </div>
  )
}
