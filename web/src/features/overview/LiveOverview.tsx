import { LoadingRows } from '../../components/PanelLoading' /* 운영 현황에 필요한 PanelLoading 모듈을 불러온다 */
import { ManualRecoveryControl } from '../recovery/ManualRecoveryControl' /* 운영 현황에 필요한 ManualRecoveryControl 모듈을 불러온다 */
import { recoveryActionForDetails } from '../recovery/manualRecovery' /* 운영 현황에 필요한 manualRecovery 모듈을 불러온다 */
import { Cloud, RefreshCw, TriangleAlert } from 'lucide-react' /* 운영 현황에 쓸 아이콘을 선택한다 */
import { Fragment, useCallback, useEffect, useLayoutEffect, useMemo, useState } from 'react' /* 운영 현황에 필요한 React 기능을 불러온다 */
import type { ReactNode } from 'react' /* react에서 타입 정보만 가져온다 */
import { useAuditCatalog } from '../audit/auditApi' /* 운영 현황에 필요한 auditApi 모듈을 불러온다 */
import type { AuditScope } from '../audit/auditApi' /* auditApi에서 타입 정보만 가져온다 */
import { FailoverDemo } from '../incidents/FailoverDemo' /* 운영 현황에 필요한 FailoverDemo 모듈을 불러온다 */
import type { DemoRun, Workload } from '../incidents/FailoverDemo' /* FailoverDemo에서 타입 정보만 가져온다 */
import { nodeObservation } from '../incidents/failoverScope' /* 운영 현황에 필요한 failoverScope 모듈을 불러온다 */
import { fetchAwsInventory } from '../../observations/awsInventory' /* 운영 현황에 필요한 awsInventory 모듈을 불러온다 */
import type { AwsInstance, AwsInventory } from '../../observations/awsInventory' /* awsInventory에서 타입 정보만 가져온다 */
import { databaseEvidence } from './databaseEvidence' /* 운영 현황에 필요한 databaseEvidence 모듈을 불러온다 */
import { useDatabaseBackup } from '../../observations/databaseBackup' /* 운영 현황에 필요한 databaseBackup 모듈을 불러온다 */
import { ArchitectureMap, NetworkInspector } from './ArchitectureMap' /* 운영 현황에 필요한 ArchitectureMap 모듈을 불러온다 */
import type { ResourceSelection } from './ArchitectureMap' /* ArchitectureMap에서 타입 정보만 가져온다 */
import { OverviewWorkbench } from './OverviewWorkbench' /* 운영 현황에 필요한 OverviewWorkbench 모듈을 불러온다 */
import { nodeIntervals } from '../monitoring/monitoringIntervals'
import { ServerMetrics } from '../monitoring/ServerMetrics' /* 운영 현황에 필요한 ServerMetrics 모듈을 불러온다 */
import { TerraformProgress, terraformProgressStatus, useExpectedTopology, useTerraformRun, useTerraformVerificationDeadline } from '../terraform/TerraformProgress' /* 운영 현황에 필요한 TerraformProgress 모듈을 불러온다 */
import { applyProgress, terraformFinishedAt, terraformOperation, terraformRunActive, terraformVerificationWindow } from '../terraform/terraformProgressState' /* 운영 현황에 필요한 terraformProgressState 모듈을 불러온다 */
import type { TerraformRun } from '../terraform/terraformProgressState' /* terraformProgressState에서 타입 정보만 가져온다 */
import { navigate } from '../../AppShell' /* 운영 현황에 필요한 AppShell 모듈을 불러온다 */
import { useOperationToasts } from '../../shared/operationToasts' /* 운영 현황에 필요한 operationToasts 모듈을 불러온다 */
import { terraformActionLabel, terraformOutcome } from '../../shared/operationJobNotices' /* 운영 현황에 필요한 operationJobNotices 모듈을 불러온다 */
import type { TerraformAction } from '../../shared/operationJobNotices' /* operationJobNotices에서 타입 정보만 가져온다 */
import { TerraformActions } from '../terraform/TerraformActions' /* 운영 현황에 필요한 TerraformActions 모듈을 불러온다 */
import { TerraformSourceControl } from '../terraform/TerraformSourceControl' /* 운영 현황에 필요한 TerraformSourceControl 모듈을 불러온다 */
import type { ManagedStack } from '../stacks/stackScope' /* stackScope에서 타입 정보만 가져온다 */
import { fetchNodeOverview } from '../../observations/metricsData' /* 운영 현황에 필요한 metricsData 모듈을 불러온다 */
import { startPolling } from '../../observations/polling' /* 운영 현황에 필요한 polling 모듈을 불러온다 */
import { nodeRequestActivity } from '../../observations/requestActivity' /* 운영 현황에 필요한 requestActivity 모듈을 불러온다 */
import { useRequestActivity } from '../../observations/useRequestActivity' /* 운영 현황에 필요한 useRequestActivity 모듈을 불러온다 */
import { collectorHealthStatus, compareAvailabilityZones, computeStatus, isMonitoringWitness, monitoringForNode, serviceObservationsForDisplay, serviceStatus } from '../monitoring/monitoringStatus' /* 운영 현황에 필요한 monitoringStatus 모듈을 불러온다 */
import type { DeploymentObservation, MonitoringObservation, NodeStatus, NodeStatuses } from '../monitoring/monitoringStatus' /* monitoringStatus에서 타입 정보만 가져온다 */
import { useOperationRuns } from '../ansible/OperationRunsPanel' /* 운영 현황에 필요한 OperationRunsPanel 모듈을 불러온다 */
import { InfrastructureConsole } from '../../InfrastructureConsole' /* 운영 현황에 필요한 InfrastructureConsole 모듈을 불러온다 */
import type { DestroyConsoleUpdate } from '../../InfrastructureConsole' /* InfrastructureConsole에서 타입 정보만 가져온다 */
import { AnsibleDeployment } from '../ansible/AnsibleDeployment' /* 운영 현황에 필요한 AnsibleDeployment 모듈을 불러온다 */
import { operationGuidance } from '../../operationGuidance' /* 운영 현황에 필요한 operationGuidance 모듈을 불러온다 */
import type { OperationGuidance } from '../../operationGuidance' /* operationGuidance에서 타입 정보만 가져온다 */
import { NodeLogsPanel } from '../monitoring/ServiceLogsPanel' /* 운영 현황에 필요한 ServiceLogsPanel 모듈을 불러온다 */
import { ProvisioningPanel } from '../terraform/ProvisioningPanel' /* 운영 현황에 필요한 ProvisioningPanel 모듈을 불러온다 */
import { needsProvisioningWatch, provisioningPollInterval } from '../terraform/provisioningTimeline' /* 운영 현황에 필요한 provisioningTimeline 모듈을 불러온다 */
import { RecoveryPanel } from '../incidents/RecoveryPanel' /* 운영 현황에 필요한 RecoveryPanel 모듈을 불러온다 */
import { useRecoveryStatus } from '../incidents/recoveryStatus' /* 운영 현황에 필요한 recoveryStatus 모듈을 불러온다 */
import { healthForVpc, healthPollInterval, useServiceHealth } from '../../observations/serviceHealth' /* 운영 현황에 필요한 serviceHealth 모듈을 불러온다 */
import { formatTime } from '../../utils/time' /* 운영 현황에 필요한 time 모듈을 불러온다 */
import { useNginxRecovery } from '../incidents/nginxRecovery' /* 운영 현황에 필요한 nginxRecovery 모듈을 불러온다 */
import { useAlbTraffic } from '../../observations/trafficData' /* 운영 현황에 필요한 trafficData 모듈을 불러온다 */
import type { AlbTarget } from '../../observations/trafficData' /* trafficData에서 타입 정보만 가져온다 */
import { WorkloadMark } from '../../components/visuals' /* 운영 현황에 필요한 visuals 모듈을 불러온다 */
import type { ResourceStatus } from '../../components/visuals' /* visuals에서 타입 정보만 가져온다 */
import { folderNginxAccess, nginxAccess } from './nginxAccess' /* 운영 현황에 필요한 nginxAccess 모듈을 불러온다 */
import { runningServiceNames } from './workloadIdentity' /* 운영 현황에 필요한 workloadIdentity 모듈을 불러온다 */
import { InstanceDetails, NginxAccessButton } from './components/InstanceDetails' /* 운영 현황에 필요한 InstanceDetails 모듈을 불러온다 */
import { InventorySummary, StackMonitoring } from './components/OverviewSummary' /* 운영 현황에 필요한 OverviewSummary 모듈을 불러온다 */

type InventoryState = { inventory?: AwsInventory; loading: boolean; error?: string } /* 운영 현황에서 사용할 InventoryState 타입을 정의한다 */
type OverviewHeaderState = { stackId?: string; awsVersion: number; inventory?: AwsInventory; loading: boolean } /* 운영 현황에서 사용할 OverviewHeaderState 타입을 정의한다 */
type LiveOverviewProps = { /* 운영 현황에서 사용할 LiveOverviewProps 타입을 정의한다 */
  active: boolean; stack?: ManagedStack; renderStackSelector: (inventory?: AwsInventory, refresh?: ReactNode) => ReactNode /* 활성 항목에 대응하는 값을 지정한다 */
  onStackConfigured: () => void /* 첫 적용을 접수한 뒤 스택의 종류를 갱신한다 */
  onAudit: (id: string, scope?: AuditScope) => void /* onAudit 호출에 필요한 인수를 정한다 */
  awsAvailable: boolean; awsVersion: number; awsNotice: ReactNode; operationPrerequisite?: OperationGuidance /* AWS 가용 항목에 대응하는 값을 지정한다 */
} /* LiveOverviewProps의 처리 범위를 닫는다 */

export function LiveOverview({ onStackConfigured, active, stack, renderStackSelector, onAudit, awsAvailable, awsVersion, awsNotice, operationPrerequisite }: LiveOverviewProps) { /* 운영 현황의 LiveOverview를 화면에 구성한다 */
  const stackId = stack?.stack_id /* 운영 현황의 스택 ID를 정한다 */
  const [refreshRequest, setRefreshRequest] = useState(0) /* refreshRequest을 화면 상태로 두고 갱신 함수를 받는다 */
  const [header, setHeader] = useState<OverviewHeaderState>() /* 헤더를 화면 상태로 두고 갱신 함수를 받는다 */
  const current = awsAvailable && header?.stackId === stackId && header?.awsVersion === awsVersion ? header : undefined /* 현재 값을 결정할 조건을 비교한다 */
  const inventory = current?.inventory /* 운영 현황의 인벤토리를 정한다 */
  const region = stack?.region || inventory?.region /* 리전 값을 결정할 조건을 비교한다 */
  const terraformOnly = stack?.vpc_mode === 'terraform' || stack?.vpc_mode === 'pending' /* terraformOnly 값을 결정할 조건을 비교한다 */
  const loading = current?.loading ?? !terraformOnly /* 운영 현황의 로딩 여부를 정한다 */
  const refresh = awsAvailable && <button className="btn btn-outline ops-button inventory-refresh" type="button" /* refresh 값을 결정할 조건을 비교한다 */
    disabled={loading} aria-busy={loading} title={terraformOnly ? 'Terraform 실행 기록 새로고침' : 'AWS 구성 새로고침'} onClick={() => setRefreshRequest((previous) => previous + 1)}>{/* 운영 현황에서 조작을 막을 조건을 지정한다 */}
    <RefreshCw size={16} aria-hidden="true" />새로고침
  </button> /* 1행 운영 현황의 장식 요소를 화면 읽기 순서에서 뺀다 · 운영 현황 버튼을 닫는다 */

  return ( /* 운영 현황 처리 결과를 호출부에 반환한다 */
    <div className="page overview-page console-overview">{/* 운영 현황 영역을 배치한다 */}
      <header className="page-heading">{/* 운영 현황 머리글을 배치한다 */}
        <div>{/* 운영 현황 영역을 배치한다 */}
          <h1 tabIndex={-1}>운영 현황</h1>{/* ‘운영 현황’ 화면 제목을 표시한다 */}
          <p className="console-overview-meta">{/* 운영 현황 문단을 배치한다 */}
            {region && <span>{region === 'ap-northeast-2' && '서울 리전 · '}<code>{region}</code></span>}{/* 표시 조건에 맞는 운영 현황 내용만 렌더링한다 */}
            {stack?.vpc_mode === 'pending' && <span>Terraform 폴더 미선택</span>}{/* 첫 승인 전에는 연결된 폴더가 없다 */}
            {stack?.vpc_mode === 'terraform' && <span>일반 Terraform · <code>{stack.configuration_id}</code></span>}{/* 연결된 일반 폴더만 표시한다 */}
            {awsAvailable && !terraformOnly && <>{/* 표시 조건에 맞는 운영 현황 내용만 렌더링한다 */}
              <span className="console-overview-interval">{/* 운영 현황 문구를 배치한다 */}
                <span className="visually-hidden">자동 조회 주기 </span>{provisioningPollInterval / 1000}초
              </span>{/* 1행 ‘자동 조회 주기’ 문구를 표시한다 · 운영 현황 문구를 닫는다 */}
              <span className="mono inventory-updated">최근 조회: {inventory /* 운영 현황 문구를 배치한다 */
                ? <time dateTime={inventory.collected_at}>{formatTime(Date.parse(inventory.collected_at))} KST</time> /* 운영 현황 조건이 참일 때 사용할 값을 정한다 */
                : '—'}</span>{/* 운영 현황 조건이 거짓일 때 사용할 값을 정한다 */}
            </>}{/* 운영 현황에서 여러 요소를 추가 태그 없이 묶는다 */}
          </p>{/* 운영 현황 문단을 닫는다 */}
        </div>{/* 운영 현황 영역을 닫는다 */}
      </header>{/* 운영 현황 머리글을 닫는다 */}
      {renderStackSelector(inventory, refresh)}{/* renderStackSelector을 LiveOverview 처리에 사용한다 */}
      {awsNotice}{/* AWS 안내를 화면에 표시한다 */}
      <LiveOverviewContent onStackConfigured={onStackConfigured} key={stackId ?? ''} active={active} stack={stack} onAudit={onAudit} awsAvailable={awsAvailable} awsVersion={awsVersion} /* 운영 현황에서 LiveOverviewContent을 렌더링한다 */
        operationPrerequisite={operationPrerequisite} refreshRequest={refreshRequest} onHeaderChange={setHeader} />{/* operationPrerequisite를 하위 컴포넌트에 전달한다 */}
    </div> /* 운영 현황 영역을 닫는다 */
  ) /* LiveOverview의 인수 구성을 마친다 */
} /* LiveOverview의 처리 범위를 닫는다 */

const emptyInventory: InventoryState = { loading: true } /* 운영 현황의 비어 있는 인벤토리를 정한다 */

function LiveOverviewContent({ onStackConfigured, active, stack, onAudit, awsAvailable, awsVersion, operationPrerequisite, refreshRequest, onHeaderChange }: Omit<LiveOverviewProps, 'renderStackSelector' | 'awsNotice'> & { /* 선택한 스택의 인벤토리와 관측값을 구성도에 연결한다 */
  refreshRequest: number; onHeaderChange: (state: OverviewHeaderState) => void /* refreshRequest 항목에 대응하는 값을 지정한다 */
}) { /* LiveOverviewContent의 처리 단계를 마친다 */
  const stackId = stack?.stack_id /* 운영 현황의 스택 ID를 정한다 */
  const terraformOnly = stack?.vpc_mode === 'terraform' || stack?.vpc_mode === 'pending' /* terraformOnly 값을 결정할 조건을 비교한다 */
  const [selectedResource, setSelection] = useState<ResourceSelection>() /* 선택한 리소스를 화면 상태로 두고 갱신 함수를 받는다 */
  const [cache, setCache] = useState<{ version: number; value: InventoryState }>() /* 캐시를 화면 상태로 두고 갱신 함수를 받는다 */
  const state = awsAvailable && cache?.version === awsVersion ? cache.value : emptyInventory /* 상태 값을 결정할 조건을 비교한다 */
  const [applyPending, setApplyPending] = useState(false) /* applyPending을 화면 상태로 두고 갱신 함수를 받는다 */
  const [planPending, setPlanPending] = useState(false) /* 계획 대기 중인을 화면 상태로 두고 갱신 함수를 받는다 */
  const [terraformBusy, setTerraformBusy] = useState(false) /* Terraform 작업 진행 여부를 화면 상태로 두고 갱신 함수를 받는다 */
  const [demoLock, setDemoLock] = useState(false) /* 모의 장애 잠금을 화면 상태로 두고 갱신 함수를 받는다 */
  const onTerraformBusy = useCallback((busy: boolean, demoOnly = false) => { /* onTerraformBusy 함수의 참조를 의존 값이 바뀔 때까지 유지한다 */
    setTerraformBusy(busy) /* Terraform 작업 진행 여부를 새 상태로 갱신한다 */
    setDemoLock(busy && demoOnly) /* 모의 장애 잠금을 새 상태로 갱신한다 */
  }, []) /* 운영 현황에서 같은 작업을 매번 다시 만들지 않는다 */
  const [demo, setDemo] = useState<DemoRun>() /* 모의 장애를 화면 상태로 두고 갱신 함수를 받는다 */
  const [primary, setPrimary] = useState<{ vpc: string; selected: string; id: string }>() /* Primary를 화면 상태로 두고 갱신 함수를 받는다 */
  const [serviceBusy, setServiceBusy] = useState(false) /* 서비스 작업 진행 여부를 화면 상태로 두고 갱신 함수를 받는다 */
  const [deployment, setDeployment] = useState<DeploymentObservation>() /* 배포를 화면 상태로 두고 갱신 함수를 받는다 */
  const [consoleRequest, setConsoleRequest] = useState(0) /* consoleRequest을 화면 상태로 두고 갱신 함수를 받는다 */
  const [ownedTerraform, setOwnedTerraform] = useState<{ id: string; action: TerraformAction }>() /* ownedTerraform을 화면 상태로 두고 갱신 함수를 받는다 */
  const [destroyUpdate, setDestroyUpdate] = useState<DestroyConsoleUpdate>() /* destroyUpdate를 화면 상태로 두고 갱신 함수를 받는다 */
  const [detailsRequest, setDetailsRequest] = useState<{ kind: 'terraform' | 'service'; runId: string }>() /* 상세 내역 요청을 화면 상태로 두고 갱신 함수를 받는다 */
  const notify = useOperationToasts() /* 운영 현황에서 notify를 관리할 훅을 호출한다 */
  const vpcId = state.inventory?.vpc?.id /* 운영 현황의 VPC ID를 정한다 */
  const requestActivity = useRequestActivity(!terraformOnly && active && awsAvailable, stackId, vpcId, awsVersion, refreshRequest) /* 운영 현황에서 requestActivity를 관리할 훅을 호출한다 */
  const requestsFor = (node: AwsInstance) => nodeRequestActivity(requestActivity?.snapshot, node, requestActivity?.recentNodes, requestActivity?.failed) /* 운영 현황에서 사용할 requestsFor 함수를 정의한다 */

  const terraformAvailable = stack?.terraform_available !== false /* Terraform 가용 값을 결정할 조건을 비교한다 */
  const terraform = useTerraformRun(stackId, (active || Boolean(ownedTerraform)) && awsAvailable && terraformAvailable, /* 운영 현황에서 Terraform을 관리할 훅을 호출한다 */
    refreshRequest, ownedTerraform?.id) /* refreshRequest을 관련 항목에 포함한다 */
  const ownedRun = ownedTerraform && terraform.run?.run_id === ownedTerraform.id ? terraform.run : undefined /* ownedRun 값을 결정할 조건을 비교한다 */
  const verifyInBackground = !terraformOnly && ownedTerraform?.action === 'apply' && ownedRun?.status === 'succeeded' /* verifyInBackground 값을 결정할 조건을 비교한다 */
    && Date.now() < terraformFinishedAt(ownedRun) + terraformVerificationWindow /* Date.now 조건도 함께 만족해야 한다 */
  const readInfrastructure = !terraformOnly && (active || verifyInBackground) /* readInfrastructure 값을 결정할 조건을 비교한다 */
  // Resolve the inventory and first run summary before reading the same topology twice.
  const terraformActive = terraformRunActive(terraform.run) /* terraformRunActive 호출 결과를 Terraform 활성 값으로 사용한다 */
  const folderReady = stack?.vpc_mode === 'terraform' && active && terraform.loaded && !terraform.error && !terraformActive && !applyPending /* 폴더 준비 여부 값을 결정할 조건을 비교한다 */
    && (!terraform.run || (terraform.run.status === 'succeeded' && terraformOperation(terraform.run) === 'apply')) /* terraform.run 조건도 함께 만족해야 한다 */
  const knownScope = Boolean(state.inventory || state.error) && terraform.loaded /* knownScope 값을 결정할 조건을 비교한다 */
  const expected = useExpectedTopology(stackId, folderReady || (readInfrastructure && awsAvailable && terraformAvailable && knownScope), /* 운영 현황에서 예상을 관리할 훅을 호출한다 */
    terraform.run, refreshRequest, vpcId) /* Terraform을 LiveOverviewContent 처리에 사용한다 */
  const folderLinks = folderReady ? folderNginxAccess(stackId, expected.topology) : [] /* 조건에 맞춰 폴더 연결 목록을 선택한다 */
  useTerraformVerificationDeadline(terraformOnly ? undefined : terraform.run) /* 운영 현황에서 useTerraformVerificationDeadline를 호출한다 */
  const supportsAlbProbes = stack?.alb_probes_configured !== false /* supportsAlbProbes 값을 결정할 조건을 비교한다 */
  // ALB 상세가 열린 동안에만 현재 구성도에 쓰는 조회 한 곳에 속성을 요청한다.
  const routingFor = selectedResource?.kind === 'alb' ? selectedResource.id : undefined
  const showStructure = readInfrastructure && terraformAvailable
  const traffic = useAlbTraffic(active && (supportsAlbProbes || !terraformAvailable) ? vpcId : undefined, refreshRequest, /* 운영 현황에서 traffic를 관리할 훅을 호출한다 */
    { stackId, includeProbes: supportsAlbProbes, routingFor: showStructure ? undefined : routingFor }) /* 스택 ID를 LiveOverviewContent 처리에 사용한다 */
  const albStructure = useAlbTraffic(showStructure ? vpcId : undefined, refreshRequest, { stackId, includeProbes: false, routingFor }) /* 운영 현황에서 albStructure를 관리할 훅을 호출한다 */
  const mapTraffic = albStructure.snapshot ?? traffic.snapshot /* 운영 현황의 mapTraffic를 정한다 */
  const progress = applyProgress({ stackId, terraformOnly, inventory: state.inventory, traffic: albStructure.snapshot, /* applyProgress 호출 결과를 진행률 값으로 사용한다 */
    run: terraform.run, expected: expected.topology, topologyError: expected.error, inventoryError: Boolean(state.error), trafficError: Boolean(albStructure.error), /* 실행 항목에 대응하는 값을 지정한다 */
    disconnected: terraform.error, requesting: applyPending }) /* disconnected 항목에 대응하는 값을 지정한다 */
  const progressStatus = terraformProgressStatus(progress, terraform.run, /* terraformProgressStatus 호출 결과를 진행률 상태 값으로 사용한다 */
    { planning: planPending, requesting: applyPending, disconnected: terraform.error }) /* planning을 LiveOverviewContent 처리에 사용한다 */
  const working = !terraform.error && (applyPending || terraformActive || progress.verification === 'waiting') /* working 값을 결정할 조건을 비교한다 */
  useEffect(() => { /* 운영 현황 상태와 외부 동작을 동기화한다 */
    if (!readInfrastructure || !awsAvailable) return /* readInfrastructure 조건이 성립하지 않는 경우를 처리한다 */
    function update(updateValue: (previous: InventoryState) => InventoryState) { /* 갱신 값을 받아 운영 현황의 update 작업을 처리한다 */
      setCache((previous) => ({ version: awsVersion, value: updateValue(previous?.version === awsVersion ? previous.value : emptyInventory) })) /* 캐시를 새 상태로 갱신한다 */
    } /* update의 처리 범위를 닫는다 */

    update((previous) => ({ ...previous, loading: true })) /* 운영 현황에서 update를 호출한다 */
    return startPolling(async (signal) => { /* startPolling 호출 결과를 반환한다 */
      try { /* 운영 현황 작업 중 발생할 예외를 이 범위에서 처리한다 */
        const inventory = await fetchAwsInventory(AbortSignal.any([signal, AbortSignal.timeout(15_000)]), stackId) /* 비동기 작업을 마친 뒤 인벤토리를 받는다 */
        if (stackId && inventory.stack_id && inventory.stack_id !== stackId) throw new Error('선택한 환경의 응답과 일치하지 않습니다.') /* 운영 현황의 스택 식별자 조건을 검사한다 */
        if (!signal.aborted) update(() => ({ inventory, loading: false })) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } catch (error) { /* 운영 현황에서 처리 중 발생한 오류를 받아 처리한다 */
        const message = error instanceof Error ? error.message : 'AWS 인벤토리 조회에 실패했습니다.' /* 조건에 맞춰 메시지를 선택한다 */
        if (!signal.aborted) update((previous) => ({ ...previous, loading: false, error: message })) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } /* LiveOverviewContent의 처리 범위를 닫는다 */
      return provisioningPollInterval /* provisioningPollInterval을 호출부에 반환한다 */
    }).stop /* LiveOverviewContent의 처리 단계를 마친다 */
  }, [readInfrastructure, awsAvailable, awsVersion, refreshRequest, stackId]) /* 운영 현황에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  const viewTerraformConsole = () => setConsoleRequest((previous) => previous + 1) /* 운영 현황에서 사용할 viewTerraformConsole 함수를 정의한다 */

  function acceptTerraform(run: TerraformRun, action: TerraformAction) { /* 실행, 작업을 받아 운영 현황의 acceptTerraform 작업을 처리한다 */
    if (action === 'apply' && stack?.vpc_mode === 'pending') onStackConfigured() /* 첫 승인으로 연결된 폴더에 맞춰 운영 항목을 표시한다 */
    terraform.track(run) /* 운영 현황에서 track을 호출한다 */
    setOwnedTerraform({ id: run.run_id, action }) /* OwnedTerraform을 새 상태로 갱신한다 */
    notify({ id: 'terraform:' + run.run_id, title: terraformActionLabel[action] + ' 접수', /* 운영 현황에서 notify를 호출한다 */
      subtitle: stack?.display_name, status: 'pending' }) /* subtitle 항목에 대응하는 값을 지정한다 */
  } /* acceptTerraform의 처리 범위를 닫는다 */

  const openOperationDetails = useCallback((kind: 'terraform' | 'service', runId: string) => { /* openOperationDetails 함수의 참조를 의존 값이 바뀔 때까지 유지한다 */
    setDetailsRequest({ kind, runId }) /* 상세 내역 요청을 새 상태로 갱신한다 */
    navigate('overview') /* 운영 현황에서 navigate를 호출한다 */
  }, []) /* 운영 현황에서 같은 작업을 매번 다시 만들지 않는다 */

  useEffect(() => { /* 운영 현황 상태와 외부 동작을 동기화한다 */
    if (!active || !detailsRequest) return /* 활성 조건이 성립하지 않는 경우를 처리한다 */
    const frame = window.requestAnimationFrame(() => { /* frame 값을 결정할 조건을 비교한다 */
      const runId = CSS.escape(detailsRequest.runId) /* escape 호출 결과를 실행 ID 값으로 사용한다 */
      const exact = detailsRequest.kind === 'terraform' /* exact 값을 결정할 조건을 비교한다 */
        ? document.querySelector<HTMLDetailsElement>(`details[data-terraform-run-id="${runId}"]`) /* 운영 현황 조건이 참일 때 사용할 값을 정한다 */
        : document.querySelector<HTMLDetailsElement>(`.ansible-deployment [data-run-id="${runId}"] details, .ansible-deployment details[data-run-id="${runId}"]`) /* 운영 현황 조건이 거짓일 때 사용할 값을 정한다 */
      if (exact) { /* exact 조건에 따라 운영 현황 처리를 나눈다 */
        exact.open = true /* exact.open을 참으로 설정한다 */
        exact.querySelector('summary')?.focus() /* 운영 현황에서 querySelector을 호출한다 */
      } else if (detailsRequest.kind === 'terraform') { /* detailsRequest.kind 값이 비교 기준과 일치하는지 확인한다 */
        setConsoleRequest((previous) => previous + 1) /* ConsoleRequest을 새 상태로 갱신한다 */
      } else { /* 운영 현황에서 앞 조건에 해당하지 않는 경우를 처리한다 */
        const history = document.querySelector<HTMLDetailsElement>('.ansible-deployment .deployment-history') /* 운영 현황의 이력을 정한다 */
        if (history) { /* 이력 조건에 따라 운영 현황 처리를 나눈다 */
          history.open = true /* history.open을 참으로 설정한다 */
          history.querySelector('summary')?.focus() /* 운영 현황에서 querySelector을 호출한다 */
        } /* LiveOverviewContent의 처리 범위를 닫는다 */
      } /* LiveOverviewContent의 처리 범위를 닫는다 */
      setDetailsRequest(undefined) /* 상세 내역 요청을 새 상태로 갱신한다 */
    }) /* LiveOverviewContent의 처리 범위를 닫는다 */
    return () => window.cancelAnimationFrame(frame) /* 운영 현황 의존 값이 바뀌거나 화면을 떠날 때 정리한다 */
  }, [active, detailsRequest]) /* 운영 현황에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  const recordDestroyUpdate = useCallback((next: DestroyConsoleUpdate) => { /* recordDestroyUpdate 함수의 참조를 의존 값이 바뀔 때까지 유지한다 */
    setDestroyUpdate((previous) => previous?.runId === next.runId /* DestroyUpdate를 새 상태로 갱신한다 */
      && (previous.outcome === 'no_changes' || previous.outcome === next.outcome) ? previous : next) /* previous.outcome 조건도 함께 만족해야 한다 */
  }, []) /* 운영 현황에서 같은 작업을 매번 다시 만들지 않는다 */
  const pendingDestroyResult = ownedTerraform?.action === 'destroy' && ownedRun?.status === 'succeeded' /* pendingDestroyResult 값을 결정할 조건을 비교한다 */
    && ownedRun.run_id !== destroyUpdate?.runId ? ownedRun.run_id : undefined /* ownedRun.run_id 값이 있는지 확인한다 */
  useEffect(() => { /* 운영 현황 상태와 외부 동작을 동기화한다 */
    if (!pendingDestroyResult) return /* pendingDestroyResult 조건이 성립하지 않는 경우를 처리한다 */
    // On installations without a retained SSE event, keep the proven successful result.
    const timer = window.setTimeout(() => recordDestroyUpdate({ runId: pendingDestroyResult, outcome: 'finished' }), 1_500) /* 타이머 타이머로 다음 처리를 예약한다 */
    return () => window.clearTimeout(timer) /* 기존 운영 현황 예약을 취소해 중복 실행을 막는다 */
  }, [pendingDestroyResult, recordDestroyUpdate]) /* 운영 현황에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useEffect(() => { /* 운영 현황 상태와 외부 동작을 동기화한다 */
    if (!ownedTerraform || !ownedRun) return /* ownedTerraform 조건이 성립하지 않는 경우를 처리한다 */
    const noChanges = ownedRun.run_id === destroyUpdate?.runId ? destroyUpdate.outcome === 'no_changes' : undefined /* noChanges 값을 결정할 조건을 비교한다 */
    const outcome = terraformOutcome(ownedRun, ownedTerraform.action, progress.verification, noChanges) /* terraformOutcome 호출 결과를 outcome 값으로 사용한다 */
    if (!outcome) return /* outcome 조건이 성립하지 않는 경우를 처리한다 */
    notify({ ...outcome, id: 'terraform:' + ownedRun.run_id, subtitle: stack?.display_name, /* 운영 현황에서 notify를 호출한다 */
      onDetails: outcome.status === 'error' ? () => openOperationDetails('terraform', ownedRun.run_id) : undefined }) /* onDetails 항목에 대응하는 값을 지정한다 */
    setOwnedTerraform(undefined) /* OwnedTerraform을 새 상태로 갱신한다 */
  }, [destroyUpdate, notify, openOperationDetails, ownedRun, ownedTerraform, progress.verification, stack?.display_name]) /* 운영 현황에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  const { inventory, loading, error } = state /* 운영 현황의 인벤토리를 정한다 */
  const completedDestroy = progress.operation === 'destroy' && terraform.run?.status === 'succeeded' ? terraform.run.run_id : undefined /* completedDestroy 값을 결정할 조건을 비교한다 */
  const backup = useDatabaseBackup(!terraformOnly && active && awsAvailable ? stackId : undefined, vpcId, completedDestroy) /* 운영 현황에서 백업을 관리할 훅을 호출한다 */
  const deploymentPrerequisite = operationPrerequisite ?? (!inventory /* 운영 현황의 deploymentPrerequisite를 정한다 */
    ? operationGuidance(error ? 'aws_check_failed' : 'loading') /* 운영 현황 조건이 참일 때 사용할 값을 정한다 */
    : !vpcId ? operationGuidance('no_workload_targets') : undefined) /* 운영 현황 조건이 거짓일 때 사용할 값을 정한다 */
  const selection = selectedResource?.kind === 's3' && selectedResource.id !== backup?.destination?.bucket_name ? undefined : selectedResource /* 선택 정보 값을 결정할 조건을 비교한다 */
  const backupDetailClosed = selectedResource?.kind === 's3' && !selection /* backupDetailClosed 값을 결정할 조건을 비교한다 */
  useLayoutEffect(() => { /* 운영 현황 상태와 외부 동작을 동기화한다 */
    if (!backupDetailClosed) return /* backupDetailClosed 조건이 성립하지 않는 경우를 처리한다 */
    setSelection(undefined) /* 선택 정보를 새 상태로 갱신한다 */
    const focused = document.activeElement /* 운영 현황의 focused를 정한다 */
    if (focused !== document.body && !focused?.closest('#resource-inspector')) return /* focused 값이 비교 기준과 일치하는지 확인한다 */
    const fallback = (vpcId && document.getElementById('topology-vpc:' + vpcId)) /* fallback 값을 결정할 조건을 비교한다 */
      || document.querySelector<HTMLElement>('.console-overview .page-heading h1') /* 앞 조건이 거짓이면 이 조건도 검사한다 */
    fallback?.focus({ preventScroll: true }) /* fallback을 LiveOverviewContent 처리에 사용한다 */
  }, [backupDetailClosed, vpcId]) /* 운영 현황에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
  const provisioning = working || Boolean(!stackId && inventory && needsProvisioningWatch(inventory)) /* provisioning 값을 결정할 조건을 비교한다 */
  useLayoutEffect(() => { /* 운영 현황 상태와 외부 동작을 동기화한다 */
    onHeaderChange({ stackId, awsVersion, inventory, loading: terraformOnly ? !terraform.loaded && !terraform.error : loading }) /* 운영 현황에서 onHeaderChange를 호출한다 */
  }, [stackId, awsVersion, inventory, loading, onHeaderChange, terraformOnly, terraform.loaded, terraform.error]) /* 운영 현황에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  const queriedHealth = useServiceHealth(!terraformOnly && active && awsAvailable && Boolean(stackId || inventory?.instances.length), stackId, awsVersion) /* 운영 현황에서 queriedHealth을 관리할 훅을 호출한다 */
  const serviceHealth = healthForVpc(queriedHealth, vpcId) /* healthForVpc 호출 결과를 서비스 상태 검사 값으로 사용한다 */
  const loadNodeOverview = useCallback((nodeId: string, signal: AbortSignal) => /* loadNodeOverview 함수의 참조를 의존 값이 바뀔 때까지 유지한다 */
    fetchNodeOverview(nodeId, signal, stackId), [stackId]) /* 운영 현황에서 fetchNodeOverview를 호출한다 */
  const nodeMonitoring = useMemo(() => new Map(inventory?.instances.map((node) => /* 노드 모니터링 계산 결과를 의존 값이 바뀔 때까지 재사용한다 */
    [node.id, monitoringForNode(node, serviceHealth.byNode, serviceHealth.byZone)])), [inventory, serviceHealth.byNode, serviceHealth.byZone]) /* 노드를 LiveOverviewContent 처리에 사용한다 */
  const lifecycle = vpcId && deployment?.vpc_id === vpcId /* lifecycle 값을 결정할 조건을 비교한다 */
    && (deployment.observed_at || deployment.state === 'stopping') ? deployment : undefined /* deployment.observed_at 값이 있는지 확인한다 */
  const observedServices = useMemo(() => { /* 관측 서비스 목록 계산 결과를 의존 값이 바뀔 때까지 재사용한다 */
    const result = new Map(serviceHealth.servicesByNode) /* 결과 항목을 키별로 관리한다 */
    for (const node of inventory?.instances ?? []) { /* 운영 현황에서 노드를 하나씩 처리한다 */
      const observations = result.get(node.id) /* get 호출 결과를 관측 목록 값으로 사용한다 */
      if (!observations) continue /* 관측 목록 조건이 성립하지 않는 경우를 처리한다 */
      const visible = serviceObservationsForDisplay(node, observations, nodeMonitoring.get(node.id), lifecycle) /* serviceObservationsForDisplay 호출 결과를 표시 여부 값으로 사용한다 */
      if (visible.length > 0) result.set(node.id, visible) /* visible.length 조건에 따라 운영 현황 처리를 나눈다 */
      else result.delete(node.id) /* 앞의 조건이 맞지 않을 때 적용할 값을 선택한다 */
    } /* LiveOverviewContent의 처리 범위를 닫는다 */
    return result /* 결과를 호출부에 반환한다 */
  }, [inventory, lifecycle, nodeMonitoring, serviceHealth.servicesByNode]) /* 운영 현황에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
  const serviceNamesByNode = useMemo(() => new Map((inventory?.instances ?? []).map((node) => /* serviceNamesByNode 계산 결과를 의존 값이 바뀔 때까지 재사용한다 */
    [node.id, runningServiceNames(node, observedServices.get(node.id))] as const)), /* 노드를 LiveOverviewContent 처리에 사용한다 */
  [inventory?.instances, observedServices]) /* 인벤토리를 LiveOverviewContent 처리에 사용한다 */
  const recoveryVpc = active && inventory?.instances.some(({ role }) => role === 'db_restore') ? vpcId : undefined /* 복구 VPC 조건을 만족하는 항목을 찾는다 */
  const operationRuns = useOperationRuns(recoveryVpc) /* 운영 현황에서 operationRuns을 관리할 훅을 호출한다 */
  const recoveryQuery = useRecoveryStatus(recoveryVpc) /* 운영 현황에서 복구 조회를 관리할 훅을 호출한다 */
  const recoveryStatus = recoveryQuery.status /* 운영 현황의 복구 상태를 정한다 */
  const recovery = recoveryStatus && inventory?.instances.some(({ id, role }) => id === recoveryStatus.target_id && role === 'db_restore') ? recoveryStatus : undefined /* 복구 조건을 만족하는 항목을 찾는다 */
  const recoveryRecord = recoveryStatus === null ? null : recovery /* 복구 기록 값을 결정할 조건을 비교한다 */
  const evidence = useMemo(() => databaseEvidence(traffic.snapshot, inventory?.instances ?? [], recoveryRecord), /* 판정 근거 계산 결과를 의존 값이 바뀔 때까지 재사용한다 */
    [traffic.snapshot, inventory?.instances, recoveryRecord]) /* traffic를 LiveOverviewContent 처리에 사용한다 */
  const { connectedDatabases, databaseChecks, databaseLinks } = useMemo(() => ({ /* connectedDatabases 계산 결과를 의존 값이 바뀔 때까지 재사용한다 */
    connectedDatabases: new Set(evidence.connections.map(({ database }) => database.id)), /* connectedDatabases 항목에 대응하는 값을 지정한다 */
    databaseChecks: new Map(evidence.checks.map((check) => [check.app.id, check])), /* 데이터베이스 검사 목록 항목에 대응하는 값을 지정한다 */
    databaseLinks: evidence.connections.map(({ app, database }) => ({ appId: app.id, databaseId: database.id })), /* 데이터베이스 연결 목록 항목에 대응하는 값을 지정한다 */
  }), [evidence]) /* LiveOverviewContent의 처리 단계를 마친다 */
  const targetsByNode = useMemo(() => { /* targetsByNode 계산 결과를 의존 값이 바뀔 때까지 재사용한다 */
    const nodes = new Map<string, AlbTarget[]>() /* 노드 목록 항목을 키별로 관리한다 */
    for (const group of mapTraffic?.health ?? []) { /* 운영 현황에서 그룹을 하나씩 처리한다 */
      for (const target of group.targets) { /* 운영 현황에서 대상을 하나씩 처리한다 */
        if (!target.node_id) continue /* target.node_id 조건이 성립하지 않는 경우를 처리한다 */
        const registrations = nodes.get(target.node_id) ?? [] /* get 호출 결과를 registrations 값으로 사용한다 */
        registrations.push(target) /* registrations에 항목을 추가한다 */
        nodes.set(target.node_id, registrations) /* 노드 목록을 저장한다 */
      } /* LiveOverviewContent의 처리 범위를 닫는다 */
    } /* LiveOverviewContent의 처리 범위를 닫는다 */
    return nodes /* 노드 목록을 호출부에 반환한다 */
  }, [mapTraffic?.health]) /* 운영 현황에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
  const selectedId = selection?.kind === 'node' ? selection.id : undefined /* 선택한 ID 값을 결정할 조건을 비교한다 */
  const instance = inventory?.instances.find(({ id }) => id === selectedId) /* 인스턴스 조건을 만족하는 항목을 찾는다 */
  const recoveryAction = instance && recoveryActionForDetails(instance.role, instance.state) /* 복구 작업 값을 결정할 조건을 비교한다 */
  const witness = instance && isMonitoringWitness(instance) /* witness 값을 결정할 조건을 비교한다 */
  const intervals = nodeIntervals(inventory, stackId, instance?.role)
  const role = instance?.role /* 운영 현황의 역할을 정한다 */
  const demoWorkload: Workload | undefined = role === 'web' || role === 'api' || role === 'db' ? role /* 모의 장애 워크로드 값을 결정할 조건을 비교한다 */
    : role === 'db_standby' ? 'db' : undefined /* 운영 현황 조건이 거짓일 때 사용할 값을 정한다 */
  const nginxRecovery = useNginxRecovery(active && role === 'web' ? stackId : undefined, vpcId) /* 운영 현황에서 Nginx 복구를 관리할 훅을 호출한다 */
  const audit = useAuditCatalog(active && Boolean(instance) && !witness, false, JSON.stringify([vpcId, selectedId, refreshRequest])) /* 운영 현황에서 점검을 관리할 훅을 호출한다 */
  const selectedSubnet = inventory?.subnets.find(({ id }) => id === instance?.subnet_id) /* 선택한 서브넷 조건을 만족하는 항목을 찾는다 */
  const nodeServices = observedServices.get(instance?.id ?? '') ?? [] /* get 호출 결과를 노드 서비스 목록 값으로 사용한다 */
  const workloads = serviceNamesByNode.get(instance?.id ?? '') ?? [] /* get 호출 결과를 워크로드 목록 값으로 사용한다 */
  const demoHealth = instance && (role === 'web' || role === 'api') /* 모의 장애 상태 검사 값을 결정할 조건을 비교한다 */
    ? [instance.state, ...nodeServices.filter(row => row.kind === 'service').map(row => row.state).sort(), /* 운영 현황 조건이 참일 때 사용할 값을 정한다 */
        ...(targetsByNode.get(instance.id) ?? []).map(row => row.state).sort()].join('|') /* 운영 현황에서 를 호출한다 */
    : undefined /* 운영 현황 조건이 거짓일 때 사용할 값을 정한다 */
  const otherWork = terraformActive || applyPending || planPending || serviceBusy /* otherWork 값을 결정할 조건을 비교한다 */
  const actionsBusy = terraformBusy || otherWork /* 작업 목록 작업 진행 여부 값을 결정할 조건을 비교한다 */
  const onlyDemo = demoLock && !otherWork /* onlyDemo 값을 결정할 조건을 비교한다 */
  const demoControl = (serviceButton?: ReactNode, drillBusy = false, serverMode?: string) => active && stackId && vpcId && instance && demoWorkload && <FailoverDemo /* 운영 현황에서 사용할 demoControl 함수를 정의한다 */
    key={stackId + ':' + vpcId + ':' + instance.id + ':' + demoWorkload} stackId={stackId} vpcId={vpcId} /* 운영 현황에서 목록에서 같은 항목을 식별할 키를 지정한다 */
    nodeId={instance.id} workload={demoWorkload} healthKey={demoHealth} serverMode={serverMode} onObservation={setDemo} /* 노드 ID를 하위 컴포넌트에 전달한다 */
    onPrimary={setPrimary} busy={actionsBusy || drillBusy} serviceButton={serviceButton} /> /* onPrimary를 하위 컴포넌트에 전달한다 */
  const nginxUrl = instance && vpcId && workloads.includes('NGINX') && !error && !terraformActive && !applyPending /* Nginx URL 값을 결정할 조건을 비교한다 */
    && !terraform.error && !(terraform.run?.status === 'succeeded' && terraformOperation(terraform.run) === 'destroy') /* terraform.error 조건도 함께 만족해야 한다 */
    ? nginxAccess(stackId, vpcId, instance.id, expected.topology, /* 운영 현황 조건이 참일 때 사용할 값을 정한다 */
      !albStructure.error && expected.topology?.nginx_access?.[instance.id] ? mapTraffic : traffic.snapshot) /* albStructure를 LiveOverviewContent 처리에 사용한다 */
    : undefined /* 운영 현황 조건이 거짓일 때 사용할 값을 정한다 */

  const healthFailure: MonitoringObservation | undefined = serviceHealth.error ? { status: 'unavailable' } : undefined /* 조건에 맞춰 상태 검사 실패를 선택한다 */
  const computeFor = (node: AwsInstance): NodeStatus => error && inventory?.instances.includes(node) /* 운영 현황에서 사용할 computeFor 함수를 정의한다 */
    ? { label: 'EC2 상태 조회 지연', tone: 'muted' } : computeStatus(node) /* 운영 현황 조건이 참일 때 사용할 값을 정한다 */
  function statusFor(node: AwsInstance): NodeStatuses { /* 운영 현황에서 for을 확인한다 */
    const observed = demo && active && node.id && demo.stack_id === stackId && demo.vpc_id === vpcId /* 관측 값을 결정할 조건을 비교한다 */
      && demo.target.id === selectedId && demo.workload === demoWorkload && !otherWork && (!terraformBusy || onlyDemo) /* demo.target.id 조건도 함께 만족해야 한다 */
      ? nodeObservation(demo, node.id) : undefined /* 운영 현황 조건이 참일 때 사용할 값을 정한다 */
    const leader = active && !error && demoWorkload === 'db' && primary?.vpc === vpcId /* leader 값을 결정할 조건을 비교한다 */
      && primary?.selected === selectedId && primary?.id === node.id && node.state === 'running' /* Primary 조건도 함께 만족해야 한다 */
      && (node.role === 'db' || node.role === 'db_standby') /* node.role 조건도 함께 만족해야 한다 */
    return { compute: computeFor(node), observed, primary: leader, service: serviceStatus(node, observedServices.get(node.id) ?? [], /* 운영 현황 처리 결과를 호출부에 반환한다 */
      nodeMonitoring.get(node.id) ?? healthFailure, lifecycle) } /* 운영 현황에서 get을 호출한다 */
  } /* statusFor의 처리 범위를 닫는다 */

  const awaitingInventory = awsAvailable && loading && !inventory && !error /* awaitingInventory 값을 결정할 조건을 비교한다 */
  const infrastructure: ResourceStatus = progressStatus ?? (error ? { label: '인프라 조회 불가', tone: 'muted' } /* 조건에 맞춰 infrastructure를 선택한다 */
    : awaitingInventory ? { label: '인프라 조회 중', tone: 'blue' } /* 운영 현황 조건이 거짓일 때 사용할 값을 정한다 */
      : inventory?.vpc ? { label: '인프라 관측 확인', tone: 'good' } : { label: '인프라 미구성', tone: 'muted' }) /* 운영 현황 조건이 거짓일 때 사용할 값을 정한다 */
  const zones = [...serviceHealth.byZone].filter(([, { status }]) => status !== 'not_monitored') /* 영역 목록 조건에 맞는 항목만 남긴다 */
    .sort(([left], [right]) => compareAvailabilityZones(left, right)) /* 운영 현황에서 sort을 호출한다 */

  function selectNode(id: string) { setSelection({ kind: 'node', id }) } /* 운영 현황에서 노드를 선택한다 */

  function closeDetails() { /* 운영 현황에서 상세 내역을 닫는다 */
    if (selection) { /* 선택 정보 조건에 따라 운영 현황 처리를 나눈다 */
      setSelection(undefined) /* 선택 정보를 새 상태로 갱신한다 */
      window.requestAnimationFrame(() => document.getElementById('topology-' + selection.kind + ':' + selection.id)?.focus({ preventScroll: true })) /* 운영 현황에서 requestAnimationFrame를 호출한다 */
    } /* closeDetails의 처리 범위를 닫는다 */
  } /* closeDetails의 처리 범위를 닫는다 */

  return ( /* 운영 현황 처리 결과를 호출부에 반환한다 */
    <>{/* 운영 현황에서 여러 요소를 추가 태그 없이 묶는다 */}
      {error && <div className="live-notice" role="alert"><TriangleAlert size={18} aria-hidden="true" /><div>{/* 표시 조건에 맞는 운영 현황 내용만 렌더링한다 */}
        <strong>{inventory ? '마지막으로 확인한 구성도를 표시합니다.' : 'AWS 인벤토리를 불러오지 못했습니다.'}</strong><p>{error}</p>{/* 인벤토리를 강조 문구에 표시한다 */}
      </div></div>}{/* 운영 현황 영역을 닫는다 */}
      {stack?.vpc_mode === 'existing' && !terraformAvailable && <div className="live-notice">{/* 표시 조건에 맞는 운영 현황 내용만 렌더링한다 */}
        <Cloud size={18} aria-hidden="true" /><div><strong>관측 전용 VPC</strong>{/* ‘관측 전용 VPC’ Cloud를 표시한다 */}
          <p>이 VPC의 AWS 리소스를 조회합니다. 운영 Plan을 실행하려면 호환되는 Terraform 구성을 연결하세요.</p></div>{/* 운영 현황 문단을 배치한다 */}
      </div>}{/* 운영 현황 영역을 닫는다 */}
      <TerraformProgress inventory={inventory} run={terraform.run} progress={progress} status={terraformAvailable ? progressStatus : undefined} /* 운영 현황에서 TerraformProgress을 렌더링한다 */
        working={working} albObservationError={Boolean(albStructure.error)} /* working을 하위 컴포넌트에 전달한다 */
        showStages={!terraformOnly && awsAvailable && terraformAvailable && Boolean(stack || inventory && (!inventory.vpc || provisioning))} /* showStages을 하위 컴포넌트에 전달한다 */
        controls={awsAvailable && terraformAvailable && stack && <TerraformSourceControl key={stack.stack_id} stack={stack} active={active} />} /* controls을 하위 컴포넌트에 전달한다 */
        actions={<TerraformActions key={stack?.stack_id} stack={stack} refresh={refreshRequest} active={active} run={terraform.run} serviceBusy={serviceBusy} /* 작업 목록을 하위 컴포넌트에 전달한다 */
          prerequisite={operationPrerequisite ?? (terraformAvailable ? undefined : operationGuidance('stack_observation_only'))} /* prerequisite를 하위 컴포넌트에 전달한다 */
          onRun={acceptTerraform} onApplyPending={setApplyPending} onPlanningChange={setPlanPending} onBusyChange={onTerraformBusy} /* onRun을 하위 컴포넌트에 전달한다 */
          onViewConsole={viewTerraformConsole} />} />{/* onViewConsole를 하위 컴포넌트에 전달한다 */}
      {folderLinks.length > 0 && <section className="card panel console-folder-nginx" aria-label="Nginx">{/* 표시 조건에 맞는 운영 현황 내용만 렌더링한다 */}
        {folderLinks.map(({ id, url }) => <div key={id} className="console-selected-service">{/* 폴더 연결 목록을 순서대로 화면에 표시한다 */}
          <WorkloadMark names={['NGINX']} />{/* 운영 현황에서 WorkloadMark을 렌더링한다 */}
          <div><h3>NGINX</h3><p>{id}</p></div>{/* 운영 현황 영역을 배치한다 */}
          <NginxAccessButton url={url} />{/* 운영 현황에서 NginxAccessButton을 렌더링한다 */}
        </div>)}{/* 운영 현황 영역을 닫는다 */}
      </section>}{/* 운영 현황 구역을 닫는다 */}
      {!terraformOnly && <>{/* 표시 조건에 맞는 운영 현황 내용만 렌더링한다 */}
      {awsAvailable && <StackMonitoring infrastructure={infrastructure} zones={zones} /* 표시 조건에 맞는 운영 현황 내용만 렌더링한다 */
        hasVpc={Boolean(inventory?.vpc)} failed={Boolean(serviceHealth.error)} />}{/* hasVpc를 하위 컴포넌트에 전달한다 */}
      {(inventory?.vpc && !provisioning || awsAvailable && stack?.vpc_id && !inventory?.vpc) && <InventorySummary /* 표시 조건에 맞는 운영 현황 내용만 렌더링한다 */
        observed={Boolean(inventory?.vpc)} loading={awaitingInventory} /* 관측을 하위 컴포넌트에 전달한다 */
        health={(inventory?.instances ?? []).map(computeFor)} /* 상태 검사를 하위 컴포넌트에 전달한다 */
        services={(inventory?.instances ?? []).flatMap((node) => { /* 서비스 목록을 하위 컴포넌트에 전달한다 */
          const { service } = statusFor(node) /* statusFor 호출 결과를 서비스 값으로 사용한다 */
          return service ? [service] : [] /* 운영 현황 처리 결과를 호출부에 반환한다 */
        })} /* LiveOverviewContent의 처리 범위를 닫는다 */
      />}{/* LiveOverviewContent의 처리 범위를 닫는다 */}
      {inventory?.vpc ? ( /* 표시 조건에 맞는 운영 현황 내용만 렌더링한다 */
        <OverviewWorkbench selection={selection} detailTitle={witness ? 'EC2 상세' : undefined} /* 투표 전용 서버는 EC2 상세로 구분한다 */
          selectedNode={instance && { /* 상세와 구성도에서 같은 서버를 가리킨다 */
            name: instance.name || instance.id, /* 이름 태그가 없으면 인스턴스 ID를 쓴다 */
            workloads: workloads.length || witness ? workloads : ['EC2'], /* 확인된 서비스가 없으면 EC2로 표시하고 투표 노드는 제목과 중복을 피한다 */
          }} /* 선택한 서버가 사라지면 이전 이름도 지운다 */
          onClose={closeDetails} map={<ArchitectureMap inventory={inventory} traffic={mapTraffic} backup={backup} /* 운영 현황에서 OverviewWorkbench을 렌더링한다 */
          serviceNamesByNode={serviceNamesByNode} databaseLinks={databaseLinks} /* serviceNamesByNode를 하위 컴포넌트에 전달한다 */
          selection={selection} onSelect={setSelection} nodeStatus={statusFor} nodeRequests={requestsFor} />}>{/* 선택 정보를 하위 컴포넌트에 전달한다 */}
          {selection?.kind === 'node' ? <>{/* 표시 조건에 맞는 운영 현황 내용만 렌더링한다 */}
            <InstanceDetails instance={instance} subnet={selectedSubnet} statuses={instance && statusFor(instance)} requests={instance ? requestsFor(instance) : undefined} /* 운영 현황에서 InstanceDetails을 렌더링한다 */
              workloads={workloads} nginxUrl={nginxUrl} databaseEndpoint={inventory?.database_endpoint} /* 워크로드 목록을 하위 컴포넌트에 전달한다 */
              services={nodeServices} /* 서비스 목록을 하위 컴포넌트에 전달한다 */
              nginx={instance?.role === 'web' ? nginxRecovery.nodes[instance.id] : undefined} /* Nginx을 하위 컴포넌트에 전달한다 */
              targets={targetsByNode.get(instance?.id ?? '') ?? []} /* 대상 목록을 하위 컴포넌트에 전달한다 */
              databaseCheck={databaseChecks.get(instance?.id ?? '')} /* 데이터베이스 검사를 하위 컴포넌트에 전달한다 */
              databaseConnected={connectedDatabases.has(instance?.id ?? '')} healthError={serviceHealth.error} audit={audit} onAudit={onAudit} /* databaseConnected를 하위 컴포넌트에 전달한다 */
              recoveryPhase={recovery && recovery.target_id === instance?.id ? recovery.phase : undefined}>{/* 복구 단계를 하위 컴포넌트에 전달한다 */}
              {active && stackId && vpcId && instance && recoveryAction && /* 표시 조건에 맞는 운영 현황 내용만 렌더링한다 */
                <ManualRecoveryControl key={stackId + ':' + vpcId + ':' + instance.id} /* 운영 현황에서 ManualRecoveryControl을 렌더링한다 */
                  stackId={stackId} vpc={vpcId} instanceId={instance.id} name={instance.name ?? instance.id} /* 스택 ID를 하위 컴포넌트에 전달한다 */
                  blocked={actionsBusy} demoOnly={onlyDemo} fallbackAction={recoveryAction} servicePolicy={role === 'web' || role === 'api' || role === 'db' || role === 'db_standby' ? role : undefined} /* blocked를 하위 컴포넌트에 전달한다 */
                  renderDemo={demoControl} />}{/* renderDemo를 하위 컴포넌트에 전달한다 */}
              {!recoveryAction && demoControl()}{/* 표시 조건에 맞는 운영 현황 내용만 렌더링한다 */}
            </InstanceDetails>{/* 운영 현황 InstanceDetails을 닫는다 */}
            {active && instance && !witness && <Fragment key={instance.id}>{/* 표시 조건에 맞는 운영 현황 내용만 렌더링한다 */}
              <ServerMetrics intervals={intervals} nodeId={instance.id} load={loadNodeOverview} refreshMs={healthPollInterval} /* 운영 현황에서 ServerMetrics을 렌더링한다 */
                collectorStatus={instance.role === 'monitoring' ? undefined : collectorHealthStatus(nodeServices)} /* 호스트 지표에는 별도의 수집기 판정을 붙이지 않는다 */
                availabilityZone={instance.availability_zone} monitoringNode={instance.role === 'monitoring'} />{/* 가용 영역을 하위 컴포넌트에 전달한다 */}
              {stackId && <NodeLogsPanel intervals={intervals} stackId={stackId} /* 표시 조건에 맞는 운영 현황 내용만 렌더링한다 */
                node={{ id: instance.id, name: instance.name, database: role === 'db' || role === 'db_standby' }} availabilityZone={instance.availability_zone} />}{/* 노드를 하위 컴포넌트에 전달한다 */}
            </Fragment>}{/* 운영 현황 Fragment을 닫는다 */}
          </> : selection && <>{/* 운영 현황에서 여러 요소를 추가 태그 없이 묶는다 */}
            <NetworkInspector selection={selection} inventory={inventory} traffic={mapTraffic} backup={backup} onSelect={setSelection} />{/* 운영 현황에서 NetworkInspector을 렌더링한다 */}
          </>}{/* 운영 현황에서 여러 요소를 추가 태그 없이 묶는다 */}
        </OverviewWorkbench> /* 운영 현황 OverviewWorkbench을 닫는다 */
      ) : awsAvailable && stack && <section className="card panel console-map-placeholder" aria-labelledby="overview-map-placeholder-title" aria-busy={awaitingInventory}>{/* LiveOverviewContent 본문에서 앞서 받은 입력을 사용한다 */}
        <header className="panel-heading"><h2 id="overview-map-placeholder-title">AWS 구성도</h2></header>{/* 운영 현황 머리글을 배치한다 */}
        {awaitingInventory ? <div className="panel-body console-map-placeholder-grid">{/* 표시 조건에 맞는 운영 현황 내용만 렌더링한다 */}
          <LoadingRows label="AWS 구성도 조회 중" /><LoadingRows label="가용 영역 조회 중" />{/* 운영 현황에서 LoadingRows을 렌더링한다 */}
        </div> : <div className="panel-body console-map-empty" role="status">
          {error ? <><TriangleAlert size={22} aria-hidden="true" /><strong>AWS 구성도를 불러오지 못했습니다.</strong>
            <span className="subtle">AWS 연결을 확인한 뒤 새로고침하세요.</span></>
            : <><Cloud size={24} aria-hidden="true" />
              <strong>{completedDestroy && !stack.vpc_id ? '인프라 삭제가 완료됐습니다.' : '아직 표시할 AWS 리소스가 없습니다.'}</strong>
              {!stack.vpc_id && stack.vpc_mode === 'new' && <span className="subtle">인프라를 구성하면 여기에 VPC와 서버가 표시됩니다.</span>}
            </>}
        </div>}
      </section>}{/* 운영 현황 구역을 닫는다 */}
      </>}{/* 운영 현황에서 여러 요소를 추가 태그 없이 묶는다 */}
      <div className="console-observation-grid">{/* 운영 현황 영역을 배치한다 */}
        {stackId && <InfrastructureConsole key={'infrastructure-console:' + stackId} stackId={stackId} /* 표시 조건에 맞는 운영 현황 내용만 렌더링한다 */
          active={active} openRequest={consoleRequest} watchDestroyRun={ownedTerraform?.action === 'destroy' ? ownedTerraform.id : undefined} /* 활성을 하위 컴포넌트에 전달한다 */
          onDestroyUpdate={recordDestroyUpdate} />}{/* onDestroyUpdate를 하위 컴포넌트에 전달한다 */}
        {!terraformOnly && <>{/* 표시 조건에 맞는 운영 현황 내용만 렌더링한다 */}
        <AnsibleDeployment key={vpcId ?? ''} stackId={stackId} vpcId={vpcId} subtitle={stack?.display_name} active={active} prerequisite={deploymentPrerequisite}
          checkingInventory={awaitingInventory && !operationPrerequisite}
          noVpc={Boolean(inventory && !vpcId && !error && !operationPrerequisite && !stack?.vpc_id)} /* 운영 현황에서 AnsibleDeployment을 렌더링한다 */
          onViewRun={(runId) => openOperationDetails('service', runId)} /* onViewRun을 하위 컴포넌트에 전달한다 */
          refresh={refreshRequest} observationOnly={!terraformAvailable} /* refresh을 하위 컴포넌트에 전달한다 */
          terraformBusy={terraformBusy || terraformActive || applyPending} onBusyChange={setServiceBusy} onObservation={setDeployment} />{/* Terraform 작업 진행 여부를 하위 컴포넌트에 전달한다 */}
        {awsAvailable && !stackId && provisioning && <ProvisioningPanel key={inventory?.vpc?.id} inventory={inventory} services={observedServices} healthAt={serviceHealth.collectedAt} />}{/* 표시 조건에 맞는 운영 현황 내용만 렌더링한다 */}
        <RecoveryPanel status={recovery} watch={recoveryQuery.watch} error={recoveryQuery.error ?? recoveryQuery.watchError} /* 운영 현황에서 RecoveryPanel을 렌더링한다 */
          operations={operationRuns} instances={inventory?.instances ?? []} evidence={evidence} onSelect={selectNode} />{/* operations을 하위 컴포넌트에 전달한다 */}
        </>}{/* 운영 현황에서 여러 요소를 추가 태그 없이 묶는다 */}
      </div>{/* 운영 현황 영역을 닫는다 */}
    </> /* 운영 현황에서 여러 요소를 추가 태그 없이 묶는다 */
  ) /* LiveOverviewContent의 인수 구성을 마친다 */
} /* LiveOverviewContent의 처리 범위를 닫는다 */
