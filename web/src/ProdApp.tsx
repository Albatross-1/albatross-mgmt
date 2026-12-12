import { Fragment, lazy, Suspense, useState } from 'react'
import type { ReactNode } from 'react'
import { AppShell, navigate, useRoute } from './AppShell'
import { AwsLoginNotice, useAwsConnection } from './features/auth/AwsLoginNotice'
import { AwsPricingPanel } from './features/home/AwsPricingPanel'
import type { AuditScope } from './features/audit/auditApi'
import type { AwsInventory } from './observations/awsInventory'
import { LiveAudit } from './features/audit/LiveAudit'
import { LiveOverview } from './features/overview/LiveOverview'
import { ManagementHome } from './features/home/ManagementHome'
import { Incidents } from './features/incidents/Incidents'
import { useStackDirectory } from './features/stacks/stackScope'
import type { ManagedStack } from './features/stacks/stackScope'
import { StackSelector } from './features/stacks/StackSelector'
import { StackRegistryControls } from './features/stacks/StackRegistryControls'
import { operationGuidance } from './operationGuidance'
import type { OperationGuidance } from './operationGuidance'

const LiveReports = lazy(() => import('./features/reports/LiveReports').then(({ LiveReports }) => ({ default: LiveReports })))

export default function ProdApp({ account }: { account: ReactNode }) {
  const { page } = useRoute('home')
  const directory = useStackDirectory()
  const aws = useAwsConnection()
  const awsNotice = <AwsLoginNotice page={page} connection={aws} />
  const emptyRegistry = directory.registryAvailable && !directory.stacks.length && !directory.loading && !directory.error
  const renderSelector = (inventory?: AwsInventory, refresh?: ReactNode) => page === 'overview' && directory.registryAvailable
    ? <StackRegistryControls stacks={directory.stacks} hiddenStacks={directory.hiddenStacks} canHide={directory.canHide}
      active={directory.active?.stack_id} inventory={inventory}
      empty={emptyRegistry} refresh={refresh} onSelect={directory.select} onSaved={directory.refresh} />
    : <>
      {refresh && <div className="console-stack-tools">{refresh}</div>}
      <StackSelector stacks={directory.stacks} active={directory.active?.stack_id} inventory={inventory} onSelect={directory.select} />
    </>
  const operationPrerequisite = !directory.active ? operationGuidance(directory.loading ? 'loading'
    : directory.error ? 'directory_unavailable' : 'stack_unselected')
    : !aws.available ? operationGuidance(aws.status === 'checking' ? 'loading'
      : aws.status === 'unavailable' ? 'aws_check_failed' : 'aws_login_required') : undefined
  const views = <ManagementViews stack={directory.active} renderSelector={renderSelector} operationPrerequisite={operationPrerequisite}
    awsAvailable={aws.available && (Boolean(directory.active) || !directory.registryAvailable && !directory.loading && !directory.error)}
    awsVersion={aws.version}
    awsNotice={<>{awsNotice}{directory.error && <p role="alert" className="panel-body subtle">{directory.error}{' '}
      <button type="button" className="btn btn-text ops-button" onClick={() => directory.refresh()}>다시 불러오기</button></p>}</>} />
  return <AppShell page={page} environment="prod" account={account}>
    {page === 'home' ? <ManagementHome stacks={directory.stacks} directoryLoading={directory.loading} directoryError={directory.error}
      awsNotice={awsNotice} awsAvailable={aws.available} awsVersion={aws.version}
      onSelectStack={(id) => { directory.select(id); navigate('overview') }} />
      : page === 'costs' ? <div className="page">
        <header className="page-heading"><h1 tabIndex={-1}>AWS 비용</h1></header>
        {awsNotice}
        <AwsPricingPanel />
      </div>
      : page === 'overview' ? views
      : directory.loading ? <p className="panel-body subtle" role="status">AWS 환경 목록을 불러오는 중입니다.</p>
      : directory.error ? <section className="card panel live-waiting" role="alert">
        <p>{directory.error}</p>
        <button type="button" className="btn btn-outline ops-button" onClick={() => directory.refresh()}>다시 불러오기</button>
      </section> : views}
  </AppShell>
}

function ManagementViews({ stack, renderSelector, awsAvailable, awsVersion, awsNotice, operationPrerequisite }: {
  stack?: ManagedStack; renderSelector: (inventory?: AwsInventory, refresh?: ReactNode) => ReactNode
  awsAvailable: boolean; awsVersion: number; awsNotice: ReactNode; operationPrerequisite?: OperationGuidance
}) {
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
        <LiveOverview active={page === 'overview'} stack={stack} renderStackSelector={renderSelector} onAudit={openAudit}
          awsAvailable={awsAvailable} awsVersion={awsVersion} operationPrerequisite={operationPrerequisite}
          awsNotice={page === 'overview' ? awsNotice : null} />
      </div>
      <Fragment key={stackId ?? ''}>
        {page === 'audit' && <LiveAudit stackSelector={stackSelector} nodeId={selection.audit?.nodeId} initialScope={selection.audit?.scope} onReport={openReport} />}
        {(page === 'incidents' || incidentReport) && <Incidents stackSelector={stackSelector} stack={stack} id={incidentId} report={incidentReport} />}
        {page === 'reports' && !incidentReport && (
          <div className="page report-page">
            <header className="page-heading"><h1 tabIndex={-1}>점검 보고서</h1></header>
            {stackSelector}
            <Suspense fallback={<p className="panel-body subtle" role="status">보고서 화면 준비 중</p>}>
              <LiveReports preferredNodeId={selection.reportNodeId} onSelect={selectReportNode} onAuditRequested={openAudit} />
            </Suspense>
          </div>
        )}
      </Fragment>
    </>
  )
}
