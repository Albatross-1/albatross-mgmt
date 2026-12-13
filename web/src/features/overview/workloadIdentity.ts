import type { AwsInstance } from '../../observations/awsInventory'
import type { ServiceObservation } from '../../observations/serviceHealth'

const knownNames = new Map([
  ['nginx', 'NGINX'], ['fastapi', 'FastAPI'], ['postgresql', 'PostgreSQL'],
  ['prometheus', 'Prometheus'], ['grafana', 'Grafana'], ['loki', 'Loki'],
])

export function serviceNames(names: readonly string[]) {
  const unique = new Map<string, string>()
  for (const name of names) {
    const label = name.trim()
    const key = label.toLowerCase()
    if (label && !unique.has(key)) unique.set(key, knownNames.get(key) ?? label)
  }
  return [...unique.values()]
}

export function runningServiceNames(node: Pick<AwsInstance, 'id' | 'state'>, observations: readonly ServiceObservation[] = []) {
  if (node.state !== 'running' && node.state !== 'registered') return []
  return serviceNames(observations.filter(({ node_id, kind, state }) => node_id === node.id && kind === 'service' && state === 'healthy')
    .map(({ name }) => name))
}

// Only used for labels. Eligibility for probes and audits still requires a healthy response.
export function displayServiceNames(node: Pick<AwsInstance, 'id' | 'state' | 'role'>, observations: readonly ServiceObservation[] = []) {
  const running = runningServiceNames(node, observations)
  const expected = node.role === 'web' ? 'nginx' : node.role === 'api' ? 'fastapi' : undefined
  if (!expected || node.state !== 'running') return running
  const down = observations.some(row => row.node_id === node.id && row.kind === 'service'
    && row.state === 'unhealthy' && row.name.trim().toLowerCase() === expected)
  return down ? serviceNames([...running, expected]) : running
}

export function webNodesFirst<T extends Pick<AwsInstance, 'id'>>(nodes: readonly T[], services: ReadonlyMap<string, readonly string[]>) {
  const web = (node: T) => Number(services.get(node.id)?.includes('NGINX') ?? false)
  return [...nodes].sort((first, second) => web(second) - web(first))
}
