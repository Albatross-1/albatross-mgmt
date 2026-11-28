import assert from 'node:assert/strict'
import { test } from 'node:test'
import { parseServiceLogs, serviceLogExpiry } from '../src/serviceLogs.ts'

const logs = {
  stack_id: 'amazon', service: 'api', collected_at: '2026-11-29T03:00:00Z',
  sources: [{ node: 'api-a', stream: 'journal', status: 'ok', lines: [{ timestamp: null, message: '<b>ordinary log text</b>' }] },
    { node: 'api-c', stream: 'journal', status: 'unavailable', lines: [] }],
}

test('validates scope and preserves plain log strings, partial failures and empty sources', () => {
  assert.deepEqual(parseServiceLogs(logs, 'amazon', 'api'), logs)
  assert.deepEqual(parseServiceLogs({ ...logs, sources: [] }, 'amazon', 'api')?.sources, [])
  assert.equal(parseServiceLogs(logs, 'ubuntu', 'api'), undefined)
  assert.equal(parseServiceLogs(logs, 'amazon', 'web'), undefined)
  assert.equal(parseServiceLogs({ ...logs, collected_at: 'invalid' }, 'amazon', 'api'), undefined)
  assert.equal(parseServiceLogs({ ...logs, sources: [{ ...logs.sources[0], lines: [{ message: [] }] }] }, 'amazon', 'api'), undefined)
})

test('marks a snapshot stale 45 seconds after collection', () => {
  assert.equal(serviceLogExpiry(logs.collected_at), Date.parse('2026-11-29T03:00:45Z'))
})
