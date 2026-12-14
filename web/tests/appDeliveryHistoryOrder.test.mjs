import assert from 'node:assert/strict'
import test from 'node:test'
import { latestDeliveryJobs, summary } from '../src/features/ansible/appDelivery.ts'

const first = { id: '1', role: 'web', status: 'failed', revision: 'old', updated: '2026-12-13T14:02:00Z' }
const latest = { id: '2', role: 'web', status: 'running', revision: 'new', updated: '2026-12-13T14:04:00Z' }

test('orders deployment history newest first without mutating its current snapshot', () => {
  const jobs = [first, latest]
  assert.deepEqual(latestDeliveryJobs(jobs), [latest, first])
  assert.deepEqual(jobs, [first, latest])
  assert.equal(summary({ role: 'web', enabled: true, version: 1 }, latestDeliveryJobs(jobs)), '배포 중')
})
