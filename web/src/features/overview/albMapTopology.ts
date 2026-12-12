import type { AwsInstance, AwsInventory } from '../../observations/awsInventory'
import type { AlbEdge, AlbTarget, TrafficSnapshot } from '../../observations/trafficData'

export type AlbMapTarget = {
  node: AwsInstance
  checks: AlbTarget[]
  groupNames: Set<string>
  routes: Set<string>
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
    const edgeZones = new Map<string, Map<string, AlbMapTarget>>()
    for (const subnetId of new Set(edge.subnet_ids)) {
      const subnet = subnets.get(subnetId)
      if (!subnet) continue
      attachments.set(subnetId, [...(attachments.get(subnetId) ?? []), edge])
      edgeZones.set(subnet.availability_zone, new Map())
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
        const targets = edgeZones.get(zone) ?? new Map<string, AlbMapTarget>()
        const entry = targets.get(node.id) ?? { node, checks: [], groupNames: new Set<string>(), routes: new Set<string>() }
        entry.checks.push(target)
        entry.groupNames.add(group.name)
        for (const route of routeNames) entry.routes.add(route)
        targets.set(node.id, entry)
        edgeZones.set(zone, targets)
      }
    }

    for (const [zone, registrations] of edgeZones) {
      const targets = [...registrations.values()].sort((a, b) => Number(b.routes.has('기본 경로')) - Number(a.routes.has('기본 경로')))
      zones.set(zone, [...(zones.get(zone) ?? []), { edge, targets }])
    }
  }
  return { attachments, zones, targetNodeIds }
}
