import assert from 'node:assert/strict'
import { test } from 'node:test'
import { canStartDemo, nodeObservation, sameFailoverScope } from '../src/features/incidents/failoverScope.ts'

test('matches the confirmed VPC, EC2 and service independently of their IDs', () => {
  const selections = [
    { vpc_id: 'vpc-first-team', node_id: 'i-first-team', workload: 'web' },
    { vpc_id: 'vpc-second-team', node_id: 'i-second-team', workload: 'db' },
  ]
  for (const selected of selections) {
    assert.equal(sameFailoverScope({ ...selected }, selected), true)
    assert.equal(sameFailoverScope(undefined, selected), false)
    assert.equal(sameFailoverScope({ ...selected, node_id: 'i-old-node' }, selected), false)
    assert.equal(sameFailoverScope({ ...selected, vpc_id: 'vpc-old-vpc' }, selected), false)
    assert.equal(sameFailoverScope({ ...selected, workload: 'api' }, selected), false)
  }
})

test('service and host readiness are independent and require the selected instance', () => {
  for (const workload of ['web', 'api', 'db']) {
    const scope = { vpc_id: 'vpc-team', node_id: 'i-selected', workload }
    const target = { id: scope.node_id }
    const item = { target, autonomous_recovery: true, standby: { id: 'i-replica' }, service_enabled: true, ec2_enabled: false }
    assert.equal(canStartDemo(scope, 'service', { ...item, autonomous_recovery: undefined }), false)
    assert.equal(canStartDemo(scope, 'ec2', { ...item, ec2_enabled: true, autonomous_recovery: false }), false)
    assert.equal(canStartDemo(scope, 'service', item), true)
    assert.equal(canStartDemo(scope, 'ec2', item), false)
    const ec2 = { ...item, service_enabled: false, ec2_enabled: true }
    assert.equal(canStartDemo(scope, 'service', ec2), false)
    assert.equal(canStartDemo(scope, 'ec2', ec2), true)
    assert.equal(canStartDemo(scope, 'service', { ...item, target: { id: 'i-stale' } }), false)
    assert.equal(canStartDemo(scope, 'ec2', { ...ec2, target: null }), false)
    assert.equal(canStartDemo(scope, 'ec2', { ...ec2, standby: target }), workload !== 'db')
    assert.equal(canStartDemo(scope, 'service', { ...item, standby: null }), workload !== 'db')
  }
})

test('node evidence separates the original EC2 from later service responses and other zones', () => {
  const stopped = { target: { id: 'one' }, kind: 'ec2', outage_at: '01' }
  assert.equal(nodeObservation({ ...stopped, outage_at: null }, 'one'), undefined)
  assert.equal(nodeObservation(stopped, 'two'), undefined)
  assert.equal(nodeObservation(stopped, 'one').label, 'EC2 중지 관측')
  const running = { ...stopped, other_response: { node: { id: 'two' }, requested_at: '02' }, ec2_running_at: '03' }
  assert.deepEqual(nodeObservation(running, 'two'), { label: '대체 응답', at: '02' })
  assert.deepEqual(nodeObservation(running, 'one'), { label: 'EC2 실행 확인', at: '03' })
  assert.equal(nodeObservation({ ...running, recovered_response: { requested_at: '04' } }, 'one').label, '응답 복귀')
  const db = { ...stopped, standby: { id: 'two' }, db_promoted_at: '02', db_replica_rejoined_at: '03' }
  assert.equal(nodeObservation(db, 'two').label, 'Primary 승격')
  assert.equal(nodeObservation(db, 'one').label, '복제 재합류')
})
