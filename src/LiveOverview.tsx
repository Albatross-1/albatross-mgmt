import { CircleHelp, Cloud, Database, Eye, Globe, Lock, RefreshCw, Server, ShieldCheck, TriangleAlert } from 'lucide-react'
import { useEffect, useState } from 'react'
import { AlbTopology, albStatus } from './AlbTopology'
import { useAuditCatalog } from './auditApi'
import type { AuditScope } from './auditApi'
import { AvailabilityPanel } from './AvailabilityPanel'
import { fetchAwsInventory } from './awsInventory'
import type { AwsInstance, AwsInventory, AwsSubnet } from './awsInventory'
import { databaseEvidence } from './databaseEvidence'
import type { DatabaseEvidence } from './databaseEvidence'
import { NodeMetrics, revealMetrics } from './NodeMetrics'
import { fetchNodeMetrics } from './metricsData'
import { ProvisioningPanel } from './ProvisioningPanel'
import { needsProvisioningWatch, provisioningPollInterval } from './provisioningTimeline'
import { RecoveryPanel } from './RecoveryPanel'
import { useRecoveryStatus } from './recoveryStatus'
import type { RecoveryPhase, RecoveryStatus, RecoveryWatch } from './recoveryStatus'
import { healthPollInterval, useServiceHealth } from './serviceHealth'
import type { ServiceObservation } from './serviceHealth'
import { formatTime } from './time'
import { useAlbTraffic } from './trafficData'
import type { AlbTarget, TrafficState } from './trafficData'
import { useVmwareInventory } from './vmwareInventory'
import { StatusMark } from './visuals'
import type { Tone } from './visuals'

const pollInterval = 60_000
const exposures = { public: '퍼블릭', private: '프라이빗', unknown: '라우팅 확인 필요' }
const exposureIcons = { public: Globe, private: Lock, unknown: CircleHelp }
const instanceStates: Record<string, { label: string; tone: Tone }> = {
  registered: { label: '등록됨', tone: 'muted' },
  running: { label: '실행 중', tone: 'muted' },
  stopped: { label: '중지됨', tone: 'bad' },
  stopping: { label: '중지 중', tone: 'muted' },
  pending: { label: '시작 중', tone: 'blue' },
  'shutting-down': { label: '종료 중', tone: 'muted' },
  terminated: { label: '종료됨', tone: 'bad' },
}

const serviceStates = {
  healthy: { label: '정상', tone: 'good' },
  unhealthy: { label: '장애', tone: 'bad' },
  unknown: { label: '미확인', tone: 'muted' },
} satisfies Record<ServiceObservation['state'], { label: string; tone: Tone }>

const collectorStates = {
  healthy: { label: '응답 확인', tone: 'good' },
  unhealthy: { label: '연결 실패', tone: 'bad' },
  unknown: serviceStates.unknown,
} satisfies Record<ServiceObservation['state'], { label: string; tone: Tone }>

type DatabaseCheck = DatabaseEvidence['checks'][number]

const databaseCheckStates = {
  connected: { label: 'DB 조회 성공', tone: 'good' },
  unavailable: { label: 'DB 조회 실패', tone: 'bad' },
  unidentified: { label: 'DB 대상 미확인', tone: 'muted' },
} satisfies Record<DatabaseCheck['state'], { label: string; tone: Tone }>

const recoveryNodeStates: Record<RecoveryPhase, { label: string; tone: Tone }> = {
  restoring: { label: '복원 중', tone: 'blue' },
  restore_failed: { label: '복원 실패', tone: 'bad' },
  switching_dns: { label: '복원 확인', tone: 'blue' },
  dns_active: { label: '앱 연결 대기', tone: 'blue' },
  dns_observed: { label: '앱 연결 대기', tone: 'blue' },
  dns_failed: { label: '전환 확인 필요', tone: 'bad' },
}

function instanceStatus(instance: AwsInstance, services: ServiceObservation[], targets: AlbTarget[], databaseConnected: boolean, phase?: RecoveryPhase, databaseCheck?: DatabaseCheck): { label: string; tone: Tone } {
  const { state, role } = instance
  if (state === 'stopped' || state === 'terminated') return instanceStates[state]
  if (databaseCheck?.state === 'unavailable') return databaseCheckStates.unavailable
  const applicationChecks = [
    ...services.filter(({ kind }) => kind !== 'collector').map(({ state }) => serviceStates[state]),
    ...targets.map(albStatus),
  ]
  if (databaseConnected) applicationChecks.push(serviceStates.healthy)
  if (applicationChecks.some((check) => check.tone === 'bad')) return serviceStates.unhealthy
  if (services.some(({ kind, state }) => kind === 'collector' && state === 'unhealthy')) {
    return { label: '수집기 연결 실패', tone: 'bad' }
  }
  if (state === 'running' || state === 'registered') {
    if (role === 'db_restore' && !databaseConnected) return phase ? recoveryNodeStates[phase] : { label: '복구 대기', tone: 'muted' }
    if (applicationChecks.length > 0 && applicationChecks.every((check) => check.tone === 'good')) return serviceStates.healthy
    const pending = applicationChecks.find((check) => check.tone === 'blue')
    if (pending) return pending
  }
  return instanceStates[state] ?? { label: state, tone: 'muted' }
}

function InstanceCard({ instance, services, targets, databaseConnected, databaseCheck, recoveryPhase, selected, onSelect }: {
  instance: AwsInstance
  services: ServiceObservation[]
  targets: AlbTarget[]
  databaseConnected: boolean
  databaseCheck?: DatabaseCheck
  recoveryPhase?: RecoveryPhase
  selected: boolean
  onSelect: () => void
}) {
  const status = instanceStatus(instance, services, targets, databaseConnected, recoveryPhase, databaseCheck)
  const label = instance.name ?? instance.id
  const Icon = instance.role === 'db' || instance.role === 'db_restore' ? Database : Server
  const workloads = services.filter(({ kind }) => kind !== 'collector')
  const names = workloads.slice(0, 2).map(({ name }) => name).join(' · ')
  const others = workloads.length > 2 ? ` 외 ${workloads.length - 2}개` : ''
  const accessibleName = [label, names && `${names}${others}`, status.label].filter(Boolean).join(' ')
  return (
    <button type="button" className={`node-card live-node ${selected ? 'selected' : ''}`} aria-pressed={selected} aria-label={accessibleName} aria-controls="instance-inspector node-metrics" title={accessibleName} onClick={onSelect}>
      <span className="node-icon"><Icon size={16} aria-hidden="true" /></span>
      <span className="node-text"><strong>{label}</strong><small>{names ? `${names}${others}` : status.label}</small>
        {names && databaseCheck?.state === 'unavailable' && <small>{databaseCheckStates.unavailable.label}</small>}
      </span>
      <StatusMark tone={status.tone} />
    </button>
  )
}

function LiveTopology({ inventory, servicesByNode, targetsByNode, connectedDatabases, databaseChecks, traffic, recovery, recoveryWatch, recoveryError, evidence, selected, onSelect }: {
  inventory: AwsInventory & { vpc: NonNullable<AwsInventory['vpc']> }
  servicesByNode: Map<string, ServiceObservation[]>
  targetsByNode: Map<string, AlbTarget[]>
  connectedDatabases: Set<string>
  databaseChecks: ReadonlyMap<string, DatabaseCheck>
  traffic: TrafficState
  recovery?: RecoveryStatus
  recoveryWatch?: RecoveryWatch | null
  recoveryError?: string
  evidence: DatabaseEvidence
  selected?: string
  onSelect: (id: string) => void
}) {
  const { region, vpc, subnets, instances } = inventory
  const zones = [...new Set(subnets.map((subnet) => subnet.availability_zone))]
  const subnetIds = new Set(subnets.map((subnet) => subnet.id))
  const bySubnet = new Map<string, AwsInstance[]>()
  const ungrouped: AwsInstance[] = []
  for (const instance of instances) {
    const id = instance.subnet_id
    if (!id || !subnetIds.has(id)) {
      ungrouped.push(instance)
      continue
    }
    const members = bySubnet.get(id) ?? []
    members.push(instance)
    bySubnet.set(id, members)
  }

  function cards(nodes: AwsInstance[]) {
    return nodes.map((instance) => <InstanceCard key={instance.id} instance={instance}
      services={servicesByNode.get(instance.id) ?? []} targets={targetsByNode.get(instance.id) ?? []}
      databaseConnected={connectedDatabases.has(instance.id)} databaseCheck={databaseChecks.get(instance.id)}
      recoveryPhase={recovery?.target_id === instance.id ? recovery.phase : undefined}
      selected={instance.id === selected} onSelect={() => onSelect(instance.id)} />)
  }

  return (
    <section className="card panel" aria-labelledby="aws-topology-title">
      <header className="panel-heading">
        <h2 id="aws-topology-title">AWS 구성도</h2>
        <span className="subtle mono">{region}</span>
      </header>
      <div className="topology diagram-surface">
        <section className="cloud-block" aria-labelledby="vpc-title">
          <header className="environment-label live-vpc-label">
            <h3 id="vpc-title" title={vpc.id}><Cloud size={18} aria-hidden="true" /><span>{vpc.name ?? vpc.id}</span></h3>
            <span className="mono">{vpc.cidrs.join(' · ')}</span>
          </header>
          {vpc.state !== 'available' && <p className="live-empty">VPC 상태 <code>{vpc.state}</code></p>}
          <AlbTopology traffic={traffic} instances={instances} onSelect={onSelect} />
          <div className="zone-grid live-zone-grid">
            {zones.map((zone) => (
              <section className="zone live-zone" key={zone} aria-label={`가용 영역 ${zone}`}>
                <header className="zone-label"><h4 className="mono">{zone}</h4></header>
                {subnets.filter((item) => item.availability_zone === zone).map((subnet) => {
                  const ExposureIcon = exposureIcons[subnet.exposure]
                  return (
                    <div className="live-subnet" key={subnet.id}>
                      <header className="live-subnet-title">
                        <div><strong title={subnet.id}>{subnet.name ?? subnet.id}</strong><small className="mono">{subnet.cidrs.join(' · ')}</small></div>
                        <span className="exposure-icon" title={exposures[subnet.exposure]}><ExposureIcon size={16} aria-hidden="true" /><span className="visually-hidden">{exposures[subnet.exposure]}</span></span>
                      </header>
                      {subnet.state !== 'available' && <p className="live-empty mono">{subnet.state}</p>}
                      <div className="zone-nodes">{bySubnet.has(subnet.id) ? cards(bySubnet.get(subnet.id)!) : <p className="live-empty">EC2 없음</p>}</div>
                    </div>
                  )
                })}
              </section>
            ))}
          </div>
          {subnets.length === 0 && <p className="live-empty">표시할 서브넷이 없습니다.</p>}
          {ungrouped.length > 0 && <section className="zone live-ungrouped"><h4>서브넷 정보 확인 대기</h4><div className="zone-nodes">{cards(ungrouped)}</div></section>}
          <RecoveryPanel status={recovery} watch={recoveryWatch} error={recoveryError} instances={instances} evidence={evidence} onSelect={onSelect} />
        </section>
      </div>
      <ul className="map-legend" aria-label="인스턴스와 서브넷 범례">
        <li><StatusMark tone="good" />서비스 정상</li><li><StatusMark tone="bad" />장애·수집 실패</li><li><StatusMark tone="muted" />미확인·중지</li>
        <li><Globe size={13} aria-hidden="true" />퍼블릭</li><li><Lock size={13} aria-hidden="true" />프라이빗</li>
      </ul>
    </section>
  )
}

function InstanceDetails({ instance, subnet, local, services, targets, databaseConnected, databaseCheck, recoveryPhase, healthError, audit, onAudit }: {
  instance?: AwsInstance
  subnet?: AwsSubnet
  local: boolean
  services: ServiceObservation[]
  targets: AlbTarget[]
  databaseConnected: boolean
  databaseCheck?: DatabaseCheck
  recoveryPhase?: RecoveryPhase
  healthError?: string
  audit: ReturnType<typeof useAuditCatalog>
  onAudit: (id: string, scope?: AuditScope) => void
}) {
  const status = instance && instanceStatus(instance, services, targets, databaseConnected, recoveryPhase, databaseCheck)
  const enrolled = audit.catalog?.targets.some(({ id }) => id === instance?.id) ?? false
  let auditHint: string | undefined
  if (audit.error) auditHint = '점검 설정 확인 필요'
  else if (!audit.catalog) auditHint = '점검 대상 조회 중'
  else if (!enrolled) auditHint = '점검 대상 등록 대기'
  else if (!audit.catalog.ready) auditHint = 'Git 스크립트 동기화 필요'
  const facts = instance ? local ? [
    { label: '노드 ID', value: instance.id },
    { label: '관리 주소', value: instance.private_ip },
  ] : [
    { label: 'EC2 상태', value: instanceStates[instance.state]?.label ?? instance.state },
    ...(targets.length > 0 ? [{ label: 'ALB 대상 상태', value: targets.map((target) => albStatus(target).label).join(' · ') }] : []),
    ...(instance.role === 'api' ? [{ label: 'DB 연결', value: databaseCheck ? databaseCheckStates[databaseCheck.state].label : '조회 대기' }] : []),
    ...(databaseConnected ? [{ label: 'PostgreSQL', value: '앱 연결 확인' }] : []),
    { label: '인스턴스 ID', value: instance.id },
    { label: '가용 영역', value: instance.availability_zone },
    { label: '서브넷', value: subnet?.name ?? instance.subnet_id },
    ...(subnet?.name ? [{ label: '서브넷 ID', value: instance.subnet_id }] : []),
    { label: 'CIDR', value: subnet?.cidrs.join(' · ') },
    { label: '유형', value: instance.instance_type },
    { label: '프라이빗 IP', value: instance.private_ip },
  ] : []

  return (
    <section id="instance-inspector" className="card panel" aria-labelledby="instance-detail-title">
      <header className="panel-heading"><h2 id="instance-detail-title">인스턴스 정보</h2>{status && <span role="status" className={`badge tag ${status.tone}`}><StatusMark tone={status.tone} />{status.label}</span>}</header>
      {instance ? (
        <div className="details-content live-instance-details">
          <h3>{instance.name ?? instance.id}</h3>
          {!local && instance.name === null && <p className="subtle">Name 태그 없음</p>}
          <section className="live-services" aria-labelledby="service-checks-title">
            <header>
              <h4 id="service-checks-title">서비스 헬스체크</h4>
              <span className="subtle">{healthPollInterval / 1000}초마다 조회</span>
            </header>
            {services.length > 0 && (
              <ul>{services.map((service) => {
                const collector = service.kind === 'collector'
                const check = (collector ? collectorStates : serviceStates)[service.state]
                const scope = enrolled && !collector && audit.catalog?.scopes?.find(({ service: name }) => name === service.name)
                return <li key={`${service.kind}:${service.name}`}>
                  <span>{collector && '수집기 · '}{service.name}</span>
                  <span className="live-service-actions">
                    <span className={`badge tag ${check.tone}`}><StatusMark tone={check.tone} />{check.label}</span>
                    {scope && <button className="btn btn-text ops-button live-service-audit" type="button"
                      title={`${service.name} 점검`} aria-label={`${service.name} 점검`} onClick={() => onAudit(instance.id, scope.id)}>
                      <ShieldCheck size={16} aria-hidden="true" />
                    </button>}
                  </span>
                </li>
              })}</ul>
            )}
            {!services.some(({ kind }) => kind !== 'collector') && <p className="live-empty">{healthError ?? '수집된 서비스 상태 없음'}</p>}
          </section>
          <dl>{facts.map(({ label, value }) => <div key={label}><dt>{label}</dt><dd className="mono">{value || '—'}</dd></div>)}</dl>
          <div className="instance-audit-actions">
            <button className="btn btn-outline ops-button" type="button" disabled={!enrolled}
              aria-describedby={auditHint ? 'instance-audit-hint' : undefined} onClick={() => onAudit(instance.id)}><ShieldCheck size={16} aria-hidden="true" />이 노드 점검</button>
            {auditHint && <small id="instance-audit-hint" className="subtle" role="status" title={audit.error}>{auditHint}</small>}
          </div>
        </div>
      ) : <p className="panel-body subtle">조회된 인스턴스가 없습니다.</p>}
    </section>
  )
}

type InventoryState = { inventory?: AwsInventory; loading: boolean; watching: boolean; error?: string }

export function LiveOverview({ active, onAudit }: { active: boolean; onAudit: (id: string, scope?: AuditScope) => void }) {
  const [selectedId, setSelectedId] = useState<string>()
  const [inventoryRequest, setInventoryRequest] = useState<{ watch?: boolean }>({})
  const [state, setState] = useState<InventoryState>({ loading: true, watching: false })

  useEffect(() => {
    const controller = new AbortController()
    let timer: number | undefined
    let watching = inventoryRequest.watch

    async function load() {
      try {
        const inventory = await fetchAwsInventory(controller.signal)
        if (!controller.signal.aborted) {
          watching ??= needsProvisioningWatch(inventory)
          setState({ inventory, watching, loading: false })
        }
      } catch (error) {
        const message = error instanceof Error ? error.message : 'AWS 인벤토리 조회에 실패했습니다.'
        if (!controller.signal.aborted) setState((previous) => ({ ...previous, loading: false, error: message }))
      }
      if (!controller.signal.aborted) timer = window.setTimeout(load, watching ? provisioningPollInterval : pollInterval)
    }

    setState((previous) => ({ ...previous, loading: true }))
    void load()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [inventoryRequest])

  const { inventory, loading, error } = state
  const watching = inventoryRequest.watch ?? state.watching
  const vmware = useVmwareInventory()
  const serviceHealth = useServiceHealth(Boolean(inventory?.instances.length || vmware.nodes.length))
  const traffic = useAlbTraffic(inventory?.vpc?.id)
  const recoveryQuery = useRecoveryStatus(inventory?.instances.some(({ role }) => role === 'db_restore') ? inventory.vpc?.id : undefined)
  const recoveryStatus = recoveryQuery.status
  const recovery = recoveryStatus && inventory?.instances.some(({ id, role }) => id === recoveryStatus.target_id && role === 'db_restore') ? recoveryStatus : undefined
  const recoveryRecord = recoveryStatus === null ? null : recovery
  const evidence = databaseEvidence(traffic.snapshot, inventory?.instances ?? [], recoveryRecord)
  const connectedDatabases = new Set(evidence.connections.map(({ database }) => database.id))
  const databaseChecks = new Map(evidence.checks.map((check) => [check.app.id, check]))
  const targetsByNode = new Map<string, AlbTarget[]>()
  for (const group of traffic.snapshot?.health ?? []) {
    for (const target of group.targets) {
      if (!target.node_id) continue
      const registrations = targetsByNode.get(target.node_id) ?? []
      registrations.push(target)
      targetsByNode.set(target.node_id, registrations)
    }
  }
  const vm = vmware.nodes.find(({ id }) => id === selectedId) ?? (inventory?.instances.length ? undefined : vmware.nodes[0])
  const instance = vm ?? inventory?.instances.find(({ id }) => id === selectedId) ?? inventory?.instances[0]
  const audit = useAuditCatalog(active && Boolean(instance))
  const selectedSubnet = inventory?.subnets.find(({ id }) => id === instance?.subnet_id)
  function selectNode(id: string) {
    setSelectedId(id)
    revealMetrics()
  }

  return (
    <div className="page overview-page">
      <header className="page-heading">
        <h1 tabIndex={-1}>운영 현황</h1>
        <div className="inventory-actions">
          {inventory && <span className="inventory-updated subtle">최근 조회 <time className="mono" dateTime={inventory.collected_at}>{formatTime(Date.parse(inventory.collected_at))} KST</time></span>}
          <button className="btn btn-outline ops-button inventory-watch" type="button" aria-pressed={watching} onClick={() => setInventoryRequest({ watch: !watching })}><Eye size={16} aria-hidden="true" />배포 관측</button>
          <button className="btn btn-outline ops-button" type="button" disabled={loading} onClick={() => setInventoryRequest({ watch: watching })}><RefreshCw size={16} aria-hidden="true" />{loading ? 'AWS 조회 중' : 'AWS 다시 조회'}</button>
        </div>
      </header>
      {error && <div className="live-notice" role="alert"><TriangleAlert size={18} aria-hidden="true" /><div><strong>AWS 인벤토리 조회 실패</strong><p>{error}</p></div></div>}
      {!inventory && !error && <p className="card panel panel-body subtle" role="status">AWS 인벤토리 조회 중</p>}
      {inventory && !inventory.vpc && (
        <section className="card panel live-waiting" aria-labelledby="waiting-title">
          <div className="waiting-icon"><Cloud size={32} aria-hidden="true" /></div>
          <h2 id="waiting-title">Terraform 인프라 생성 대기</h2>
          <p className="mono subtle">{inventory.region} · Project={inventory.project}</p>
        </section>
      )}
      {inventory?.vpc && (
        <div className="summary-strip row g-0 live-stats">
          <section className="stat col"><h2>리전</h2><p className="live-region mono">{inventory.region}</p><p>Project={inventory.project}</p></section>
          <section className="stat col"><h2>서브넷</h2><div className="stat-value">{inventory.subnets.length}<span>개</span></div><p>AZ {new Set(inventory.subnets.map((subnet) => subnet.availability_zone)).size}개</p></section>
          <section className="stat col"><h2>EC2 인스턴스</h2><div className="stat-value">{inventory.instances.length}<span>대</span></div><p>실행 중 {inventory.instances.filter(({ state }) => state === 'running').length}대</p></section>
        </div>
      )}
      {vmware.error && <p className="panel-body subtle" role="alert">{vmware.error}</p>}
      {(inventory?.vpc || vmware.nodes.length > 0) && (
        <div className="overview-workbench">
          <div className="workbench-map panel-stack">
            {inventory?.vpc && <LiveTopology
              inventory={{ ...inventory, vpc: inventory.vpc }} servicesByNode={serviceHealth.servicesByNode}
              targetsByNode={targetsByNode} connectedDatabases={connectedDatabases} databaseChecks={databaseChecks} traffic={traffic}
              recovery={recovery} recoveryWatch={recoveryQuery.watch} recoveryError={recoveryQuery.error ?? recoveryQuery.watchError} evidence={evidence}
              selected={instance?.id} onSelect={selectNode}
            />}
            {vmware.nodes.length > 0 && <section className="card panel" aria-labelledby="vmware-topology-title">
              <header className="panel-heading"><h2 id="vmware-topology-title">VMware 구성도</h2></header>
              <div className="diagram-surface">
                <div className="local-nodes">
                  {vmware.nodes.map((node) => <InstanceCard key={node.id} instance={node}
                    services={serviceHealth.servicesByNode.get(node.id) ?? []} targets={[]} databaseConnected={false}
                    selected={node.id === instance?.id} onSelect={() => selectNode(node.id)} />)}
                </div>
              </div>
            </section>}
            <InstanceDetails instance={instance} subnet={selectedSubnet} local={Boolean(vm)}
              services={serviceHealth.servicesByNode.get(instance?.id ?? '') ?? []}
              targets={targetsByNode.get(instance?.id ?? '') ?? []}
              databaseCheck={databaseChecks.get(instance?.id ?? '')}
              databaseConnected={connectedDatabases.has(instance?.id ?? '')} healthError={serviceHealth.error} audit={audit} onAudit={onAudit}
              recoveryPhase={recovery && recovery.target_id === instance?.id ? recovery.phase : undefined}
            />
          </div>
          <div className="panel-stack">
            {watching && <ProvisioningPanel inventory={inventory} services={serviceHealth.servicesByNode} healthAt={serviceHealth.collectedAt} />}
            {active && instance && <NodeMetrics nodeId={instance.id} nodeName={instance.name ?? instance.id} load={fetchNodeMetrics} refreshMs={healthPollInterval} />}
            <AvailabilityPanel servicesByNode={serviceHealth.servicesByNode} serviceCollectedAt={serviceHealth.collectedAt}
              traffic={traffic.snapshot} vpcId={inventory?.vpc?.id} nodes={[...inventory?.instances ?? [], ...vmware.nodes]} />
          </div>
        </div>
      )}
    </div>
  )
}
