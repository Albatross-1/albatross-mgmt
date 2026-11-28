import type { AwsInstance, AwsInventory } from './awsInventory'
import type { AlbEdge, AlbTarget, TrafficSnapshot } from './trafficData'

export type AlbMapTarget = {
  node: AwsInstance
  target: AlbTarget
  group: AlbEdge['groups'][number]
  routes: string[]
}

type ZoneAlb = { edge: AlbEdge; targets: AlbMapTarget[] }

export function albMapTopology(inventory?: AwsInventory, traffic?: TrafficSnapshot) {
  const attachments = new Map<string, AlbEdge[]>()
  const zones = new Map<string, ZoneAlb[]>()
  const targetNodeIds = new Set<string>()
  if (!inventory?.vpc || traffic?.vpc_id !== inventory.vpc.id) return { attachments, zones, targetNodeIds }

  const subnets = new Map(inventory.subnets.map((subnet) => [subnet.id, subnet]))
  const nodes = new Map(inventory.instances.map((node) => [node.id, node]))
  const health = new Map(traffic.health.map(({ group_arn, targets }) => [group_arn, targets]))
  for (const edge of traffic.edges) {
    const edgeZones = new Map<string, AlbMapTarget[]>()
    for (const subnetId of new Set(edge.subnet_ids)) {
      const subnet = subnets.get(subnetId)
      if (!subnet) continue
      attachments.set(subnetId, [...(attachments.get(subnetId) ?? []), edge])
      edgeZones.set(subnet.availability_zone, [])
    }

    const routes = edge.listeners.flatMap((listener) => listener.routes)
    for (const group of edge.groups) {
      const labels = routes.filter((rule) => rule.forward.some(({ group_arn }) => group_arn === group.arn))
        .map((rule) => rule.default ? '기본 경로' : [...rule.hosts, ...rule.paths, ...rule.other_conditions].join(' · '))
      const routeNames = [...new Set(labels.filter(Boolean))]
      for (const target of health.get(group.arn) ?? []) {
        const node = target.node_id ? nodes.get(target.node_id) : undefined
        if (!node) continue
        targetNodeIds.add(node.id)
        const zone = node.availability_zone ?? subnets.get(node.subnet_id ?? '')?.availability_zone
        if (!zone) continue
        const targets = edgeZones.get(zone) ?? []
        targets.push({ node, target, group, routes: routeNames })
        edgeZones.set(zone, targets)
      }
    }

    for (const [zone, targets] of edgeZones) {
      targets.sort((a, b) => Number(b.routes.includes('기본 경로')) - Number(a.routes.includes('기본 경로')))
      zones.set(zone, [...(zones.get(zone) ?? []), { edge, targets }])
    }
  }
  return { attachments, zones, targetNodeIds }
}
