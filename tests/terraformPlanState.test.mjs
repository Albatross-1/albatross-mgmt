import assert from 'node:assert/strict'
import { test } from 'node:test'
import { canApprovePlan, planInput } from '../src/terraformPlanState.ts'

const variables = [{ name: 'ingress_desired_count', label: 'HAProxy 태스크 수', type: 'integer', value: 2, minimum: 2, maximum: 4 }]

test('only server-listed variables with whole values in range are submitted', () => {
  assert.deepEqual(planInput(variables, { ingress_desired_count: '3', unlisted: '100' }), { ingress_desired_count: 3 })
  for (const value of ['', ' ', '3.1', '2e0', '1', '5']) {
    assert.equal(planInput(variables, { ingress_desired_count: value }), undefined)
  }
})

test('approval requires a ready, unexpired plan and supports approved settings with no resource changes', () => {
  const expiry = '2026-11-29T03:05:00Z'
  const now = Date.parse(expiry) - 1
  const ready = { plan_id: 'approved', status: 'ready', expires_at: expiry,
    changes: [{ address: 'aws_ecs_service.ingress', actions: ['update'] }] }
  assert.equal(canApprovePlan(ready, now), true)
  assert.equal(canApprovePlan(ready, now + 1), false)
  assert.equal(canApprovePlan({ ...ready, changes: [] }, now), true)
  for (const update of [{ status: 'planning' }, { status: 'failed' }, { expires_at: undefined }, { expires_at: 'invalid' }]) {
    assert.equal(canApprovePlan({ ...ready, ...update }, now), false)
  }
})
