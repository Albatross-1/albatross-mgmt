import { Plug } from 'lucide-react'
import { Fragment, lazy, Suspense, useState } from 'react'
import type { ReactNode } from 'react'
import { AppShell, navigate, useRoute } from './AppShell'
import type { AuditScope } from './auditApi'
import type { AwsInventory } from './awsInventory'
import { LiveAudit } from './LiveAudit'
import { LiveOverview } from './LiveOverview'
import { ManagementHome } from './ManagementHome'
import { Incidents } from './Incidents'
import { useStackDirectory } from './stackScope'
import type { ManagedStack } from './stackScope'
import { StackSelector } from './StackSelector'

const LiveReports = lazy(() => import('./LiveReports').then(({ LiveReports }) => ({ default: LiveReports })))

export default function ProdApp({ account }: { account: ReactNode }) {
  const { page } = useRoute('home')
  const directory = useStackDirectory()
  const renderSelector = (inventory?: AwsInventory) =>
    <StackSelector stacks={directory.stacks} active={directory.active?.stack_id} inventory={inventory} onSelect={directory.select} />
  return <AppShell page={page} environment="prod" account={account}>
    {page === 'home' ? <ManagementHome stacks={directory.stacks} directoryLoading={directory.loading} directoryError={directory.error}
      onSelectStack={(id) => { directory.select(id); navigate('overview') }} />
      : directory.loading ? <p className="panel-body subtle" role="status">AWS 환경 목록을 불러오는 중입니다.</p>
      : directory.error ? <section className="card panel live-waiting" role="alert">
        <p>{directory.error}</p>
        <button type="button" className="btn btn-outline ops-button" onClick={directory.refresh}>다시 불러오기</button>
      </section> : <ManagementViews stack={directory.active} renderSelector={renderSelector} />}
  </AppShell>
}

function ManagementViews({ stack, renderSelector }: { stack?: ManagedStack; renderSelector: (inventory?: AwsInventory) => ReactNode }) {
  const { page, incidentReport, incidentId } = useRoute('home')
  const stackId = stack?.stack_id
  const [selection, setSelection] = useState<{ stackId?: string; audit?: { nodeId: string; scope: AuditScope }; reportNodeId?: string }>({ stackId })
  if (selection.stackId !== stackId) setSelection({ stackId })
  const stackSelector = page === 'overview' ? null : renderSelector()

  function openAudit(nodeId: string, scope: AuditScope = 'auto') {
    setSelection((previous) => ({ ...previous, audit: { nodeId, scope } }))
    navigate('audit')
  }

  function selectReportNode(reportNodeId: string) {
    setSelection((previous) => previous.reportNodeId === reportNodeId ? previous : { ...previous, reportNodeId })
  }

  function openReport(nodeId: string) {
    selectReportNode(nodeId)
    navigate('reports')
  }

  return (
    <>
      <div hidden={page !== 'overview'}>
        <LiveOverview active={page === 'overview'} stack={stack} renderStackSelector={renderSelector} onAudit={openAudit} />
      </div>
      <Fragment key={stackId ?? ''}>
        {page === 'audit' && <LiveAudit stackSelector={stackSelector} nodeId={selection.audit?.nodeId} initialScope={selection.audit?.scope} onReport={openReport} />}
        {(page === 'incidents' || incidentReport) && <Incidents stackSelector={stackSelector} id={incidentId} report={incidentReport} />}
        {page === 'reports' && !incidentReport && (
          <div className="page report-page">
            <header className="page-heading"><h1 tabIndex={-1}>점검 보고서</h1></header>
            {stackSelector}
            <Suspense fallback={<p className="panel-body subtle" role="status">보고서 화면 준비 중</p>}>
              <LiveReports preferredNodeId={selection.reportNodeId} onSelect={selectReportNode} onAuditRequested={openAudit} />
            </Suspense>
          </div>
        )}
        {page === 'costs' && (
          <div className="page">
            <header className="page-heading"><h1 tabIndex={-1}>AWS 비용</h1></header>
            {stackSelector}
            <section className="card panel live-waiting"><div className="waiting-icon"><Plug size={28} aria-hidden="true" /></div><p className="subtle">운영 비용 데이터 소스 연결 대기 중입니다.</p></section>
          </div>
        )}
      </Fragment>
    </>
  )
}
