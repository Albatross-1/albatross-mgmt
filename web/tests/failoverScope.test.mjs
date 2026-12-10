import assert from 'node:assert/strict'
import { test } from 'node:test'
import { sameFailoverScope } from '../src/failoverScope.ts'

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
