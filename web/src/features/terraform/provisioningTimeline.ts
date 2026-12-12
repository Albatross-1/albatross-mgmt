import type { AwsInventory } from '../../observations/awsInventory'
import type { ServiceObservation } from '../../observations/serviceHealth'

type ObservedResource = {
  kind: 'vpc' | 'subnet' | 'instance' | 'service'
  id: string
  name: string
  state: string
  detail?: string | null
}

export type ProvisioningEvent = ObservedResource & { key: string; at: number }
type Timeline = {
  scope: string
  inventoryAt: number
  serviceAt: number
  observed: Map<string, string>
  events: ProvisioningEvent[]
}

export const provisioningPollInterval = 5_000
export const emptyProvisioningTimeline: Timeline = {
  scope: '', inventoryAt: -Infinity, serviceAt: -Infinity, observed: new Map(), events: [],
}

export function needsProvisioningWatch({ vpc, subnets, instances }: AwsInventory) {
  return vpc?.state !== 'available' || subnets.length === 0 || instances.length === 0
    || subnets.some(({ state }) => state === 'pending')
    || instances.some(({ state }) => state === 'pending')
}

export function observeProvisioning(
  previous: Timeline,
  inventory: AwsInventory,
  services: ReadonlyMap<string, ServiceObservation[]>,
  healthAt?: number,
): Timeline {
  const { vpc, subnets, instances } = inventory
  const inventoryAt = Date.parse(inventory.collected_at)
  if (!Number.isFinite(inventoryAt) || inventoryAt < previous.inventoryAt) return previous
  const scope = JSON.stringify([inventory.region, inventory.project, vpc?.id])
  const prior = previous.scope === scope ? previous : emptyProvisioningTimeline
  const observed = new Map(prior.observed)
  const events = [...prior.events]
  let serviceAt = prior.serviceAt

  function note(resource: ObservedResource, at: number) {
    const key = JSON.stringify([resource.kind, resource.id])
    if (observed.get(key) === resource.state) return
    observed.set(key, resource.state)
    events.push({ ...resource, at, key: JSON.stringify([key, at, resource.state]) })
  }

  if (vpc && inventoryAt > prior.inventoryAt) {
    note({ kind: 'vpc', id: vpc.id, name: vpc.name ?? vpc.id, state: vpc.state }, inventoryAt)
    for (const { id, name, state, availability_zone: detail } of subnets) {
      note({ kind: 'subnet', id, name: name ?? id, state, detail }, inventoryAt)
    }
    for (const { id, name, state, availability_zone: detail } of instances) {
      note({ kind: 'instance', id, name: name ?? id, state, detail }, inventoryAt)
    }
  }

  if (vpc && healthAt !== undefined && Number.isFinite(healthAt) && healthAt >= serviceAt) {
    serviceAt = healthAt
    for (const instance of instances) {
      if (instance.state !== 'running') continue
      for (const service of services.get(instance.id) ?? []) {
        if (service.kind === 'collector' || service.state !== 'healthy') continue
        note({
          kind: 'service', id: JSON.stringify([instance.id, service.name]),
          name: instance.name ?? instance.id, state: service.state, detail: service.name,
        }, healthAt)
      }
    }
  }

  return { scope, inventoryAt, serviceAt, observed, events: events.sort((a, b) => a.at - b.at).slice(-8) }
}
