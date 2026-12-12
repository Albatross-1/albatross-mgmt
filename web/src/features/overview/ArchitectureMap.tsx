import { ArrowRight, Cloud, Globe, HardDrive, Layers, Lock, Network, Route, Server } from 'lucide-react'
import { useLayoutEffect, useMemo, useRef } from 'react'
import type { ReactNode } from 'react'
import { albMapTopology } from './albMapTopology'
import { albStatus } from './albTargetStatus'
import type { AwsInstance, AwsInventory, AwsRoute, AwsSubnet } from '../../observations/awsInventory'
import type { DatabaseBackup } from '../../observations/databaseBackup'
import { backupScheduleLabel } from '../../observations/databaseBackup'
import { formatDateTime } from '../../utils/time'
import type { TrafficSnapshot } from '../../observations/trafficData'
import { TopologyConnections } from './TopologyConnections'
import type { ArchitectureLink } from './TopologyConnections'
import { TopologyNodeCard } from './TopologyNodeCard'
import type { NodeRequestActivity } from '../../observations/requestActivity'
import { ResourceMark } from '../../components/visuals'
import type { ResourceStatus } from '../../components/visuals'
import { webNodesFirst } from './workloadIdentity'
import { compareAvailabilityZones, isMonitoringWitness } from '../monitoring/monitoringStatus'
import type { NodeStatuses } from '../monitoring/monitoringStatus'

export type ResourceSelection = { kind: 'vpc' | 'zone' | 'subnet' | 'nat' | 'alb' | 'node' | 's3'; id: string }
const exposure = { public: '퍼블릭 서브넷', private: '프라이빗 서브넷', unknown: '서브넷' }
const exposureIcon = { public: Globe, private: Lock, unknown: Layers }
const exposureOrder = { public: 0, private: 1, unknown: 2 }

export function inventoryStatus(state?: string | null): ResourceStatus {
  if (state === 'available' || state === 'active' || state === 'attached') return { label: '사용 가능', tone: 'good' }
  if (state === 'failed' || state === 'deleted' || state === 'terminated' || state === 'stopped' || state === 'blackhole') return { label: '사용할 수 없음', tone: 'bad' }
  if (state === 'pending' || state === 'provisioning' || state === 'initial' || state === 'starting') return { label: '생성·시작 중', tone: 'blue' }
  return { label: state === 'running' ? 'EC2 실행 중' : '상태 확인 대기', tone: 'muted' }
}

const backupStatus: Record<DatabaseBackup['status'], ResourceStatus> = {
  verified: { label: 'S3 백업 확인', tone: 'good' },
  no_backup: { label: '확인된 백업 없음', tone: 'muted' },
  not_configured: { label: '백업 미설정', tone: 'muted' },
  unavailable: { label: '백업 조회 실패', tone: 'bad' },
}

function activeRoute(subnet: AwsSubnet, target: string) {
  return (subnet.default_routes ?? []).some((route) => route.target_type === 'nat_gateway' && route.target_id === target && route.state === 'active')
}

type DatabaseLink = { appId: string; databaseId: string }

function architectureLinks(inventory: AwsInventory | undefined, attachments: ReadonlyMap<string, { arn: string }[]>, databaseLinks: readonly DatabaseLink[], backup?: DatabaseBackup): ArchitectureLink[] {
  if (!inventory?.vpc) return []
  const links: ArchitectureLink[] = []
  const subnets = inventory.subnets
  const gates = (inventory.nat_gateways ?? []).filter(({ state }) => state === 'available')
  const nodes = new Map(inventory.instances.map((node) => [node.id, node]))
  const source = backup?.latest_backup && nodes.get(backup.latest_backup.source_instance_id)
  const isDatabase = source?.role === 'db' || source?.role === 'db_standby'
  if (backup?.status === 'verified' && backup.destination && source?.state === 'running' && isDatabase) {
    links.push({ from: 'topology-node:' + source.id, to: 'topology-s3:' + backup.destination.bucket_name, kind: 'backup' })
  }

  for (const [subnetId, edges] of attachments) {
    for (const { arn } of edges) {
      links.push({ from: 'topology-alb:' + arn, to: albAttachmentId(arn, subnetId), kind: 'alb' })
    }
  }
  for (const gateway of gates) {
    for (const subnet of subnets.filter((item) => activeRoute(item, gateway.id))) {
      links.push(gateway.subnet_id
        ? { from: 'topology-subnet:' + subnet.id, to: 'topology-nat:' + gateway.id, kind: 'nat', zone: subnet.availability_zone }
        : { from: 'topology-nat:' + gateway.id, to: natRouteId(gateway.id, subnet.id), kind: 'shared-nat' })
    }
  }
  const seen = new Set<string>()
  for (const { appId, databaseId } of databaseLinks) {
    const app = nodes.get(appId)
    const db = nodes.get(databaseId)
    const key = appId + '/' + databaseId
    if (app?.state !== 'running' || db?.state !== 'running' || seen.has(key)) continue
    seen.add(key)
    links.push({ from: 'topology-node:' + app.id, to: 'topology-node:' + db.id, kind: 'database',
      crossZone: db.availability_zone !== app.availability_zone })
  }
  return links
}

const albAttachmentId = (arn: string, subnetId: string) => `topology-alb-attachment:${arn}:${subnetId}`
const natRouteId = (id: string, subnetId: string) => `topology-nat-route:${id}:${subnetId}`

function groupBy<T>(items: readonly T[], keyOf: (item: T) => string | null | undefined) {
  const groups = new Map<string, T[]>()
  for (const item of items) {
    const key = keyOf(item)
    if (!key) continue
    const group = groups.get(key)
    if (group) group.push(item)
    else groups.set(key, [item])
  }
  return groups
}

function groupTopology(inventory?: AwsInventory) {
  const subnets = inventory?.subnets ?? []
  const nodes = inventory?.instances ?? []
  const gateways = inventory?.nat_gateways ?? []
  const zoneSubnets = groupBy(subnets, ({ availability_zone }) => availability_zone)
  for (const group of zoneSubnets.values()) group.sort((a, b) => exposureOrder[a.exposure] - exposureOrder[b.exposure])
  const subnetById = new Map(subnets.map((subnet) => [subnet.id, subnet]))
  return {
    zoneSubnets, subnetById,
    nodeById: new Map(nodes.map((node) => [node.id, node])),
    subnetNodes: groupBy(nodes, ({ subnet_id }) => subnet_id),
    subnetGateways: groupBy(gateways, ({ subnet_id }) => subnet_id),
    sharedNats: gateways.filter(({ subnet_id }) => !subnet_id),
    ungrouped: nodes.filter(({ subnet_id }) => !subnet_id || !subnetById.has(subnet_id)),
  }
}

type MapProps = {
  inventory?: AwsInventory
  traffic?: TrafficSnapshot
  backup?: DatabaseBackup
  local?: AwsInstance[]
  serviceNamesByNode: ReadonlyMap<string, readonly string[]>
  databaseLinks: readonly DatabaseLink[]
  selection?: ResourceSelection
  onSelect: (value: ResourceSelection | undefined) => void
  nodeStatus: (node: AwsInstance) => NodeStatuses
  nodeRequests?: (node: AwsInstance) => NodeRequestActivity | undefined
  controls?: ReactNode
}

export function ArchitectureMap({ inventory, traffic, backup, local = [], serviceNamesByNode, databaseLinks, selection, onSelect, nodeStatus, nodeRequests, controls }: MapProps) {
  const scrollport = useRef<HTMLDivElement>(null)
  const { zoneSubnets, subnetById, nodeById, subnetNodes, subnetGateways, sharedNats, ungrouped } = useMemo(() => groupTopology(inventory), [inventory])
  const alb = useMemo(() => albMapTopology(inventory, traffic), [inventory, traffic])
  const links = useMemo(() => architectureLinks(inventory, alb.attachments, databaseLinks, backup), [inventory, alb.attachments, databaseLinks, backup])
  const vpcLinks = useMemo(() => links.filter(({ kind }) => kind !== 'backup'), [links])
  const backupLinks = useMemo(() => links.filter(({ kind }) => kind === 'backup'), [links])
  const zones = useMemo(() => [...zoneSubnets].sort(([left], [right]) => compareAvailabilityZones(left, right)).map(([zone, subnets]) => {
    const nodes = subnets.flatMap(({ id }) => subnetNodes.get(id) ?? [])
    return { zone, subnets, compact: nodes.length > 0 && nodes.every(isMonitoringWitness) }
  }), [zoneSubnets, subnetNodes])
  const compactCount = zones.filter(({ compact }) => compact).length
  const zoneColumns = zones.map(({ compact }) => compact ? 'minmax(var(--flow-witness-width), .63fr)' : 'minmax(var(--flow-zone-width), 1fr)').join(' ')
  const canvasWidth = `calc(${zones.length - compactCount} * var(--flow-zone-width) + ${compactCount} * var(--flow-witness-width) + ${Math.max(0, zones.length - 1)} * var(--flow-zone-gap) + 2 * var(--flow-rail))`
  const extraZoneWidth = zones.length > 3 ? `calc(100% + ${zones.length - 3} * (var(--flow-zone-width) + var(--flow-zone-gap)))` : '100%'
  const edgesCount = traffic?.edges.length ?? 0
  const gatewayCount = edgesCount + sharedNats.length
  const gatewayWidth = `calc(${gatewayCount} * var(--flow-gateway-width) + ${Math.max(0, gatewayCount - 1)} * var(--flow-gateway-gap) + 2 * var(--flow-rail))`
  const multipleAlbs = edgesCount > 1
  const { vpc } = inventory ?? {}
  const selectedZone = selection?.kind === 'zone' ? selection.id
    : selection?.kind === 'node' ? nodeById.get(selection.id)?.availability_zone
    : selection?.kind === 'subnet' ? subnetById.get(selection.id)?.availability_zone
    : undefined

  useLayoutEffect(() => {
    const region = scrollport.current
    if (!region || !selection) return
    const selected = document.getElementById(`topology-${selection.kind}:${selection.id}`)
    if (!selected || !region.contains(selected)) return
    const observer = new ResizeObserver(() => {
      const viewport = region.getBoundingClientRect()
      const anchor = selected.getBoundingClientRect()
      if (anchor.left < viewport.left + 4) region.scrollLeft -= viewport.left + 4 - anchor.left
      else if (anchor.right > viewport.right - 4) region.scrollLeft += anchor.right - viewport.right + 4
    })
    observer.observe(region)
    return () => observer.disconnect()
  }, [selection])

  function binding(kind: ResourceSelection['kind'], id: string) {
    return { type: 'button' as const, 'aria-controls': 'resource-inspector', 'aria-pressed': selection?.kind === kind && selection.id === id,
      onClick: () => onSelect({ kind, id }) }
  }

  function renderNodes(items: AwsInstance[], localNodes = false) {
    const compute = localNodes ? 'VMware' : 'EC2'
    return webNodesFirst(items, serviceNamesByNode).map((node) => {
      const workloads = isMonitoringWitness(node) ? [] : serviceNamesByNode.get(node.id) ?? []
      const selected = selection?.kind === 'node' && selection.id === node.id
      return <TopologyNodeCard key={node.id} id={node.id} name={node.name ?? node.id} compute={compute} workloads={workloads}
        statuses={nodeStatus(node)} requests={localNodes ? undefined : nodeRequests?.(node)} privateIp={!localNodes && workloads.includes('NGINX') ? node.private_ip : undefined}
        albTarget={!localNodes && alb.targetNodeIds.has(node.id)} selected={selected}
        onSelect={() => onSelect(selected ? undefined : { kind: 'node', id: node.id })} />
    })
  }

  function renderSubnet(subnet: AwsSubnet) {
    const ExposureIcon = exposureIcon[subnet.exposure] ?? Layers
    const nats = subnetGateways.get(subnet.id) ?? []
    const natRoutes = sharedNats.filter(({ id }) => activeRoute(subnet, id))
    const edges = alb.attachments.get(subnet.id) ?? []
    return <div key={subnet.id} className="flow-subnet" data-exposure={subnet.exposure}>
      <button className="flow-resource-button flow-subnet-button" id={'topology-subnet:' + subnet.id} {...binding('subnet', subnet.id)}
        aria-label={exposure[subnet.exposure] + ' · ' + (subnet.name ?? subnet.id)}>
        <span className="flow-subnet-exposure"><ExposureIcon size={14} aria-hidden="true" />{exposure[subnet.exposure]}</span>
        <ResourceMark status={inventoryStatus(subnet.state)} />
      </button>
      {(nats.length > 0 || edges.length > 0) && <div className="flow-public-resources">
        {edges.map((edge) => <button key={edge.arn} id={albAttachmentId(edge.arn, subnet.id)} className="flow-alb-attachment" {...binding('alb', edge.arn)} title={edge.name}>
          <Network size={14} aria-hidden="true" />{multipleAlbs ? edge.name : 'ALB 연결'}
        </button>)}
        {nats.map((gateway) => <button key={gateway.id} className="flow-resource-button flow-nat-button" id={'topology-nat:' + gateway.id}
          {...binding('nat', gateway.id)}><Route size={15} aria-hidden="true" /><strong>NAT 게이트웨이</strong><ResourceMark status={inventoryStatus(gateway.state)} /></button>)}
      </div>}
      {natRoutes.length > 0 && <div className="flow-public-resources flow-nat-routes">
        {natRoutes.map((gateway) => <button key={gateway.id} id={natRouteId(gateway.id, subnet.id)} className="flow-resource-button flow-nat-route"
          {...binding('nat', gateway.id)}><Route size={14} aria-hidden="true" />{gateway.availability_mode === 'regional' ? '리전 NAT 경로' : '공용 NAT 경로'}</button>)}
      </div>}
      <div className="flow-nodes">{renderNodes(subnetNodes.get(subnet.id) ?? [])}</div>
    </div>
  }

  const title = inventory ? 'AWS 구성도' : 'VMware 상태'
  return <section className="card panel flow-topology" aria-label={title}>
    <header className="panel-heading console-topology-heading"><h2>{title}</h2>
      {controls && <div>{controls}</div>}
    </header>
    {links.length > 0 && <ul className="flow-map-key" aria-label="구성도 연결선">
      {links.some(({ kind }) => kind === 'alb') && <li><i data-kind="alb" />ALB 서브넷 연결</li>}
      {links.some(({ kind }) => kind === 'nat' || kind === 'shared-nat') && <li><i data-kind="nat" />NAT 송신 경로</li>}
      {links.some(({ kind }) => kind === 'database') && <li><i data-kind="database" />FastAPI ↔ PostgreSQL</li>}
      {links.some(({ kind }) => kind === 'backup') && <li><i data-kind="backup" />DB 백업 기록</li>}
    </ul>}
    <div className="flow-map">
      {vpc && <section className="flow-vpc-boundary" aria-label={'VPC ' + (vpc.name ?? vpc.id)}>
        <div className="flow-vpc-heading"><button className="flow-map-vpc-button" id={'topology-vpc:' + vpc.id} {...binding('vpc', vpc.id)}>
          <Cloud size={16} aria-hidden="true" /><strong>VPC</strong>
          <span>{vpc.name ?? vpc.id}</span><code>{vpc.cidrs.join(' · ')}</code><ResourceMark status={inventoryStatus(vpc.state)} />
        </button></div>
        <div ref={scrollport} className="flow-vpc-scroll" tabIndex={0} role="region" aria-label="VPC 가용 영역 구성도">
          <div className="flow-vpc-canvas" style={{ minInlineSize: `max(${extraZoneWidth}, ${canvasWidth}, ${gatewayWidth})` }}>
            {gatewayCount > 0 && <div className="console-edge-row">
              {traffic?.edges.map((item) => <button key={item.arn} id={'topology-alb:' + item.arn} className="flow-alb" {...binding('alb', item.arn)}
                aria-label={'ALB · ' + item.name}><Network size={21} aria-hidden="true" /><span><strong>ALB</strong><small>{item.name}</small></span>
                {item.state && <ResourceMark status={inventoryStatus(item.state)} />}</button>)}
              {sharedNats.map((gateway) => <button key={gateway.id} id={'topology-nat:' + gateway.id} className="flow-alb flow-shared-nat" {...binding('nat', gateway.id)}>
                <Route size={20} aria-hidden="true" /><span><strong>{gateway.availability_mode === 'regional' ? '리전 NAT' : 'VPC 공용 NAT'}</strong>
                  <small>{gateway.name ?? gateway.id}</small></span><ResourceMark status={inventoryStatus(gateway.state)} /></button>)}
            </div>}
            {zones.length > 0 ? <div className="flow-zones" style={{ gridTemplateColumns: zoneColumns }}>
              {zones.map(({ zone, subnets, compact }) => (
                <section key={zone} className="flow-zone" data-compact={compact || undefined} data-selected={zone === selectedZone || undefined} aria-label={'가용 영역 ' + zone}>
                  <h3><button className="flow-resource-button" id={'topology-az:' + zone} {...binding('zone', zone)}>
                    <Layers size={16} aria-hidden="true" /><strong>{'AZ ' + zone.slice(-1).toUpperCase()}</strong><code>{zone}</code>
                  </button></h3>
                  {subnets.map(renderSubnet)}
                </section>
              ))}
            </div> : <div className="console-map-note"><ResourceMark status={{ label: '서브넷 확인 대기', tone: 'muted' }} /></div>}
            {vpcLinks.length > 0 && <TopologyConnections links={vpcLinks} selectedAlb={selection?.kind === 'alb' ? 'topology-alb:' + selection.id : undefined} />}
          </div>
        </div>
        {inventory?.gateway_status?.nat_gateways === 'unavailable' &&
          <div className="console-map-note console-map-warning"><ResourceMark status={{ label: 'NAT 정보 조회 실패', tone: 'bad' }} /></div>}
        {ungrouped.length > 0 && <section className="flow-local" aria-label="서브넷 미확인"><h3>서브넷 정보 확인 대기</h3><div className="flow-nodes">{renderNodes(ungrouped)}</div></section>}
      </section>}
      {local.length > 0 && <section className="flow-local" aria-label="VMware"><h3><Server size={16} aria-hidden="true" />VMware</h3><div className="flow-local-nodes">{renderNodes(local, true)}</div></section>}
      {backup?.destination && <div className="console-backup-row">
        <button className="flow-alb flow-s3" id={'topology-s3:' + backup.destination.bucket_name} {...binding('s3', backup.destination.bucket_name)}>
          <HardDrive size={19} aria-hidden="true" /><span><strong>S3 DB 백업 <small>VPC 외부</small></strong><small>{backup.destination.bucket_name}</small></span>
          <ResourceMark status={backupStatus[backup.status]} />
        </button>
      </div>}
      {backupLinks.length > 0 && <TopologyConnections links={backupLinks} selectedAlb={selection?.kind === 'alb' ? 'topology-alb:' + selection.id : undefined} />}
    </div>
  </section>
}

function AlbRouteMappings({ arn, inventory, traffic, onSelect }: {
  arn: string; inventory?: AwsInventory; traffic?: TrafficSnapshot; onSelect: (value: ResourceSelection) => void
}) {
  const { zones } = albMapTopology(inventory, traffic)
  const registrations = [...zones].flatMap(([zone, edges]) =>
    edges.filter(({ edge }) => edge.arn === arn).map(({ targets }) => ({ zone, targets })))
    .sort((a, b) => a.zone.localeCompare(b.zone))
  return <section className="console-alb-route-mappings" aria-labelledby="alb-route-mappings-title">
    <h4 id="alb-route-mappings-title">경로별 대상 EC2</h4>
    {registrations.length === 0 && <p className="subtle">확인된 대상 EC2 없음</p>}
    {registrations.map(({ zone, targets }) =>
      <div className="console-alb-route-zone" role="group" key={zone} aria-label={'가용 영역 ' + zone}>
        <h5><strong>{'AZ ' + zone.slice(-1).toUpperCase()}</strong><code>{zone}</code></h5>
        {targets.length > 0 ? <ul className="console-alb-targets">
          {targets.map(({ node, checks, groupNames, routes }) => {
            const states = checks.map(albStatus)
            const status = states.find(({ tone }) => tone === 'bad') ?? states.find(({ tone }) => tone === 'blue')
              ?? states.find(({ tone }) => tone === 'muted') ?? states[0]
            return <li key={node.id}>
              <button type="button" className="console-alb-target" data-node-id={node.id}
                title={[node.id, ...groupNames].join(' · ')} onClick={(event) => {
                  event.currentTarget.closest<HTMLElement>('.console-inspector')?.focus({ preventScroll: true })
                  onSelect({ kind: 'node', id: node.id })
                }}>
                <span>{[...(routes.size ? routes : groupNames)].join(' · ')}</span><ArrowRight size={13} aria-hidden="true" />
                <strong>{node.name ?? node.id}</strong><ResourceMark status={status} />
              </button>
            </li>
          })}
        </ul> : <small>확인된 대상 EC2 없음</small>}
      </div>)}
  </section>
}

export function NetworkInspector({ selection, inventory, traffic, backup, onSelect }: {
  selection: ResourceSelection; inventory?: AwsInventory; traffic?: TrafficSnapshot; backup?: DatabaseBackup; onSelect: (value: ResourceSelection) => void
}) {
  const subnet = inventory?.subnets.find(({ id }) => id === selection.id)
  const nat = inventory?.nat_gateways?.find(({ id }) => id === selection.id)
  const alb = traffic?.edges.find(({ arn }) => arn === selection.id)
  const vpc = inventory?.vpc
  const showRoute = (route: AwsRoute) => route.destination + ' → ' + (route.target_id ?? route.target_type ?? '확인 대기')
  const common = [['VPC', vpc?.name ?? vpc?.id], ['리전', inventory?.region]]
  const observed = backup?.latest_backup
  const schedule = backup?.schedule
  const backupSource = inventory?.instances.find(({ id }) => id === observed?.source_instance_id)
  const backupPrefix = backup?.destination && `s3://${backup.destination.bucket_name}/backups/`
  const data = selection.kind === 'subnet' ? { title: subnet?.name ?? subnet?.id ?? '서브넷', type: subnet && exposure[subnet.exposure],
    facts: [['ID', subnet?.id], ['가용 영역', subnet?.availability_zone], ['CIDR', subnet?.cidrs.join(' · ')], ['라우팅 테이블', subnet?.route_table_id],
      ['기본 경로', subnet?.default_routes?.map(showRoute).join('\n')], ['공인 IPv4 자동 할당', subnet?.map_public_ip_on_launch == null ? undefined : subnet.map_public_ip_on_launch ? '사용' : '사용 안 함'], ...common] }
    : selection.kind === 'nat' ? { title: 'NAT 게이트웨이', type: nat?.name, facts: [['ID', nat?.id],
      ...(nat?.subnet_id ? [['서브넷 ID', nat.subnet_id]] : [['범위', nat?.availability_mode === 'regional' ? '리전' : 'VPC 공용']]),
      ['연결 유형', nat?.connectivity_type], ...common] }
    : selection.kind === 'alb' ? { title: 'ALB', type: alb?.name, facts: [['ARN', alb?.arn], ['공개 범위', alb?.scheme],
      ['리스너', alb?.listeners.map(({ protocol, port }) => protocol + ' ' + port).join(' · ')],
      ['대상 그룹', alb?.groups.map(({ name }) => name).join('\n')], ...common] }
    : selection.kind === 'zone' ? { title: 'AZ ' + selection.id.slice(-1).toUpperCase(), type: selection.id,
      facts: [['서브넷', String(inventory?.subnets.filter(({ availability_zone }) => availability_zone === selection.id).length ?? 0) + '개'], ...common] }
    : selection.kind === 's3' ? { title: 'S3 DB 백업', type: backup?.destination?.bucket_name, facts: [
      ['백업 경로', backupPrefix],
      ...(backupPrefix && observed ? [['최근 덤프', `${backupPrefix}${observed.backup_id}/data.dump`]] : []),
      ['백업 주기', backupScheduleLabel(schedule)],
      ...(schedule?.next_run_at && schedule.enabled && schedule.status === 'active' ? [['다음 백업', formatDateTime(Date.parse(schedule.next_run_at)) + ' KST']] : []),
      ...(schedule ? [['주기 확인 시각', formatDateTime(Date.parse(schedule.observed_at)) + ' KST']] : []),
      ['백업을 만든 EC2', backupSource?.name ?? observed?.source_instance_id], ['가용 영역', backupSource?.availability_zone],
      ['최근 백업', observed?.created_at && formatDateTime(Date.parse(observed.created_at)) + ' KST'],
      ['최근 확인', observed && formatDateTime(Date.parse(observed.observed_at)) + ' KST'], ...common,
    ] }
    : { title: 'VPC', type: vpc?.name, facts: [['ID', vpc?.id], ['CIDR', vpc?.cidrs.join(' · ')], ['리전', inventory?.region]] }
  return <div className="console-inspector-body">
    <h3>{data.title}</h3>{data.type && <p className="subtle">{data.type}</p>}
    {selection.kind === 'alb' && <AlbRouteMappings arn={selection.id} inventory={inventory} traffic={traffic} onSelect={onSelect} />}
    <dl className="console-resource-facts">{data.facts.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value ?? '확인 대기'}</dd></div>)}</dl>
  </div>
}
