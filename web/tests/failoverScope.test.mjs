import assert from 'node:assert/strict'
import { test } from 'node:test'
import { canStartDemo, sameFailoverScope } from '../src/failoverScope.ts'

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
    const item = { target, standby: { id: 'i-replica' }, service_enabled: true, ec2_enabled: false }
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
