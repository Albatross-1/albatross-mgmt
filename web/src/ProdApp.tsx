import { lazy, Suspense, useState } from 'react' /* 운영 콘솔에 필요한 React 기능을 불러온다 */
import { LoadingPanel, LoadingRows } from './components/PanelLoading' /* 운영 콘솔에 필요한 PanelLoading 모듈을 불러온다 */
import type { ReactNode } from 'react' /* react에서 타입 정보만 가져온다 */
import { AppShell, navigate, useRoute } from './AppShell' /* 운영 콘솔에 필요한 AppShell 모듈을 불러온다 */
import { AwsLoginNotice, useAwsConnection } from './features/auth/AwsLoginNotice' /* 운영 콘솔에 필요한 AwsLoginNotice 모듈을 불러온다 */
import type { AuditScope } from './features/audit/auditApi' /* auditApi에서 타입 정보만 가져온다 */
import type { AwsInventory } from './observations/awsInventory' /* awsInventory에서 타입 정보만 가져온다 */
import { LiveAudit } from './features/audit/LiveAudit' /* 운영 콘솔에 필요한 LiveAudit 모듈을 불러온다 */
import { AuditRunsProvider } from './features/audit/AuditRunsProvider' /* 운영 콘솔에 필요한 AuditRunsProvider 모듈을 불러온다 */
import { OperationToastProvider } from './shared/operationToasts' /* 운영 콘솔에 필요한 operationToasts 모듈을 불러온다 */
import { OperationToastSoundProvider } from './shared/operationToastSoundSettings' /* 운영 콘솔에 필요한 operationToastSoundSettings 모듈을 불러온다 */
import { LiveOverview } from './features/overview/LiveOverview' /* 운영 콘솔에 필요한 LiveOverview 모듈을 불러온다 */
import { ManagementHome } from './features/home/ManagementHome' /* 운영 콘솔에 필요한 ManagementHome 모듈을 불러온다 */
import { Incidents } from './features/incidents/Incidents' /* 운영 콘솔에 필요한 Incidents 모듈을 불러온다 */
import { useStackDirectory } from './features/stacks/stackScope' /* 운영 콘솔에 필요한 stackScope 모듈을 불러온다 */
import type { ManagedStack } from './features/stacks/stackScope' /* stackScope에서 타입 정보만 가져온다 */
import { StackSelector } from './features/stacks/StackSelector' /* 운영 콘솔에 필요한 StackSelector 모듈을 불러온다 */
import { StackRegistryControls } from './features/stacks/StackRegistryControls' /* 운영 콘솔에 필요한 StackRegistryControls 모듈을 불러온다 */
import { operationGuidance } from './operationGuidance' /* 운영 콘솔에 필요한 operationGuidance 모듈을 불러온다 */
import type { OperationGuidance } from './operationGuidance' /* operationGuidance에서 타입 정보만 가져온다 */

const LiveReports = lazy(() => import('./features/reports/LiveReports').then(({ LiveReports }) => ({ default: LiveReports }))) /* LiveReports 값을 결정할 조건을 비교한다 */

export default function ProdApp({ account }: { account: ReactNode }) { /* 운영 콘솔의 ProdApp을 화면에 구성한다 */
  const { page, incidentReport } = useRoute('home') /* 운영 콘솔에서 페이지를 관리할 훅을 호출한다 */
  const directory = useStackDirectory() /* 운영 콘솔에서 디렉터리를 관리할 훅을 호출한다 */
  const aws = useAwsConnection() /* 운영 콘솔에서 AWS을 관리할 훅을 호출한다 */
  const awsNotice = <AwsLoginNotice page={page} connection={aws} /> /* 운영 콘솔의 AWS 안내를 정한다 */
  const emptyRegistry = directory.registryAvailable && !directory.stacks.length && !directory.loading && !directory.error /* 비어 있는 등록 정보 값을 결정할 조건을 비교한다 */
  const renderSelector = (inventory?: AwsInventory, refresh?: ReactNode) => page === 'overview' && directory.registryAvailable /* 운영 콘솔에서 사용할 renderSelector 함수를 정의한다 */
    ? <StackRegistryControls stacks={directory.stacks} hiddenStacks={directory.hiddenStacks} canHide={directory.canHide} /* 운영 콘솔 조건이 참일 때 사용할 값을 정한다 */
      active={directory.active?.stack_id} inventory={inventory} /* 활성을 하위 컴포넌트에 전달한다 */
      empty={emptyRegistry} refresh={refresh} onSelect={directory.select} onSaved={directory.refresh} /> /* 비어 있는을 하위 컴포넌트에 전달한다 */
    : <>{/* 운영 콘솔 조건이 거짓일 때 사용할 값을 정한다 */}
      {refresh && <div className="console-stack-tools">{refresh}</div>}{/* 표시 조건에 맞는 운영 콘솔 내용만 렌더링한다 */}
      <StackSelector stacks={directory.stacks} active={directory.active?.stack_id} inventory={inventory} onSelect={directory.select} />{/* 운영 콘솔에서 StackSelector을 렌더링한다 */}
    </> /* 운영 콘솔에서 여러 요소를 추가 태그 없이 묶는다 */
  const standalone = directory.active?.vpc_mode === 'terraform' || directory.active?.vpc_mode === 'pending' /* standalone 값을 결정할 조건을 비교한다 */
  const operationPrerequisite = !directory.active ? operationGuidance(directory.loading ? 'loading' /* 조건에 맞춰 operationPrerequisite를 선택한다 */
    : directory.error ? 'directory_unavailable' : 'stack_unselected') /* 운영 콘솔 조건이 거짓일 때 사용할 값을 정한다 */
    : !standalone && !aws.available ? operationGuidance(aws.status === 'checking' ? 'loading' /* 운영 콘솔 조건이 거짓일 때 사용할 값을 정한다 */
      : aws.status === 'unavailable' ? 'aws_check_failed' : 'aws_login_required') : undefined /* 운영 콘솔 조건이 거짓일 때 사용할 값을 정한다 */
  const ready = !directory.loading && !directory.error /* 준비 여부 값을 결정할 조건을 비교한다 */
  const managementVisible = page === 'overview' || (ready && page !== 'home') /* managementVisible 값을 결정할 조건을 비교한다 */
  const views = <ManagementViews onStackConfigured={directory.refresh} visible={managementVisible} stack={directory.active} renderSelector={renderSelector} operationPrerequisite={operationPrerequisite} /* 운영 콘솔의 views을 정한다 */
    awsAvailable={standalone || aws.available && (Boolean(directory.active) || !directory.registryAvailable && !directory.loading && !directory.error)} /* AWS 가용을 하위 컴포넌트에 전달한다 */
    awsVersion={aws.version} /* AWS 버전을 하위 컴포넌트에 전달한다 */
    awsNotice={<>{!standalone && awsNotice}{directory.error && <p role="alert" className="panel-body subtle">{directory.error}{' '}{/* AWS 안내를 하위 컴포넌트에 전달한다 */}
      <button type="button" className="btn btn-text ops-button" onClick={() => directory.refresh()}>다시 불러오기</button></p>}</>} /> /* ‘다시 불러오기’ 버튼을 표시한다 */
  return <OperationToastSoundProvider><AppShell page={page} environment="prod" account={account}>{/* 운영 콘솔에서 OperationToastSoundProvider을 렌더링한다 */}
    {page === 'home' ? <ManagementHome stacks={directory.stacks} directoryLoading={directory.loading} directoryError={directory.error} /* 표시 조건에 맞는 운영 콘솔 내용만 렌더링한다 */
      awsNotice={awsNotice} awsAvailable={aws.available} awsChecking={aws.status === 'checking'} awsVersion={aws.version} /* AWS 안내를 하위 컴포넌트에 전달한다 */
      onSelectStack={(id) => { directory.select(id); navigate('overview') }} /> /* onSelectStack을 하위 컴포넌트에 전달한다 */
      : !managementVisible && (directory.loading ? <div className="page">{/* 운영 콘솔 조건이 거짓일 때 사용할 값을 정한다 */}
          <header className="page-heading"><h1 tabIndex={-1}>{page === 'audit' ? 'CCE 점검' /* 운영 콘솔 머리글을 배치한다 */
            : page === 'incidents' ? '장애 타임라인' : incidentReport ? '통합 사고 보고서' : '점검 보고서'}</h1></header>{/* 운영 콘솔 조건이 거짓일 때 사용할 값을 정한다 */}
          <LoadingRows label="AWS 환경 목록 조회 중" count={1} />{/* 운영 콘솔에서 LoadingRows을 렌더링한다 */}
          {page === 'audit' ? <div className="console-audit-grid">{/* 표시 조건에 맞는 운영 콘솔 내용만 렌더링한다 */}
            <LoadingPanel label="Git 점검 스크립트 조회 중" count={4} />{/* 운영 콘솔에서 LoadingPanel을 렌더링한다 */}
            <LoadingPanel label="점검 상태 조회 중" count={4} />{/* 운영 콘솔에서 LoadingPanel을 렌더링한다 */}
          </div> : <LoadingPanel label="기록 조회 중" count={8} />}{/* 운영 콘솔 영역을 닫는다 */}
        </div> /* 운영 콘솔 영역을 닫는다 */
        : <section className="card panel live-waiting" role="alert">{/* 운영 콘솔 조건이 거짓일 때 사용할 값을 정한다 */}
          <p>{directory.error}</p>{/* directory.error을 문단에 표시한다 */}
          <button type="button" className="btn btn-outline ops-button" onClick={() => directory.refresh()}>다시 불러오기</button>{/* ‘다시 불러오기’ 버튼을 표시한다 */}
        </section>)}{/* 운영 콘솔 구역을 닫는다 */}
    {views}{/* views을 화면에 표시한다 */}
  </AppShell></OperationToastSoundProvider> /* 운영 콘솔 AppShell을 닫는다 */
} /* ProdApp의 처리 범위를 닫는다 */

function ManagementViews({ onStackConfigured, visible, stack, renderSelector, awsAvailable, awsVersion, awsNotice, operationPrerequisite }: { /* 운영 콘솔의 ManagementViews을 화면에 구성한다 */
  onStackConfigured: () => void /* 첫 계획을 승인하면 해당 스택의 구성 정보를 새로 읽는다 */
  visible: boolean; stack?: ManagedStack; renderSelector: (inventory?: AwsInventory, refresh?: ReactNode) => ReactNode /* 표시 여부 항목에 대응하는 값을 지정한다 */
  awsAvailable: boolean; awsVersion: number; awsNotice: ReactNode; operationPrerequisite?: OperationGuidance /* AWS 가용 항목에 대응하는 값을 지정한다 */
}) { /* ManagementViews의 처리 단계를 마친다 */
  const { page, incidentReport, incidentId } = useRoute('home') /* 운영 콘솔에서 페이지를 관리할 훅을 호출한다 */
  const terraformOnly = stack?.vpc_mode === 'terraform' || stack?.vpc_mode === 'pending' /* terraformOnly 값을 결정할 조건을 비교한다 */
  const stackId = stack?.stack_id /* 운영 콘솔의 스택 ID를 정한다 */
  const scope = JSON.stringify([stackId, stack?.vpc_id]) /* stringify 호출 결과를 범위 값으로 사용한다 */
  const [selection, setSelection] = useState<{ stackId?: string; audit?: { nodeId: string; scope: AuditScope }; reportNodeId?: string }>({ stackId }) /* 선택 정보를 화면 상태로 두고 갱신 함수를 받는다 */
  if (selection.stackId !== stackId) setSelection({ stackId }) /* 운영 콘솔의 스택 식별자 조건을 검사한다 */
  const stackSelector = !visible || page === 'overview' ? null : renderSelector() /* 스택 선택자 값을 결정할 조건을 비교한다 */

  function openAudit(nodeId: string, scope: AuditScope = 'auto') { /* 운영 콘솔에서 점검을 연다 */
    setSelection((previous) => ({ ...previous, audit: { nodeId, scope } })) /* 선택 정보를 새 상태로 갱신한다 */
    navigate('audit') /* 운영 콘솔에서 navigate를 호출한다 */
  } /* openAudit의 처리 범위를 닫는다 */

  function selectReportNode(reportNodeId: string) { /* 운영 콘솔에서 보고서 노드를 선택한다 */
    setSelection((previous) => previous.reportNodeId === reportNodeId ? previous : { ...previous, reportNodeId }) /* 선택 정보를 새 상태로 갱신한다 */
  } /* selectReportNode의 처리 범위를 닫는다 */

  function openReport(nodeId: string) { /* 운영 콘솔에서 보고서를 연다 */
    selectReportNode(nodeId) /* 운영 콘솔에서 selectReportNode를 호출한다 */
    navigate('reports') /* 운영 콘솔에서 navigate를 호출한다 */
  } /* openReport의 처리 범위를 닫는다 */

  return ( /* 운영 콘솔 처리 결과를 호출부에 반환한다 */
    <OperationToastProvider key={scope}>{/* 운영 콘솔에서 OperationToastProvider을 렌더링한다 */}
      <AuditRunsProvider active={!terraformOnly && visible && (page === 'audit' || page === 'reports' && !incidentReport)}>{/* 운영 콘솔에서 AuditRunsProvider을 렌더링한다 */}
        <div hidden={!visible || page !== 'overview'}>{/* 운영 콘솔 영역을 배치한다 */}
          <LiveOverview onStackConfigured={onStackConfigured} active={visible && page === 'overview'} stack={stack} renderStackSelector={renderSelector} onAudit={openAudit} /* 운영 콘솔에서 LiveOverview를 렌더링한다 */
            awsAvailable={awsAvailable} awsVersion={awsVersion} operationPrerequisite={operationPrerequisite} /* AWS 가용을 하위 컴포넌트에 전달한다 */
            awsNotice={page === 'overview' ? awsNotice : null} />{/* AWS 안내를 하위 컴포넌트에 전달한다 */}
        </div>{/* 운영 콘솔 영역을 닫는다 */}
        {visible && terraformOnly && page !== 'overview' && <div className="page">{/* 표시 조건에 맞는 운영 콘솔 내용만 렌더링한다 */}
          <header className="page-heading"><h1>{page === 'audit' ? 'CCE 점검' : page === 'incidents' ? '장애 타임라인' : '보고서'}</h1></header>{/* 운영 콘솔 머리글을 배치한다 */}
          {stackSelector}{/* 스택 선택자를 화면에 표시한다 */}
          <p className="card panel panel-body">{stack.vpc_mode === 'pending' ? '운영 현황의 인프라 구성에서 Terraform 폴더를 선택하세요.' : '일반 Terraform 스택은 운영 현황에서 관리합니다. 이 기능을 사용하려면 VPC 스택을 선택하세요.'}</p>{/* 구성 여부에 따라 다음 단계를 안내한다 */}
        </div>}{/* 운영 콘솔 영역을 닫는다 */}
        {visible && !terraformOnly && page === 'audit' && <LiveAudit stackSelector={stackSelector} stack={stack} nodeId={selection.audit?.nodeId} initialScope={selection.audit?.scope} onReport={openReport} />}{/* 표시 조건에 맞는 운영 콘솔 내용만 렌더링한다 */}
        {visible && !terraformOnly && (page === 'incidents' || incidentReport) && <Incidents stackSelector={stackSelector} stack={stack} id={incidentId} report={incidentReport} />}{/* 표시 조건에 맞는 운영 콘솔 내용만 렌더링한다 */}
        {visible && !terraformOnly && page === 'reports' && !incidentReport && ( /* 표시 조건에 맞는 운영 콘솔 내용만 렌더링한다 */
          <div className="page report-page">{/* 운영 콘솔 영역을 배치한다 */}
            <header className="page-heading"><h1 tabIndex={-1}>점검 보고서</h1></header>{/* ‘점검 보고서’ 머리글을 표시한다 */}
            {stackSelector}{/* 스택 선택자를 화면에 표시한다 */}
            <Suspense fallback={<LoadingPanel label="보고서 화면 준비 중" count={8} />}>{/* 운영 콘솔에서 Suspense를 렌더링한다 */}
              <LiveReports awaitingVpc={stack?.vpc_mode === 'new' && !stack.vpc_id} preferredNodeId={selection.reportNodeId} onSelect={selectReportNode} onAuditRequested={openAudit} />{/* 운영 콘솔에서 LiveReports을 렌더링한다 */}
            </Suspense>{/* 운영 콘솔 Suspense를 닫는다 */}
          </div> /* 운영 콘솔 영역을 닫는다 */
        )}{/* ManagementViews의 처리 범위를 닫는다 */}
      </AuditRunsProvider>{/* 운영 콘솔 AuditRunsProvider을 닫는다 */}
    </OperationToastProvider> /* 운영 콘솔 OperationToastProvider을 닫는다 */
  ) /* ManagementViews의 인수 구성을 마친다 */
} /* ManagementViews의 처리 범위를 닫는다 */
