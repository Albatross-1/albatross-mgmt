import { Cloud, Database, Globe, Layers, LoaderCircle, Lock, Network, Route, Server } from 'lucide-react'
import { useMemo } from 'react'
import type { ReactNode } from 'react'
import type { AwsInstance, AwsInventory, AwsRoute, AwsSubnet } from './awsInventory'
import type { TrafficSnapshot } from './trafficData'
import { TopologyConnections } from './TopologyConnections'
import type { ArchitectureLink } from './TopologyConnections'
import { StatusMark } from './visuals'
import type { Tone } from './visuals'

export type ResourceSelection = { kind: 'vpc' | 'zone' | 'subnet' | 'nat' | 'igw' | 'alb' | 'database' | 'node'; id: string }
export type ResourceStatus = { label: string; tone: Tone }

const roles: Record<string, { name: string; mark: string }> = {
  web: { name: 'NGINX', mark: 'nginx' }, api: { name: 'FastAPI', mark: 'fastapi' },
  db: { name: 'PostgreSQL', mark: 'postgresql' }, db_restore: { name: 'PostgreSQL', mark: 'postgresql' },
}
const exposure = { public: '퍼블릭 서브넷', private: '프라이빗 서브넷', unknown: '서브넷' }
const exposureIcon = { public: Globe, private: Lock, unknown: Layers }

export function workloadName(node: AwsInstance) {
  return roles[node.role ?? '']?.name ?? '서버'
}

export function WorkloadMark({ node }: { node: AwsInstance }) {
  const service = roles[node.role ?? '']
  return service ? <img className="flow-service-mark" src={'/service-marks/' + service.mark + '.svg'} alt="" width={22} height={22} />
    : <Server size={21} aria-hidden="true" />
}

export function ResourceMark({ status }: { status: ResourceStatus }) {
  return <span className="console-resource-mark" role="img" aria-label={status.label} title={status.label}>{status.tone === 'blue' ? <span className="status-mark blue console-loading-mark" aria-hidden="true"><LoaderCircle size={13} /></span>
    : <StatusMark tone={status.tone} />}</span>
}

export function inventoryStatus(state?: string | null): ResourceStatus {
  if (state === 'available' || state === 'active' || state === 'attached') return { label: '사용 가능', tone: 'good' }
  if (state === 'failed' || state === 'deleted' || state === 'terminated' || state === 'stopped' || state === 'blackhole') return { label: '사용할 수 없음', tone: 'bad' }
  if (state === 'pending' || state === 'provisioning' || state === 'initial' || state === 'starting') return { label: '생성·시작 중', tone: 'blue' }
  return { label: state === 'running' ? 'EC2 실행 중' : '상태 확인 대기', tone: 'muted' }
}

function activeRoute(subnet: AwsSubnet, target: string) {
  return (subnet.default_routes ?? []).some((route) => route.target_id === target && route.state === 'active')
}

function architectureLinks(inventory: AwsInventory | undefined, traffic: TrafficSnapshot | undefined): ArchitectureLink[] {
  if (!inventory?.vpc) return []
  const links: ArchitectureLink[] = []
  const subnets = inventory.subnets
  const gates = (inventory.nat_gateways ?? []).filter(({ state }) => state === 'available')
  const internet = (inventory.internet_gateways ?? []).filter(({ state }) => !state || state === 'available' || state === 'attached')
  const nodes = new Map(inventory.instances.map((node) => [node.id, node]))

  for (const gateway of internet) {
    links.push({ from: 'topology-internet', to: 'topology-igw:' + gateway.id, kind: 'alb' })
  }
  for (const gateway of gates) {
    const publicSubnet = subnets.find((item) => item.id === gateway.subnet_id)
    for (const internetGateway of internet.filter(({ id }) => gateway.connectivity_type !== 'private' && publicSubnet && activeRoute(publicSubnet, id))) {
      links.push({ from: 'topology-nat:' + gateway.id, to: 'topology-igw:' + internetGateway.id, kind: 'nat' })
    }
    for (const subnet of subnets.filter((item) => activeRoute(item, gateway.id))) {
      links.push({ from: 'topology-subnet:' + subnet.id, to: 'topology-nat:' + gateway.id, kind: 'nat', rail: 'right', zone: subnet.availability_zone })
    }
  }
  for (const edge of traffic?.edges ?? []) {
    if (edge.state && edge.state !== 'active') continue
    let wiredToInternet = false
    for (const subnet of subnets.filter(({ id }) => edge.subnet_ids?.includes(id))) {
      const anchor = 'topology-alb-zone:' + edge.arn + ':' + subnet.availability_zone
      links.push({ from: 'topology-alb:' + edge.arn, to: anchor, kind: 'alb' })
      if (!wiredToInternet && edge.scheme === 'internet-facing') {
        for (const gateway of internet.filter(({ id }) => activeRoute(subnet, id))) {
          links.push({ from: 'topology-igw:' + gateway.id, to: 'topology-alb:' + edge.arn, kind: 'alb' })
          wiredToInternet = true
        }
      }
    }
    const groups = new Set(edge.groups.map(({ arn }) => arn))
    const nodeIds = new Set(traffic?.health.filter(({ group_arn }) => groups.has(group_arn)).flatMap(({ targets }) =>
      targets.flatMap(({ node_id }) => node_id ? [node_id] : [])) ?? [])
    for (const id of nodeIds) {
      const node = nodes.get(id)
      if (!node) continue
      const zone = node.availability_zone
      const alias = zone && subnets.some((item) => item.availability_zone === zone && edge.subnet_ids?.includes(item.id))
      links.push({ from: alias ? 'topology-alb-zone:' + edge.arn + ':' + zone : 'topology-alb:' + edge.arn,
        to: 'topology-node:' + id, kind: 'alb', rail: 'left', zone: zone ?? undefined })
    }
  }
  const db = inventory.database_route?.target_id ? nodes.get(inventory.database_route.target_id) : undefined
  const databaseAnchor = db ? 'topology-node:' + db.id : inventory.database_endpoint ? 'topology-database:endpoint' : undefined
  if (databaseAnchor) {
    for (const node of inventory.instances.filter(({ role }) => role === 'api')) {
      links.push({ from: 'topology-node:' + node.id, to: databaseAnchor, kind: 'database', crossZone: Boolean(db && db.availability_zone !== node.availability_zone) })
    }
  }
  return links
}

type MapProps = {
  inventory?: AwsInventory
  traffic?: TrafficSnapshot
  local?: AwsInstance[]
  selection?: ResourceSelection
  onSelect: (value: ResourceSelection) => void
  nodeStatus: (node: AwsInstance) => ResourceStatus
  controls?: ReactNode
}

export function ArchitectureMap({ inventory, traffic, local = [], selection, onSelect, nodeStatus, controls }: MapProps) {
  const zones = [...new Set(inventory?.subnets.map(({ availability_zone }) => availability_zone) ?? [])]
  const subnets = inventory?.subnets ?? []
  const nodes = inventory?.instances ?? []
  const links = useMemo(() => architectureLinks(inventory, traffic), [inventory, traffic])
  const shownIds = new Set(subnets.map(({ id }) => id))
  const ungrouped = nodes.filter(({ subnet_id }) => !subnet_id || !shownIds.has(subnet_id))
  const attached = inventory?.internet_gateways ?? []
  const { vpc } = inventory ?? {}

  function binding(kind: ResourceSelection['kind'], id: string) {
    return { type: 'button' as const, 'aria-controls': 'resource-inspector', 'aria-pressed': selection?.kind === kind && selection.id === id,
      onClick: () => onSelect({ kind, id }) }
  }

  function renderNodes(items: AwsInstance[], localNodes = false) {
    return items.map((node) => {
      const status = nodeStatus(node)
      const name = node.name ?? node.id
      return <button key={node.id} id={'topology-node:' + node.id} className="flow-node" {...binding('node', node.id)}
        aria-label={workloadName(node) + ' · ' + name + ' · ' + status.label}>
        <span className="flow-node-identity"><WorkloadMark node={node} /><strong>{workloadName(node)}</strong></span>
        <ResourceMark status={status} />
        <span className="flow-node-meta"><span className="flow-compute-label">{localNodes ? 'VMware' : 'EC2'}</span><small>{name}</small></span>
      </button>
    })
  }

  return <section className="card panel flow-topology" aria-label="AWS 구성도">
    <header className="panel-heading console-topology-heading"><h2>AWS 구성도</h2>
      <div>
        {vpc && <button className="flow-map-vpc-button" id={'topology-vpc:' + vpc.id} {...binding('vpc', vpc.id)}><Cloud size={16} aria-hidden="true" /><strong>VPC</strong>
          <span>{vpc.name ?? vpc.id}</span><code>{vpc.cidrs.join(' · ')}</code><ResourceMark status={inventoryStatus(vpc.state)} /></button>}
        {controls}
      </div>
    </header>
    {links.length > 0 && <ul className="flow-map-key" aria-label="구성도 연결선">
      {links.some(({ kind }) => kind === 'alb') && <li><i data-kind="alb" />인터넷·ALB 연결</li>}
      {links.some(({ kind }) => kind === 'database') && <li><i data-kind="database" />FastAPI ↔ PostgreSQL</li>}
      {links.some(({ kind }) => kind === 'nat') && <li><i data-kind="nat" />NAT 송신 경로</li>}
    </ul>}
    <div className="flow-map">
      {attached.length > 0 && <div className="flow-map-external"><span id="topology-internet"><Globe size={15} aria-hidden="true" />인터넷</span>
        {attached.map((gateway) => <button key={gateway.id} id={'topology-igw:' + gateway.id} {...binding('igw', gateway.id)}><Route size={15} aria-hidden="true" />IGW</button>)}
      </div>}
      {(traffic?.edges.length ?? 0) > 0 && <div className="console-edge-row">
        {traffic?.edges.map((item) => <button key={item.arn} id={'topology-alb:' + item.arn} className="flow-alb" {...binding('alb', item.arn)}
          aria-label={'ALB · ' + item.name}><Network size={21} aria-hidden="true" /><span><strong>ALB</strong><small>{item.name}</small></span>
          {item.state && <ResourceMark status={inventoryStatus(item.state)} />}</button>)}
      </div>}
      {zones.length > 0 ? <div className="flow-zones">
        {zones.map((zone) => <section key={zone} className="flow-zone" aria-label={'가용 영역 ' + zone}>
          <h3><button className="flow-resource-button" id={'topology-az:' + zone} {...binding('zone', zone)}>
            <Layers size={16} aria-hidden="true" /><strong>{'AZ ' + zone.slice(-1).toUpperCase()}</strong><code>{zone}</code>
          </button></h3>
          {subnets.filter(({ availability_zone }) => zone === availability_zone).map((subnet) => {
            const ExposureIcon = exposureIcon[subnet.exposure] ?? Layers
            const nats = inventory?.nat_gateways?.filter(({ subnet_id }) => subnet_id === subnet.id) ?? []
            const edges = traffic?.edges.filter(({ subnet_ids }) => subnet_ids?.includes(subnet.id)) ?? []
            return <div key={subnet.id} className="flow-subnet" data-exposure={subnet.exposure}>
              <button className="flow-resource-button flow-subnet-button" id={'topology-subnet:' + subnet.id} {...binding('subnet', subnet.id)}
                aria-label={exposure[subnet.exposure] + ' · ' + (subnet.name ?? subnet.id)}>
                <span className="flow-subnet-exposure"><ExposureIcon size={14} aria-hidden="true" />{exposure[subnet.exposure]}</span>
                <ResourceMark status={inventoryStatus(subnet.state)} />
              </button>
              {(nats.length > 0 || edges.length > 0) && <div className="flow-public-resources">
                {edges.map((edge) => <span key={edge.arn} className="flow-public-link" id={'topology-alb-zone:' + edge.arn + ':' + zone}><Network size={14} aria-hidden="true" />ALB 연결</span>)}
                {nats.map((gateway) => <button key={gateway.id} className="flow-resource-button flow-nat-button" id={'topology-nat:' + gateway.id}
                  {...binding('nat', gateway.id)}><Route size={15} aria-hidden="true" /><strong>NAT 게이트웨이</strong><ResourceMark status={inventoryStatus(gateway.state)} /></button>)}
              </div>}
              <div className="flow-nodes">{renderNodes(nodes.filter(({ subnet_id }) => subnet_id === subnet.id))}</div>
            </div>
          })}
        </section>)}
      </div> : vpc && <p className="console-map-note">서브넷이 확인되면 이곳에 표시됩니다.</p>}
      {inventory?.database_endpoint && !inventory.database_route?.target_id && <div className="console-db-endpoint">
        <button id="topology-database:endpoint" className="flow-resource-button" {...binding('database', 'endpoint')}>
          <Database size={15} aria-hidden="true" /><strong>DB DNS</strong>
        </button>
      </div>}
      {Object.values(inventory?.gateway_status ?? {}).includes('unavailable') &&
        <p className="console-map-note console-map-warning">IGW 또는 NAT 정보를 확인하지 못했습니다.</p>}
      {ungrouped.length > 0 && <section className="flow-local" aria-label="서브넷 미확인"><h3>서브넷 정보 확인 대기</h3><div className="flow-nodes">{renderNodes(ungrouped)}</div></section>}
      {local.length > 0 && <section className="flow-local" aria-label="VMware"><h3><Server size={16} aria-hidden="true" />VMware</h3><div className="flow-local-nodes">{renderNodes(local, true)}</div></section>}
      {links.length > 0 && <TopologyConnections links={links} />}
    </div>
  </section>
}

export function NetworkInspector({ selection, inventory, traffic }: { selection: ResourceSelection; inventory?: AwsInventory; traffic?: TrafficSnapshot }) {
  const subnet = inventory?.subnets.find(({ id }) => id === selection.id)
  const nat = inventory?.nat_gateways?.find(({ id }) => id === selection.id)
  const igw = inventory?.internet_gateways?.find(({ id }) => id === selection.id)
  const alb = traffic?.edges.find(({ arn }) => arn === selection.id)
  const vpc = inventory?.vpc
  const showRoute = (route: AwsRoute) => route.destination + ' → ' + (route.target_id ?? route.target_type ?? '확인 대기')
  const common = [['VPC', vpc?.name ?? vpc?.id], ['리전', inventory?.region]]
  const endpoint = inventory?.database_endpoint
  const data = selection.kind === 'database' ? { title: 'PostgreSQL 연결 설정', type: undefined,
    facts: [['사설 DNS', endpoint?.hostname], ['포트', endpoint ? String(endpoint.port) : undefined], ...common] }
    : selection.kind === 'subnet' ? { title: subnet?.name ?? subnet?.id ?? '서브넷', type: subnet && exposure[subnet.exposure],
    facts: [['ID', subnet?.id], ['가용 영역', subnet?.availability_zone], ['CIDR', subnet?.cidrs.join(' · ')], ['라우팅 테이블', subnet?.route_table_id],
      ['기본 경로', subnet?.default_routes?.map(showRoute).join('\n')], ['공인 IPv4 자동 할당', subnet?.map_public_ip_on_launch == null ? undefined : subnet.map_public_ip_on_launch ? '사용' : '사용 안 함'], ...common] }
    : selection.kind === 'nat' ? { title: 'NAT 게이트웨이', type: nat?.name, facts: [['ID', nat?.id], ['서브넷 ID', nat?.subnet_id], ['연결 유형', nat?.connectivity_type], ...common] }
    : selection.kind === 'igw' ? { title: '인터넷 게이트웨이', type: igw?.name, facts: [['ID', igw?.id], ...common] }
    : selection.kind === 'alb' ? { title: 'ALB', type: alb?.name, facts: [['ARN', alb?.arn], ['공개 범위', alb?.scheme],
      ['리스너', alb?.listeners.map(({ protocol, port }) => protocol + ' ' + port).join(' · ')],
      ['대상 그룹', alb?.groups.map(({ name }) => name).join('\n')], ...common] }
    : selection.kind === 'zone' ? { title: 'AZ ' + selection.id.slice(-1).toUpperCase(), type: selection.id,
      facts: [['서브넷', String(inventory?.subnets.filter(({ availability_zone }) => availability_zone === selection.id).length ?? 0) + '개'], ...common] }
    : { title: 'VPC', type: vpc?.name, facts: [['ID', vpc?.id], ['CIDR', vpc?.cidrs.join(' · ')], ['리전', inventory?.region]] }
  return <div className="console-inspector-body">
    <h3>{data.title}</h3>{data.type && <p className="subtle">{data.type}</p>}
    <dl className="console-resource-facts">{data.facts.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value ?? '확인 대기'}</dd></div>)}</dl>
  </div>
}
