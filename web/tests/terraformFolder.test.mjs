import test from 'node:test'
import assert from 'node:assert/strict'
import { activeConfiguration, matchesConfigurationPlan, canApprovePlan } from '../src/features/terraform/terraformPlanState.ts'
import { applyProgress } from '../src/features/terraform/terraformProgressState.ts'

test('a folder stack never falls back to a different configuration', () => {
  const catalog = { active_configuration_id: 'lab', configurations: [{ id: 'lab', label: 'lab' }] }
  assert.equal(activeConfiguration(catalog, 'lab'), 'lab')
  assert.equal(activeConfiguration(catalog, 'other'), undefined)
  assert.equal(activeConfiguration(catalog, null), undefined)
  assert.equal(activeConfiguration({ ...catalog, active_configuration_id: 'other' }, 'lab'), undefined)
  assert.equal(activeConfiguration({ ...catalog, configurations: [...catalog.configurations, { id: 'other', label: 'other' }] }, 'lab'), undefined)
  const preview = { plan_id: 'a', configuration_id: 'lab', status: 'planning', changes: [] }
  assert.equal(matchesConfigurationPlan(preview, 'other'), false)
  assert.equal(canApprovePlan(preview, Date.now()), false)
})

test('standalone apply finishes from its own state result without VPC topology', () => {
  const run = { stack_id: 'lab', source: 'dashboard', run_id: '1', status: 'succeeded',
    result_revision: 'rev', events: [{ seq: 1, step: 'apply' }] }
  const base = { stackId: 'lab', terraformOnly: true, run }
  const result = applyProgress(base)
  assert.equal(result.verification, 'confirmed')
  assert.equal(result.awaitingInventory, false)
  assert.equal(result.phases.size, 0)
  assert.notEqual(applyProgress({ ...base, terraformOnly: false }).verification, 'confirmed')
  for (const change of [{ stack_id: 'other' }, { status: 'failed' }, { status: 'running' },
    { result_revision: null }, { events: [{ seq: 1, step: 'destroy' }] }]) {
    assert.equal(applyProgress({ ...base, run: { ...run, ...change } }).completed, false)
  }
})
