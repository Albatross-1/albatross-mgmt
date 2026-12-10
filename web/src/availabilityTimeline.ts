import type { ServiceObservation } from './observations/serviceHealth'
import type { AlbEdge, AlbTarget, TrafficSnapshot } from './observations/trafficData'
import type { AwsInstance } from './observations/awsInventory'

type Signal = 'prometheus' | 'collector' | 'alb'
type CheckState = 'healthy' | 'unhealthy'
type ResponseEvidence = 'alternative' | 'different-az'
type Probe = TrafficSnapshot['probes'][number]
export type AlbService = 'web' | 'api'
type AppResponse = {
  edgeArn: string
  responseNodeId: string
  responseZone: string | null
  path: string
  httpStatus: number
  requestAt: number
}
type AlbResponse = AppResponse & { groupArn: string; viaProxy: boolean }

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
  | ({ kind: ResponseEvidence } & AlbResponse)
)

type Check = {
  key: string
  signal: Signal
  nodeId: string
  name: string
  state: CheckState | null
  reason?: string | null
}

type CheckHistory = { state: CheckState; outageAt?: number; witnesses?: Map<string, AlbWitness> }
type AlbWitness = Extract<AvailabilityEvent, { kind: ResponseEvidence }>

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

export function latestAvailabilityEvents(services: Timeline, alb: AlbTimeline) {
  return [...services.events, ...alb.events].sort((a, b) => b.at - a.at).slice(0, eventLimit)
}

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
    const outageAt = check.state === 'unhealthy' && prior?.state === 'healthy' ? at : undefined
    checks.set(check.key, { state: check.state, outageAt })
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

function serviceForPath(path: string): AlbService {
  const pathname = path.split('?', 1)[0]
  return pathname === '/api' || pathname.startsWith('/api/') ? 'api' : 'web'
}

function matchesPath(pattern: string, path: string) {
  const glob = [...pattern].map((char) => char === '*' ? '.*' : char === '?' ? '.' : char.replace(/[\^$.*+?()[\]{}|\\]/g, '\\$&')).join('')
  return new RegExp('^' + glob + '$').test(path)
}

function routeForPath(edge: AlbEdge, path: string) {
  // Probe results have no listener or host identity. Attribute a request only if the
  // path resolves unambiguously across the listeners that forward requests.
  const pathname = path.split('?', 1)[0]
  const listeners = edge.listeners.filter(({ routes }) => routes.some(({ forward }) => forward.length > 0))
  const matches = listeners.map(({ routes }) => {
    const candidates = routes.filter(({ default: fallback, paths }) => !fallback &&
      (!paths.length || paths.some((pattern) => !pattern.startsWith('/') || matchesPath(pattern, pathname))))
    if (candidates.length > 1) {
      if (candidates.some(({ priority }) => priority == null) ||
          new Set(candidates.map(({ priority }) => priority)).size !== candidates.length) return undefined
      candidates.sort((first, second) => first.priority! - second.priority!)
    }
    const rule = candidates[0] ?? routes.find(({ default: fallback }) => fallback)
    if (!rule || rule.hosts.length || rule.other_conditions.length ||
      rule.paths.some((pattern) => !pattern.startsWith('/'))) return undefined
    const groups = [...new Set(rule.forward.map(({ group_arn }) => group_arn))].sort()
    const activeGroups = [...new Set(rule.forward.filter(({ weight }) => weight !== 0).map(({ group_arn }) => group_arn))].sort()
    const fallback = rule.default || rule.paths.includes('/*')
    return activeGroups.length ? { groups, activeGroups, fallback } : undefined
  })
  const first = matches[0]
  return first && matches.every((item) => item && item.fallback === first.fallback &&
    item.groups.join('\n') === first.groups.join('\n') &&
    item.activeGroups.join('\n') === first.activeGroups.join('\n')) ? first : undefined
}

function targetScope(edge: AlbEdge, path: string) {
  const route = routeForPath(edge, path)
  if (!route) return undefined
  const service = serviceForPath(path)
  const proxy = route.activeGroups.length === 1 && edge.groups.find(({ arn, name }) =>
    arn === route.activeGroups[0] && name.endsWith(`-${service}-proxy`))
  if (!proxy) return { ...route, appGroups: route.groups, eligibleGroups: route.activeGroups, viaProxy: false }

  // The dedicated ingress keeps the same service's two original groups as app health checks.
  const app = proxy.name.slice(0, -'-proxy'.length)
  const appGroups = edge.groups.filter(({ name }) => name === app || name === app + '-c').map(({ arn }) => arn)
  return { ...route, appGroups, eligibleGroups: appGroups, viaProxy: true }
}

function targetKey(groupArn: string, target: AlbTarget) {
  return JSON.stringify([groupArn, target.id, target.port, target.node_id])
}

function probeRequest(probe: Probe) {
  const requestAt = Date.parse(probe.started_at ?? '')
  const { node_id: nodeId, status_code: code } = probe
  if (probe.outcome !== 'observed' || !nodeId || code === null || code < 200 || code >= 300 || !Number.isFinite(requestAt)) return
  return { edgeArn: probe.edge_arn, responseNodeId: nodeId, path: probe.path, httpStatus: code, requestAt }
}

export function albAppResponse(edge: AlbEdge, snapshot: TrafficSnapshot, service: AlbService, instances: readonly AwsInstance[]): AppResponse | undefined {
  const groupIds = new Set(edge.groups.map(({ arn }) => arn))
  const registered = new Set(snapshot.health.filter(({ group_arn }) => groupIds.has(group_arn)).flatMap(({ targets }) =>
    targets.map(({ node_id }) => node_id)))
  const appNodes = new Map(instances.filter(({ id, role }) => role === service && registered.has(id)).map((node) => [node.id, node]))
  const collected = Date.parse(snapshot.collected_at)
  let latest: AppResponse | undefined
  for (const probe of snapshot.probes) {
    if (probe.edge_arn !== edge.arn || serviceForPath(probe.path) !== service) continue
    const request = probeRequest(probe)
    const node = request && appNodes.get(request.responseNodeId)
    if (request && node && request.requestAt <= collected && (!latest || request.requestAt > latest.requestAt)) {
      latest = { ...request, responseZone: node.availability_zone }
    }
  }
  return latest
}

function identifyResponse(edge: AlbEdge, probe: Probe, groups: ReadonlyMap<string, AlbTarget[]>, instances: readonly AwsInstance[]): AlbResponse | undefined {
  const request = probeRequest(probe)
  const route = request && targetScope(edge, request.path)
  if (!request || !route) return
  const app = instances.find(({ id }) => id === request.responseNodeId)
  const service = serviceForPath(request.path)
  if (app?.role && app.role !== service) return
  if (route.viaProxy && (app?.role !== service ||
    !route.activeGroups.some((group) => groups.get(group)?.some((target) => albHealthState(target) === 'healthy')))) return
  const matches = route.eligibleGroups.flatMap((groupArn) =>
    (groups.get(groupArn) ?? []).filter((target) => target.node_id === request.responseNodeId).map((target) => ({ groupArn, target })))
  if (matches.length !== 1 || albHealthState(matches[0].target) !== 'healthy') return
  return { ...request, groupArn: matches[0].groupArn, responseZone: app?.availability_zone ?? matches[0].target.zone, viaProxy: route.viaProxy }
}

export function observeAlb(previous: AlbTimeline, snapshot: TrafficSnapshot, instances: readonly AwsInstance[] = []): AlbTimeline {
  const at = Date.parse(snapshot.collected_at)
  const sameVpc = previous.vpcId === snapshot.vpc_id
  if (!Number.isFinite(at) || (sameVpc && at <= previous.at)) return previous

  const names = new Map(snapshot.edges.flatMap((edge) => edge.groups.map((group) => [group.arn, group.name] as const)))
  const registrations = new Map<string, Registration[]>()
  const health = new Map(snapshot.health.map(({ group_arn, targets }) => [group_arn, targets]))
  for (const group of snapshot.health) {
    const name = names.get(group.group_arn)
    if (!name) continue
    registrations.set(group.group_arn, group.targets.flatMap((target) => target.node_id ? [{
      key: targetKey(group.group_arn, target),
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
    const edge = edges.get(probe.edge_arn)
    const response = edge && identifyResponse(edge, probe, health, instances)
    if (!response || response.requestAt > at) continue
    const groupsForPath = targetScope(edge, response.path)?.appGroups ?? []
    for (const failed of groupsForPath.flatMap((group) => registrations.get(group) ?? [])) {
      if (failed.state !== 'unhealthy' || failed.nodeId === response.responseNodeId) continue
      if (response.viaProxy && !instances.some(({ id, role }) => id === failed.nodeId && role === serviceForPath(response.path))) continue
      const incident = next.checks.get(failed.key)
      if (incident?.outageAt === undefined || response.requestAt <= incident.outageAt) continue
      const kind = failed.zone && response.responseZone && failed.zone !== response.responseZone ? 'different-az' : 'alternative'
      const key = JSON.stringify([response.edgeArn, serviceForPath(response.path), response.viaProxy, response.responseZone, response.responseNodeId])
      const prior = incident.witnesses?.get(key)
      if (prior?.kind === 'different-az' || prior?.kind === kind) continue
      const event: AlbWitness = { ...eventDetails(at, failed, kind), ...response, kind, key: JSON.stringify([failed.key, key, at, kind]) }
      next.checks.set(failed.key, { ...incident, witnesses: new Map(incident.witnesses).set(key, event) })
      next.events.push(event)
    }
  }

  return { ...next, vpcId: snapshot.vpc_id, events: next.events.slice(-eventLimit) }
}

function zoneSuffix(target: Pick<AlbTarget, 'zone'>, zone: 'a' | 'c') {
  return target.zone?.slice(-1).toLowerCase() === zone
}

export function albRouteObservation(edge: AlbEdge, snapshot: TrafficSnapshot, timeline: AlbTimeline, service: AlbService, instances: readonly AwsInstance[] = []) {
  const representativePaths = service === 'api' ? ['/api', '/api/v1/utils/db-readiness/'] : ['/']
  const choices = representativePaths.map((path) => ({ path, route: targetScope(edge, path) }))
    .filter(({ route }) => route && route.fallback === (service === 'web'))
  const route = choices[0]?.route
  if (!route || choices.length !== representativePaths.length || choices.some(({ route: choice }) =>
    choice?.groups.join('\n') !== route.groups.join('\n') ||
    choice.activeGroups.join('\n') !== route.activeGroups.join('\n'))) return undefined
  const health = new Map(snapshot.health.map(({ group_arn, targets }) => [group_arn, targets]))
  const targets = route.appGroups.flatMap((groupArn) => (health.get(groupArn) ?? []).map((target) => ({ groupArn, target })))
  const a = targets.filter(({ target }) => zoneSuffix(target, 'a'))
  const c = targets.filter(({ target }) => zoneSuffix(target, 'c'))
  const active = targets.filter(({ groupArn }) => route.activeGroups.includes(groupArn))
  const priority = !route.viaProxy && route.groups.length === 2 && route.activeGroups.length === 1 && a.length > 0 && c.length > 0 &&
    targets.length === a.length + c.length && new Set(a.map(({ groupArn }) => groupArn)).size === 1 &&
    new Set(c.map(({ groupArn }) => groupArn)).size === 1 && a[0].groupArn !== c[0].groupArn
  const activeZone = priority && active.length ? (active[0].groupArn === a[0].groupArn ? 'A' : 'C') : undefined
  const unavailable = a.length > 0 && c.length > 0 && route.appGroups.every((group) => health.has(group)) &&
    targets.every(({ target }) => albHealthState(target) === 'unhealthy')
  const observedAt = Date.parse(snapshot.collected_at)
  const response = snapshot.probes.flatMap((probe) => {
    if (probe.edge_arn !== edge.arn || serviceForPath(probe.path) !== service) return []
    const identified = identifyResponse(edge, probe, health, instances)
    return identified && identified.requestAt <= observedAt && route.appGroups.includes(identified.groupArn) ? [identified] : []
  }).reduce<AlbResponse | undefined>((latest, current) => !latest || current.requestAt > latest.requestAt ? current : latest, undefined)
  const healthyC = new Set(c.filter(({ target }) => albHealthState(target) === 'healthy').map(({ groupArn, target }) =>
    JSON.stringify([groupArn, target.node_id])))
  const confirmation = timeline.vpcId === snapshot.vpc_id ? a.flatMap(({ groupArn, target }) => {
    if (albHealthState(target) !== 'unhealthy') return []
    const events = timeline.checks.get(targetKey(groupArn, target))?.witnesses?.values() ?? []
    return [...events].filter((event) => event.edgeArn === edge.arn && event.viaProxy === route.viaProxy && serviceForPath(event.path) === service &&
      zoneSuffix({ zone: event.responseZone }, 'c') && healthyC.has(JSON.stringify([event.groupArn, event.responseNodeId])))
  }).sort((first, last) => last.requestAt - first.requestAt)[0] : undefined
  const proxies = route.viaProxy ? route.activeGroups.flatMap((group) => health.get(group) ?? []) : undefined
  return { groups: route.groups, a: a.map(({ target }) => target), c: c.map(({ target }) => target),
    activeZone, unavailable, response, confirmation, proxies }
}
