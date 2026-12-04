import type { AwsInventory, AwsSubnet } from './awsInventory'
import type { TrafficSnapshot } from './trafficData'

const stageKinds = {
  vpc: ['vpc', 'aws_vpc'],
  subnet: ['subnet', 'aws_subnet', 'route_table', 'aws_route_table'],
  nat: ['nat', 'nat_gateway', 'aws_nat_gateway'],
  ec2: ['ec2', 'instance', 'aws_instance'],
  alb: ['alb', 'load_balancer', 'aws_lb', 'target_group', 'aws_lb_target_group'],
}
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
}

export type PhaseState = 'ready' | 'checking' | 'failed' | 'waiting' | 'skipped'
export const terraformVerificationWindow = 45_000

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

export function applyProgress({ inventory, traffic, run, expected, inventoryError, trafficError, topologyError, disconnected, requesting,
  now = Date.now() }: {
  inventory?: AwsInventory; traffic?: TrafficSnapshot; run?: TerraformRun; expected?: ExpectedTopology
  inventoryError?: boolean; trafficError?: boolean; topologyError?: boolean; disconnected?: boolean; requesting?: boolean; now?: number
}) {
  const operation = terraformOperation(run)
  const awaitingInventory = !requesting && operation === 'apply' && run?.status === 'succeeded'
  const finishedAt = terraformFinishedAt(run)
  const freshInventory = Boolean(inventory && !inventoryError && Date.parse(inventory.collected_at) >= finishedAt
    && (!inventory.stack_id || inventory.stack_id === run?.stack_id))
  const scopedTraffic = traffic && inventory?.vpc && traffic.vpc_id === inventory.vpc.id ? traffic : undefined
  const freshTraffic = Boolean(scopedTraffic && !trafficError && Date.parse(scopedTraffic.collected_at) >= finishedAt)
  const plan = topologyForRun(expected, run)
  const latest = new Map<string, TerraformEvent>()
  for (const event of requesting ? [] : run?.events ?? []) {
    const key = event.resource_address ?? event.step
    if (key && (latest.get(key)?.seq ?? 0) < event.seq) latest.set(key, event)
  }

  const vpc = inventory?.vpc
  const externalVpc = appliedVpc(run)
  const sameVpc = !externalVpc || vpc?.id === externalVpc
  const subnets = inventory?.subnets ?? []
  const routeTables = inventory?.route_tables ?? []
  const nats = inventory?.nat_gateways ?? []
  const instances = inventory?.instances.filter(({ state }) => state !== 'terminated' && state !== 'shutting-down') ?? []
  const edges = scopedTraffic?.edges ?? []
  const resourceIds = new Map(plan?.resources.map(({ key, aws_id }) => [key, aws_id] as const))
  const routeBySubnet = new Map(subnets.map(({ id, route_table_id }) => [id, route_table_id]))
  const routingMatches = (plan?.links ?? []).filter(({ kind }) => kind === 'subnet_route_table').every(({ from_key, to_key }) => {
    const subnet = resourceIds.get(from_key)
    const table = resourceIds.get(to_key)
    return Boolean(subnet && table && routeBySubnet.get(subnet) === table)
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
    ec2: { total: instances.length, ready: new Set(instances.filter(({ state }) => state === 'running').map(({ id }) => id)),
      complete: instances.length > 0 && instances.every(({ state }) => state === 'running') },
    alb: { total: edges.length, ready: new Set(edges.filter(({ state }) => state === 'active').flatMap(({ arn, groups }) => [arn, ...groups.map((group) => group.arn)])),
      complete: edges.length > 0 && edges.every(({ state }) => state === 'active'), absent: Boolean(scopedTraffic && !edges.length) },
  }

  const phases = new Map<TerraformStage, PhaseState>()
  for (const id of Object.keys(stageKinds) as TerraformStage[]) {
    const events = [...latest.values()].filter((event) => resourceStep(event) === id)
    const desired = plan?.resources.filter(({ kind }) => stageKinds[id].includes(kind)) ?? []
    const enabled = desired.filter(({ enabled }) => enabled)
    const observed = observations[id]
    const fresh = id === 'alb' ? freshTraffic : freshInventory
    const namedResources = enabled.length > 0 && enabled.every(({ aws_id }) => Boolean(aws_id))
    const confirmed = (namedResources || observed.complete) && coversPlan(enabled, observed.ready)
      && (id !== 'subnet' || routingMatches)
    const optionalInState = plan?.source === 'terraform-state' && (id === 'nat' || id === 'alb')

    let state: PhaseState = 'waiting'
    if (events.some(({ status }) => status === 'failed')) state = 'failed'
    else if (!enabled.length && (optionalInState || desired.length > 0 || events.length > 0 && events.every(({ status }) => status === 'skipped'))) state = 'skipped'
    else if (!requesting && confirmed
      && (awaitingInventory ? fresh && sameVpc : namedResources
        || !run && (id === 'vpc' || observed.complete)
        || run?.source !== 'dashboard' && events.some(({ status }) => status === 'succeeded')
          && events.every(({ status }) => status === 'succeeded' || status === 'skipped'))) state = 'ready'
    else if ((awaitingInventory && fresh && sameVpc || !run && !requesting) && observed.absent && !enabled.length && !events.length) state = 'skipped'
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
