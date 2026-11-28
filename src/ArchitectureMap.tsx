import { ArrowRight, Cloud, Database, ExternalLink, Globe, Layers, LoaderCircle, Lock, Network, Route, Server } from 'lucide-react'
import { useMemo } from 'react'
import type { ReactNode } from 'react'
import { albMapTopology } from './albMapTopology'
import { albStatus } from './AlbTopology'
import type { AwsInstance, AwsInventory, AwsRoute, AwsSubnet } from './awsInventory'
import type { TrafficSnapshot } from './trafficData'
import { TopologyConnections } from './TopologyConnections'
import type { ArchitectureLink } from './TopologyConnections'
import { StatusMark } from './visuals'
import type { Tone } from './visuals'

export type ResourceSelection = { kind: 'vpc' | 'zone' | 'subnet' | 'nat' | 'alb' | 'database' | 'node'; id: string }
export type ResourceStatus = { label: string; tone: Tone }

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
  return (subnet.default_routes ?? []).some((route) => route.target_type === 'nat_gateway' && route.target_id === target && route.state === 'active')
}

type DatabaseLink = { appId: string; databaseId: string }

function architectureLinks(inventory: AwsInventory | undefined, databaseLinks: readonly DatabaseLink[]): ArchitectureLink[] {
  if (!inventory?.vpc) return []
  const links: ArchitectureLink[] = []
  const subnets = inventory.subnets
  const gates = (inventory.nat_gateways ?? []).filter(({ state, subnet_id }) => state === 'available' && subnet_id)
  const nodes = new Map(inventory.instances.map((node) => [node.id, node]))

  for (const gateway of gates) {
    for (const subnet of subnets.filter((item) => activeRoute(item, gateway.id))) {
      links.push({ from: 'topology-subnet:' + subnet.id, to: 'topology-nat:' + gateway.id, kind: 'nat', zone: subnet.availability_zone })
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

type MapProps = {
  inventory?: AwsInventory
  traffic?: TrafficSnapshot
  stackId?: string
  local?: AwsInstance[]
  serviceNamesByNode: ReadonlyMap<string, readonly string[]>
  databaseLinks: readonly DatabaseLink[]
  selection?: ResourceSelection
  onSelect: (value: ResourceSelection) => void
  nodeStatus: (node: AwsInstance) => ResourceStatus
  controls?: ReactNode
}

function examplePreviewUrl(stackId: string | undefined) {
  if (!stackId || !/^[a-z0-9-]+$/.test(stackId) || !['127.0.0.1', 'localhost'].includes(window.location.hostname)) return undefined
  const url = new URL('/', window.location.origin)
  url.hostname = stackId + '.albatross.localhost'
  return url.href
}

export function ArchitectureMap({ inventory, traffic, stackId, local = [], serviceNamesByNode, databaseLinks, selection, onSelect, nodeStatus, controls }: MapProps) {
  const zones = [...new Set(inventory?.subnets.map(({ availability_zone }) => availability_zone) ?? [])]
  const subnets = inventory?.subnets ?? []
  const nodes = inventory?.instances ?? []
  const natGateways = inventory?.nat_gateways ?? []
  const sharedNats = natGateways.filter(({ subnet_id }) => !subnet_id)
  const links = useMemo(() => architectureLinks(inventory, databaseLinks), [inventory, databaseLinks])
  const alb = useMemo(() => albMapTopology(inventory, traffic), [inventory, traffic])
  const multipleAlbs = (traffic?.edges.length ?? 0) > 1
  const shownIds = new Set(subnets.map(({ id }) => id))
  const ungrouped = nodes.filter(({ subnet_id }) => !subnet_id || !shownIds.has(subnet_id))
  const { vpc } = inventory ?? {}
  const exampleOrigin = vpc && traffic?.vpc_id === vpc.id ? traffic.example_origin : undefined
  const exampleUrl = exampleOrigin ? examplePreviewUrl(stackId) : undefined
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
    return items.map((node) => {
      const status = nodeStatus(node)
      const name = node.name ?? node.id
      const workloads = serviceNamesByNode.get(node.id) ?? []
      const title = workloads.join(' · ') || compute
      const albTarget = !localNodes && alb.targetNodeIds.has(node.id)
      const nginxIp = !localNodes && workloads.includes('NGINX') ? node.private_ip : undefined
      return <button key={node.id} id={'topology-node:' + node.id} className="flow-node" {...binding('node', node.id)}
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
        {edges.map((edge) => <span key={edge.arn} className="flow-alb-attachment" title={edge.name}>
          <Network size={14} aria-hidden="true" />{multipleAlbs ? edge.name : 'ALB 연결'}
        </span>)}
        {nats.map((gateway) => <button key={gateway.id} className="flow-resource-button flow-nat-button" id={'topology-nat:' + gateway.id}
          {...binding('nat', gateway.id)}><Route size={15} aria-hidden="true" /><strong>NAT 게이트웨이</strong><ResourceMark status={inventoryStatus(gateway.state)} /></button>)}
      </div>}
      {natRoutes.length > 0 && <div className="flow-public-resources">
        {natRoutes.map((gateway) => <button key={gateway.id} className="flow-resource-button flow-nat-route"
          {...binding('nat', gateway.id)}><Route size={14} aria-hidden="true" />{gateway.availability_mode === 'regional' ? '리전 NAT 경로' : '공용 NAT 경로'}</button>)}
      </div>}
      <div className="flow-nodes">{renderNodes(nodes.filter(({ subnet_id }) => subnet_id === subnet.id))}</div>
    </div>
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
      {links.some(({ kind }) => kind === 'database') && <li><i data-kind="database" />FastAPI ↔ PostgreSQL</li>}
      {links.some(({ kind }) => kind === 'nat') && <li><i data-kind="nat" />NAT 송신 경로</li>}
    </ul>}
    <div className="flow-map">
      {((traffic?.edges.length ?? 0) > 0 || sharedNats.length > 0 || exampleOrigin) && <div className="console-edge-row">
        {traffic?.edges.map((item) => <button key={item.arn} id={'topology-alb:' + item.arn} className="flow-alb" {...binding('alb', item.arn)}
          aria-label={'ALB · ' + item.name}><Network size={21} aria-hidden="true" /><span><strong>ALB</strong><small>{item.name}</small></span>
          {item.state && <ResourceMark status={inventoryStatus(item.state)} />}</button>)}
        {sharedNats.map((gateway) => <button key={gateway.id} id={'topology-nat:' + gateway.id} className="flow-alb flow-shared-nat" {...binding('nat', gateway.id)}>
          <Route size={20} aria-hidden="true" /><span><strong>{gateway.availability_mode === 'regional' ? '리전 NAT' : 'VPC 공용 NAT'}</strong>
            <small>{gateway.name ?? gateway.id}</small></span><ResourceMark status={inventoryStatus(gateway.state)} /></button>)}
        {exampleOrigin && <div className="flow-alb flow-example">
          <WorkloadMark names={['NGINX']} /><span>
            {exampleUrl ? <a href={exampleUrl} target="_blank" rel="noreferrer noopener">예시 NGINX 열기 <ExternalLink size={13} aria-hidden="true" /></a> : <strong>예시 NGINX</strong>}
            <small><code>{exampleOrigin}</code></small>
          </span>
        </div>}
      </div>}
      {zones.length > 0 ? <div className="flow-zones">
        {zones.map((zone) => {
          const zoneSubnets = subnets.filter(({ availability_zone }) => zone === availability_zone)
            .sort((a, b) => exposureOrder[a.exposure] - exposureOrder[b.exposure])
          return <section key={zone} className="flow-zone" data-selected={zone === selectedZone || undefined} aria-label={'가용 영역 ' + zone}>
            <h3><button className="flow-resource-button" id={'topology-az:' + zone} {...binding('zone', zone)}>
              <Layers size={16} aria-hidden="true" /><strong>{'AZ ' + zone.slice(-1).toUpperCase()}</strong><code>{zone}</code>
            </button></h3>
            {zoneSubnets.filter(({ exposure }) => exposure === 'public').map(renderSubnet)}
            {(alb.zones.get(zone) ?? []).map(({ edge, targets }) => (
              <div key={edge.arn} className="flow-alb-target-panel" role="group" aria-label={`ALB 대상 EC2 · ${edge.name}`}>
                <div className="flow-alb-target-heading"><Network size={14} aria-hidden="true" /><strong>ALB 대상 EC2</strong>
                  {multipleAlbs && <small>{edge.name}</small>}</div>
                {targets.length > 0 ? <ul className="flow-alb-targets">
                  {targets.map(({ node, checks, groupNames, routes }) => {
                    const states = checks.map(albStatus)
                    const status = states.find(({ tone }) => tone === 'bad') ?? states.find(({ tone }) => tone === 'blue')
                      ?? states.find(({ tone }) => tone === 'muted') ?? states[0]
                    return <li key={node.id}>
                      <button className="flow-alb-target" {...binding('node', node.id)} data-node-id={node.id}
                        title={[node.id, ...groupNames].join(' · ')}>
                        <span>{[...(routes.size ? routes : groupNames)].join(' · ')}</span><ArrowRight size={13} aria-hidden="true" />
                        <strong>{node.name ?? node.id}</strong><ResourceMark status={status} />
                      </button>
                    </li>
                  })}
                </ul> : <small>확인된 대상 EC2 없음</small>}
              </div>
            ))}
            {zoneSubnets.filter(({ exposure }) => exposure !== 'public').map(renderSubnet)}
          </section>
        })}
      </div> : vpc && <p className="console-map-note">서브넷이 확인되면 이곳에 표시됩니다.</p>}
      {inventory?.database_endpoint && !inventory.database_route?.target_id && <div className="console-db-endpoint">
        <button id="topology-database:endpoint" className="flow-resource-button" {...binding('database', 'endpoint')}>
          <Database size={15} aria-hidden="true" /><strong>DB DNS</strong>
        </button>
      </div>}
      {inventory?.gateway_status?.nat_gateways === 'unavailable' &&
        <p className="console-map-note console-map-warning">NAT 정보를 확인하지 못했습니다.</p>}
      {ungrouped.length > 0 && <section className="flow-local" aria-label="서브넷 미확인"><h3>서브넷 정보 확인 대기</h3><div className="flow-nodes">{renderNodes(ungrouped)}</div></section>}
      {local.length > 0 && <section className="flow-local" aria-label="VMware"><h3><Server size={16} aria-hidden="true" />VMware</h3><div className="flow-local-nodes">{renderNodes(local, true)}</div></section>}
      {links.length > 0 && <TopologyConnections links={links} />}
    </div>
  </section>
}

export function NetworkInspector({ selection, inventory, traffic }: { selection: ResourceSelection; inventory?: AwsInventory; traffic?: TrafficSnapshot }) {
  const subnet = inventory?.subnets.find(({ id }) => id === selection.id)
  const nat = inventory?.nat_gateways?.find(({ id }) => id === selection.id)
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
    : selection.kind === 'nat' ? { title: 'NAT 게이트웨이', type: nat?.name, facts: [['ID', nat?.id],
      ...(nat?.subnet_id ? [['서브넷 ID', nat.subnet_id]] : [['범위', nat?.availability_mode === 'regional' ? '리전' : 'VPC 공용']]),
      ['연결 유형', nat?.connectivity_type], ...common] }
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
