import assert from 'node:assert/strict'
import { test } from 'node:test'
import { emptyProvisioningTimeline, needsProvisioningWatch, observeProvisioning } from '../src/features/terraform/provisioningTimeline.ts'

const vpc = { id: 'vpc-a', name: 'project network', state: 'available' }
const subnet = { id: 'subnet-a', name: 'private workloads', state: 'available', availability_zone: 'eu-west-1b' }
const server = { id: 'i-app', name: 'workload-x', state: 'running', availability_zone: subnet.availability_zone }

function frame(at, overrides = {}) {
  return { source: 'aws', region: 'eu-west-1', project: 'observed-project', collected_at: new Date(at).toISOString(),
    vpc, subnets: [subnet], instances: [server], ...overrides }
}

function check(node, name, state) {
  return { node_id: node, name, state }
}

const noChecks = new Map()

test('enables fast observation for an empty scope or resources starting up', () => {
  assert.equal(needsProvisioningWatch(frame(1, { vpc: null, subnets: [], instances: [] })), true)
  assert.equal(needsProvisioningWatch(frame(2, { instances: [] })), true)
  assert.equal(needsProvisioningWatch(frame(3, { instances: [{ ...server, state: 'pending' }] })), true)
  assert.equal(needsProvisioningWatch(frame(4)), false)
})

test('records actual AWS and service observations from an empty stack without duplicates', () => {
  let state = observeProvisioning(emptyProvisioningTimeline, frame(1, { vpc: null, subnets: [], instances: [] }), noChecks)
  assert.deepEqual(state.events, [])
  state = observeProvisioning(state, frame(2, { vpc: { ...vpc, state: 'pending' }, subnets: [], instances: [] }), noChecks)
  state = observeProvisioning(state, frame(3, { instances: [{ ...server, state: 'pending' }] }), noChecks)
  const checks = new Map([
    [server.id, [check(server.id, 'FastAPI', 'healthy'), { ...check(server.id, 'Telegraf', 'healthy'), kind: 'collector' }]],
    ['local-vm', [check('local-vm', 'Nginx', 'healthy')]],
  ])
  state = observeProvisioning(state, frame(4), checks, 5)
  state = observeProvisioning(state, frame(6), checks, 7)
  assert.deepEqual(state.events.map(({ kind, name, state, at }) => [kind, name, state, at]), [
    ['vpc', vpc.name, 'pending', 2], ['vpc', vpc.name, 'available', 3],
    ['subnet', subnet.name, 'available', 3], ['instance', server.name, 'pending', 3],
    ['instance', server.name, 'running', 4], ['service', server.name, 'healthy', 5],
  ])
})

test('ignores stale observations and clears AWS history when the VPC changes', () => {
  const state = observeProvisioning(emptyProvisioningTimeline, frame(5), noChecks, 6)
  const checks = new Map([[server.id, [check(server.id, 'FastAPI', 'healthy')]]])
  assert.equal(observeProvisioning(state, frame(3), checks, 4), state)
  assert.equal(observeProvisioning(state, frame(5), checks, 4).events.some(({ kind }) => kind === 'service'), false)
  const next = observeProvisioning(state, frame(7, { vpc: { ...vpc, id: 'vpc-b' }, subnets: [], instances: [] }), checks, 8)
  assert.deepEqual(next.events.map(({ kind, id }) => [kind, id]), [['vpc', 'vpc-b']])
})
