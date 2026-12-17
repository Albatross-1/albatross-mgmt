import { LoadingRows } from '../../components/PanelLoading'
import { ManualRecoveryControl } from '../recovery/ManualRecoveryControl'
import { recoveryActionForDetails } from '../recovery/manualRecovery'
import { Cloud, RefreshCw, TriangleAlert } from 'lucide-react'
import { Fragment, useCallback, useEffect, useLayoutEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { useAuditCatalog } from '../audit/auditApi'
import type { AuditScope } from '../audit/auditApi'
import { FailoverDemo } from '../incidents/FailoverDemo'
import type { DemoRun, Workload } from '../incidents/FailoverDemo'
import { nodeObservation } from '../incidents/failoverScope'
import { fetchAwsInventory } from '../../observations/awsInventory'
import type { AwsInstance, AwsInventory } from '../../observations/awsInventory'
import { databaseEvidence } from './databaseEvidence'
import { useDatabaseBackup } from '../../observations/databaseBackup'
import { ArchitectureMap, NetworkInspector } from './ArchitectureMap'
import type { ResourceSelection } from './ArchitectureMap'
import { OverviewWorkbench } from './OverviewWorkbench'
import { ServerMetrics } from '../monitoring/ServerMetrics'
import { TerraformProgress, terraformProgressStatus, useExpectedTopology, useTerraformRun, useTerraformVerificationDeadline } from '../terraform/TerraformProgress'
import { applyProgress, terraformFinishedAt, terraformOperation, terraformRunActive, terraformVerificationWindow } from '../terraform/terraformProgressState'
import type { TerraformRun } from '../terraform/terraformProgressState'
import { navigate } from '../../AppShell'
import { useOperationToasts } from '../../shared/operationToasts'
import { terraformActionLabel, terraformOutcome } from '../../shared/operationJobNotices'
import type { TerraformAction } from '../../shared/operationJobNotices'
import { TerraformActions } from '../terraform/TerraformActions'
import { TerraformSourceControl } from '../terraform/TerraformSourceControl'
import type { ManagedStack } from '../stacks/stackScope'
import { fetchNodeOverview } from '../../observations/metricsData'
import { startPolling } from '../../observations/polling'
import { nodeRequestActivity } from '../../observations/requestActivity'
import { useRequestActivity } from '../../observations/useRequestActivity'
import { compareAvailabilityZones, computeStatus, isMonitoringWitness, monitoringForNode, serviceObservationsForDisplay, serviceStatus } from '../monitoring/monitoringStatus'
import type { DeploymentObservation, MonitoringObservation, NodeStatus, NodeStatuses } from '../monitoring/monitoringStatus'
import { useOperationRuns } from '../ansible/OperationRunsPanel'
import { InfrastructureConsole } from '../../InfrastructureConsole'
import type { DestroyConsoleUpdate } from '../../InfrastructureConsole'
import { AnsibleDeployment } from '../ansible/AnsibleDeployment'
import { operationGuidance } from '../../operationGuidance'
import type { OperationGuidance } from '../../operationGuidance'
import { NodeLogsPanel, ProxyLogsPanel } from '../monitoring/ServiceLogsPanel'
import { ProvisioningPanel } from '../terraform/ProvisioningPanel'
import { needsProvisioningWatch, provisioningPollInterval } from '../terraform/provisioningTimeline'
import { RecoveryPanel } from '../incidents/RecoveryPanel'
import { useRecoveryStatus } from '../incidents/recoveryStatus'
import { healthForVpc, healthPollInterval, useServiceHealth } from '../../observations/serviceHealth'
import { formatTime } from '../../utils/time'
import { useNginxRecovery } from '../incidents/nginxRecovery'
import { useAlbTraffic } from '../../observations/trafficData'
import type { AlbTarget } from '../../observations/trafficData'
import { WorkloadMark } from '../../components/visuals'
import type { ResourceStatus } from '../../components/visuals'
import { folderNginxAccess, nginxAccess } from './nginxAccess'
import { runningServiceNames } from './workloadIdentity'
import { InstanceDetails, NginxAccessButton } from './components/InstanceDetails'
import { InventorySummary, StackMonitoring } from './components/OverviewSummary'

type InventoryState = { inventory?: AwsInventory; loading: boolean; error?: string }
type OverviewHeaderState = { stackId?: string; awsVersion: number; inventory?: AwsInventory; loading: boolean }
type LiveOverviewProps = {
  active: boolean; stack?: ManagedStack; renderStackSelector: (inventory?: AwsInventory, refresh?: ReactNode) => ReactNode
  onAudit: (id: string, scope?: AuditScope) => void
  awsAvailable: boolean; awsVersion: number; awsNotice: ReactNode; operationPrerequisite?: OperationGuidance
}

export function LiveOverview({ active, stack, renderStackSelector, onAudit, awsAvailable, awsVersion, awsNotice, operationPrerequisite }: LiveOverviewProps) {
  const stackId = stack?.stack_id
  const [refreshRequest, setRefreshRequest] = useState(0)
  const [header, setHeader] = useState<OverviewHeaderState>()
  const current = awsAvailable && header?.stackId === stackId && header?.awsVersion === awsVersion ? header : undefined
  const inventory = current?.inventory
  const region = stack?.region || inventory?.region
  const terraformOnly = stack?.vpc_mode === 'terraform'
  const loading = current?.loading ?? !terraformOnly
  const refresh = awsAvailable && <button className="btn btn-outline ops-button inventory-refresh" type="button"
    disabled={loading} aria-busy={loading} title={terraformOnly ? 'Terraform 실행 기록 새로고침' : 'AWS 구성 새로고침'} onClick={() => setRefreshRequest((previous) => previous + 1)}>
    <RefreshCw size={16} aria-hidden="true" />새로고침
  </button>

  return (
    <div className="page overview-page console-overview">
      <header className="page-heading">
        <div>
          <h1 tabIndex={-1}>운영 현황</h1>
          <p className="console-overview-meta">
            {region && <span>{region === 'ap-northeast-2' && '서울 리전 · '}<code>{region}</code></span>}
            {terraformOnly && <span>일반 Terraform · <code>{stack.configuration_id}</code></span>}
            {awsAvailable && !terraformOnly && <>
              <span className="console-overview-interval">
                <span className="visually-hidden">자동 조회 주기 </span>{provisioningPollInterval / 1000}초
              </span>
              <span className="mono inventory-updated">최근 조회: {inventory
                ? <time dateTime={inventory.collected_at}>{formatTime(Date.parse(inventory.collected_at))} KST</time>
                : '—'}</span>
            </>}
          </p>
        </div>
      </header>
      {renderStackSelector(inventory, refresh)}
      {awsNotice}
      <LiveOverviewContent key={stackId ?? ''} active={active} stack={stack} onAudit={onAudit} awsAvailable={awsAvailable} awsVersion={awsVersion}
        operationPrerequisite={operationPrerequisite} refreshRequest={refreshRequest} onHeaderChange={setHeader} />
    </div>
  )
}

const emptyInventory: InventoryState = { loading: true }

function LiveOverviewContent({ active, stack, onAudit, awsAvailable, awsVersion, operationPrerequisite, refreshRequest, onHeaderChange }: Omit<LiveOverviewProps, 'renderStackSelector' | 'awsNotice'> & {
  refreshRequest: number; onHeaderChange: (state: OverviewHeaderState) => void
}) {
  const stackId = stack?.stack_id
  const terraformOnly = stack?.vpc_mode === 'terraform'
  const [selectedResource, setSelection] = useState<ResourceSelection>()
  const [cache, setCache] = useState<{ version: number; value: InventoryState }>()
  const state = awsAvailable && cache?.version === awsVersion ? cache.value : emptyInventory
  const [applyPending, setApplyPending] = useState(false)
  const [planPending, setPlanPending] = useState(false)
  const [terraformBusy, setTerraformBusy] = useState(false)
  const [demoLock, setDemoLock] = useState(false)
  const onTerraformBusy = useCallback((busy: boolean, demoOnly = false) => {
    setTerraformBusy(busy)
    setDemoLock(busy && demoOnly)
  }, [])
  const [demo, setDemo] = useState<DemoRun>()
  const [primary, setPrimary] = useState<{ vpc: string; selected: string; id: string }>()
  const [serviceBusy, setServiceBusy] = useState(false)
  const [deployment, setDeployment] = useState<DeploymentObservation>()
  const [consoleRequest, setConsoleRequest] = useState(0)
  const [ownedTerraform, setOwnedTerraform] = useState<{ id: string; action: TerraformAction }>()
  const [destroyUpdate, setDestroyUpdate] = useState<DestroyConsoleUpdate>()
  const [detailsRequest, setDetailsRequest] = useState<{ kind: 'terraform' | 'service'; runId: string }>()
  const notify = useOperationToasts()
  const vpcId = state.inventory?.vpc?.id
  const requestActivity = useRequestActivity(!terraformOnly && active && awsAvailable, stackId, vpcId, awsVersion, refreshRequest)
  const requestsFor = (node: AwsInstance) => nodeRequestActivity(requestActivity?.snapshot, node, requestActivity?.recentNodes, requestActivity?.failed)

  const terraformAvailable = stack?.terraform_available !== false
  const terraform = useTerraformRun(stackId, (active || Boolean(ownedTerraform)) && awsAvailable && terraformAvailable,
    refreshRequest, ownedTerraform?.id)
  const ownedRun = ownedTerraform && terraform.run?.run_id === ownedTerraform.id ? terraform.run : undefined
  const verifyInBackground = !terraformOnly && ownedTerraform?.action === 'apply' && ownedRun?.status === 'succeeded'
    && Date.now() < terraformFinishedAt(ownedRun) + terraformVerificationWindow
  const readInfrastructure = !terraformOnly && (active || verifyInBackground)
  // Resolve the inventory and first run summary before reading the same topology twice.
  const terraformActive = terraformRunActive(terraform.run)
  const folderReady = terraformOnly && active && terraform.loaded && !terraform.error && !terraformActive && !applyPending
    && (!terraform.run || (terraform.run.status === 'succeeded' && terraformOperation(terraform.run) === 'apply'))
  const knownScope = Boolean(state.inventory || state.error) && terraform.loaded
  const expected = useExpectedTopology(stackId, folderReady || (readInfrastructure && awsAvailable && terraformAvailable && knownScope),
    terraform.run, refreshRequest, vpcId)
  const folderLinks = folderReady ? folderNginxAccess(stackId, expected.topology) : []
  useTerraformVerificationDeadline(terraformOnly ? undefined : terraform.run)
  const supportsAlbProbes = stack?.alb_probes_configured !== false
  const traffic = useAlbTraffic(active && (supportsAlbProbes || !terraformAvailable) ? vpcId : undefined, refreshRequest,
    { stackId, includeProbes: supportsAlbProbes })
  const albStructure = useAlbTraffic(readInfrastructure && terraformAvailable ? vpcId : undefined, refreshRequest, { stackId, includeProbes: false })
  const mapTraffic = albStructure.snapshot ?? traffic.snapshot
  const progress = applyProgress({ stackId, terraformOnly, inventory: state.inventory, traffic: albStructure.snapshot,
    run: terraform.run, expected: expected.topology, topologyError: expected.error, inventoryError: Boolean(state.error), trafficError: Boolean(albStructure.error),
    disconnected: terraform.error, requesting: applyPending })
  const progressStatus = terraformProgressStatus(progress, terraform.run,
    { planning: planPending, requesting: applyPending, disconnected: terraform.error })
  const working = !terraform.error && (applyPending || terraformActive || progress.verification === 'waiting')
  useEffect(() => {
    if (!readInfrastructure || !awsAvailable) return
    function update(updateValue: (previous: InventoryState) => InventoryState) {
      setCache((previous) => ({ version: awsVersion, value: updateValue(previous?.version === awsVersion ? previous.value : emptyInventory) }))
    }

    update((previous) => ({ ...previous, loading: true }))
    return startPolling(async (signal) => {
      try {
        const inventory = await fetchAwsInventory(AbortSignal.any([signal, AbortSignal.timeout(15_000)]), stackId)
        if (stackId && inventory.stack_id && inventory.stack_id !== stackId) throw new Error('선택한 환경의 응답과 일치하지 않습니다.')
        if (!signal.aborted) update(() => ({ inventory, loading: false }))
      } catch (error) {
        const message = error instanceof Error ? error.message : 'AWS 인벤토리 조회에 실패했습니다.'
        if (!signal.aborted) update((previous) => ({ ...previous, loading: false, error: message }))
      }
      return provisioningPollInterval
    }).stop
  }, [readInfrastructure, awsAvailable, awsVersion, refreshRequest, stackId])

  const viewTerraformConsole = () => setConsoleRequest((previous) => previous + 1)

  function acceptTerraform(run: TerraformRun, action: TerraformAction) {
    terraform.track(run)
    setOwnedTerraform({ id: run.run_id, action })
    notify({ id: 'terraform:' + run.run_id, title: terraformActionLabel[action] + ' 접수',
      subtitle: stack?.display_name, status: 'pending' })
  }

  const openOperationDetails = useCallback((kind: 'terraform' | 'service', runId: string) => {
    setDetailsRequest({ kind, runId })
    navigate('overview')
  }, [])

  useEffect(() => {
    if (!active || !detailsRequest) return
    const frame = window.requestAnimationFrame(() => {
      const runId = CSS.escape(detailsRequest.runId)
      const exact = detailsRequest.kind === 'terraform'
        ? document.querySelector<HTMLDetailsElement>(`details[data-terraform-run-id="${runId}"]`)
        : document.querySelector<HTMLDetailsElement>(`.ansible-deployment [data-run-id="${runId}"] details, .ansible-deployment details[data-run-id="${runId}"]`)
      if (exact) {
        exact.open = true
        exact.querySelector('summary')?.focus()
      } else if (detailsRequest.kind === 'terraform') {
        setConsoleRequest((previous) => previous + 1)
      } else {
        const history = document.querySelector<HTMLDetailsElement>('.ansible-deployment .deployment-history')
        if (history) {
          history.open = true
          history.querySelector('summary')?.focus()
        }
      }
      setDetailsRequest(undefined)
    })
    return () => window.cancelAnimationFrame(frame)
  }, [active, detailsRequest])

  const recordDestroyUpdate = useCallback((next: DestroyConsoleUpdate) => {
    setDestroyUpdate((previous) => previous?.runId === next.runId
      && (previous.outcome === 'no_changes' || previous.outcome === next.outcome) ? previous : next)
  }, [])
  const pendingDestroyResult = ownedTerraform?.action === 'destroy' && ownedRun?.status === 'succeeded'
    && ownedRun.run_id !== destroyUpdate?.runId ? ownedRun.run_id : undefined
  useEffect(() => {
    if (!pendingDestroyResult) return
    // On installations without a retained SSE event, keep the proven successful result.
    const timer = window.setTimeout(() => recordDestroyUpdate({ runId: pendingDestroyResult, outcome: 'finished' }), 1_500)
    return () => window.clearTimeout(timer)
  }, [pendingDestroyResult, recordDestroyUpdate])

  useEffect(() => {
    if (!ownedTerraform || !ownedRun) return
    const noChanges = ownedRun.run_id === destroyUpdate?.runId ? destroyUpdate.outcome === 'no_changes' : undefined
    const outcome = terraformOutcome(ownedRun, ownedTerraform.action, progress.verification, noChanges)
    if (!outcome) return
    notify({ ...outcome, id: 'terraform:' + ownedRun.run_id, subtitle: stack?.display_name,
      onDetails: outcome.status === 'error' ? () => openOperationDetails('terraform', ownedRun.run_id) : undefined })
    setOwnedTerraform(undefined)
  }, [destroyUpdate, notify, openOperationDetails, ownedRun, ownedTerraform, progress.verification, stack?.display_name])

  const { inventory, loading, error } = state
  const completedDestroy = progress.operation === 'destroy' && terraform.run?.status === 'succeeded' ? terraform.run.run_id : undefined
  const backup = useDatabaseBackup(!terraformOnly && active && awsAvailable ? stackId : undefined, vpcId, completedDestroy)
  const deploymentPrerequisite = operationPrerequisite ?? (!inventory
    ? operationGuidance(error ? 'aws_check_failed' : 'loading')
    : !vpcId ? operationGuidance('no_workload_targets') : undefined)
  const selection = selectedResource?.kind === 's3' && selectedResource.id !== backup?.destination?.bucket_name ? undefined : selectedResource
  const backupDetailClosed = selectedResource?.kind === 's3' && !selection
  useLayoutEffect(() => {
    if (!backupDetailClosed) return
    setSelection(undefined)
    const focused = document.activeElement
    if (focused !== document.body && !focused?.closest('#resource-inspector')) return
    const fallback = (vpcId && document.getElementById('topology-vpc:' + vpcId))
      || document.querySelector<HTMLElement>('.console-overview .page-heading h1')
    fallback?.focus({ preventScroll: true })
  }, [backupDetailClosed, vpcId])
  const provisioning = working || Boolean(!stackId && inventory && needsProvisioningWatch(inventory))
  useLayoutEffect(() => {
    onHeaderChange({ stackId, awsVersion, inventory, loading: terraformOnly ? !terraform.loaded && !terraform.error : loading })
  }, [stackId, awsVersion, inventory, loading, onHeaderChange, terraformOnly, terraform.loaded, terraform.error])

  const queriedHealth = useServiceHealth(!terraformOnly && active && awsAvailable && Boolean(stackId || inventory?.instances.length), stackId, awsVersion)
  const serviceHealth = healthForVpc(queriedHealth, vpcId)
  const loadNodeOverview = useCallback((nodeId: string, signal: AbortSignal) =>
    fetchNodeOverview(nodeId, signal, stackId), [stackId])
  const nodeMonitoring = useMemo(() => new Map(inventory?.instances.map((node) =>
    [node.id, monitoringForNode(node, serviceHealth.byNode, serviceHealth.byZone)])), [inventory, serviceHealth.byNode, serviceHealth.byZone])
  const lifecycle = vpcId && deployment?.vpc_id === vpcId
    && (deployment.observed_at || deployment.state === 'stopping') ? deployment : undefined
  const observedServices = useMemo(() => {
    const result = new Map(serviceHealth.servicesByNode)
    for (const node of inventory?.instances ?? []) {
      const observations = result.get(node.id)
      if (!observations) continue
      const visible = serviceObservationsForDisplay(node, observations, nodeMonitoring.get(node.id), lifecycle)
      if (visible.length > 0) result.set(node.id, visible)
      else result.delete(node.id)
    }
    return result
  }, [inventory, lifecycle, nodeMonitoring, serviceHealth.servicesByNode])
  const serviceNamesByNode = useMemo(() => new Map((inventory?.instances ?? []).map((node) =>
    [node.id, runningServiceNames(node, observedServices.get(node.id))] as const)),
  [inventory?.instances, observedServices])
  const recoveryVpc = active && inventory?.instances.some(({ role }) => role === 'db_restore') ? vpcId : undefined
  const operationRuns = useOperationRuns(recoveryVpc)
  const recoveryQuery = useRecoveryStatus(recoveryVpc)
  const recoveryStatus = recoveryQuery.status
  const recovery = recoveryStatus && inventory?.instances.some(({ id, role }) => id === recoveryStatus.target_id && role === 'db_restore') ? recoveryStatus : undefined
  const recoveryRecord = recoveryStatus === null ? null : recovery
  const evidence = useMemo(() => databaseEvidence(traffic.snapshot, inventory?.instances ?? [], recoveryRecord),
    [traffic.snapshot, inventory?.instances, recoveryRecord])
  const { connectedDatabases, databaseChecks, databaseLinks } = useMemo(() => ({
    connectedDatabases: new Set(evidence.connections.map(({ database }) => database.id)),
    databaseChecks: new Map(evidence.checks.map((check) => [check.app.id, check])),
    databaseLinks: evidence.connections.map(({ app, database }) => ({ appId: app.id, databaseId: database.id })),
  }), [evidence])
  const targetsByNode = useMemo(() => {
    const nodes = new Map<string, AlbTarget[]>()
    for (const group of mapTraffic?.health ?? []) {
      for (const target of group.targets) {
        if (!target.node_id) continue
        const registrations = nodes.get(target.node_id) ?? []
        registrations.push(target)
        nodes.set(target.node_id, registrations)
      }
    }
    return nodes
  }, [mapTraffic?.health])
  const selectedId = selection?.kind === 'node' ? selection.id : undefined
  const instance = inventory?.instances.find(({ id }) => id === selectedId)
  const recoveryAction = instance && recoveryActionForDetails(instance.role, instance.state)
  const witness = instance && isMonitoringWitness(instance)
  const role = instance?.role
  const demoWorkload: Workload | undefined = role === 'web' || role === 'api' || role === 'db' ? role
    : role === 'db_standby' ? 'db' : undefined
  const nginxRecovery = useNginxRecovery(active && role === 'web' ? stackId : undefined, vpcId)
  const audit = useAuditCatalog(active && Boolean(instance) && !witness, false, JSON.stringify([vpcId, selectedId, refreshRequest]))
  const selectedSubnet = inventory?.subnets.find(({ id }) => id === instance?.subnet_id)
  const nodeServices = observedServices.get(instance?.id ?? '') ?? []
  const workloads = serviceNamesByNode.get(instance?.id ?? '') ?? []
  const demoHealth = instance && (role === 'web' || role === 'api')
    ? [instance.state, ...nodeServices.filter(row => row.kind === 'service').map(row => row.state).sort(),
        ...(targetsByNode.get(instance.id) ?? []).map(row => row.state).sort()].join('|')
    : undefined
  const otherWork = terraformActive || applyPending || planPending || serviceBusy
  const actionsBusy = terraformBusy || otherWork
  const onlyDemo = demoLock && !otherWork
  const demoControl = (serviceButton?: ReactNode, drillBusy = false, serverMode?: string) => active && stackId && vpcId && instance && demoWorkload && <FailoverDemo
    key={stackId + ':' + vpcId + ':' + instance.id + ':' + demoWorkload} stackId={stackId} vpcId={vpcId}
    nodeId={instance.id} workload={demoWorkload} healthKey={demoHealth} serverMode={serverMode} onObservation={setDemo}
    onPrimary={setPrimary} busy={actionsBusy || drillBusy} serviceButton={serviceButton} />
  const nginxUrl = instance && vpcId && workloads.includes('NGINX') && !error && !terraformActive && !applyPending
    && !terraform.error && !(terraform.run?.status === 'succeeded' && terraformOperation(terraform.run) === 'destroy')
    ? nginxAccess(stackId, vpcId, instance.id, expected.topology,
      !albStructure.error && expected.topology?.nginx_access?.[instance.id] ? mapTraffic : traffic.snapshot)
    : undefined

  const healthFailure: MonitoringObservation | undefined = serviceHealth.error ? { status: 'unavailable' } : undefined
  const computeFor = (node: AwsInstance): NodeStatus => error && inventory?.instances.includes(node)
    ? { label: 'EC2 상태 조회 지연', tone: 'muted' } : computeStatus(node)
  function statusFor(node: AwsInstance): NodeStatuses {
    const observed = demo && active && node.id && demo.stack_id === stackId && demo.vpc_id === vpcId
      && demo.target.id === selectedId && demo.workload === demoWorkload && !otherWork && (!terraformBusy || onlyDemo)
      ? nodeObservation(demo, node.id) : undefined
    const leader = active && !error && demoWorkload === 'db' && primary?.vpc === vpcId
      && primary?.selected === selectedId && primary?.id === node.id && node.state === 'running'
      && (node.role === 'db' || node.role === 'db_standby')
    return { compute: computeFor(node), observed, primary: leader, service: serviceStatus(node, observedServices.get(node.id) ?? [],
      nodeMonitoring.get(node.id) ?? healthFailure, lifecycle) }
  }

  const awaitingInventory = awsAvailable && loading && !inventory && !error
  const infrastructure: ResourceStatus = progressStatus ?? (error ? { label: '인프라 조회 불가', tone: 'muted' }
    : awaitingInventory ? { label: '인프라 조회 중', tone: 'blue' }
      : inventory?.vpc ? { label: '인프라 관측 확인', tone: 'good' } : { label: '인프라 미구성', tone: 'muted' })
  const zones = [...serviceHealth.byZone].filter(([, { status }]) => status !== 'not_monitored')
    .sort(([left], [right]) => compareAvailabilityZones(left, right))

  function selectNode(id: string) { setSelection({ kind: 'node', id }) }

  function closeDetails() {
    if (selection) {
      setSelection(undefined)
      window.requestAnimationFrame(() => document.getElementById('topology-' + selection.kind + ':' + selection.id)?.focus({ preventScroll: true }))
    }
  }

  return (
    <>
      {error && <div className="live-notice" role="alert"><TriangleAlert size={18} aria-hidden="true" /><div>
        <strong>{inventory ? '마지막으로 확인한 구성도를 표시합니다.' : 'AWS 인벤토리를 불러오지 못했습니다.'}</strong><p>{error}</p>
      </div></div>}
      {stack?.vpc_mode === 'existing' && !terraformAvailable && <div className="live-notice">
        <Cloud size={18} aria-hidden="true" /><div><strong>관측 전용 VPC</strong>
          <p>이 VPC의 AWS 리소스를 조회합니다. 운영 Plan을 실행하려면 호환되는 Terraform 구성을 연결하세요.</p></div>
      </div>}
      <TerraformProgress inventory={inventory} run={terraform.run} progress={progress} status={terraformAvailable ? progressStatus : undefined}
        working={working} albObservationError={Boolean(albStructure.error)}
        showStages={!terraformOnly && awsAvailable && terraformAvailable && Boolean(stack || inventory && (!inventory.vpc || provisioning))}
        controls={awsAvailable && terraformAvailable && stack && <TerraformSourceControl key={stack.stack_id} stack={stack} active={active} />}
        actions={<TerraformActions key={stack?.stack_id} stack={stack} refresh={refreshRequest} active={active} run={terraform.run} serviceBusy={serviceBusy}
          prerequisite={operationPrerequisite ?? (terraformAvailable ? undefined : operationGuidance('stack_observation_only'))}
          onRun={acceptTerraform} onApplyPending={setApplyPending} onPlanningChange={setPlanPending} onBusyChange={onTerraformBusy}
          onViewConsole={viewTerraformConsole} />} />
      {folderLinks.length > 0 && <section className="card panel console-folder-nginx" aria-label="Nginx">
        {folderLinks.map(({ id, url }) => <div key={id} className="console-selected-service">
          <WorkloadMark names={['NGINX']} />
          <div><h3>NGINX</h3><p>{id}</p></div>
          <NginxAccessButton url={url} />
        </div>)}
      </section>}
      {!terraformOnly && <>
      {awsAvailable && <StackMonitoring infrastructure={infrastructure} zones={zones}
        hasVpc={Boolean(inventory?.vpc)} failed={Boolean(serviceHealth.error)} />}
      {(inventory?.vpc && !provisioning || awsAvailable && stack?.vpc_id && !inventory?.vpc) && <InventorySummary
        observed={Boolean(inventory?.vpc)} loading={awaitingInventory}
        health={(inventory?.instances ?? []).map(computeFor)}
        services={(inventory?.instances ?? []).flatMap((node) => {
          const { service } = statusFor(node)
          return service ? [service] : []
        })}
      />}
      {inventory?.vpc ? (
        <OverviewWorkbench selection={selection} detailTitle={witness ? 'EC2 상세' : undefined} onClose={closeDetails} map={<ArchitectureMap inventory={inventory} traffic={mapTraffic} backup={backup}
          serviceNamesByNode={serviceNamesByNode} databaseLinks={databaseLinks}
          selection={selection} onSelect={setSelection} nodeStatus={statusFor} nodeRequests={requestsFor} />}>
          {selection?.kind === 'node' ? <>
            <InstanceDetails instance={instance} subnet={selectedSubnet} statuses={instance && statusFor(instance)} requests={instance ? requestsFor(instance) : undefined}
              workloads={workloads} nginxUrl={nginxUrl} databaseEndpoint={inventory?.database_endpoint}
              services={nodeServices}
              nginx={instance?.role === 'web' ? nginxRecovery.nodes[instance.id] : undefined}
              targets={targetsByNode.get(instance?.id ?? '') ?? []}
              databaseCheck={databaseChecks.get(instance?.id ?? '')}
              databaseConnected={connectedDatabases.has(instance?.id ?? '')} healthError={serviceHealth.error} audit={audit} onAudit={onAudit}
              recoveryPhase={recovery && recovery.target_id === instance?.id ? recovery.phase : undefined}>
              {active && stackId && vpcId && instance && recoveryAction &&
                <ManualRecoveryControl key={stackId + ':' + vpcId + ':' + instance.id}
                  stackId={stackId} vpc={vpcId} instanceId={instance.id} name={instance.name ?? instance.id}
                  blocked={actionsBusy} demoOnly={onlyDemo} fallbackAction={recoveryAction} servicePolicy={role === 'web' || role === 'api' || role === 'db' || role === 'db_standby' ? role : undefined}
                  renderDemo={demoControl} />}
              {!recoveryAction && demoControl()}
            </InstanceDetails>
            {active && instance && !witness && <Fragment key={instance.id}>
              <ServerMetrics nodeId={instance.id} load={loadNodeOverview} refreshMs={healthPollInterval}
                availabilityZone={instance.availability_zone} monitoringNode={instance.role === 'monitoring'} />
              {stackId && <NodeLogsPanel stackId={stackId}
                node={{ id: instance.id, name: instance.name }} availabilityZone={instance.availability_zone} />}
            </Fragment>}
          </> : selection && <>
            <NetworkInspector selection={selection} inventory={inventory} traffic={mapTraffic} backup={backup} onSelect={setSelection} />
            {active && stackId && selection.kind === 'alb' && <ProxyLogsPanel key={selection.id} stackId={stackId} />}
          </>}
        </OverviewWorkbench>
      ) : awsAvailable && stack && <section className="card panel console-map-placeholder" aria-labelledby="overview-map-placeholder-title" aria-busy={awaitingInventory}>
        <header className="panel-heading"><h2 id="overview-map-placeholder-title">AWS 구성도</h2></header>
        {awaitingInventory ? <div className="panel-body console-map-placeholder-grid">
          <LoadingRows label="AWS 구성도 조회 중" /><LoadingRows label="가용 영역 조회 중" />
        </div> : <p className="panel-body subtle" role="status">{error ? 'AWS 구성도를 확인하지 못했습니다.' : '아직 표시할 AWS 리소스가 없습니다.'}</p>}
      </section>}
      </>}
      <div className="console-observation-grid">
        {stackId && <InfrastructureConsole key={'infrastructure-console:' + stackId} stackId={stackId}
          active={active} openRequest={consoleRequest} watchDestroyRun={ownedTerraform?.action === 'destroy' ? ownedTerraform.id : undefined}
          onDestroyUpdate={recordDestroyUpdate} />}
        {!terraformOnly && <>
        <AnsibleDeployment key={vpcId ?? ''} stackId={stackId} vpcId={vpcId} subtitle={stack?.display_name} active={active} prerequisite={deploymentPrerequisite}
          onViewRun={(runId) => openOperationDetails('service', runId)}
          refresh={refreshRequest} observationOnly={!terraformAvailable}
          terraformBusy={terraformBusy || terraformActive || applyPending} onBusyChange={setServiceBusy} onObservation={setDeployment} />
        {awsAvailable && !stackId && provisioning && <ProvisioningPanel key={inventory?.vpc?.id} inventory={inventory} services={observedServices} healthAt={serviceHealth.collectedAt} />}
        <RecoveryPanel status={recovery} watch={recoveryQuery.watch} error={recoveryQuery.error ?? recoveryQuery.watchError}
          operations={operationRuns} instances={inventory?.instances ?? []} evidence={evidence} onSelect={selectNode} />
        </>}
      </div>
    </>
  )
}
