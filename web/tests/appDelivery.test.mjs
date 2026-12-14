import assert from 'node:assert/strict'
import test from 'node:test'
import { changes, summary } from '../src/features/ansible/appDelivery.ts'

test('automatic delivery status is per service and opt-in', () => {
  const policy = { role: 'web', enabled: false }
  const job = { role: 'api', status: 'running' }
  assert.equal(summary(policy, [job]), '자동 배포 꺼짐')
  assert.equal(summary({ role: 'api' }, [job]), '배포 중')
  assert.match(summary({ ...policy, enabled: true, reason: 'release_failed' }, [job]), /배포 실패/)
})

test('repeated poll and queued to running do not duplicate alerts', () => {
  const job = { id: 'a', status: 'queued' }
  assert.deepEqual(changes([job], [{ ...job, status: 'running' }]), [])
  const done = { ...job, status: 'succeeded' }
  assert.deepEqual(changes([job], [done]), [done])
  assert.deepEqual(changes([done], [done]), [])
})
