import { ArrowRight, Cloud, Globe, HardDrive, Layers, LoaderCircle, Lock, Network, Route, Server } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { useMemo } from 'react'
import type { ReactNode } from 'react'
import { albMapTopology } from './albMapTopology'
import { albStatus } from './AlbTopology'
import type { AwsInstance, AwsInventory, AwsRoute, AwsSubnet } from './awsInventory'
import type { DatabaseBackup } from './databaseBackup'
import { backupScheduleLabel } from './databaseBackup'
import { formatDateTime } from './time'
import type { TrafficSnapshot } from './trafficData'
import { TopologyConnections } from './TopologyConnections'
import type { ArchitectureLink } from './TopologyConnections'
import { StatusMark } from './visuals'
import type { Tone } from './visuals'
import { webNodesFirst } from './workloadIdentity'

export type ResourceSelection = { kind: 'vpc' | 'zone' | 'subnet' | 'nat' | 'alb' | 'node' | 's3'; id: string }
export type ResourceStatus = { label: string; tone: Tone; icon?: LucideIcon }

const serviceMarks = new Map([['NGINX', 'nginx'], ['FastAPI', 'fastapi'], ['PostgreSQL', 'postgresql']])
const exposure = { public: '퍼블릭 서브넷', private: '프라이빗 서브넷', unknown: '서브넷' }
const exposureIcon = { public: Globe, private: Lock, unknown: Layers }
const exposureOrder = { public: 0, private: 1, unknown: 2 }

export function WorkloadMark({ names }: { names: readonly string[] }) {
  const mark = names.map((name) => serviceMarks.get(name)).find(Boolean)
  return mark ? <img className="flow-service-mark" src={'/service-marks/' + mark + '.svg'} alt="" width={22} height={22} />
    : <Server size={21} aria-hidden="true" />
}

export function ResourceMark({ status }: { status: ResourceStatus }) {
  const Icon = status.icon ?? (status.tone === 'blue' ? LoaderCircle : undefined)
  return <span className="console-resource-mark" role="img" aria-label={status.label} title={status.label}>
    {Icon ? <span className={`status-mark ${status.tone}${Icon === LoaderCircle ? ' console-loading-mark' : ''}`} aria-hidden="true"><Icon size={14} /></span>
      : <StatusMark tone={status.tone} />}</span>
}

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
  if (backup?.status === 'verified' && backup.destination && source?.state === 'running' && source.role === 'db') {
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

type MapProps = {
  inventory?: AwsInventory
  traffic?: TrafficSnapshot
  backup?: DatabaseBackup
  local?: AwsInstance[]
  serviceNamesByNode: ReadonlyMap<string, readonly string[]>
  databaseLinks: readonly DatabaseLink[]
  selection?: ResourceSelection
  onSelect: (value: ResourceSelection) => void
  nodeStatus: (node: AwsInstance) => ResourceStatus
  controls?: ReactNode
}

export function ArchitectureMap({ inventory, traffic, backup, local = [], serviceNamesByNode, databaseLinks, selection, onSelect, nodeStatus, controls }: MapProps) {
  const zones = [...new Set(inventory?.subnets.map(({ availability_zone }) => availability_zone) ?? [])]
  const subnets = inventory?.subnets ?? []
  const nodes = inventory?.instances ?? []
  const natGateways = inventory?.nat_gateways ?? []
  const sharedNats = natGateways.filter(({ subnet_id }) => !subnet_id)
  const alb = useMemo(() => albMapTopology(inventory, traffic), [inventory, traffic])
  const links = useMemo(() => architectureLinks(inventory, alb.attachments, databaseLinks, backup), [inventory, alb.attachments, databaseLinks, backup])
  const multipleAlbs = (traffic?.edges.length ?? 0) > 1
  const shownIds = new Set(subnets.map(({ id }) => id))
  const ungrouped = nodes.filter(({ subnet_id }) => !subnet_id || !shownIds.has(subnet_id))
  const { vpc } = inventory ?? {}
  const selectedZone = selection?.kind === 'zone' ? selection.id
    : selection?.kind === 'node' ? nodes.find(({ id }) => id === selection.id)?.availability_zone
    : selection?.kind === 'subnet' ? subnets.find(({ id }) => id === selection.id)?.availability_zone
    : undefined

  function binding(kind: ResourceSelection['kind'], id: string) {
    return { type: 'button' as const, 'aria-controls': 'resource-inspector', 'aria-pressed': selection?.kind === kind && selection.id === id,
      onClick: () => onSelect({ kind, id }) }
  }

  function renderNodes(items: AwsInstance[], localNodes = false) {
    const compute = localNodes ? 'VMware' : 'EC2'
    const hasSeparateApi = items.some(({ id }) => {
      const services = serviceNamesByNode.get(id)
      return services?.includes('FastAPI') && !services.includes('NGINX')
    })
    return webNodesFirst(items, serviceNamesByNode).map((node) => {
      const status = nodeStatus(node)
      const name = node.name ?? node.id
      const workloads = serviceNamesByNode.get(node.id) ?? []
      const title = workloads.join(' · ') || compute
      const albTarget = !localNodes && alb.targetNodeIds.has(node.id)
      const isNginx = workloads.includes('NGINX')
      const nginxIp = !localNodes && isNginx ? node.private_ip : undefined
      return <button key={node.id} id={'topology-node:' + node.id}
        className={hasSeparateApi && isNginx ? 'flow-node flow-node-web-priority' : 'flow-node'} {...binding('node', node.id)}
        aria-label={[title, name, nginxIp ? '사설 IP ' + nginxIp : undefined, albTarget ? 'ALB 등록 대상' : undefined, status.label].filter(Boolean).join(' · ')}>
        <span className="flow-node-identity"><WorkloadMark names={workloads} /><strong>{title}</strong></span>
        <ResourceMark status={status} />
        <span className="flow-node-meta">{workloads.length > 0 && <span className="flow-compute-label">{compute}</span>}<small>{name}</small>
          {albTarget && <span className="flow-node-alb" title="ALB 등록 대상"><Network size={12} aria-hidden="true" />ALB</span>}
        </span>
        {nginxIp && <small className="flow-node-address">사설 IP <code>{nginxIp}</code></small>}
      </button>
    })
  }

  function renderSubnet(subnet: AwsSubnet) {
    const ExposureIcon = exposureIcon[subnet.exposure] ?? Layers
    const nats = natGateways.filter(({ subnet_id }) => subnet_id === subnet.id)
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
      {natRoutes.length > 0 && <div className="flow-public-resources">
        {natRoutes.map((gateway) => <button key={gateway.id} id={natRouteId(gateway.id, subnet.id)} className="flow-resource-button flow-nat-route"
          {...binding('nat', gateway.id)}><Route size={14} aria-hidden="true" />{gateway.availability_mode === 'regional' ? '리전 NAT 경로' : '공용 NAT 경로'}</button>)}
      </div>}
      <div className="flow-nodes">{renderNodes(nodes.filter(({ subnet_id }) => subnet_id === subnet.id))}</div>
    </div>
  }

  return <section className="card panel flow-topology" aria-label="AWS 구성도">
    <header className="panel-heading console-topology-heading"><h2>AWS 구성도</h2>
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
        {((traffic?.edges.length ?? 0) > 0 || sharedNats.length > 0) && <div className="console-edge-row">
          {traffic?.edges.map((item) => <button key={item.arn} id={'topology-alb:' + item.arn} className="flow-alb" {...binding('alb', item.arn)}
            aria-label={'ALB · ' + item.name}><Network size={21} aria-hidden="true" /><span><strong>ALB</strong><small>{item.name}</small></span>
            {item.state && <ResourceMark status={inventoryStatus(item.state)} />}</button>)}
          {sharedNats.map((gateway) => <button key={gateway.id} id={'topology-nat:' + gateway.id} className="flow-alb flow-shared-nat" {...binding('nat', gateway.id)}>
            <Route size={20} aria-hidden="true" /><span><strong>{gateway.availability_mode === 'regional' ? '리전 NAT' : 'VPC 공용 NAT'}</strong>
              <small>{gateway.name ?? gateway.id}</small></span><ResourceMark status={inventoryStatus(gateway.state)} /></button>)}
        </div>}
        {zones.length > 0 ? <div className="flow-zones">
          {zones.map((zone) => {
            const zoneSubnets = subnets.filter(({ availability_zone }) => zone === availability_zone)
              .sort((a, b) => exposureOrder[a.exposure] - exposureOrder[b.exposure])
            return <section key={zone} className="flow-zone" data-selected={zone === selectedZone || undefined} aria-label={'가용 영역 ' + zone}>
              <h3><button className="flow-resource-button" id={'topology-az:' + zone} {...binding('zone', zone)}>
                <Layers size={16} aria-hidden="true" /><strong>{'AZ ' + zone.slice(-1).toUpperCase()}</strong><code>{zone}</code>
              </button></h3>
              {zoneSubnets.map(renderSubnet)}
            </section>
          })}
        </div> : <div className="console-map-note"><ResourceMark status={{ label: '서브넷 확인 대기', tone: 'muted' }} /></div>}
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
      {links.length > 0 && <TopologyConnections links={links} selectedAlb={selection?.kind === 'alb' ? 'topology-alb:' + selection.id : undefined} />}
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
