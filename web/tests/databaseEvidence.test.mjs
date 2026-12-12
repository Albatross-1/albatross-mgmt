import assert from 'node:assert/strict'
import { test } from 'node:test'
import { databaseEvidence } from '../src/features/overview/databaseEvidence.ts'

const api = { id: 'i-api', role: 'api', name: 'orders-api', availability_zone: 'eu-west-1b' }
const web = { id: 'i-web', role: 'web' }
const primary = { id: 'i-db', role: 'db' }
const restore = { id: 'i-restore', role: 'db_restore' }
const instances = [api, web, primary, restore]
const recovery = { target_id: restore.id, phase: 'dns_active', updated_at: '2026-11-26T00:00:03Z' }

function observation(overrides = {}) {
  return {
    outcome: 'observed', node_id: api.id, database_state: 'connected', database_node_id: restore.id,
    status_code: 200, started_at: '2026-11-26T00:00:04Z', ...overrides,
  }
}

function snapshot(...probes) {
  return { collected_at: '2026-11-26T00:00:05Z', probes }
}

test('uses the request start to exclude pre-cutover responses from both recovery and node confirmations', () => {
  const delayed = observation({ started_at: '2026-11-26T00:00:02Z' })
  const legacy = observation({ started_at: undefined })
  assert.deepEqual(databaseEvidence(snapshot(delayed, legacy), instances, recovery), { checks: [], connections: [] })
  assert.equal(databaseEvidence(snapshot(legacy), instances, null).checks[0].database, restore)
  assert.equal(databaseEvidence(snapshot(legacy), instances, null).connections.length, 0)
})

test('holds recovery confirmation while the recovery journal has not been read', () => {
  const result = databaseEvidence(snapshot(observation(), observation({ database_node_id: primary.id })), instances, undefined)
  assert.deepEqual(result.connections.map(({ database }) => database.id), [primary.id])
})

test('an identified database is not evidence of recovery without the matching journal', () => {
  for (const record of [null, { ...recovery, target_id: 'i-some-other-restore' }]) {
    const result = databaseEvidence(snapshot(observation()), instances, record)
    assert.equal(result.checks[0].state, 'connected')
    assert.deepEqual(result.connections, [])
  }
})

test('waits for a successful, identified FastAPI request after the DNS change', () => {
  for (const phase of ['restoring', 'switching_dns', 'dns_failed']) {
    assert.equal(databaseEvidence(snapshot(observation()), instances, { ...recovery, phase }).connections.length, 0)
  }
  const { checks, connections } = databaseEvidence(snapshot(
    observation({ node_id: web.id }),
    observation({ status_code: 503 }),
    observation({ database_state: 'unavailable', database_node_id: null, status_code: 503 }),
    observation({ database_node_id: primary.id }),
    observation(),
  ), instances, recovery)
  assert.deepEqual(checks.map(({ state }) => state), ['unidentified', 'unavailable', 'connected', 'connected'])
  assert.deepEqual(connections.map(({ app, database, at }) => [app.name, database.id, at]), [
    [api.name, primary.id, '2026-11-26T00:00:04Z'], [api.name, restore.id, '2026-11-26T00:00:04Z'],
  ])
  assert.equal(databaseEvidence(snapshot(observation()), instances, { ...recovery, phase: 'dns_observed' }).connections[0].database, restore)
})
