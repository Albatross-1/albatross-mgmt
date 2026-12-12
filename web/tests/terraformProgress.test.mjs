import assert from 'node:assert/strict'
import { test } from 'node:test'
import { applyProgress, sameCompletedRun } from '../src/features/terraform/terraformProgressState.ts'

const before = '2026-11-28T12:11:48Z'
const finished = '2026-11-28T12:11:49Z'
const after = '2026-11-28T12:11:50Z'
const run = {
  run_id: 'apply', stack_id: 'amazon', source: 'dashboard', revision: 'rev-a',
  status: 'succeeded', updated_at: finished, finished_at: finished,
  events: [{ seq: 1, step: 'apply', status: 'queued' }, { seq: 2, step: 'apply', status: 'succeeded' }],
}
const subnet = {
  id: 'subnet-a', state: 'available', exposure: 'public', route_table_id: 'rtb-a', map_public_ip_on_launch: true,
  default_routes: [{ destination: '0.0.0.0/0', state: 'active', target_type: 'internet_gateway' }],
}
const inventory = {
  stack_id: 'amazon', collected_at: after, vpc: { id: 'vpc-a', state: 'available' },
  subnets: [subnet, { ...subnet, id: 'subnet-c' }], instances: [{ id: 'i-a', state: 'running' }],
  nat_gateways: [], gateway_status: { nat_gateways: 'observed' },
}
const traffic = { vpc_id: 'vpc-a', collected_at: after, edges: [], health: [] }
const expected = { stack_id: 'amazon', revision: 'rev-a', resources: [
  { kind: 'vpc', key: 'vpc-a', aws_id: 'vpc-a', enabled: true },
  { kind: 'subnet', key: 'subnet-a', aws_id: 'subnet-a', enabled: true },
  { kind: 'subnet', key: 'subnet-c', aws_id: 'subnet-c', enabled: true },
  { kind: 'ec2', key: 'i-a', aws_id: 'i-a', enabled: true },
] }
const snapshot = { inventory, run, traffic, expected }

test('an ended apply only animates during the initial AWS verification window', () => {
  const observationEnds = Date.parse(finished) + 45_000
  const unverified = { ...snapshot, expected: undefined }
  assert.equal(applyProgress({ ...unverified, now: observationEnds - 1 }).verification, 'waiting')
  assert.equal(applyProgress({ ...unverified, now: observationEnds }).verification, 'delayed')
  assert.equal(applyProgress({ ...unverified, now: observationEnds + 1, topologyError: true }).verification, 'unavailable')
  assert.equal(applyProgress({ ...unverified, now: observationEnds + 1, inventoryError: true }).verification, 'unavailable')
  assert.equal(applyProgress({ ...snapshot, now: observationEnds + 1 }).verification, 'confirmed')
  assert.equal(applyProgress({ ...unverified, run: { ...run, status: 'failed' } }).verification, undefined)
  assert.equal(applyProgress({ ...unverified, requesting: true }).verification, undefined)
})

test('the applied state revision supersedes the reservation revision for a dashboard apply', () => {
  const applied = { ...run, result_revision: 'rev-result' }
  const postApplyState = { ...expected, source: 'terraform-state', revision: applied.result_revision }
  const appliedSnapshot = { ...snapshot, run: applied }
  assert.equal(applyProgress({ ...appliedSnapshot, expected: postApplyState, trafficError: true }).completed, true)
  for (const unmatched of [expected, { ...postApplyState, source: 'terraform-expected' },
    { ...postApplyState, stack_id: 'ubuntu' }]) {
    assert.equal(applyProgress({ ...appliedSnapshot, expected: unmatched }).completed, false)
  }
  assert.equal(applyProgress({ ...appliedSnapshot, expected: postApplyState, inventory: { ...inventory, collected_at: before } }).completed, false)
  assert.equal(applyProgress({ ...snapshot, run: { ...run, result_revision: null } }).completed, true)
})

test('a new submission or a non-successful run never reuses a previous completion', () => {
  assert.equal(applyProgress({ ...snapshot, requesting: true }).completed, false)
  for (const status of ['queued', 'running', 'failed', 'canceled']) {
    assert.equal(applyProgress({ ...snapshot, run: { ...run, status } }).completed, false)
  }
})

test('successful apply waits for fresh AWS responses for the selected stack and VPC', () => {
  for (const overrides of [
    { inventory: { ...inventory, collected_at: before } },
    { inventory: { ...inventory, subnets: [subnet] } },
    { inventory: { ...inventory, stack_id: 'ubuntu' } },
    { traffic: { ...traffic, vpc_id: 'vpc-other' } },
    { traffic: { ...traffic, collected_at: before } },
    { inventoryError: true },
    { trafficError: true },
    { disconnected: true },
    { expected: undefined },
    { expected: { ...expected, revision: 'older-config' } },
  ]) {
    const result = applyProgress({ ...snapshot, ...overrides })
    assert.equal(result.completed, false)
    assert.equal(result.awaitingInventory, true)
  }
})

test('confirms subnet routing directly with AWS even when Terraform reports only aggregate events', () => {
  for (const changes of [
    { route_table_id: null },
    { default_routes: [] },
    { default_routes: [{ ...subnet.default_routes[0], state: 'blackhole' }] },
  ]) {
    const subnets = [subnet, { ...subnet, ...changes, id: 'subnet-c' }]
    const result = applyProgress({ ...snapshot, inventory: { ...inventory, subnets } })
    assert.equal(result.phases.get('subnet'), 'checking')
    assert.equal(result.completed, false)
  }
  const privateSubnet = { ...subnet, id: 'subnet-c', exposure: 'private', map_public_ip_on_launch: false, default_routes: [] }
  const result = applyProgress({ ...snapshot, inventory: { ...inventory, subnets: [subnet, privateSubnet] } })
  assert.equal(result.phases.get('subnet'), 'ready')
  assert.equal(result.phases.get('nat'), 'skipped')
  assert.equal(result.phases.get('alb'), 'skipped')
  assert.equal(result.completed, true)
})

test('waits for enabled NAT and EC2 resources and does not count route tables as expected subnets', () => {
  const configured = { ...expected, resources: [...expected.resources,
    { kind: 'nat_gateway', enabled: true, aws_id: 'nat-a' },
    { kind: 'ec2', enabled: true, aws_id: 'i-c' },
    { kind: 'subnet', enabled: true, aws_id: 'subnet-missing' },
  ] }
  const result = applyProgress({ ...snapshot, expected: configured })
  assert.equal(result.completed, false)
  assert.deepEqual(['subnet', 'nat', 'ec2'].map((id) => result.phases.get(id)), ['checking', 'checking', 'checking'])
  const unknownNat = applyProgress({ ...snapshot, inventory: { ...inventory, gateway_status: { nat_gateways: 'unavailable' } } })
  assert.equal(unknownNat.completed, false)
})

test('counts a stopped managed EC2 without using its instance health check', () => {
  const stopped = { ...inventory.instances[0], state: 'stopped', aws_status_checks: { status: 'observed', instance: 'impaired' } }
  const result = applyProgress({ ...snapshot, inventory: { ...inventory, instances: [stopped] } })
  assert.equal(result.phases.get('ec2'), 'ready')
  assert.equal(result.completed, true)
  for (const state of ['shutting-down', 'terminated']) {
    assert.equal(applyProgress({ ...snapshot, inventory: { ...inventory, instances: [{ ...stopped, state }] } }).completed, false)
  }
})

const configuredAlb = { ...expected, source: 'terraform-state', resources: [
  ...expected.resources, { kind: 'aws_lb', key: 'edge', aws_id: 'alb-a', enabled: true },
  { kind: 'aws_lb_target_group', key: 'group', aws_id: 'targetgroup-a', enabled: true },
], links: [{ kind: 'alb_target_registration', from_key: 'group', to_key: 'i-a' }] }
const registeredAlb = { ...traffic, stack_id: 'amazon', edges: [
  { arn: 'alb-a', state: 'active', groups: [{ arn: 'targetgroup-a', target_type: 'instance' }] },
], health: [{ group_arn: 'targetgroup-a', targets: [{ id: 'i-a', node_id: 'i-a', state: 'unhealthy' }] }],
  probes: [{ status_code: 503 }], probe_error: 'service unavailable' }

test('confirms ALB configuration independently of EC2 and target health and web probes', () => {
  const result = applyProgress({ ...snapshot, expected: configuredAlb, traffic: registeredAlb,
    inventory: { ...inventory, instances: [{ ...inventory.instances[0], state: 'stopped' }] } })
  assert.equal(result.phases.get('alb'), 'ready')
  assert.equal(result.completed, true)
  assert.equal(applyProgress({ ...snapshot, expected: configuredAlb, traffic: registeredAlb,
    inventory: { ...inventory, instances: [...inventory.instances, { id: 'i-other', state: 'pending' }] } }).phases.get('alb'), 'ready')
})

test('rejects a missing expected ALB registration and out-of-scope traffic', () => {
  const complete = (traffic) => applyProgress({ ...snapshot, expected: configuredAlb, traffic }).completed
  const group = registeredAlb.health[0]
  assert.equal(complete({ ...registeredAlb, stack_id: 'ubuntu' }), false)
  assert.equal(complete({ ...registeredAlb, vpc_id: 'vpc-other' }), false)
  assert.equal(complete({ ...registeredAlb, collected_at: before }), false)
  assert.equal(complete({ ...registeredAlb, health: [] }), false)
  assert.equal(complete({ ...registeredAlb, health: [{ ...group, targets: [] }] }), false)
  assert.equal(complete({ ...registeredAlb, health: [{ ...group, targets: [{ ...group.targets[0], node_id: 'i-other', id: 'i-other' }] }] }), false)
  assert.equal(complete({ ...registeredAlb, health: [{ ...group, targets: [{ ...group.targets[0], reason: 'Target.NotRegistered' }] }] }), false)
  const [edge] = registeredAlb.edges
  assert.equal(complete({ ...registeredAlb, edges: [{ ...edge, groups: [] }, { ...edge, arn: 'alb-other' }] }), false)
})

test('verifies matching state IDs on stacks with no recorded Terraform execution', () => {
  const apply = (overrides = {}) => applyProgress({ ...snapshot, run: undefined, expected: configuredAlb, traffic: registeredAlb, ...overrides })
  const observed = apply()
  assert.equal(observed.hasTopology, true)
  assert.deepEqual([...observed.phases.values()], ['ready', 'ready', 'skipped', 'ready', 'ready'])
  assert.equal(observed.completed, false)
  assert.notEqual(apply({ inventory: { ...inventory, instances: [{ id: 'i-unrelated', state: 'running' }] } }).phases.get('ec2'), 'ready')
  assert.notEqual(apply({ inventory: { ...inventory, vpc: { ...inventory.vpc, id: 'vpc-other' } } }).phases.get('ec2'), 'ready')
  assert.notEqual(apply({ traffic: { ...registeredAlb, health: [{ ...registeredAlb.health[0], targets: [] }] } }).phases.get('alb'), 'ready')
  assert.notEqual(apply({ trafficError: true }).phases.get('alb'), 'ready')
  assert.equal(apply({ expected: { ...configuredAlb, links: [] }, traffic: {
    ...registeredAlb, health: [{ ...registeredAlb.health[0], targets: [] }],
  } }).phases.get('alb'), 'ready')
})

test('requires the exact route table association from Terraform state', () => {
  const routeTable = { id: 'rtb-a', default_routes: subnet.default_routes }
  const wrongTable = { ...routeTable, id: 'rtb-b' }
  const settled = { ...inventory, route_tables: [routeTable, wrongTable], subnets: [subnet, { ...subnet, id: 'subnet-c', route_table_id: 'rtb-b' }] }
  const plan = { ...expected, source: 'terraform-state', resources: [
    ...expected.resources,
    { kind: 'route_table', key: 'public', aws_id: 'rtb-a', enabled: true },
  ], links: [{ from_key: 'subnet-c', to_key: 'public', kind: 'subnet_route_table' }] }
  assert.equal(applyProgress({ ...snapshot, inventory: settled, expected: plan }).completed, false)
  assert.equal(applyProgress({ ...snapshot, inventory: { ...settled, subnets: inventory.subnets }, expected: plan, traffic: undefined }).completed, true)
})

test('highlights a latest resource-specific route failure inside a module', () => {
  const address = 'module.network.aws_route_table_association.public["c"]'
  const events = [...run.events, { seq: 4, step: 'apply', status: 'failed', resource_address: address },
    { seq: 3, step: 'apply', status: 'running', resource_address: address }]
  const result = applyProgress({ ...snapshot, run: { ...run, events, status: 'failed' } })
  assert.equal(result.phases.get('subnet'), 'failed')
  assert.equal(result.completed, false)
})

test('verifies a successful VMware apply by VPC and concrete Terraform state IDs', () => {
  const external = { ...run, source: 'vmware-cli', revision: 'external-sha', events: [
    { seq: 1, step: 'plan_verified', status: 'succeeded' },
    { seq: 2, step: 'apply_complete', status: 'succeeded', resource_address: 'aws_vpc.project', aws_id: 'vpc-a' },
  ] }
  const topology = { ...expected, source: 'terraform-state' }
  assert.equal(applyProgress({ ...snapshot, run: external, expected: topology }).completed, true)
  for (const overrides of [
    { expected },
    { expected: { ...topology, stack_id: 'ubuntu' } },
    { run: { ...external, events: [external.events[0], { ...external.events[1], aws_id: 'vpc-other' }] } },
    { inventory: { ...inventory, vpc: { ...inventory.vpc, id: 'vpc-other' } } },
    { inventory: { ...inventory, instances: [] } },
  ]) {
    assert.equal(applyProgress({ ...snapshot, run: external, expected: topology, ...overrides }).completed, false)
  }
})

test('only reuses a terminal detail when the summary still identifies the exact run', () => {
  const summary = { ...run, events: undefined }
  assert.ok(sameCompletedRun(summary, run))
  assert.ok(!sameCompletedRun(summary, summary))
  for (const change of [{ stack_id: 'other' }, { run_id: 'another' }, { status: 'failed' },
    { updated_at: after }, { revision: 'rev-b' }, { result_revision: 'rev-c' }]) {
    assert.ok(!sameCompletedRun({ ...summary, ...change }, run))
  }
  for (const status of ['queued', 'running']) {
    assert.ok(!sameCompletedRun({ ...summary, status }, { ...run, status }))
  }
})
