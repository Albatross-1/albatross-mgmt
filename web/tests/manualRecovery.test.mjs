import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  canStartEc2, recoveryActionForDetails, recoveryPath, recoveryReason, recoveryRunLabel, recoveryRunMessage, saveRecoveryPolicy, saveServerMode, submitRecovery,
} from '../src/features/recovery/manualRecovery.ts'

test('saves maintenance for the chosen EC2 and VPC and labels automatic jobs', async (t) => {
  const policy = { auto_restart: true, maintenance: true, revision: 2, automatic_available: true }
  const request = t.mock.method(globalThis, 'fetch', async () => Response.json(policy))
  await saveRecoveryPolicy('team web', 'i-0123456789abcdef0', 'vpc-test', policy)
  const [url, options] = request.mock.calls[0].arguments
  assert.equal(url, '/api/stacks/team%20web/recovery/targets/i-0123456789abcdef0/policy')
  assert.equal(options.method, 'PUT')
  assert.deepEqual(JSON.parse(options.body), { vpc: 'vpc-test', auto_restart: true, maintenance: true, revision: 2 })
  assert.equal(recoveryRunLabel({ action: 'restart_nginx', trigger_kind: 'automatic' }), '자동 · Nginx 재시작')
})

test('shows only EC2 start for stopped database members and preserves Web and API actions', () => {
  for (const role of ['db', 'db_standby']) {
    assert.equal(recoveryActionForDetails(role, 'stopped'), 'start_ec2')
    for (const state of ['running', 'stopping', 'pending']) {
      assert.equal(recoveryActionForDetails(role, state), 'start_patroni')
    }
  }
  assert.equal(recoveryActionForDetails('db_restore', 'stopped'), undefined)
  assert.equal(recoveryActionForDetails('etcd', 'stopped'), undefined)
  assert.equal(recoveryActionForDetails('monitoring', 'stopped'), undefined)
  assert.equal(recoveryActionForDetails('web', 'running'), 'restart_nginx')
  assert.equal(recoveryActionForDetails('api', 'running'), 'restart_fastapi')
  assert.equal(recoveryActionForDetails('web', 'stopped'), 'start_ec2')
  assert.equal(recoveryActionForDetails('api', 'stopped'), 'start_ec2')
})

test('sends the chosen instance and action with a stable request key', async (t) => {
  const response = { run_id: 'run-1', status: 'queued' }
  const request = t.mock.method(globalThis, 'fetch', async () => Response.json(response, { status: 202 }))
  const args = ['team web', 'i-0123456789abcdef0', 'restart_nginx', 'request-key']
  assert.deepEqual(await submitRecovery(...args), response)
  assert.deepEqual(await submitRecovery(...args), response)
  assert.equal(recoveryPath(args[0]), '/api/stacks/team%20web/recovery')
  for (const call of request.mock.calls) {
    const [url, options] = call.arguments
    assert.equal(url, '/api/stacks/team%20web/recovery/runs')
    assert.equal(options.headers['Idempotency-Key'], 'request-key')
    assert.deepEqual(JSON.parse(options.body), { instance_id: args[1], action: args[2] })
  }
})

test('shows the server rejection and distinguishes readiness from completion', async (t) => {
  t.mock.method(globalThis, 'fetch', async () => Response.json({ detail: { message: '대상 상태 변경' } }, { status: 409 }))
  await assert.rejects(submitRecovery('stack', 'node', 'start_ec2', 'key'), /대상 상태 변경/)
  assert.match(recoveryReason('manual_start_disabled'), /수동 시작/)
  assert.match(recoveryRunMessage({ status: 'running', code: 'ec2_checks_pending' }), /대기 중/)
  assert.match(recoveryRunMessage({ status: 'verification_required', code: 'target_health_timeout' }), /확인해야/)
})

test('rejects unreadable or empty successes without retrying a mutation', async (t) => {
  const request = t.mock.method(globalThis, 'fetch', async () => new Response('<html>'))
  await assert.rejects(submitRecovery('stack', 'node', 'restart_nginx', 'key'), /복구 응답/)
  request.mock.mockImplementation(async () => Response.json(null))
  await assert.rejects(saveRecoveryPolicy('stack', 'node', 'vpc', { revision: 1 }), /복구 응답/)
  assert.equal(request.mock.callCount(), 2)
  for (const { arguments: [, init] } of request.mock.calls) {
    assert.equal(init.credentials, 'same-origin')
    assert.equal(init.cache, 'no-store')
  }
})

test('server switch sends only the selected VPC and expected mode', async (t) => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({}))
  for (const expected of ['automatic', 'manual']) {
    await saveServerMode('team web', 'i-123', 'vpc-test', expected)
    const [path, init] = fetch.mock.calls.at(-1).arguments
    assert.equal(path, '/api/stacks/team%20web/recovery/targets/i-123/server-policy')
    assert.equal(init.method, 'PUT')
    assert.deepEqual(JSON.parse(init.body), { vpc: 'vpc-test', expected, automatic: expected === 'manual' })
  }
})

test('only an eligible manual EC2 start remains available during a demo-only lock', () => {
  const target = { action: 'start_ec2', manual_demo_id: 'demo', server_mode: 'manual', reason: null }
  assert.equal(canStartEc2(target, true, true), true)
  assert.equal(canStartEc2(target, true, false), false)
  assert.equal(canStartEc2({ ...target, reason: 'deployment_busy' }, true, true), false)
  assert.equal(canStartEc2({ ...target, action: 'restart_nginx' }, true, true), false)
  assert.equal(canStartEc2({ ...target, server_mode: 'automatic' }, true, true), false)
  assert.equal(canStartEc2({ ...target, manual_demo_id: null }, true, true), false)
  assert.equal(canStartEc2({ ...target, manual_demo_id: null }, false, false), true)
})

test('binds a manual EC2 request to the reviewed demo only', async (t) => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({}))
  await submitRecovery('test', 'i-a', 'start_ec2', 'op', 'demo')
  assert.deepEqual(JSON.parse(fetch.mock.calls[0].arguments[1].body),
    { instance_id: 'i-a', action: 'start_ec2', demo_id: 'demo' })
  await submitRecovery('test', 'i-a', 'start_ec2', 'op2')
  assert.deepEqual(JSON.parse(fetch.mock.calls[1].arguments[1].body), { instance_id: 'i-a', action: 'start_ec2' })
})
