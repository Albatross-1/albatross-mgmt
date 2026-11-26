import type { ServiceObservation } from './serviceHealth'
import type { AlbTarget, TrafficSnapshot } from './trafficData'

type Signal = 'prometheus' | 'collector' | 'alb'
type CheckState = 'healthy' | 'unhealthy'
type ResponseEvidence = 'alternative' | 'different-az'

type EventDetails = {
  signal: Signal
  at: number
  nodeId: string
  name: string
  key: string
  reason?: string
}

export type AvailabilityEvent = EventDetails & (
  | { kind: 'outage' | 'recovery' }
  | {
    kind: ResponseEvidence
    responseNodeId: string
    responseZone: string | null
    path: string
    httpStatus: number
  }
)

type Check = {
  key: string
  signal: Signal
  nodeId: string
  name: string
  state: CheckState | null
  reason?: string | null
}

type CheckHistory = { state: CheckState; evidence?: ResponseEvidence }

type Timeline = {
  at: number
  checks: Map<string, CheckHistory>
  events: AvailabilityEvent[]
}

const eventLimit = 12
const emptyTimeline: Timeline = { at: -Infinity, checks: new Map(), events: [] }

export type AlbTimeline = Timeline & { vpcId: string | null }
export const emptyAlbTimeline: AlbTimeline = { ...emptyTimeline, vpcId: null }
export const emptyServiceTimeline = emptyTimeline

export function albHealthState({ state, reason }: Pick<AlbTarget, 'state' | 'reason'>): CheckState | null {
  if (state === 'healthy') return 'healthy'
  if (state === 'unhealthy' || state === 'unhealthy.draining' || (state === 'unused' && reason === 'Target.InvalidState')) {
    return 'unhealthy'
  }
  return null
}

function eventDetails(at: number, { signal, nodeId, name, key, reason }: Check, kind: AvailabilityEvent['kind']): EventDetails {
  return { signal, at, nodeId, name, key: JSON.stringify([signal, key, at, kind]), ...(reason ? { reason } : {}) }
}

function trackChecks(previous: Timeline, at: number, observations: Iterable<Check>, checks = new Map<string, CheckHistory>()) {
  const events = [...previous.events]
  for (const check of observations) {
    const prior = previous.checks.get(check.key)
    if (check.state === null || check.state === prior?.state) {
      if (prior) checks.set(check.key, prior)
      continue
    }
    checks.set(check.key, { state: check.state })
    if (check.state === 'unhealthy' || prior?.state === 'unhealthy') {
      const kind = check.state === 'unhealthy' ? 'outage' : 'recovery'
      events.push({ ...eventDetails(at, check, kind), kind })
    }
  }
  return { at, checks, events }
}

export function observeServices(
  previous: Timeline,
  at: number,
  servicesByNode: ReadonlyMap<string, ServiceObservation[]>,
): Timeline {
  if (!Number.isFinite(at) || at <= previous.at) return previous
  const observations = [...servicesByNode.values()].flatMap((services) => services.map((service): Check => {
    const signal = service.kind === 'collector' ? 'collector' : 'prometheus'
    return {
      key: JSON.stringify([service.node_id, signal, service.name]),
      signal,
      nodeId: service.node_id,
      name: service.name,
      state: service.state === 'unknown' ? null : service.state,
    }
  }))
  // An unavailable collector can temporarily remove an application check from the snapshot.
  const unresolved = new Map([...previous.checks].filter(([, check]) => check.state === 'unhealthy'))
  const next = trackChecks(previous, at, observations, unresolved)
  return { ...next, events: next.events.slice(-eventLimit) }
}

type Registration = Check & { groupArn: string; zone: AlbTarget['zone'] }

export function observeAlb(previous: AlbTimeline, snapshot: TrafficSnapshot): AlbTimeline {
  const at = Date.parse(snapshot.collected_at)
  const sameVpc = previous.vpcId === snapshot.vpc_id
  if (!Number.isFinite(at) || (sameVpc && at <= previous.at)) return previous

  const names = new Map(snapshot.edges.flatMap((edge) => edge.groups.map((group) => [group.arn, group.name] as const)))
  const registrations = new Map<string, Registration[]>()
  for (const group of snapshot.health) {
    const name = names.get(group.group_arn)
    if (!name) continue
    registrations.set(group.group_arn, group.targets.flatMap((target) => target.node_id ? [{
      key: JSON.stringify([group.group_arn, target.id, target.port, target.node_id]),
      signal: 'alb',
      nodeId: target.node_id,
      name,
      state: albHealthState(target),
      reason: target.reason,
      groupArn: group.group_arn,
      zone: target.zone,
    }] : []))
  }

  const next = trackChecks(sameVpc ? previous : emptyTimeline, at, [...registrations.values()].flat())
  const edges = new Map(snapshot.edges.map((edge) => [edge.arn, edge]))
  for (const probe of snapshot.probes) {
    const { node_id: nodeId, status_code: code } = probe
    if (probe.outcome !== 'observed' || !nodeId || code === null || code < 200 || code >= 300) continue
    const edge = edges.get(probe.edge_arn)
    if (!edge) continue

    // A node response identifies the target only when it has one registration on this ALB.
    const responders = edge.groups.flatMap((group) => registrations.get(group.arn) ?? [])
      .filter((target) => target.nodeId === nodeId)
    if (responders.length !== 1 || responders[0].state !== 'healthy') continue
    const [responder] = responders
    for (const failed of registrations.get(responder.groupArn) ?? []) {
      if (failed.state !== 'unhealthy' || failed.nodeId === responder.nodeId) continue
      const incident = next.checks.get(failed.key)
      if (!incident) continue
      const kind = failed.zone && responder.zone && failed.zone !== responder.zone ? 'different-az' : 'alternative'
      if (incident.evidence === 'different-az' || incident.evidence === kind) continue
      next.checks.set(failed.key, { ...incident, evidence: kind })
      next.events.push({
        ...eventDetails(at, failed, kind), kind,
        responseNodeId: responder.nodeId, responseZone: responder.zone, path: probe.path, httpStatus: code,
      })
    }
  }

  return { ...next, vpcId: snapshot.vpc_id, events: next.events.slice(-eventLimit) }
}
