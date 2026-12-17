import assert from 'node:assert/strict'
import { test } from 'node:test'
import { resultLabel, resultSteps } from '../src/features/incidents/failoverPresentation.ts'

const node = { id: 'i-1', zone: 'az-c', name: 'app-c' }
const peer = { id: 'i-2', zone: 'az-a', name: 'app-a' }
const at = n => `2026-12-12T12:05:0${n}.000Z`
const web = {
  phase: 'unverified', workload: 'web', kind: 'ec2', target: node,
  outage_at: at(1), monitor_start_at: at(3), monitor_zone: 'az-c', ec2_running_at: at(4),
  recovered_response: { node, requested_at: at(5), http_status: 200 },
}

test('return of one node does not prove other AZ traffic or overall success', () => {
  assert.equal(resultLabel(web), '응답 복귀 · 다른 AZ 응답 미확인')
  assert.equal(resultLabel({ ...web, phase: 'failed' }), '시연 실패')
  assert.equal(resultLabel({ ...web, phase: 'restoring' }), '복구 확인 중')
  assert.equal(resultLabel({ ...web, outage_at: null }), '결과 확인 필요')
  assert.equal(resultLabel({ ...web, recovered_response: null }), '결과 확인 필요')
  assert.equal(resultLabel({ ...web, other_response: { node: peer } }), '결과 확인 필요')
  assert.equal(resultLabel({ ...web, kind: 'service', workload: 'api' }), '응답 복귀 · 다른 AZ 응답 미확인')
})

test('detail preserves actual time order and identifies the responding AZ', () => {
  const switched = { ...web, phase: 'completed', other_response: { node: peer, requested_at: at(2), http_status: 204 } }
  assert.equal(resultLabel(switched), '전환·복구 확인')
  const steps = resultSteps(switched)
  assert.deepEqual(steps.map(s => s.at), [1,2,3,4,5].map(at))
  assert.equal(steps[1].note, 'app-a · az-a · HTTP 204')
  assert.equal(steps[2].note, 'az-c')
  assert.equal(steps[4].note, 'app-c · az-c · HTTP 200')
  assert.deepEqual(resultSteps({ target: node }), [])
})

test('DB recovery and primary switch are distinct', () => {
  const db = { phase: 'unverified', workload: 'db', kind: 'service', target: node, standby: peer, outage_at: at(1) }
  assert.equal(resultLabel({ ...db, db_primary_returned_at: at(2) }), '기존 Primary 복귀 · 전환 미확인')
  assert.equal(resultLabel({ ...db, db_promoted_at: at(2) }), '결과 확인 필요')
  const steps = resultSteps({ ...db, db_promoted_at: at(2), db_write: { node: peer, via: node, observed_at: at(3) }, db_replica_rejoined_at: at(4) })
  assert.deepEqual(steps.map(s => s.label), ['중지 관측', 'Primary 승격', '쓰기 확인', '복제 재합류'])
})

test('dispatch acceptance is not evidence of an outage or a leader change', () => {
  const accepted = { phase: 'running', target: node, workload: 'db', kind: 'ec2', accepted_at: at(1), outage_at: null }
  assert.equal(resultLabel(accepted), '중지 접수 · 상태 확인 중')
  assert.equal(resultSteps(accepted).length, 0)
  assert.equal(resultLabel({ ...accepted, phase: 'requested', accepted_at: null }), '요청 확인 중')
  assert.equal(resultLabel({ ...accepted, outage_at: at(2) }), '시연 중')
})

test('manual EC2 progress moves from operator wait to startup and verification', () => {
  const waiting = { kind: 'ec2', target: node, phase: 'restoring', manual_start: true, outage_at: at(1) }
  assert.match(resultLabel(waiting), /EC2 시작을 누르세요/)
  const accepted = { ...waiting, restore_requested_at: at(2) }
  assert.match(resultLabel(accepted), /수동 시작 접수/)
  assert.equal(resultSteps(accepted)[1].label, '운영자가 EC2 시작 요청')
  assert.equal(resultLabel({ ...accepted, ec2_running_at: at(4) }), '복구 확인 중')
  assert.equal(resultLabel({ ...accepted, phase: 'completed' }), '전환·복구 확인')
})
