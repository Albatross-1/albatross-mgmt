import type { AwsInstance, AwsInventory } from '../../observations/awsInventory' /* awsInventory에서 타입 정보만 가져온다 */
import type { AlbEdge, AlbTarget, TrafficSnapshot } from '../../observations/trafficData' /* trafficData에서 타입 정보만 가져온다 */

export type AlbMapTarget = { /* ALB 구성도에서 사용할 AlbMapTarget 타입을 정의한다 */
  node: AwsInstance /* 노드 항목에 대응하는 값을 지정한다 */
  checks: AlbTarget[] /* 검사 목록 항목에 대응하는 값을 지정한다 */
  groupNames: Set<string> /* 그룹 이름 목록 항목에 대응하는 값을 지정한다 */
  routes: Set<string> /* 경로 목록 항목에 대응하는 값을 지정한다 */
} /* AlbMapTarget의 처리 범위를 닫는다 */

type ZoneAlb = { edge: AlbEdge; targets: AlbMapTarget[] } /* ALB 구성도에서 사용할 ZoneAlb 타입을 정의한다 */

export function albMapTopology(inventory?: AwsInventory, traffic?: TrafficSnapshot) { /* 인벤토리, traffic를 받아 ALB 구성도의 albMapTopology 작업을 처리한다 */
  const attachments = new Map<string, AlbEdge[]>() /* attachments 항목을 키별로 관리한다 */
  const zones = new Map<string, ZoneAlb[]>() /* 영역 목록 항목을 키별로 관리한다 */
  const targetNodeIds = new Set<string>() /* 대상 노드 ID 목록 항목의 중복을 없앤다 */
  if (!inventory?.vpc || traffic?.vpc_id !== inventory.vpc.id) return { attachments, zones, targetNodeIds } /* 인벤토리 조건에 해당하면 여기서 결과를 반환한다 */

  const subnets = new Map(inventory.subnets.map((subnet) => [subnet.id, subnet])) /* subnets 항목을 키별로 관리한다 */
  const nodes = new Map(inventory.instances.map((node) => [node.id, node])) /* 노드 목록 항목을 키별로 관리한다 */
  const health = new Map(traffic.health.map(({ group_arn, targets }) => [group_arn, targets])) /* 상태 검사 항목을 키별로 관리한다 */
  for (const edge of traffic.edges) { /* ALB 구성도에서 외부 진입점을 하나씩 처리한다 */
    const edgeZones = new Map<string, Map<string, AlbMapTarget>>() /* 외부 진입점 영역 목록 항목을 키별로 관리한다 */
    for (const subnetId of new Set(edge.subnet_ids)) { /* ALB 구성도에서 서브넷 ID를 하나씩 처리한다 */
      const subnet = subnets.get(subnetId) /* get 호출 결과를 서브넷 값으로 사용한다 */
      if (!subnet) continue /* 서브넷 조건이 성립하지 않는 경우를 처리한다 */
      attachments.set(subnetId, [...(attachments.get(subnetId) ?? []), edge]) /* attachments을 저장한다 */
      edgeZones.set(subnet.availability_zone, new Map()) /* 외부 진입점 영역 목록을 저장한다 */
    } /* albMapTopology의 처리 범위를 닫는다 */

    const routes = edge.listeners.flatMap((listener) => listener.routes) /* 경로 목록 값을 결정할 조건을 비교한다 */
    for (const group of edge.groups) { /* ALB 구성도에서 그룹을 하나씩 처리한다 */
      const labels = routes.filter((rule) => rule.forward.some(({ group_arn }) => group_arn === group.arn)) /* 라벨 목록 조건에 맞는 항목만 남긴다 */
        .map((rule) => rule.default ? '기본 경로' : [...rule.hosts, ...rule.paths, ...rule.other_conditions].join(' · ')) /* ALB 구성도에서 map을 호출한다 */
      const routeNames = [...new Set(labels.filter(Boolean))] /* 경로 이름 목록 항목의 중복을 없앤다 */
      for (const target of health.get(group.arn) ?? []) { /* ALB 구성도에서 대상을 하나씩 처리한다 */
        const node = target.node_id ? nodes.get(target.node_id) : undefined /* 조건에 맞춰 노드를 선택한다 */
        if (!node) continue /* 노드 조건이 성립하지 않는 경우를 처리한다 */
        targetNodeIds.add(node.id) /* 대상 노드 ID 목록에 항목을 추가한다 */
        const zone = node.availability_zone ?? subnets.get(node.subnet_id ?? '')?.availability_zone /* ALB 구성도의 영역을 정한다 */
        if (!zone) continue /* 영역 조건이 성립하지 않는 경우를 처리한다 */
        const targets = edgeZones.get(zone) ?? new Map<string, AlbMapTarget>() /* 대상 목록 항목을 키별로 관리한다 */
        const entry = targets.get(node.id) ?? { node, checks: [], groupNames: new Set<string>(), routes: new Set<string>() } /* 항목 항목의 중복을 없앤다 */
        entry.checks.push(target) /* entry.checks에 항목을 추가한다 */
        entry.groupNames.add(group.name) /* entry.groupNames에 항목을 추가한다 */
        for (const route of routeNames) entry.routes.add(route) /* ALB 구성도에서 경로를 하나씩 처리한다 */
        targets.set(node.id, entry) /* 대상 목록을 저장한다 */
        edgeZones.set(zone, targets) /* 외부 진입점 영역 목록을 저장한다 */
      } /* albMapTopology의 처리 범위를 닫는다 */
    } /* albMapTopology의 처리 범위를 닫는다 */

    for (const [zone, registrations] of edgeZones) { /* ALB 구성도에서 [zone, registrations]를 하나씩 처리한다 */
      const targets = [...registrations.values()].sort((a, b) => Number(b.routes.has('기본 경로')) - Number(a.routes.has('기본 경로'))) /* 대상 목록을 지정한 순서로 정렬한다 */
      zones.set(zone, [...(zones.get(zone) ?? []), { edge, targets }]) /* 영역 목록을 저장한다 */
    } /* albMapTopology의 처리 범위를 닫는다 */
  } /* albMapTopology의 처리 범위를 닫는다 */
  return { attachments, zones, targetNodeIds } /* ALB 구성도 처리 결과를 호출부에 반환한다 */
} /* albMapTopology의 처리 범위를 닫는다 */
