import assert from 'node:assert/strict'
import { test } from 'node:test'
import { currentOperationRuns, latestOperationSteps, operationRunPollInterval, pollOperationRuns, recoveryOperationRuns } from '../src/features/ansible/operationRuns.ts'

const at = '2026-11-28T01:00:00.000Z'
const rocky = 'albatross-rocky'
const ubuntu = 'albatross-ubuntu'

function event(seq, step, status, node_id = null) {
  return { seq, step, status, observed_at: at, node_id, evidence: null }
}

function run(id, overrides = {}) {
  return {
    run_id: '00112233-4455-4677-8899-' + id.toString(16).padStart(12, '0'),
    kind: 'deploy', inventory_set: rocky, vpc_id: 'vpc-a', status: 'succeeded', updated_at: at, incident_id: null,
    events: [], ...overrides,
  }
}

test('shows concurrent executions and retains the most recent terminal run for an inactive set', () => {
  const old = run(1, { updated_at: '2026-11-28T00:00:00Z' })
  const completed = run(2)
  const parallelA = run(3, { inventory_set: ubuntu, status: 'running' })
  const parallelB = run(4, { inventory_set: ubuntu, status: 'running' })
  const priorUbuntu = run(5, { inventory_set: ubuntu, status: 'failed' })
  assert.deepEqual(currentOperationRuns([priorUbuntu, parallelB, completed, old, parallelA]), [completed, parallelA, parallelB])
  assert.deepEqual(currentOperationRuns([priorUbuntu, completed]), [completed, priorUbuntu])
})

test('renders only observed steps, retaining the highest recorded sequence and explicit skips', () => {
  const events = [
    event(1, 'scap', 'skipped'),
    event(9, 'initial_backup', 'skipped'),
    event(4, 'postgresql', 'succeeded'),
    event(2, 'postgresql', 'running'),
    event(8, 'nginx', 'failed'),
  ]
  assert.deepEqual(latestOperationSteps(events).map(({ step, status }) => [step, status]), [
    ['postgresql', 'succeeded'], ['nginx', 'failed'], ['initial_backup', 'skipped'],
  ])
})

test('ties Ansible recovery to both the exact incident and target EC2 evidence', () => {
  const recovery = { kind: 'recovery', incident_id: 'incident-1' }
  const prepare = event(1, 'prepare_hosts', 'succeeded')
  const restore = event(2, 'restore', 'succeeded', 'i-target')
  const match = run(1, { ...recovery, events: [prepare, restore] })
  const wrongIncident = run(2, { ...recovery, incident_id: 'incident-2', events: [restore] })
  const wrongTarget = run(3, { ...recovery, events: [event(2, 'restore', 'succeeded', 'i-old')] })
  const unknownTarget = run(4, { ...recovery, events: [prepare] })
  const multipleTargets = run(5, { ...recovery, events: [restore, event(3, 'restore', 'running', 'i-other')] })
  const deploy = run(6, { incident_id: recovery.incident_id, events: [restore] })
  const manual = run(7, { ...recovery, incident_id: null, events: [prepare, restore] })
  const otherManual = run(8, { ...recovery, incident_id: null, events: [event(1, 'restore', 'running', 'i-other')] })
  const runs = [wrongIncident, wrongTarget, unknownTarget, multipleTargets, match, deploy, manual, otherManual]
  assert.deepEqual(recoveryOperationRuns(runs, 'incident-1', 'i-target'), [match])
  assert.deepEqual(recoveryOperationRuns(runs, null, 'i-target'), [manual])
})

const flush = () => new Promise((resolve) => setImmediate(resolve))

test('polls the same VPC every five seconds, retaining the snapshot and timestamp until a successful response', async (t) => {
  t.mock.timers.enable({ apis: ['setInterval', 'Date'], now: Date.parse(at) })
  const matching = run(1, { status: 'running' })
  const foreign = run(2, { vpc_id: 'vpc-other' })
  const completed = { ...matching, status: 'succeeded' }
  const responses = [
    Response.json({ runs: [matching, foreign] }), new Response(null, { status: 503 }),
    Response.json({ runs: [{ ...matching, updated_at: 'unknown' }] }),
    Response.json({ runs: [completed] }), Response.json({ runs: [] }),
  ]
  const fetch = t.mock.method(globalThis, 'fetch', async () => responses.shift())
  const snapshots = []
  const stop = pollOperationRuns('vpc-a', (state) => snapshots.push(state))
  t.after(stop)
  await flush()
  assert.deepEqual(snapshots, [{ runs: [matching], checkedAt: Date.parse(at) }])
  assert.equal(fetch.mock.calls[0].arguments[0], '/api/operations/runs?vpc_id=vpc-a')
  t.mock.timers.tick(operationRunPollInterval - 1)
  assert.equal(fetch.mock.callCount(), 1)
  t.mock.timers.tick(1)
  await flush()
  assert.deepEqual(snapshots.at(-1), { ...snapshots[0], disconnected: true })
  t.mock.timers.tick(operationRunPollInterval)
  await flush()
  assert.deepEqual(snapshots.at(-1), { ...snapshots[0], disconnected: true })
  t.mock.timers.tick(operationRunPollInterval)
  await flush()
  assert.deepEqual(snapshots.at(-1), { runs: [completed], checkedAt: Date.parse(at) + 15_000 })
  t.mock.timers.tick(operationRunPollInterval)
  await flush()
  assert.deepEqual(snapshots.at(-1), { runs: [], checkedAt: Date.parse(at) + 20_000 })
})

test('cancels the old VPC request and ignores its late response after the scope changes', async (t) => {
  t.mock.timers.enable({ apis: ['setInterval'] })
  let resolveOld
  let oldSignal
  const newRun = run(1, { vpc_id: 'vpc-b' })
  const fetch = t.mock.method(globalThis, 'fetch', (url, { signal }) => {
    if (url.endsWith('vpc-a')) {
      oldSignal = signal
      return new Promise((resolve) => { resolveOld = resolve })
    }
    return Promise.resolve(Response.json({ runs: [newRun] }))
  })
  const previous = []
  const current = []
  const stopOld = pollOperationRuns('vpc-a', (state) => previous.push(state))
  t.mock.timers.tick(operationRunPollInterval)
  assert.equal(fetch.mock.callCount(), 1, 'in-flight requests should not overlap')
  stopOld()
  assert(oldSignal.aborted)
  const stopNew = pollOperationRuns('vpc-b', (state) => current.push(state))
  t.after(stopNew)
  resolveOld(Response.json({ runs: [run(2)] }))
  await flush()
  assert.equal(previous.length, 0)
  assert.deepEqual(current[0].runs, [newRun])
})
