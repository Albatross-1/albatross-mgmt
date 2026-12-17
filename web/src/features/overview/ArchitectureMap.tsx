import { ArrowRight, Cloud, Globe, HardDrive, Layers, Lock, Network, Route, Server } from 'lucide-react' /* 인프라 구성도에 쓸 아이콘을 선택한다 */
import { useLayoutEffect, useMemo, useRef } from 'react' /* 인프라 구성도에 필요한 React 기능을 불러온다 */
import type { ReactNode } from 'react' /* react에서 타입 정보만 가져온다 */
import { albMapTopology } from './albMapTopology' /* 인프라 구성도에 필요한 albMapTopology 모듈을 불러온다 */
import { albStatus } from './albTargetStatus' /* 인프라 구성도에 필요한 albTargetStatus 모듈을 불러온다 */
import type { AwsInstance, AwsInventory, AwsRoute, AwsSubnet } from '../../observations/awsInventory' /* awsInventory에서 타입 정보만 가져온다 */
import type { DatabaseBackup } from '../../observations/databaseBackup' /* databaseBackup에서 타입 정보만 가져온다 */
import { backupScheduleLabel, connectivityLabel, exposureLabel, routingLabel } from '../../observations/resourceLabels' /* ALB와 S3의 설정을 표시한다. */
import { formatDateTime } from '../../utils/time' /* 인프라 구성도에 필요한 time 모듈을 불러온다 */
import type { TrafficSnapshot } from '../../observations/trafficData' /* trafficData에서 타입 정보만 가져온다 */
import { TopologyConnections } from './TopologyConnections' /* 인프라 구성도에 필요한 TopologyConnections 모듈을 불러온다 */
import type { ArchitectureLink } from './TopologyConnections' /* TopologyConnections에서 타입 정보만 가져온다 */
import { TopologyNodeCard } from './TopologyNodeCard' /* 인프라 구성도에 필요한 TopologyNodeCard 모듈을 불러온다 */
import type { NodeRequestActivity } from '../../observations/requestActivity' /* requestActivity에서 타입 정보만 가져온다 */
import { ResourceMark } from '../../components/visuals' /* 인프라 구성도에 필요한 visuals 모듈을 불러온다 */
import type { ResourceStatus } from '../../components/visuals' /* visuals에서 타입 정보만 가져온다 */
import { webNodesFirst } from './workloadIdentity' /* 인프라 구성도에 필요한 workloadIdentity 모듈을 불러온다 */
import { compareAvailabilityZones, isMonitoringWitness } from '../monitoring/monitoringStatus' /* 인프라 구성도에 필요한 monitoringStatus 모듈을 불러온다 */
import type { NodeStatuses } from '../monitoring/monitoringStatus' /* monitoringStatus에서 타입 정보만 가져온다 */

export type ResourceSelection = { kind: 'vpc' | 'zone' | 'subnet' | 'nat' | 'alb' | 'node' | 's3'; id: string } /* 인프라 구성도에서 사용할 ResourceSelection 타입을 정의한다 */
const exposure = { public: '퍼블릭 서브넷', private: '프라이빗 서브넷', unknown: '서브넷' } /* 인프라 구성도의 exposure를 정한다 */
const exposureIcon = { public: Globe, private: Lock, unknown: Layers } /* 인프라 구성도의 exposureIcon을 정한다 */
const exposureOrder = { public: 0, private: 1, unknown: 2 } /* 인프라 구성도의 exposureOrder을 정한다 */

export function inventoryStatus(state?: string | null): ResourceStatus { /* 상태를 받아 인프라 구성도의 inventoryStatus 작업을 처리한다 */
  if (state === 'available' || state === 'active' || state === 'attached') return { label: '사용 가능', tone: 'good' } /* 상태 조건에 해당하면 여기서 결과를 반환한다 */
  if (state === 'failed' || state === 'deleted' || state === 'terminated' || state === 'stopped' || state === 'blackhole') return { label: '사용할 수 없음', tone: 'bad' } /* 상태 조건에 해당하면 여기서 결과를 반환한다 */
  if (state === 'pending' || state === 'provisioning' || state === 'initial' || state === 'starting') return { label: '생성·시작 중', tone: 'blue' } /* 상태 조건에 해당하면 여기서 결과를 반환한다 */
  return { label: state === 'running' ? 'EC2 실행 중' : '상태 확인 대기', tone: 'muted' } /* 인프라 구성도의 조건 충족 여부를 반환한다 */
} /* inventoryStatus의 처리 범위를 닫는다 */

const backupStatus: Record<DatabaseBackup['status'], ResourceStatus> = { /* 인프라 구성도의 백업 상태를 정한다 */
  verified: { label: 'S3 백업 확인', tone: 'good' }, /* verified 항목에 대응하는 값을 지정한다 */
  no_backup: { label: '확인된 백업 없음', tone: 'muted' }, /* no_backup 값에 표시할 문구를 연결한다 */
  not_configured: { label: '백업 미설정', tone: 'muted' }, /* 미확인 설정 여부 값에 표시할 문구를 연결한다 */
  unavailable: { label: '백업 조회 실패', tone: 'bad' }, /* unavailable 값에 표시할 문구를 연결한다 */
} /* 인프라 구성도의 처리 범위를 닫는다 */

function activeRoute(subnet: AwsSubnet, target: string) { /* 서브넷, 대상을 받아 인프라 구성도의 activeRoute 작업을 처리한다 */
  return (subnet.default_routes ?? []).some((route) => route.target_type === 'nat_gateway' && route.target_id === target && route.state === 'active') /* 인프라 구성도의 조건 충족 여부를 반환한다 */
} /* activeRoute의 처리 범위를 닫는다 */

type DatabaseLink = { appId: string; databaseId: string } /* 인프라 구성도에서 사용할 DatabaseLink 타입을 정의한다 */

function architectureLinks(inventory: AwsInventory | undefined, attachments: ReadonlyMap<string, { arn: string }[]>, databaseLinks: readonly DatabaseLink[], backup?: DatabaseBackup): ArchitectureLink[] { /* 인벤토리, attachments을 받아 인프라 구성도의 architectureLinks 작업을 처리한다 */
  if (!inventory?.vpc) return [] /* 인벤토리 조건에 해당하면 여기서 결과를 반환한다 */
  const links: ArchitectureLink[] = [] /* 연결 목록 항목을 모을 빈 공간을 준비한다 */
  const subnets = inventory.subnets /* 인프라 구성도의 subnets을 정한다 */
  const gates = (inventory.nat_gateways ?? []).filter(({ state }) => state === 'available') /* gates 조건에 맞는 항목만 남긴다 */
  const nodes = new Map(inventory.instances.map((node) => [node.id, node])) /* 노드 목록 항목을 키별로 관리한다 */
  const source = backup?.latest_backup && nodes.get(backup.latest_backup.source_instance_id) /* 원본 값을 결정할 조건을 비교한다 */
  const isDatabase = source?.role === 'db' || source?.role === 'db_standby' /* isDatabase 값을 결정할 조건을 비교한다 */
  if (backup?.status === 'verified' && backup.destination && source?.state === 'running' && isDatabase) { /* 백업 값이 비교 기준과 일치하는지 확인한다 */
    links.push({ from: 'topology-node:' + source.id, to: 'topology-s3:' + backup.destination.bucket_name, kind: 'backup' }) /* 연결 목록에 항목을 추가한다 */
  } /* architectureLinks의 처리 범위를 닫는다 */

  for (const [subnetId, edges] of attachments) { /* 인프라 구성도에서 [subnetId, edges]를 하나씩 처리한다 */
    for (const { arn } of edges) { /* 인프라 구성도에서 { arn }를 하나씩 처리한다 */
      links.push({ from: 'topology-alb:' + arn, to: albAttachmentId(arn, subnetId), kind: 'alb' }) /* 연결 목록에 항목을 추가한다 */
    } /* architectureLinks의 처리 범위를 닫는다 */
  } /* architectureLinks의 처리 범위를 닫는다 */
  for (const gateway of gates) { /* 인프라 구성도에서 gateway를 하나씩 처리한다 */
    for (const subnet of subnets.filter((item) => activeRoute(item, gateway.id))) { /* 인프라 구성도에서 서브넷을 하나씩 처리한다 */
      links.push(gateway.subnet_id /* 연결 목록에 항목을 추가한다 */
        ? { from: 'topology-subnet:' + subnet.id, to: 'topology-nat:' + gateway.id, kind: 'nat', zone: subnet.availability_zone } /* 인프라 구성도 조건이 참일 때 사용할 값을 정한다 */
        : { from: 'topology-nat:' + gateway.id, to: natRouteId(gateway.id, subnet.id), kind: 'shared-nat' }) /* 인프라 구성도 조건이 거짓일 때 사용할 값을 정한다 */
    } /* architectureLinks의 처리 범위를 닫는다 */
  } /* architectureLinks의 처리 범위를 닫는다 */
  const seen = new Set<string>() /* seen 항목의 중복을 없앤다 */
  for (const { appId, databaseId } of databaseLinks) { /* 인프라 구성도에서 { appId, databaseId }를 하나씩 처리한다 */
    const app = nodes.get(appId) /* get 호출 결과를 애플리케이션 값으로 사용한다 */
    const db = nodes.get(databaseId) /* get 호출 결과를 DB 값으로 사용한다 */
    const key = appId + '/' + databaseId /* 인프라 구성도의 키를 정한다 */
    if (app?.state !== 'running' || db?.state !== 'running' || seen.has(key)) continue /* 애플리케이션 값이 비교 기준과 일치하는지 확인한다 */
    seen.add(key) /* seen에 항목을 추가한다 */
    links.push({ from: 'topology-node:' + app.id, to: 'topology-node:' + db.id, kind: 'database', /* 연결 목록에 항목을 추가한다 */
      crossZone: db.availability_zone !== app.availability_zone }) /* crossZone 항목에 대응하는 값을 지정한다 */
  } /* architectureLinks의 처리 범위를 닫는다 */
  return links /* 연결 목록을 호출부에 반환한다 */
} /* architectureLinks의 처리 범위를 닫는다 */

const albAttachmentId = (arn: string, subnetId: string) => `topology-alb-attachment:${arn}:${subnetId}` /* 인프라 구성도에서 사용할 ALB 연결 정보 ID 함수를 정의한다 */
const natRouteId = (id: string, subnetId: string) => `topology-nat-route:${id}:${subnetId}` /* 인프라 구성도에서 사용할 natRouteId 함수를 정의한다 */

function groupBy<T>(items: readonly T[], keyOf: (item: T) => string | null | undefined) { /* 인프라 구성도에서 by를 묶는다 */
  const groups = new Map<string, T[]>() /* 그룹 목록 항목을 키별로 관리한다 */
  for (const item of items) { /* 인프라 구성도에서 항목을 하나씩 처리한다 */
    const key = keyOf(item) /* keyOf 호출 결과를 키 값으로 사용한다 */
    if (!key) continue /* 키 조건이 성립하지 않는 경우를 처리한다 */
    const group = groups.get(key) /* get 호출 결과를 그룹 값으로 사용한다 */
    if (group) group.push(item) /* 그룹 조건에 따라 인프라 구성도 처리를 나눈다 */
    else groups.set(key, [item]) /* 앞의 조건이 맞지 않을 때 적용할 값을 선택한다 */
  } /* groupBy의 처리 범위를 닫는다 */
  return groups /* 그룹 목록을 호출부에 반환한다 */
} /* groupBy의 처리 범위를 닫는다 */

function groupTopology(inventory?: AwsInventory) { /* 인프라 구성도에서 topology를 묶는다 */
  const subnets = inventory?.subnets ?? [] /* 인프라 구성도의 subnets을 정한다 */
  const nodes = inventory?.instances ?? [] /* 인프라 구성도의 노드 목록을 정한다 */
  const gateways = inventory?.nat_gateways ?? [] /* 인프라 구성도의 gateways을 정한다 */
  const zoneSubnets = groupBy(subnets, ({ availability_zone }) => availability_zone) /* zoneSubnets 값을 결정할 조건을 비교한다 */
  for (const group of zoneSubnets.values()) group.sort((a, b) => exposureOrder[a.exposure] - exposureOrder[b.exposure]) /* 인프라 구성도에서 그룹을 하나씩 처리한다 */
  const subnetById = new Map(subnets.map((subnet) => [subnet.id, subnet])) /* subnetById 항목을 키별로 관리한다 */
  return { /* 인프라 구성도 처리 결과를 호출부에 반환한다 */
    zoneSubnets, subnetById, /* zoneSubnets을 관련 항목에 포함한다 */
    nodeById: new Map(nodes.map((node) => [node.id, node])), /* nodeById 항목에 대응하는 값을 지정한다 */
    subnetNodes: groupBy(nodes, ({ subnet_id }) => subnet_id), /* 서브넷 노드 목록 항목에 대응하는 값을 지정한다 */
    subnetGateways: groupBy(gateways, ({ subnet_id }) => subnet_id), /* subnetGateways 항목에 대응하는 값을 지정한다 */
    sharedNats: gateways.filter(({ subnet_id }) => !subnet_id), /* sharedNats 항목에 대응하는 값을 지정한다 */
    ungrouped: nodes.filter(({ subnet_id }) => !subnet_id || !subnetById.has(subnet_id)), /* ungrouped 항목에 대응하는 값을 지정한다 */
  } /* groupTopology의 처리 범위를 닫는다 */
} /* groupTopology의 처리 범위를 닫는다 */

type MapProps = { /* 인프라 구성도에서 사용할 MapProps 타입을 정의한다 */
  inventory?: AwsInventory /* 인벤토리 항목에 대응하는 값을 지정한다 */
  traffic?: TrafficSnapshot /* traffic 항목에 대응하는 값을 지정한다 */
  backup?: DatabaseBackup /* 백업 항목에 대응하는 값을 지정한다 */
  local?: AwsInstance[] /* 로컬 항목에 대응하는 값을 지정한다 */
  serviceNamesByNode: ReadonlyMap<string, readonly string[]> /* serviceNamesByNode 항목에 대응하는 값을 지정한다 */
  databaseLinks: readonly DatabaseLink[] /* 데이터베이스 연결 목록 항목에 대응하는 값을 지정한다 */
  selection?: ResourceSelection /* 선택 정보 항목에 대응하는 값을 지정한다 */
  onSelect: (value: ResourceSelection | undefined) => void /* onSelect 호출에 필요한 인수를 정한다 */
  nodeStatus: (node: AwsInstance) => NodeStatuses /* 노드 상태 호출에 필요한 인수를 정한다 */
  nodeRequests?: (node: AwsInstance) => NodeRequestActivity | undefined /* 노드 요청 목록 호출에 필요한 인수를 정한다 */
  controls?: ReactNode /* controls 항목에 대응하는 값을 지정한다 */
} /* MapProps의 처리 범위를 닫는다 */

export function ArchitectureMap({ inventory, traffic, backup, local = [], serviceNamesByNode, databaseLinks, selection, onSelect, nodeStatus, nodeRequests, controls }: MapProps) { /* 인프라 구성도의 ArchitectureMap을 화면에 구성한다 */
  const scrollport = useRef<HTMLDivElement>(null) /* 렌더링 사이에 scrollport을 보관할 참조를 만든다 */
  const { zoneSubnets, subnetById, nodeById, subnetNodes, subnetGateways, sharedNats, ungrouped } = useMemo(() => groupTopology(inventory), [inventory]) /* zoneSubnets 계산 결과를 의존 값이 바뀔 때까지 재사용한다 */
  const alb = useMemo(() => albMapTopology(inventory, traffic), [inventory, traffic]) /* ALB 계산 결과를 의존 값이 바뀔 때까지 재사용한다 */
  const links = useMemo(() => architectureLinks(inventory, alb.attachments, databaseLinks, backup), [inventory, alb.attachments, databaseLinks, backup]) /* 연결 목록 계산 결과를 의존 값이 바뀔 때까지 재사용한다 */
  const vpcLinks = useMemo(() => links.filter(({ kind }) => kind !== 'backup'), [links]) /* VPC 연결 목록 계산 결과를 의존 값이 바뀔 때까지 재사용한다 */
  const backupLinks = useMemo(() => links.filter(({ kind }) => kind === 'backup'), [links]) /* 백업 연결 목록 계산 결과를 의존 값이 바뀔 때까지 재사용한다 */
  const zones = useMemo(() => [...zoneSubnets].sort(([left], [right]) => compareAvailabilityZones(left, right)).map(([zone, subnets]) => { /* 영역 목록 계산 결과를 의존 값이 바뀔 때까지 재사용한다 */
    const nodes = subnets.flatMap(({ id }) => subnetNodes.get(id) ?? []) /* 노드 목록 값을 결정할 조건을 비교한다 */
    return { zone, subnets, compact: nodes.length > 0 && nodes.every(isMonitoringWitness) } /* 인프라 구성도 처리 결과를 호출부에 반환한다 */
  }), [zoneSubnets, subnetNodes]) /* ArchitectureMap의 처리 단계를 마친다 */
  const compactCount = zones.filter(({ compact }) => compact).length /* compactCount 조건에 맞는 항목만 남긴다 */
  const zoneColumns = zones.map(({ compact }) => compact ? 'minmax(var(--flow-witness-width), .63fr)' : 'minmax(var(--flow-zone-width), 1fr)').join(' ') /* 각 항목을 변환해 영역 열 목록을 만든다 */
  const canvasWidth = `calc(${zones.length - compactCount} * var(--flow-zone-width) + ${compactCount} * var(--flow-witness-width) + ${Math.max(0, zones.length - 1)} * var(--flow-zone-gap) + 2 * var(--flow-rail))` /* 항목 수를 읽어 canvasWidth 계산에 쓴다 */
  const extraZoneWidth = zones.length > 3 ? `calc(100% + ${zones.length - 3} * (var(--flow-zone-width) + var(--flow-zone-gap)))` : '100%' /* extraZoneWidth 값을 결정할 조건을 비교한다 */
  const edgesCount = traffic?.edges.length ?? 0 /* 인프라 구성도의 edgesCount을 정한다 */
  const gatewayCount = edgesCount + sharedNats.length /* 항목 수를 읽어 gatewayCount 계산에 쓴다 */
  const gatewayWidth = `calc(${gatewayCount} * var(--flow-gateway-width) + ${Math.max(0, gatewayCount - 1)} * var(--flow-gateway-gap) + 2 * var(--flow-rail))` /* gatewayWidth을 현재 값에 맞춰 구성한다 */
  const multipleAlbs = edgesCount > 1 /* multipleAlbs 값을 결정할 조건을 비교한다 */
  const { vpc } = inventory ?? {} /* 인프라 구성도의 VPC를 정한다 */
  const selectedZone = selection?.kind === 'zone' ? selection.id /* 선택한 영역 값을 결정할 조건을 비교한다 */
    : selection?.kind === 'node' ? nodeById.get(selection.id)?.availability_zone /* 인프라 구성도 조건이 거짓일 때 사용할 값을 정한다 */
    : selection?.kind === 'subnet' ? subnetById.get(selection.id)?.availability_zone /* 인프라 구성도 조건이 거짓일 때 사용할 값을 정한다 */
    : undefined /* 인프라 구성도 조건이 거짓일 때 사용할 값을 정한다 */

  useLayoutEffect(() => { /* 인프라 구성도 상태와 외부 동작을 동기화한다 */
    const region = scrollport.current /* 인프라 구성도의 리전을 정한다 */
    if (!region || !selection) return /* 리전 조건이 성립하지 않는 경우를 처리한다 */
    const selected = document.getElementById(`topology-${selection.kind}:${selection.id}`) /* getElementById 호출 결과를 선택한 값으로 사용한다 */
    if (!selected || !region.contains(selected)) return /* 선택한 조건이 성립하지 않는 경우를 처리한다 */
    const observer = new ResizeObserver(() => { /* observer 값을 결정할 조건을 비교한다 */
      const viewport = region.getBoundingClientRect() /* getBoundingClientRect 호출 결과를 viewport 값으로 사용한다 */
      const anchor = selected.getBoundingClientRect() /* getBoundingClientRect 호출 결과를 anchor 값으로 사용한다 */
      if (anchor.left < viewport.left + 4) region.scrollLeft -= viewport.left + 4 - anchor.left /* anchor.left 조건에 따라 인프라 구성도 처리를 나눈다 */
      else if (anchor.right > viewport.right - 4) region.scrollLeft += anchor.right - viewport.right + 4 /* anchor.right 조건에 따라 인프라 구성도 처리를 나눈다 */
    }) /* ArchitectureMap의 처리 범위를 닫는다 */
    observer.observe(region) /* 인프라 구성도에서 observe를 호출한다 */
    return () => observer.disconnect() /* 인프라 구성도 의존 값이 바뀌거나 화면을 떠날 때 정리한다 */
  }, [selection]) /* 인프라 구성도에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  function binding(kind: ResourceSelection['kind'], id: string) { /* 유형, ID를 받아 인프라 구성도의 binding 작업을 처리한다 */
    return { type: 'button' as const, 'aria-controls': 'resource-inspector', 'aria-pressed': selection?.kind === kind && selection.id === id, /* 인프라 구성도의 조건 충족 여부를 반환한다 */
      onClick: () => onSelect({ kind, id }) } /* 인프라 구성도에서 클릭할 때 처리할 작업을 연결한다 */
  } /* binding의 처리 범위를 닫는다 */

  function renderNodes(items: AwsInstance[], localNodes = false) { /* 인프라 구성도에서 노드 목록을 표시한다 */
    const compute = localNodes ? 'VMware' : 'EC2' /* 조건에 맞춰 compute를 선택한다 */
    return webNodesFirst(items, serviceNamesByNode).map((node) => { /* webNodesFirst 호출 결과를 반환한다 */
      const workloads = isMonitoringWitness(node) ? [] : serviceNamesByNode.get(node.id) ?? [] /* 조건에 맞춰 워크로드 목록을 선택한다 */
      const selected = selection?.kind === 'node' && selection.id === node.id /* 선택한 값을 결정할 조건을 비교한다 */
      return <TopologyNodeCard key={node.id} id={node.id} name={node.name ?? node.id} compute={compute} workloads={workloads} /* 인프라 구성도에서 TopologyNodeCard를 렌더링한다 */
        statuses={nodeStatus(node)} requests={localNodes ? undefined : nodeRequests?.(node)} privateIp={!localNodes && workloads.includes('NGINX') ? node.private_ip : undefined} /* statuses을 하위 컴포넌트에 전달한다 */
        albTarget={!localNodes && alb.targetNodeIds.has(node.id)} selected={selected} /* ALB 대상을 하위 컴포넌트에 전달한다 */
        onSelect={() => onSelect(selected ? undefined : { kind: 'node', id: node.id })} /> /* onSelect을 하위 컴포넌트에 전달한다 */
    }) /* renderNodes의 처리 범위를 닫는다 */
  } /* renderNodes의 처리 범위를 닫는다 */

  function renderSubnet(subnet: AwsSubnet) { /* 인프라 구성도에서 서브넷을 표시한다 */
    const ExposureIcon = exposureIcon[subnet.exposure] ?? Layers /* 인프라 구성도의 ExposureIcon을 정한다 */
    const nats = subnetGateways.get(subnet.id) ?? [] /* get 호출 결과를 nats 값으로 사용한다 */
    const natRoutes = sharedNats.filter(({ id }) => activeRoute(subnet, id)) /* natRoutes 조건에 맞는 항목만 남긴다 */
    const edges = alb.attachments.get(subnet.id) ?? [] /* get 호출 결과를 edges 값으로 사용한다 */
    return <div key={subnet.id} className="flow-subnet" data-exposure={subnet.exposure}>{/* 인프라 구성도 영역을 배치한다 */}
      <button className="flow-resource-button flow-subnet-button" id={'topology-subnet:' + subnet.id} {...binding('subnet', subnet.id)} /* 인프라 구성도 작업 버튼을 화면에 배치한다 */
        aria-label={exposure[subnet.exposure] + ' · ' + (subnet.name ?? subnet.id)}>{/* 인프라 구성도에서 보조 기기가 읽을 이름을 지정한다 */}
        <span className="flow-subnet-exposure"><ExposureIcon size={14} aria-hidden="true" />{exposure[subnet.exposure]}</span>{/* 인프라 구성도의 장식 요소를 화면 읽기 순서에서 뺀다 */}
        <ResourceMark status={inventoryStatus(subnet.state)} />{/* 인프라 구성도에서 ResourceMark을 렌더링한다 */}
      </button>{/* 인프라 구성도 버튼을 닫는다 */}
      {(nats.length > 0 || edges.length > 0) && <div className="flow-public-resources">{/* 표시 조건에 맞는 인프라 구성도 내용만 렌더링한다 */}
        {edges.map((edge) => <button key={edge.arn} id={albAttachmentId(edge.arn, subnet.id)} className="flow-alb-attachment" {...binding('alb', edge.arn)} title={edge.name}>{/* edges을 순서대로 화면에 표시한다 */}
          <Network size={14} aria-hidden="true" />{multipleAlbs ? edge.name : 'ALB 연결'}{/* 인프라 구성도의 장식 요소를 화면 읽기 순서에서 뺀다 */}
        </button>)}{/* 인프라 구성도 버튼을 닫는다 */}
        {nats.map((gateway) => <button key={gateway.id} className="flow-resource-button flow-nat-button" id={'topology-nat:' + gateway.id} /* nats을 순서대로 화면에 표시한다 */
          {...binding('nat', gateway.id)}><Route size={15} aria-hidden="true" /><strong>NAT 게이트웨이</strong><ResourceMark status={inventoryStatus(gateway.state)} /></button>)}{/* ‘게이트웨이’ 문구를 인프라 구성도에 포함한다 */}
      </div>}{/* 인프라 구성도 영역을 닫는다 */}
      {natRoutes.length > 0 && <div className="flow-public-resources flow-nat-routes">{/* 표시 조건에 맞는 인프라 구성도 내용만 렌더링한다 */}
        {natRoutes.map((gateway) => <button key={gateway.id} id={natRouteId(gateway.id, subnet.id)} className="flow-resource-button flow-nat-route" /* natRoutes을 순서대로 화면에 표시한다 */
          {...binding('nat', gateway.id)}><Route size={14} aria-hidden="true" />{gateway.availability_mode === 'regional' ? '리전 NAT 경로' : '공용 NAT 경로'}</button>)}{/* 표시 조건에 맞는 인프라 구성도 내용만 렌더링한다 */}
      </div>}{/* 인프라 구성도 영역을 닫는다 */}
      <div className="flow-nodes">{renderNodes(subnetNodes.get(subnet.id) ?? [])}</div>{/* 인프라 구성도 영역을 배치한다 */}
    </div> /* 인프라 구성도 영역을 닫는다 */
  } /* renderSubnet의 처리 범위를 닫는다 */

  const title = inventory ? 'AWS 구성도' : 'VMware 상태' /* 조건에 맞춰 제목을 선택한다 */
  return <section className="card panel flow-topology" aria-label={title}>{/* 인프라 구성도 구역을 배치한다 */}
    <header className="panel-heading console-topology-heading"><h2>{title}</h2>{/* 인프라 구성도 머리글을 배치한다 */}
      {controls && <div>{controls}</div>}{/* 표시 조건에 맞는 인프라 구성도 내용만 렌더링한다 */}
    </header>{/* 인프라 구성도 머리글을 닫는다 */}
    {links.length > 0 && <ul className="flow-map-key" aria-label="구성도 연결선">{/* 표시 조건에 맞는 인프라 구성도 내용만 렌더링한다 */}
      {links.some(({ kind }) => kind === 'alb') && <li><i data-kind="alb" />ALB 서브넷 연결</li>}{/* 표시 조건에 맞는 인프라 구성도 내용만 렌더링한다 */}
      {links.some(({ kind }) => kind === 'nat' || kind === 'shared-nat') && <li><i data-kind="nat" />NAT 송신 경로</li>}{/* 표시 조건에 맞는 인프라 구성도 내용만 렌더링한다 */}
      {links.some(({ kind }) => kind === 'database') && <li><i data-kind="database" />FastAPI ↔ PostgreSQL</li>}{/* 표시 조건에 맞는 인프라 구성도 내용만 렌더링한다 */}
      {links.some(({ kind }) => kind === 'backup') && <li><i data-kind="backup" />DB 백업 기록</li>}{/* 표시 조건에 맞는 인프라 구성도 내용만 렌더링한다 */}
    </ul>}{/* 인프라 구성도 목록을 닫는다 */}
    <div className="flow-map">{/* 인프라 구성도 영역을 배치한다 */}
      {vpc && <section className="flow-vpc-boundary" aria-label={'VPC ' + (vpc.name ?? vpc.id)}>{/* 표시 조건에 맞는 인프라 구성도 내용만 렌더링한다 */}
        <div className="flow-vpc-heading"><button className="flow-map-vpc-button" id={'topology-vpc:' + vpc.id} {...binding('vpc', vpc.id)}>{/* 인프라 구성도 영역을 배치한다 */}
          <Cloud size={16} aria-hidden="true" /><strong>VPC</strong>{/* 인프라 구성도의 장식 요소를 화면 읽기 순서에서 뺀다 */}
          <span>{vpc.name ?? vpc.id}</span><code>{vpc.cidrs.join(' · ')}</code><ResourceMark status={inventoryStatus(vpc.state)} />{/* vpc.name를 문구에 표시한다 */}
        </button></div>{/* 인프라 구성도 버튼을 닫는다 */}
        <div ref={scrollport} className="flow-vpc-scroll" tabIndex={0} role="region" aria-label="VPC 가용 영역 구성도">{/* 인프라 구성도 영역을 배치한다 */}
          <div className="flow-vpc-canvas" style={{ minInlineSize: `max(${extraZoneWidth}, ${canvasWidth}, ${gatewayWidth})` }}>{/* 인프라 구성도 영역을 배치한다 */}
            {gatewayCount > 0 && <div className="console-edge-row">{/* 표시 조건에 맞는 인프라 구성도 내용만 렌더링한다 */}
              {traffic?.edges.map((item) => <button key={item.arn} id={'topology-alb:' + item.arn} className="flow-alb" {...binding('alb', item.arn)} /* 표시 조건에 맞는 인프라 구성도 내용만 렌더링한다 */
                aria-label={'ALB · ' + item.name}><Network size={21} aria-hidden="true" /><span><strong>ALB</strong><small>{item.name}</small></span>{/* 인프라 구성도에서 보조 기기가 읽을 이름을 지정한다 */}
                {item.state && <ResourceMark status={inventoryStatus(item.state)} />}</button>)}{/* 표시 조건에 맞는 인프라 구성도 내용만 렌더링한다 */}
              {sharedNats.map((gateway) => <button key={gateway.id} id={'topology-nat:' + gateway.id} className="flow-alb flow-shared-nat" {...binding('nat', gateway.id)}>{/* sharedNats을 순서대로 화면에 표시한다 */}
                <Route size={20} aria-hidden="true" /><span><strong>{gateway.availability_mode === 'regional' ? '리전 NAT' : 'VPC 공용 NAT'}</strong>{/* 인프라 구성도의 장식 요소를 화면 읽기 순서에서 뺀다 */}
                  <small>{gateway.name ?? gateway.id}</small></span><ResourceMark status={inventoryStatus(gateway.state)} /></button>)}{/* gateway.name를 보조 설명에 표시한다 */}
            </div>}{/* 인프라 구성도 영역을 닫는다 */}
            {zones.length > 0 ? <div className="flow-zones" style={{ gridTemplateColumns: zoneColumns }}>{/* 표시 조건에 맞는 인프라 구성도 내용만 렌더링한다 */}
              {zones.map(({ zone, subnets, compact }) => ( /* 영역 목록을 순서대로 화면에 표시한다 */
                <section key={zone} className="flow-zone" data-compact={compact || undefined} data-selected={zone === selectedZone || undefined} aria-label={'가용 영역 ' + zone}>{/* 인프라 구성도 구역을 배치한다 */}
                  <h3><button className="flow-resource-button" id={'topology-az:' + zone} {...binding('zone', zone)}>{/* 인프라 구성도 항목 제목을 배치한다 */}
                    <Layers size={16} aria-hidden="true" /><strong>{'AZ ' + zone.slice(-1).toUpperCase()}</strong><code>{zone}</code>{/* 인프라 구성도의 장식 요소를 화면 읽기 순서에서 뺀다 */}
                  </button></h3>{/* 인프라 구성도 버튼을 닫는다 */}
                  {subnets.map(renderSubnet)}{/* subnets을 순서대로 화면에 표시한다 */}
                </section> /* 인프라 구성도 구역을 닫는다 */
              ))}{/* ArchitectureMap의 처리 범위를 닫는다 */}
            </div> : <div className="console-map-note"><ResourceMark status={{ label: '서브넷 확인 대기', tone: 'muted' }} /></div>}{/* 인프라 구성도 영역을 닫는다 */}
            {vpcLinks.length > 0 && <TopologyConnections links={vpcLinks} selectedAlb={selection?.kind === 'alb' ? 'topology-alb:' + selection.id : undefined} />}{/* 표시 조건에 맞는 인프라 구성도 내용만 렌더링한다 */}
          </div>{/* 인프라 구성도 영역을 닫는다 */}
        </div>{/* 인프라 구성도 영역을 닫는다 */}
        {inventory?.gateway_status?.nat_gateways === 'unavailable' && /* 표시 조건에 맞는 인프라 구성도 내용만 렌더링한다 */
          <div className="console-map-note console-map-warning"><ResourceMark status={{ label: 'NAT 정보 조회 실패', tone: 'bad' }} /></div>}{/* 인프라 구성도 영역을 배치한다 */}
        {ungrouped.length > 0 && <section className="flow-local" aria-label="서브넷 미확인"><h3>서브넷 정보 확인 대기</h3><div className="flow-nodes">{renderNodes(ungrouped)}</div></section>}{/* 표시 조건에 맞는 인프라 구성도 내용만 렌더링한다 */}
      </section>}{/* 인프라 구성도 구역을 닫는다 */}
      {local.length > 0 && <section className="flow-local" aria-label="VMware"><h3><Server size={16} aria-hidden="true" />VMware</h3><div className="flow-local-nodes">{renderNodes(local, true)}</div></section>}{/* 표시 조건에 맞는 인프라 구성도 내용만 렌더링한다 */}
      {backup?.destination && <div className="console-backup-row">{/* 표시 조건에 맞는 인프라 구성도 내용만 렌더링한다 */}
        <button className="flow-alb flow-s3" id={'topology-s3:' + backup.destination.bucket_name} {...binding('s3', backup.destination.bucket_name)}>{/* 인프라 구성도 작업 버튼을 화면에 배치한다 */}
          <HardDrive size={19} aria-hidden="true" /><span><strong>S3 DB 백업 <small>VPC 외부</small></strong><small>{backup.destination.bucket_name}</small></span>{/* 인프라 구성도의 장식 요소를 화면 읽기 순서에서 뺀다 */}
          <ResourceMark status={backupStatus[backup.status]} />{/* 인프라 구성도에서 ResourceMark을 렌더링한다 */}
        </button>{/* 인프라 구성도 버튼을 닫는다 */}
      </div>}{/* 인프라 구성도 영역을 닫는다 */}
      {backupLinks.length > 0 && <TopologyConnections links={backupLinks} selectedAlb={selection?.kind === 'alb' ? 'topology-alb:' + selection.id : undefined} />}{/* 표시 조건에 맞는 인프라 구성도 내용만 렌더링한다 */}
    </div>{/* 인프라 구성도 영역을 닫는다 */}
  </section> /* 인프라 구성도 구역을 닫는다 */
} /* ArchitectureMap의 처리 범위를 닫는다 */

function AlbRouteMappings({ arn, inventory, traffic, onSelect }: { /* 인프라 구성도의 AlbRouteMappings을 화면에 구성한다 */
  arn: string; inventory?: AwsInventory; traffic?: TrafficSnapshot; onSelect: (value: ResourceSelection) => void /* ARN 항목에 대응하는 값을 지정한다 */
}) { /* AlbRouteMappings의 처리 단계를 마친다 */
  const { zones } = albMapTopology(inventory, traffic) /* albMapTopology 호출 결과를 영역 목록 값으로 사용한다 */
  const registrations = [...zones].flatMap(([zone, edges]) => /* 인프라 구성도의 registrations을 정한다 */
    edges.filter(({ edge }) => edge.arn === arn).map(({ targets }) => ({ zone, targets }))) /* 인프라 구성도에서 filter을 호출한다 */
    .sort((a, b) => a.zone.localeCompare(b.zone)) /* 인프라 구성도에서 sort을 호출한다 */
  return <section className="console-alb-route-mappings" aria-labelledby="alb-route-mappings-title">{/* 인프라 구성도 구역을 배치한다 */}
    <h4 id="alb-route-mappings-title">경로별 대상 EC2</h4>{/* ‘경로별 대상 EC2’ 세부 제목을 표시한다 */}
    {registrations.length === 0 && <p className="subtle">확인된 대상 EC2 없음</p>}{/* 표시 조건에 맞는 인프라 구성도 내용만 렌더링한다 */}
    {registrations.map(({ zone, targets }) => /* registrations을 순서대로 화면에 표시한다 */
      <div className="console-alb-route-zone" role="group" key={zone} aria-label={'가용 영역 ' + zone}>{/* 인프라 구성도 영역을 배치한다 */}
        <h5><strong>{'AZ ' + zone.slice(-1).toUpperCase()}</strong><code>{zone}</code></h5>{/* 인프라 구성도 h5를 배치한다 */}
        {targets.length > 0 ? <ul className="console-alb-targets">{/* 표시 조건에 맞는 인프라 구성도 내용만 렌더링한다 */}
          {targets.map(({ node, checks, groupNames, routes }) => { /* 대상 목록을 순서대로 화면에 표시한다 */
            const states = checks.map(albStatus) /* 각 항목을 변환해 states을 만든다 */
            const status = states.find(({ tone }) => tone === 'bad') ?? states.find(({ tone }) => tone === 'blue') /* 상태 조건을 만족하는 항목을 찾는다 */
              ?? states.find(({ tone }) => tone === 'muted') ?? states[0] /* 인프라 구성도 조건이 참일 때 사용할 값을 정한다 */
            return <li key={node.id}>{/* 인프라 구성도 목록 항목을 배치한다 */}
              <button type="button" className="console-alb-target" data-node-id={node.id} /* 인프라 구성도 작업 버튼을 화면에 배치한다 */
                title={[node.id, ...groupNames].join(' · ')} onClick={(event) => { /* 제목을 하위 컴포넌트에 전달한다 */
                  event.currentTarget.closest<HTMLElement>('.console-inspector')?.focus({ preventScroll: true }) /* 이벤트를 AlbRouteMappings 처리에 사용한다 */
                  onSelect({ kind: 'node', id: node.id }) /* 인프라 구성도에서 onSelect을 호출한다 */
                }}>{/* AlbRouteMappings의 처리 범위를 닫는다 */}
                <span>{[...(routes.size ? routes : groupNames)].join(' · ')}</span><ArrowRight size={13} aria-hidden="true" />{/* 인프라 구성도의 장식 요소를 화면 읽기 순서에서 뺀다 */}
                <strong>{node.name ?? node.id}</strong><ResourceMark status={status} />{/* node.name를 강조 문구에 표시한다 */}
              </button>{/* 인프라 구성도 버튼을 닫는다 */}
            </li> /* 인프라 구성도 목록 항목을 닫는다 */
          })}{/* AlbRouteMappings의 처리 범위를 닫는다 */}
        </ul> : <small>확인된 대상 EC2 없음</small>}{/* 인프라 구성도 목록을 닫는다 */}
      </div>)}{/* 인프라 구성도 영역을 닫는다 */}
  </section> /* 인프라 구성도 구역을 닫는다 */
} /* AlbRouteMappings의 처리 범위를 닫는다 */

export function NetworkInspector({ selection, inventory, traffic, backup, onSelect }: { /* 인프라 구성도의 NetworkInspector을 화면에 구성한다 */
  selection: ResourceSelection; inventory?: AwsInventory; traffic?: TrafficSnapshot; backup?: DatabaseBackup; onSelect: (value: ResourceSelection) => void /* 선택 정보 항목에 대응하는 값을 지정한다 */
}) { /* NetworkInspector의 처리 단계를 마친다 */
  const subnet = inventory?.subnets.find(({ id }) => id === selection.id) /* 서브넷 조건을 만족하는 항목을 찾는다 */
  const nat = inventory?.nat_gateways?.find(({ id }) => id === selection.id) /* nat 조건을 만족하는 항목을 찾는다 */
  const alb = traffic?.edges.find(({ arn }) => arn === selection.id) /* ALB 조건을 만족하는 항목을 찾는다 */
  const vpc = inventory?.vpc /* 인프라 구성도의 VPC를 정한다 */
  const showRoute = (route: AwsRoute) => route.destination + ' → ' + (route.target_id ?? route.target_type ?? '확인 대기') /* 인프라 구성도에서 사용할 showRoute 함수를 정의한다 */
  const common = [['VPC', vpc?.name ?? vpc?.id], ['리전', inventory?.region]] /* 인프라 구성도의 common을 정한다 */
  const observed = backup?.latest_backup /* 인프라 구성도의 관측을 정한다 */
  const schedule = backup?.schedule /* 인프라 구성도의 일정을 정한다 */
  const backupSource = inventory?.instances.find(({ id }) => id === observed?.source_instance_id) /* 백업 원본 조건을 만족하는 항목을 찾는다 */
  const backupPrefix = backup?.destination && `s3://${backup.destination.bucket_name}/backups/` /* 백업 접두사 값을 결정할 조건을 비교한다 */
  const data = selection.kind === 'subnet' ? { title: subnet?.name ?? subnet?.id ?? '서브넷', type: subnet && exposure[subnet.exposure], /* 데이터 값을 결정할 조건을 비교한다 */
    facts: [['ID', subnet?.id], ['가용 영역', subnet?.availability_zone], ['CIDR', subnet?.cidrs.join(' · ')], ['라우팅 테이블', subnet?.route_table_id], /* 확인 정보 항목에 대응하는 값을 지정한다 */
      ['기본 경로', subnet?.default_routes?.length === 0 ? '기본 경로 없음' : subnet?.default_routes?.map(showRoute).join('\n')], ['공인 IPv4 자동 할당', subnet?.map_public_ip_on_launch == null ? undefined : subnet.map_public_ip_on_launch ? '사용' : '사용 안 함'], ...common] } /* 인프라 구성도 값과 기대값을 비교한다 */
    : selection.kind === 'nat' ? { title: 'NAT 게이트웨이', type: nat?.name, facts: [['ID', nat?.id], /* 인프라 구성도 조건이 거짓일 때 사용할 값을 정한다 */
      ...(nat?.subnet_id ? [['서브넷 ID', nat.subnet_id]] : [['범위', nat?.availability_mode === 'regional' ? '리전' : 'VPC 공용']]), /* 인프라 구성도에서 를 호출한다 */
      ['연결 유형', connectivityLabel(nat?.connectivity_type)], ...common] } /* ‘연결 유형’ 문구를 인프라 구성도에 포함한다 */
    : selection.kind === 'alb' ? { title: 'ALB', type: alb?.name, facts: [['분산 방식', alb ? routingLabel(alb.groups) : undefined], ['ARN', alb?.arn], ['공개 범위', exposureLabel(alb?.scheme)], /* 인프라 구성도 조건이 거짓일 때 사용할 값을 정한다 */
      ['리스너', alb?.listeners.map(({ protocol, port }) => protocol + ' ' + port).join(' · ')], /* 인프라 구성도에서 사용할 콜백의 입력과 동작을 지정한다 */
      ['대상 그룹', alb?.groups.map(({ name }) => name).join('\n')], ...common] } /* 인프라 구성도에서 사용할 콜백의 입력과 동작을 지정한다 */
    : selection.kind === 'zone' ? { title: 'AZ ' + selection.id.slice(-1).toUpperCase(), type: selection.id, /* 인프라 구성도 조건이 거짓일 때 사용할 값을 정한다 */
      facts: [['서브넷', String(inventory?.subnets.filter(({ availability_zone }) => availability_zone === selection.id).length ?? 0) + '개'], ...common] } /* 확인 정보 값에 표시할 문구를 연결한다 */
    : selection.kind === 's3' ? { title: 'S3 DB 백업', type: backup?.destination?.bucket_name, facts: [ /* 인프라 구성도 조건이 거짓일 때 사용할 값을 정한다 */
      ['백업 주기', backupScheduleLabel(schedule, backup?.configured_on_calendar)], /* ‘백업 주기’ 문구를 인프라 구성도에 포함한다 */
      ...(schedule?.next_run_at && schedule.enabled && schedule.status === 'active' ? [['다음 백업', formatDateTime(Date.parse(schedule.next_run_at)) + ' KST']] : []), /* 인프라 구성도에서 를 호출한다 */
      ...(schedule ? [['주기 확인 시각', formatDateTime(Date.parse(schedule.observed_at)) + ' KST']] : []), /* 인프라 구성도에서 를 호출한다 */
      ['백업을 만든 EC2', backupSource?.name ?? observed?.source_instance_id], ['가용 영역', backupSource?.availability_zone], /* ‘백업을 만든’ 문구를 인프라 구성도에 포함한다 */
      ['최근 백업', observed?.created_at && formatDateTime(Date.parse(observed.created_at)) + ' KST'], /* ‘최근 백업’ 문구를 인프라 구성도에 포함한다 */
      ['백업 경로', backupPrefix], /* ‘백업 경로’ 문구를 인프라 구성도에 포함한다 */
      ...(backupPrefix && observed ? [['최근 덤프', `${backupPrefix}${observed.backup_id}/data.dump`]] : []), /* 인프라 구성도에서 를 호출한다 */
      ['최근 확인', observed && formatDateTime(Date.parse(observed.observed_at)) + ' KST'], ...common, /* ‘최근 확인’ 문구를 인프라 구성도에 포함한다 */
    ] } /* NetworkInspector의 처리 범위를 닫는다 */
    : { title: 'VPC', type: vpc?.name, facts: [['ID', vpc?.id], ['CIDR', vpc?.cidrs.join(' · ')], ['리전', inventory?.region]] } /* 인프라 구성도 조건이 거짓일 때 사용할 값을 정한다 */
  return <div className="console-inspector-body">{/* 인프라 구성도 영역을 배치한다 */}
    <h3>{data.title}</h3>{data.type && <p className="subtle">{data.type}</p>}{/* 인프라 구성도 항목 제목을 배치한다 */}
    {selection.kind === 'alb' && <AlbRouteMappings arn={selection.id} inventory={inventory} traffic={traffic} onSelect={onSelect} />}{/* 표시 조건에 맞는 인프라 구성도 내용만 렌더링한다 */}
    <dl className="console-resource-facts">{data.facts.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value ?? '확인 대기'}</dd></div>)}</dl>{/* 인프라 구성도 설명 목록을 배치한다 */}
  </div> /* 인프라 구성도 영역을 닫는다 */
} /* NetworkInspector의 처리 범위를 닫는다 */
