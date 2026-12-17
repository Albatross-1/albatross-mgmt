import { lazy, Suspense, useState } from 'react'
import { LoadingPanel, LoadingRows } from './components/PanelLoading'
import type { ReactNode } from 'react'
import { AppShell, navigate, useRoute } from './AppShell'
import { AwsLoginNotice, useAwsConnection } from './features/auth/AwsLoginNotice'
import { AwsPricingPanel } from './features/home/AwsPricingPanel'
import type { AuditScope } from './features/audit/auditApi'
import { useVmwareInventory } from './observations/vmwareInventory'
import type { AwsInventory } from './observations/awsInventory'
import { LiveAudit } from './features/audit/LiveAudit'
import { AuditRunsProvider } from './features/audit/AuditRunsProvider'
import { OperationToastProvider } from './shared/operationToasts'
import { OperationToastSoundProvider } from './shared/operationToastSoundSettings'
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
  const { page, incidentReport } = useRoute('home')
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
  const standalone = directory.active?.vpc_mode === 'terraform'
  const operationPrerequisite = !directory.active ? operationGuidance(directory.loading ? 'loading'
    : directory.error ? 'directory_unavailable' : 'stack_unselected')
    : !standalone && !aws.available ? operationGuidance(aws.status === 'checking' ? 'loading'
      : aws.status === 'unavailable' ? 'aws_check_failed' : 'aws_login_required') : undefined
  const ready = !directory.loading && !directory.error
  const managementVisible = page === 'overview' || (ready && page !== 'home' && page !== 'costs')
  const views = <ManagementViews visible={managementVisible} stack={directory.active} renderSelector={renderSelector} operationPrerequisite={operationPrerequisite}
    awsAvailable={standalone || aws.available && (Boolean(directory.active) || !directory.registryAvailable && !directory.loading && !directory.error)}
    awsVersion={aws.version}
    awsNotice={<>{!standalone && awsNotice}{directory.error && <p role="alert" className="panel-body subtle">{directory.error}{' '}
      <button type="button" className="btn btn-text ops-button" onClick={() => directory.refresh()}>다시 불러오기</button></p>}</>} />
  return <OperationToastSoundProvider><AppShell page={page} environment="prod" account={account}>
    {page === 'home' ? <ManagementHome stacks={directory.stacks} directoryLoading={directory.loading} directoryError={directory.error}
      awsNotice={awsNotice} awsAvailable={aws.available} awsChecking={aws.status === 'checking'} awsVersion={aws.version}
      onSelectStack={(id) => { directory.select(id); navigate('overview') }} />
      : page === 'costs' ? <div className="page">
        <header className="page-heading"><h1 tabIndex={-1}>AWS 비용</h1></header>
        {awsNotice}
        <AwsPricingPanel />
      </div>
      : !managementVisible && (directory.loading ? <div className="page">
          <header className="page-heading"><h1 tabIndex={-1}>{page === 'audit' ? 'CCE 점검'
            : page === 'incidents' ? '장애 타임라인' : incidentReport ? '통합 사고 보고서' : '점검 보고서'}</h1></header>
          <LoadingRows label="AWS 환경 목록 조회 중" count={1} />
          {page === 'audit' ? <div className="console-audit-grid">
            <LoadingPanel label="Git 점검 스크립트 조회 중" count={4} />
            <LoadingPanel label="점검 상태 조회 중" count={4} />
          </div> : <LoadingPanel label="기록 조회 중" count={8} />}
        </div>
        : <section className="card panel live-waiting" role="alert">
          <p>{directory.error}</p>
          <button type="button" className="btn btn-outline ops-button" onClick={() => directory.refresh()}>다시 불러오기</button>
        </section>)}
    {views}
  </AppShell></OperationToastSoundProvider>
}

function ManagementViews({ visible, stack, renderSelector, awsAvailable, awsVersion, awsNotice, operationPrerequisite }: {
  visible: boolean; stack?: ManagedStack; renderSelector: (inventory?: AwsInventory, refresh?: ReactNode) => ReactNode
  awsAvailable: boolean; awsVersion: number; awsNotice: ReactNode; operationPrerequisite?: OperationGuidance
}) {
  const { page, incidentReport, incidentId } = useRoute('home')
  // The host list is shared across VPCs. Only the operation trackers belong to the selected stack.
  const terraformOnly = stack?.vpc_mode === 'terraform'
  const vmware = useVmwareInventory(!terraformOnly && visible && page === 'overview')
  const stackId = stack?.stack_id
  const scope = JSON.stringify([stackId, stack?.vpc_id])
  const [selection, setSelection] = useState<{ stackId?: string; audit?: { nodeId: string; scope: AuditScope }; reportNodeId?: string }>({ stackId })
  if (selection.stackId !== stackId) setSelection({ stackId })
  const stackSelector = !visible || page === 'overview' ? null : renderSelector()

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
    <OperationToastProvider key={scope}>
      <AuditRunsProvider active={!terraformOnly && visible && (page === 'audit' || page === 'reports' && !incidentReport)}>
        <div hidden={!visible || page !== 'overview'}>
          <LiveOverview vmware={vmware} active={visible && page === 'overview'} stack={stack} renderStackSelector={renderSelector} onAudit={openAudit}
            awsAvailable={awsAvailable} awsVersion={awsVersion} operationPrerequisite={operationPrerequisite}
            awsNotice={page === 'overview' ? awsNotice : null} />
        </div>
        {visible && terraformOnly && page !== 'overview' && <div className="page">
          <header className="page-heading"><h1>{page === 'audit' ? 'CCE 점검' : page === 'incidents' ? '장애 타임라인' : '보고서'}</h1></header>
          {stackSelector}
          <p className="card panel panel-body">일반 Terraform 스택은 운영 현황에서 관리합니다. 이 기능을 사용하려면 VPC 스택을 선택하세요.</p>
        </div>}
        {visible && !terraformOnly && page === 'audit' && <LiveAudit stackSelector={stackSelector} stack={stack} nodeId={selection.audit?.nodeId} initialScope={selection.audit?.scope} onReport={openReport} />}
        {visible && !terraformOnly && (page === 'incidents' || incidentReport) && <Incidents stackSelector={stackSelector} stack={stack} id={incidentId} report={incidentReport} />}
        {visible && !terraformOnly && page === 'reports' && !incidentReport && (
          <div className="page report-page">
            <header className="page-heading"><h1 tabIndex={-1}>점검 보고서</h1></header>
            {stackSelector}
            <Suspense fallback={<LoadingPanel label="보고서 화면 준비 중" count={8} />}>
              <LiveReports preferredNodeId={selection.reportNodeId} onSelect={selectReportNode} onAuditRequested={openAudit} />
            </Suspense>
          </div>
        )}
      </AuditRunsProvider>
    </OperationToastProvider>
  )
}
