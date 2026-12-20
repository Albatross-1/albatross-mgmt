import { Dialog } from '../../components/Dialog' /* 시연용 보고서에 필요한 Dialog 모듈을 불러온다 */
import { ChevronDown, ShieldCheck, Wrench } from 'lucide-react' /* 시연용 보고서에 쓸 아이콘을 선택한다 */
import { useRef, useState } from 'react' /* 시연용 보고서에 필요한 React 기능을 불러온다 */
import { AuditReportSheet } from '../reports/AuditReportSheet' /* 시연용 보고서에 필요한 AuditReportSheet 모듈을 불러온다 */
import { ReportSections } from '../../AppShell' /* 시연용 보고서에 필요한 AppShell 모듈을 불러온다 */
import { demoDbmsNodes, demoScopeLabels, formatDateTime, osForNode } from './demo' /* 시연용 보고서에 필요한 demo 모듈을 불러온다 */
import type { DemoWeb16, Report, ServerNode } from './demo' /* demo에서 타입 정보만 가져온다 */
import { ReportDownloadButtons } from '../reports/ReportDownloadButtons' /* 시연용 보고서에 필요한 ReportDownloadButtons 모듈을 불러온다 */
import { isKisaControl, type ReportDocument } from '../reports/reportDocument' /* reportDocument에서 타입 정보만 가져온다 */
import { Web16Action } from '../audit/Web16Action' /* 시연용 보고서에 필요한 Web16Action 모듈을 불러온다 */

type ReportsProps = { /* 시연용 보고서에서 사용할 ReportsProps 타입을 정의한다 */
  nodes: ServerNode[] /* 노드 목록 항목에 대응하는 값을 지정한다 */
  remediationNodeId: string /* remediationNodeId 항목에 대응하는 값을 지정한다 */
  reports: Report[] /* 보고서 목록 항목에 대응하는 값을 지정한다 */
  selectedId: string /* 선택한 ID 항목에 대응하는 값을 지정한다 */
  onSelect: (id: string) => void /* onSelect 호출에 필요한 인수를 정한다 */
  busy: boolean /* 작업 진행 여부 항목에 대응하는 값을 지정한다 */
  labFixed: boolean /* labFixed 항목에 대응하는 값을 지정한다 */
  onRecheck: (report: Report) => void /* onRecheck 호출에 필요한 인수를 정한다 */
  onOpenAudit: () => void /* onOpenAudit 호출에 필요한 인수를 정한다 */
  web16?: DemoWeb16 /* web16 항목에 대응하는 값을 지정한다 */
  web16Running: boolean /* web16Running 항목에 대응하는 값을 지정한다 */
  onApplyWeb16: (report: Report, nodeId: string) => void /* onApplyWeb16 호출에 필요한 인수를 정한다 */
} /* ReportsProps의 처리 범위를 닫는다 */

function demoReport(report: Report, nodes: ServerNode[]): ReportDocument { /* 보고서, 노드 목록을 받아 시연용 보고서의 demoReport 작업을 처리한다 */
  return { /* 시연용 보고서 처리 결과를 호출부에 반환한다 */
    id: report.id, /* ID 항목에 대응하는 값을 지정한다 */
    createdAt: report.createdAt, /* 생성 시각 항목에 대응하는 값을 지정한다 */
    revision: report.revision.commit, /* 리비전 항목에 대응하는 값을 지정한다 */
    scope: demoScopeLabels[report.scope], /* 범위 항목에 대응하는 값을 지정한다 */
    demo: true, /* 모의 장애 항목에 대응하는 값을 지정한다 */
    assets: nodes.filter((node) => report.targetIds.includes(node.id)).map((node) => ({ /* assets 항목에 대응하는 값을 지정한다 */
      id: node.id, name: node.name ?? node.id, platform: osForNode(node), services: node.services.map(({ name }) => name), /* ID 항목에 대응하는 값을 지정한다 */
      ...(demoDbmsNodes[node.id] ? { role: demoDbmsNodes[node.id].role, instanceId: demoDbmsNodes[node.id].instanceId } : {}), /* 시연용 보고서에서 를 호출한다 */
    })), /* demoReport의 처리 범위를 닫는다 */
    rows: report.findings.filter(({ code }) => isKisaControl(code)).map((item) => ({ /* 조회한 행 항목에 대응하는 값을 지정한다 */
      assetId: item.nodeId, id: item.id, code: item.code ?? item.id, title: item.label, scope: item.scope, /* assetId 항목에 대응하는 값을 지정한다 */
      status: item.status, assessment: item.assessment, evidence: item.evidence, guide: item.guide, /* 상태 항목에 대응하는 값을 지정한다 */
      checked_at: new Date(item.checkedAt).toISOString(), /* 확인 시각 항목에 대응하는 값을 지정한다 */
      ...(item.verdict_reason || item.observations ? { verdict_reason: item.verdict_reason, observations: item.observations } : {}), /* 시연용 보고서에서 를 호출한다 */
      ...(item.fix_snippet ? { fix_snippet: item.fix_snippet } : {}), /* 시연용 보고서에서 를 호출한다 */
    })), /* demoReport의 처리 범위를 닫는다 */
  } /* demoReport의 처리 범위를 닫는다 */
} /* demoReport의 처리 범위를 닫는다 */

export function Reports({ nodes, remediationNodeId, reports, selectedId, onSelect, busy, labFixed, onRecheck, onOpenAudit, /* 시연용 보고서의 Reports을 화면에 구성한다 */
  web16, web16Running, onApplyWeb16 }: ReportsProps) { /* web16를 관련 항목에 포함한다 */
  const report = reports.find(({ id }) => id === selectedId) ?? reports[0] /* 보고서 조건을 만족하는 항목을 찾는다 */
  const sheet = report && demoReport(report, nodes) /* sheet 값을 결정할 조건을 비교한다 */
  const dialog = useRef<HTMLDialogElement>(null) /* 렌더링 사이에 대화상자를 보관할 참조를 만든다 */
  const [plannedReport, setPlannedReport] = useState<string>() /* plannedReport을 화면 상태로 두고 갱신 함수를 받는다 */
  const canRecheck = !labFixed && report?.findings.some((item) => item.nodeId === remediationNodeId && /* canRecheck 조건을 만족하는 항목을 찾는다 */
    item.code === 'linux.auditd.service' && item.status === 'fail') /* 시연용 보고서 값과 기대값을 비교한다 */

  return ( /* 시연용 보고서 처리 결과를 호출부에 반환한다 */
    <div className="page report-page">{/* 시연용 보고서 영역을 배치한다 */}
      <header className="page-heading">{/* 시연용 보고서 머리글을 배치한다 */}
        <h1 tabIndex={-1}>점검 보고서</h1>{/* ‘점검 보고서’ 화면 제목을 표시한다 */}
        <button className="btn btn-outline ops-button" type="button" onClick={onOpenAudit}><ShieldCheck size={16} aria-hidden="true" />새 CCE 점검</button>{/* ‘새 CCE 점검’ 버튼을 표시한다 */}
      </header>{/* 시연용 보고서 머리글을 닫는다 */}
      <ReportSections />{/* 시연용 보고서에서 ReportSections을 렌더링한다 */}
      {report && sheet ? ( /* 표시 조건에 맞는 시연용 보고서 내용만 렌더링한다 */
        <>{/* 시연용 보고서에서 여러 요소를 추가 태그 없이 묶는다 */}
          <div className="report-toolbar">{/* 시연용 보고서 영역을 배치한다 */}
            <label className="report-select"><span>현재 보고서</span>{/* ‘현재 보고서’ 입력 안내를 표시한다 */}
              <span className="select-wrap"><select className="form-control" value={report.id} onChange={(event) => onSelect(event.target.value)}>{/* 시연용 보고서 문구를 배치한다 */}
                {reports.map((item) => <option key={item.id} value={item.id}>{item.targetIds.join(', ')} · {formatDateTime(item.createdAt)}</option>)}{/* 보고서 목록을 순서대로 화면에 표시한다 */}
              </select><ChevronDown size={16} aria-hidden="true" /></span>{/* 시연용 보고서 선택 목록을 닫는다 */}
            </label>{/* 시연용 보고서 입력 안내를 닫는다 */}
            <div className="button-group">{/* 시연용 보고서 영역을 배치한다 */}
              {sheet.rows.length > 0 && <ReportDownloadButtons key={report.id} report={sheet} />}{/* 시연용 보고서에서 ReportDownloadButtons을 렌더링한다 */}
              {canRecheck && <button className="btn btn-solid ops-button" type="button" disabled={busy} onClick={() => dialog.current?.showModal()}>{/* 표시 조건에 맞는 시연용 보고서 내용만 렌더링한다 */}
                <Wrench size={16} aria-hidden="true" />auditd 조치 후 재점검
              </button>}{/* 1행 시연용 보고서의 장식 요소를 화면 읽기 순서에서 뺀다 · 시연용 보고서 버튼을 닫는다 */}
            </div>{/* 시연용 보고서 영역을 닫는다 */}
          </div>{/* 시연용 보고서 영역을 닫는다 */}
          {report.kind === 'web16' && <p className="subtle" role="status">WEB-16 재점검 완료 · 현재 보고서 갱신</p>}{/* 표시 조건에 맞는 시연용 보고서 내용만 렌더링한다 */}
          {sheet.rows.length ? <AuditReportSheet key={report.id} report={sheet} highlightWeb16={report.scope === 'nginx'} /* 시연용 보고서에서 AuditReportSheet을 렌더링한다 */
            renderWeb16={(row) => web16 && row.assetId === web16.nodeId ? <Web16Action /* renderWeb16를 하위 컴포넌트에 전달한다 */
              nodeName={sheet.assets.find(({ id }) => id === row.assetId)?.name ?? row.assetId} evidence={row.evidence} /* 노드 이름을 하위 컴포넌트에 전달한다 */
              change={plannedReport === report.id ? web16.plan : undefined} busy={busy} /* 변경을 하위 컴포넌트에 전달한다 */
              progress={web16Running ? 'WEB-16 적용 및 재점검 중' : undefined} /* 진행률을 하위 컴포넌트에 전달한다 */
              onPlan={() => setPlannedReport(report.id)} onApply={() => onApplyWeb16(report, row.assetId)} /> : undefined} /> : <p className="subtle" role="status">이 점검에는 KISA 항목이 없습니다.</p>}{/* onPlan을 하위 컴포넌트에 전달한다 */}
          <Dialog ref={dialog} className="report-action-dialog" aria-labelledby="demo-repair-title">{/* 시연용 보고서에서 Dialog을 렌더링한다 */}
            <h2 id="demo-repair-title">조치 후 재점검</h2>{/* ‘조치 후 재점검’ 구역 제목을 표시한다 */}
            <p><code>{remediationNodeId}</code>의 감사 서비스에 데모 조치를 적용하고 현재 점검 결과를 갱신합니다.</p>{/* remediationNodeId를 문단에 표시한다 */}
            <form method="dialog" className="button-group">{/* 시연용 보고서 입력 양식을 배치한다 */}
              <button className="btn btn-outline ops-button" autoFocus>취소</button>{/* ‘취소’ 버튼을 표시한다 */}
              <button className="btn btn-solid ops-button" type="button" onClick={() => { dialog.current?.close(); onRecheck(report) }}>데모 조치 실행</button>{/* ‘데모 조치 실행’ 버튼을 표시한다 */}
            </form>{/* 시연용 보고서 입력 양식을 닫는다 */}
          </Dialog>{/* 시연용 보고서 Dialog을 닫는다 */}
        </> /* 시연용 보고서에서 여러 요소를 추가 태그 없이 묶는다 */
      ) : <section className="card panel"><p className="panel-body subtle">보고서 없음</p></section>}{/* ‘보고서 없음’ 문구를 시연용 보고서에 포함한다 */}
    </div> /* 시연용 보고서 영역을 닫는다 */
  ) /* Reports의 인수 구성을 마친다 */
} /* Reports의 처리 범위를 닫는다 */
