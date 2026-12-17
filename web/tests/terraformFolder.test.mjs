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

test('새 스택은 직접 폴더를 선택할 때까지 계획 입력이 비어 있다', () => { // 연결 상태와 카탈로그의 불일치도 검증한다
  const folders = [{ id: 'team', label: 'team' }, { id: 'lab', label: 'lab' }] // 관리 구성과 일반 폴더를 함께 표시한다
  const unbound = { configurations: folders, active_configuration_id: null } // 첫 승인 전에는 활성 폴더가 없다
  assert.equal(activeConfiguration(unbound, undefined, true), '') // 목록 순서에 의존하지 않는다
  assert.equal(activeConfiguration({ ...unbound, active_configuration_id: 'team' }, undefined, true), undefined) // 이미 연결된 응답을 거절한다
  assert.equal(activeConfiguration({ ...unbound, configurations: [] }, undefined, true), undefined) // 빈 목록의 계획은 막는다
  assert.equal(activeConfiguration({ ...unbound, configurations: [folders[0], folders[0]] }, undefined, true), undefined) // 중복 ID를 거절한다
}) // 새 스택 검증을 마친다
