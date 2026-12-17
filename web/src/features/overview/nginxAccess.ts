import type { ExpectedTopology } from '../terraform/terraformProgressState'
import type { TrafficSnapshot } from '../../observations/trafficData'

// Only open an HTTPS origin. The address is never a URL supplied by the browser.
function httpsOrigin(value: unknown) {
  if (typeof value !== 'string' || value.length > 266 ||
    !/^https:\/\/(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}(?::443)?\/?$/i.test(value)) return
  try {
    const { hostname, origin } = new URL(value)
    if (hostname.length <= 253 && !/\.(localhost|local|internal|lab|invalid)$/.test(hostname)) return origin
  } catch {
    // Invalid IDN labels must not interrupt detail rendering.
    return
  }
}

export function nginxAccess(stackId: string | undefined, vpcId: string, nodeId: string,
  topology?: ExpectedTopology, traffic?: TrafficSnapshot) {
  if (!traffic || traffic.vpc_id !== vpcId || (traffic.stack_id ?? undefined) !== stackId) return
  const access = topology?.nginx_access?.[nodeId]
  if (topology && topology.stack_id !== stackId) return
  if (!access && Object.keys(topology?.nginx_access ?? {}).length) return
  if (access) {
    if (topology?.source !== 'terraform-state' || access.vpc_id !== vpcId || !access.edge_arn || !access.group_arn) return
    const edge = traffic.edges.find(({ arn }) => arn === access.edge_arn)
    if (!edge || edge.scheme !== 'internet-facing' || !edge.groups?.some(group => group.arn === access.group_arn)) return
    const route = edge.listeners?.some(listener => listener.protocol === 'HTTPS' && listener.port === 443 &&
      listener.routes?.some(rule => rule.default && rule.forward?.some(target =>
        target.group_arn === access.group_arn && target.weight !== 0)))
    if (route && traffic.health.some(group => group.group_arn === access.group_arn &&
      group.targets?.some(target => target.node_id === nodeId))) return httpsOrigin(access.url)
    return
  }

  // Stacks with a configured probe can supply an observed origin without Terraform outputs.
  const probe = traffic.probes?.find(item => item.path === '/healthz' && item.outcome === 'observed' && item.status_code === 200)
  if (!probe?.edge_arn) return
  const edge = traffic.edges.find(item => item.arn === probe.edge_arn)
  if (!edge || edge.scheme !== 'internet-facing') return
  if (traffic.health.some(group => edge.groups?.some(item => item.arn === group.group_arn) &&
    group.targets?.some(target => target.node_id === nodeId))) return httpsOrigin(traffic.example_origin)
}

export function folderNginxAccess(stackId?: string, topology?: ExpectedTopology) {
  if (!stackId || topology?.source !== 'terraform-state' || topology.stack_id !== stackId || !topology.nginx_access) return []
  return topology.resources.flatMap(resource => {
    const id = resource.aws_id
    if (!resource.enabled || resource.kind !== 'aws_instance' || !id) return []
    const url = httpsOrigin(topology.nginx_access?.[id]?.url)
    return url ? [{ id, url }] : []
  })
}
