import type { AwsInventory, AwsSubnet } from '../../observations/awsInventory'
import type { TrafficSnapshot } from '../../observations/trafficData'

const stageKinds = {
  vpc: ['vpc', 'aws_vpc'],
  subnet: ['subnet', 'aws_subnet', 'route_table', 'aws_route_table'],
  nat: ['nat', 'nat_gateway', 'aws_nat_gateway'],
  ec2: ['ec2', 'instance', 'aws_instance'],
  alb: ['alb', 'load_balancer', 'aws_lb', 'target_group', 'aws_lb_target_group'],
}
const presentInstanceStates = new Set(['pending', 'running', 'stopping', 'stopped'])
const albEdgeKinds = new Set(['alb', 'load_balancer', 'aws_lb'])
export type TerraformStage = keyof typeof stageKinds

export type TerraformEvent = {
  seq: number
  status: string
  step?: string
  resource_address?: string | null
  observed_at?: string
  aws_id?: string | null
  evidence?: string | null
}

export type TerraformRun = {
  run_id: string
  stack_id: string
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'canceled' | 'cancelled'
  updated_at: string
  finished_at?: string | null
  revision?: string
  result_revision?: string | null
  source?: string
  events?: TerraformEvent[]
}

export type ExpectedTopology = {
  stack_id: string
  revision: string
  source?: 'terraform-state' | 'terraform-expected'
  resources: { key?: string; kind: string; enabled: boolean; aws_id?: string | null }[]
  links?: { from_key: string; to_key: string; kind: string }[]
  nginx_access?: Record<string, { url: string; edge_arn?: string | null; group_arn?: string | null; vpc_id?: string | null }>
}

export type PhaseState = 'ready' | 'checking' | 'failed' | 'waiting' | 'skipped'
export const terraformVerificationWindow = 45_000

// A completed run is stable only within the same stack and revision.
export function sameCompletedRun(summary: TerraformRun, detail?: TerraformRun) {
  return Boolean(detail?.events && !terraformRunActive(summary)
    && detail.stack_id === summary.stack_id && detail.run_id === summary.run_id
    && detail.status === summary.status && detail.updated_at === summary.updated_at
    && detail.revision === summary.revision && detail.result_revision === summary.result_revision)
}

export function terraformFinishedAt(run?: TerraformRun) {
  return Date.parse(run?.finished_at ?? run?.updated_at ?? '')
}

export function terraformRunActive(run?: TerraformRun) {
  return run?.status === 'running' || run?.status === 'queued'
}

function appliedVpc(run?: TerraformRun) {
  return run?.source === 'vmware-cli' && run.status === 'succeeded'
    ? run.events?.find(({ step, status, aws_id }) => step === 'apply_complete' && status === 'succeeded' && aws_id?.startsWith('vpc-'))?.aws_id
    : undefined
}

export function terraformOperation(run?: TerraformRun) {
  return run?.source === 'dashboard' ? run.events?.find(({ seq }) => seq === 1)?.step : appliedVpc(run) ? 'apply' : undefined
}

export function topologyForRun(expected?: ExpectedTopology, run?: TerraformRun) {
  if (!expected || !run || expected.stack_id !== run.stack_id) return undefined
  const externalVpc = appliedVpc(run)
  if (run.source === 'dashboard' && run.status === 'succeeded' && run.result_revision) {
    return expected.source === 'terraform-state' && expected.revision === run.result_revision ? expected : undefined
  }
  if (!externalVpc) return expected.revision === run.revision ? expected : undefined
  return expected.source === 'terraform-state' && expected.resources.some(({ kind, enabled, aws_id }) =>
    enabled && stageKinds.vpc.includes(kind) && aws_id === externalVpc) ? expected : undefined
}

function resourceStep(event: TerraformEvent): string | undefined {
  const address = event.resource_address ?? ''
  if (/\baws_nat_gateway\./.test(address)) return 'nat'
  if (/\baws_lb(?:_|\.)/.test(address)) return 'alb'
  if (/\baws_instance\./.test(address)) return 'ec2'
  if (/\b(?:aws_subnet|aws_route\w*)\./.test(address)) return 'subnet'
  if (/\b(?:aws_vpc|aws_internet_gateway)\./.test(address)) return 'vpc'
  return event.step
}

function routingReady(subnet: AwsSubnet) {
  const routes = subnet.default_routes ?? []
  return subnet.state === 'available' && Boolean(subnet.route_table_id)
    && subnet.exposure !== 'unknown' && routes.every(({ state }) => state === 'active')
    && (subnet.exposure !== 'public' && !subnet.map_public_ip_on_launch
      || routes.some(({ target_type }) => target_type === 'internet_gateway'))
}

function coversPlan(resources: ExpectedTopology['resources'], ready: Set<string>) {
  const named = new Set(resources.flatMap(({ aws_id }) => aws_id ? [aws_id] : []))
  return [...named].every((id) => ready.has(id)) && ready.size >= named.size + resources.filter(({ aws_id }) => !aws_id).length
}

export function applyProgress({ stackId, terraformOnly, inventory, traffic, run, expected, inventoryError, trafficError, topologyError, disconnected, requesting,
  now = Date.now() }: {
  stackId?: string; terraformOnly?: boolean; inventory?: AwsInventory; traffic?: TrafficSnapshot; run?: TerraformRun; expected?: ExpectedTopology
  inventoryError?: boolean; trafficError?: boolean; topologyError?: boolean; disconnected?: boolean; requesting?: boolean; now?: number
}) {
  const operation = terraformOperation(run)
  const awaitingInventory = !requesting && operation === 'apply' && run?.status === 'succeeded'
  if (terraformOnly) {
    // A standalone module may have no VPC. A different stack's run cannot confirm it.
    const completed = Boolean(awaitingInventory && !disconnected && stackId && run?.stack_id === stackId && run.result_revision)
    return { operation, phases: new Map<TerraformStage, PhaseState>(), completed, hasTopology: false,
      awaitingInventory: false, verification: completed ? 'confirmed' : undefined } as const
  }
  const finishedAt = terraformFinishedAt(run)
  const scope = stackId ?? run?.stack_id ?? inventory?.stack_id
  const inventoryObserved = Boolean(inventory && !inventoryError && (!scope || !inventory.stack_id || inventory.stack_id === scope))
  const freshInventory = inventoryObserved && Date.parse(inventory?.collected_at ?? '') >= finishedAt
  const scopedTraffic = traffic && inventory?.vpc && traffic.vpc_id === inventory.vpc.id
    && (!scope || !traffic.stack_id || traffic.stack_id === scope) ? traffic : undefined
  const trafficObserved = Boolean(scopedTraffic && !trafficError)
  const freshTraffic = Boolean(scopedTraffic && !trafficError && Date.parse(scopedTraffic.collected_at) >= finishedAt)
  const plan = run ? topologyForRun(expected, run)
    : expected?.source === 'terraform-state' && expected.stack_id === scope ? expected : undefined
  const latest = new Map<string, TerraformEvent>()
  for (const event of requesting ? [] : run?.events ?? []) {
    const key = event.resource_address ?? event.step
    if (key && (latest.get(key)?.seq ?? 0) < event.seq) latest.set(key, event)
  }

  const vpc = inventory?.vpc
  const externalVpc = appliedVpc(run)
  const expectedVpcIds = plan?.resources.filter(({ kind, enabled, aws_id }) => enabled && aws_id && stageKinds.vpc.includes(kind))
  const sameVpc = (!externalVpc || vpc?.id === externalVpc)
    && (!expectedVpcIds?.length || expectedVpcIds.some(({ aws_id }) => aws_id === vpc?.id))
  const subnets = inventory?.subnets ?? []
  const routeTables = inventory?.route_tables ?? []
  const nats = inventory?.nat_gateways ?? []
  const instances = new Set(inventory?.instances.filter(({ state }) => presentInstanceStates.has(state)).map(({ id }) => id))
  const edges = scopedTraffic?.edges ?? []
  const resourceIds = new Map(plan?.resources.map(({ key, aws_id }) => [key, aws_id] as const))
  const routeBySubnet = new Map(subnets.map(({ id, route_table_id }) => [id, route_table_id]))
  const routingMatches = (plan?.links ?? []).filter(({ kind }) => kind === 'subnet_route_table').every(({ from_key, to_key }) => {
    const subnet = resourceIds.get(from_key)
    const table = resourceIds.get(to_key)
    return Boolean(subnet && table && routeBySubnet.get(subnet) === table)
  })
  const expectedEdges = new Set(plan?.resources.flatMap(({ kind, enabled, aws_id }) =>
    enabled && aws_id && albEdgeKinds.has(kind) ? [aws_id] : []))
  const activeEdges = edges.filter(({ arn, state }) => (state === 'active' || state === 'active_impaired')
    && (!expectedEdges.size || expectedEdges.has(arn)))
  const activeGroups = new Map(activeEdges.flatMap(({ groups }) => groups.map((group) => [group.arn, group] as const)))
  // This AWS response includes registration IDs as well as health. Verify membership independently of health.
  const registrations = new Map(scopedTraffic?.health.map(({ group_arn, targets }) => [group_arn, targets] as const))
  const registrationsMatch = (plan?.links ?? []).filter(({ kind }) => kind === 'alb_target_registration').every(({ from_key, to_key }) => {
    const groupId = resourceIds.get(from_key)
    const instanceId = resourceIds.get(to_key)
    const group = groupId && activeGroups.get(groupId)
    if (!group || !instanceId) return false
    return registrations.get(group.arn)?.some((target) => target.reason !== 'Target.NotRegistered'
      && (target.node_id === instanceId || (group.target_type === 'instance' && target.id === instanceId && instances.has(instanceId)))) ?? false
  })
  const observations: Record<TerraformStage, { total: number; ready: Set<string>; complete: boolean; absent?: boolean }> = {
    vpc: { total: Number(Boolean(vpc)), ready: new Set(vpc?.state === 'available' ? [vpc.id] : []), complete: vpc?.state === 'available' },
    subnet: {
      total: subnets.length,
      ready: new Set([...subnets.filter(routingReady).map(({ id }) => id),
        ...routeTables.filter(({ default_routes }) => default_routes.every(({ state }) => state === 'active')).map(({ id }) => id)]),
      complete: subnets.length > 0 && subnets.every(routingReady) && routingMatches,
    },
    nat: { total: nats.length, ready: new Set(nats.filter(({ state }) => state === 'available').map(({ id }) => id)),
      complete: nats.length > 0 && nats.every(({ state }) => state === 'available'),
      absent: inventory?.gateway_status?.nat_gateways === 'observed' && !nats.length },
    ec2: { total: instances.size, ready: instances, complete: instances.size > 0 },
    alb: {
      total: edges.length,
      ready: new Set([...activeEdges.map(({ arn }) => arn), ...[...activeGroups.keys()].filter((arn) => registrations.has(arn))]),
      complete: activeEdges.length > 0 && activeEdges.length === (expectedEdges.size || edges.length)
        && [...activeGroups.keys()].every((arn) => registrations.has(arn)),
      absent: Boolean(scopedTraffic && !edges.length),
    },
  }

  const phases = new Map<TerraformStage, PhaseState>()
  for (const id of Object.keys(stageKinds) as TerraformStage[]) {
    const events = [...latest.values()].filter((event) => resourceStep(event) === id)
    const desired = plan?.resources.filter(({ kind }) => stageKinds[id].includes(kind)) ?? []
    const enabled = desired.filter(({ enabled }) => enabled)
    const observed = observations[id]
    const fresh = id === 'alb' ? freshTraffic : freshInventory
    const observable = id === 'alb' ? trafficObserved : inventoryObserved
    const namedResources = enabled.length > 0 && enabled.every(({ aws_id }) => Boolean(aws_id))
    const confirmed = (namedResources || observed.complete) && coversPlan(enabled, observed.ready)
      && (id !== 'subnet' || routingMatches) && (id !== 'alb' || registrationsMatch)
    const optionalInState = plan?.source === 'terraform-state' && (id === 'nat' || id === 'alb')

    let state: PhaseState = 'waiting'
    if (events.some(({ status }) => status === 'failed')) state = 'failed'
    else if (!enabled.length && (optionalInState || desired.length > 0 || events.length > 0 && events.every(({ status }) => status === 'skipped'))) state = 'skipped'
    else if (!requesting && confirmed && observable && sameVpc
      && (awaitingInventory ? fresh : namedResources
        || !run && (id === 'vpc' || observed.complete)
        || run?.source !== 'dashboard' && events.some(({ status }) => status === 'succeeded')
          && events.every(({ status }) => status === 'succeeded' || status === 'skipped'))) state = 'ready'
    else if ((awaitingInventory && fresh && sameVpc || !run && !requesting && observable) && observed.absent && !enabled.length && !events.length) state = 'skipped'
    else if (observed.total || awaitingInventory || events.some(({ status }) => status === 'running' || status === 'succeeded')) state = 'checking'
    phases.set(id, state)
  }
  const hasTopology = Boolean(plan?.resources.some(({ kind, enabled }) => enabled && stageKinds.vpc.includes(kind)))
  const completed = awaitingInventory && hasTopology && freshInventory && Boolean(vpc) && !disconnected && !topologyError
    && [...phases.values()].every((state) => state === 'ready' || state === 'skipped')
  const needsTraffic = plan?.source !== 'terraform-state'
    || plan.resources.some(({ kind, enabled }) => enabled && stageKinds.alb.includes(kind))
  const verification = !awaitingInventory ? undefined : completed ? 'confirmed'
    : inventoryError || topologyError || (needsTraffic && trafficError) ? 'unavailable'
    : !Number.isFinite(finishedAt) || now >= finishedAt + terraformVerificationWindow ? 'delayed' : 'waiting'
  return { operation, phases, completed, hasTopology, awaitingInventory: awaitingInventory && !completed, verification } as const
}

export type TerraformProgressState = ReturnType<typeof applyProgress>
