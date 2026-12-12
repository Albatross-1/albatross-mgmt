import assert from 'node:assert/strict'
import test from 'node:test'
import { operationGuidance } from '../src/operationGuidance.ts'

test('distinguishes an unpublished worker index from a stale or unreadable one', () => {
  assert.match(operationGuidance('worker_index_missing').reason, /아직/)
  assert.match(operationGuidance('worker_stale').reason, /1분/)
  assert.match(operationGuidance('worker_index_invalid').reason, /읽을 수 없/)
})

test('distinguishes an unregistered stack from a replaced VPC', () => {
  assert.match(operationGuidance('worker_unregistered').reason, /스택이 없/)
  assert.match(operationGuidance('worker_scope_changed').reason, /VPC/)
  assert.match(operationGuidance('state_changed').next, /새로고침/)
})

test('origin configuration and permission failures have separate remedies', () => {
  assert.match(operationGuidance('origin_conflict', null, 403).next, /같은 브라우저 주소/)
  assert.match(operationGuidance('origin_invalid').next, /포트/)
  assert.match(operationGuidance(null, null, 403).reason, /권한/)
})

test('an older API can still explain a disabled workflow', () => {
  assert.match(operationGuidance('workflow_disabled').reason, /배포 버전/)
  assert.equal(operationGuidance('new_reason', '서버 안내', 503).reason, '서버 안내')
})
