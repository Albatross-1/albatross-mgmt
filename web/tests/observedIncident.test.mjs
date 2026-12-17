import { test } from 'node:test'
import assert from 'node:assert/strict'
import { describe, observedRows, validHistory } from '../src/features/incidents/observedIncident.ts'

const stamp = '2026-10-31T00:06:22Z'
const event = { code: 'instance_impaired', source: 'EC2', at: stamp }
const incident = { id: 'first', stack_id: 'lab', vpc_id: 'vpc-12345678', instance_id: 'i-00000001',
  signal: 'ec2', category: 'incident', role: 'monitoring', name: 'renamed', region: 'test', phase: 'open',
  updated_at: stamp, detected_at: stamp, events: [event], pressure: {} }

test('server health evidence and recovery evidence stay separate', () => {
  assert.match(describe(incident).title, /모니터링 서버/)
  assert.equal(describe(incident).state, '복구 미확인')
  assert.match(observedRows(incident).flat().join(' '), /실제 장애/)
  const recovered = { ...incident, phase: 'recovered', events: [event, { ...event, code: 'checks_ok' }] }
  assert.equal(describe(recovered).state, 'EC2 상태 검사 통과')
  assert.match(describe(recovered).title, /검사 실패/)
})

test('only sustained high load suggests overload and EC2 termination is never attributed to it', () => {
  const pressure = { cpu: { peak: 96, samples: 4, sustained: true } }
  assert.match(describe({ ...incident, pressure }).suspected, /CPU 과부하 의심/)
  assert.equal(describe(incident).suspected, '')
  const stopped = { ...incident, pressure, events: [{ ...event, code: 'terminated' }], phase: 'terminated' }
  assert.doesNotMatch(describe(stopped).suspected, /과부하 의심/)
  assert.match(describe(stopped).state, /재구성/)
})

test('a failed service probe is not evidence of a process exit or simulated stop', () => {
  const down = { ...incident, signal: 'FastAPI', role: 'api', events: [{ ...event, code: 'down', source: 'Telegraf' }] }
  const result = Object.fromEntries(observedRows(down))
  assert.match(result['중단 원인'], /원인 미확정/)
  assert.doesNotMatch(result['중단 원인'], /모의|과부하|강제 종료/)
  assert.equal(describe({ ...down, category: 'planned' }).cause, undefined)
  assert.equal(describe({ ...down, category: 'telemetry' }).cause, undefined)
})

test('stale stack or VPC responses cannot leak into selected records', () => {
  const result = { stack_id: 'lab', vpc_id: incident.vpc_id, records: [incident] }
  assert.ok(validHistory(result, 'lab', incident.vpc_id))
  assert.ok(!validHistory(result, 'other', incident.vpc_id))
  assert.ok(!validHistory(result, 'lab', 'vpc-88888888'))
  assert.ok(!validHistory({ ...result, records: [{ ...incident, stack_id: 'other' }] }, 'lab', incident.vpc_id))
  assert.ok(validHistory({ ...result, vpc_id: null }, 'lab', null))
})

test('planned activity and telemetry never render as a real outage', () => {
  for (const category of ['planned', 'telemetry']) {
    const item = { ...incident, category }
    assert.doesNotMatch(observedRows(item).flat().join(' '), /실제 장애/)
  }
})
