import assert from 'node:assert/strict'
import { test } from 'node:test'
import { operationGuidance } from '../src/operationGuidance.ts'
import { canRetryTerraformPlanRead, TerraformRequestError, terraformExecutionBlocked, terraformPlanInvalidated } from '../src/features/terraform/terraformActionApi.ts'
import { activeConfiguration, canApprovePlan, configurationChangeCounts, matchesConfigurationPlan, planInput } from '../src/features/terraform/terraformPlanState.ts'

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

test('the configuration selector uses the server selection and only accepts a catalog with one default', () => {
  const standard = { id: 'default', label: '기본 구성' }
  const custom = { id: 'custom', label: '커스텀 구성' }
  assert.equal(activeConfiguration({ configurations: [standard, custom], active_configuration_id: 'custom' }), 'custom')
  assert.equal(activeConfiguration({ configurations: [standard], active_configuration_id: 'retired' }), 'default')
  assert.equal(activeConfiguration({ configurations: [custom], active_configuration_id: 'custom' }), 'custom')
  assert.equal(activeConfiguration({ configurations: [custom], active_configuration_id: 'retired' }), 'custom')
  assert.equal(activeConfiguration({ configurations: [], active_configuration_id: 'retired' }), undefined)
  assert.equal(activeConfiguration({ configurations: [standard, standard], active_configuration_id: 'default' }), undefined)
})

test('configuration Plans belong to the selected source and a confirmed no-op cannot be applied', () => {
  const now = Date.parse('2026-11-29T03:05:00Z') - 1
  const ready = { plan_id: 'preview', status: 'ready', configuration_id: 'custom', expires_at: '2026-11-29T03:05:00Z',
    changes: [{ address: 'aws_instance.web', actions: ['delete', 'create'] }, { address: 'aws_instance.api', actions: ['update'] }] }
  assert.equal(matchesConfigurationPlan(ready, 'custom'), true)
  assert.equal(matchesConfigurationPlan(ready, 'default'), false)
  assert.equal(configurationChangeCounts(ready.changes), '생성 1개 · 수정 1개 · 삭제 1개')
  assert.equal(matchesConfigurationPlan({ ...ready, status: 'no_changes' }, 'custom'), false)
  const noChange = { ...ready, status: 'no_changes', changes: [] }
  assert.equal(matchesConfigurationPlan(noChange, 'custom'), true)
  assert.equal(canApprovePlan(noChange, now), false)
})

test('counts masked plan entries separately and keeps zero totals visible', () => {
  const address = 'module.pool.aws_instance.worker[*]'
  const changes = [
    { address, actions: ['create'] },
    { address, actions: ['delete', 'create'] },
    { address, actions: ['update'] },
    { address, actions: ['read'] },
  ]
  assert.equal(configurationChangeCounts(changes), '생성 2개 · 수정 1개 · 삭제 1개')
  assert.equal(configurationChangeCounts([]), '생성 0개 · 수정 0개 · 삭제 0개')
})

test('only expired or unusable plans lose approval, while guard conflicts refresh execution eligibility', () => {
  for (const code of ['stale_plan', 'revision_conflict', 'plan_not_ready']) {
    const error = new TerraformRequestError(409, code, code)
    assert.equal(terraformPlanInvalidated(error), true, code)
    assert.equal(terraformExecutionBlocked(error), false, code)
    assert.equal(canRetryTerraformPlanRead(error), false, code)
  }
  for (const code of ['state_busy', 'service_busy', 'service_stop_required', 'service_state_unavailable']) {
    const error = new TerraformRequestError(409, code, code)
    assert.equal(terraformPlanInvalidated(error), false, code)
    assert.equal(terraformExecutionBlocked(error), true, code)
    assert.equal(canRetryTerraformPlanRead(error), code.endsWith('_busy'), code)
  }
  assert.equal(terraformPlanInvalidated(new TerraformRequestError(410, 'plan_expired', 'expired')), true)
  assert.equal(terraformPlanInvalidated(new TerraformRequestError(404, 'plan_not_found', 'missing')), true)
  assert.equal(canRetryTerraformPlanRead(new TerraformRequestError(503, 'runner_error', 'unavailable')), true)
})

test('Telegram preparation errors identify the VM settings to correct', () => {
  assert.match(operationGuidance('telegram_invalid').next, /deploy\/\.env/)
  assert.match(operationGuidance('telegram_prefix_mismatch').next, /TELEGRAM_SSM_PREFIX.*telegram_ssm_prefix/)
})
