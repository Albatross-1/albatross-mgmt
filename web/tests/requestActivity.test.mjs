import assert from 'node:assert/strict'
import { test } from 'node:test'
import { newlyObservedRequests, nodeRequestActivity, parseRequestActivity } from '../src/observations/requestActivity.ts'

const zone = 'ap-northeast-2a'
const node = { id: 'i-current', availability_zone: zone, role: 'web' }
const entry = { node_id: node.id, availability_zone: zone, status: 'observed',
  total: 4, succeeded: 3, last_request_at: '2026-12-12T09:59:55Z', last_status: 200, truncated: false }
const payload = { stack_id: 'demo', vpc_id: 'vpc-test', collected_at: '2026-12-12T10:00:00Z', window_seconds: 300, nodes: [entry] }
const parse = (input = payload) => parseRequestActivity(input, 'demo', 'vpc-test')
const read = (input, current = node) => nodeRequestActivity(parse({ ...payload, nodes: [{ ...entry, ...input }] }), current)

test('requires the active stack and VPC, and displays only a matching Web or API EC2 and AZ', () => {
  assert.equal(parse({ ...payload, stack_id: 'other' }), undefined)
  assert.equal(parse({ ...payload, vpc_id: 'vpc-other' }), undefined)
  assert.equal(parse({ ...payload, nodes: [entry, entry] }), undefined)
  assert.equal(parse({ ...payload, nodes: [{ ...entry, succeeded: 5 }] }), undefined)
  assert.equal(read({}, { ...node, id: 'i-other' }), undefined)
  assert.equal(read({}, { ...node, availability_zone: 'ap-northeast-2c' }), undefined)
  assert.equal(read({}, { ...node, role: 'db' }), undefined)
  const noZone = { availability_zone: null, status: 'not_monitored', total: null, succeeded: null, last_request_at: null, last_status: null }
  assert.equal(read(noZone), undefined)
  assert.equal(read(noZone, { ...node, availability_zone: null }).value, '수집 대상 아님')
  assert.equal(read({}).description, '최근 5분 웹 페이지 조회 · 성공 3건, 전체 4건')
  assert.equal(read({}, { ...node, role: 'api' }).label, '로그인·가입·항목 요청')
})

test('distinguishes a measured zero, unsuccessful requests, partial counts and missing observations', () => {
  assert.equal(nodeRequestActivity(undefined, node), undefined)
  assert.equal(nodeRequestActivity(undefined, node, undefined, true).value, '조회 불가')
  assert.equal(nodeRequestActivity(undefined, { ...node, role: 'db' }, undefined, true), undefined)
  assert.equal(read({ total: 0, succeeded: 0 }).value, '없음')
  assert.equal(read({ succeeded: 0 }).value, '0/4건')
  assert.equal(read({ truncated: true }).value, '3/4건 · 일부')
  assert.equal(read({ total: 0, succeeded: 0, truncated: true }).value, '집계 확인 불가 · 일부')
  assert.equal(read({ status: 'observed', total: null, succeeded: null }).value, '집계 확인 불가')
  assert.equal(read({ status: 'preparing', total: null, succeeded: null }).value, '수집 대기')
  assert.equal(read({ status: 'permission_denied', total: null, succeeded: null }).value, '조회 권한 필요')
  assert.equal(read({ status: 'unavailable', total: null, succeeded: null }).value, '조회 불가')
  assert.equal(read({ status: 'not_monitored', total: null, succeeded: null }).value, '수집 대상 아님')
})

test('does not emphasize the same activity again or flash older samples', () => {
  const first = parse()
  const recent = newlyObservedRequests(first)
  assert.deepEqual([...recent], [node.id])
  assert.equal(nodeRequestActivity(first, node, recent).recentRequest, entry.last_request_at)
  assert.equal(newlyObservedRequests(first, first).size, 0)
  const later = parse({ ...payload, collected_at: '2026-12-12T10:00:20Z' })
  assert.equal(newlyObservedRequests(later).size, 0)
  const newRequest = parse({ ...payload, nodes: [{ ...entry, last_request_at: '2026-12-12T09:59:58Z' }] })
  assert.equal(newlyObservedRequests(newRequest, first).size, 1)
  assert.equal(newlyObservedRequests(first, newRequest).size, 0)
})
