import type { AwsInstance } from './awsInventory'
import type { ServiceObservation } from './serviceHealth'

const knownNames = new Map([['nginx', 'NGINX'], ['fastapi', 'FastAPI'], ['postgresql', 'PostgreSQL']])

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
