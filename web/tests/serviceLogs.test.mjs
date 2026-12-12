import assert from 'node:assert/strict'
import { test } from 'node:test'
import { mergeServiceLogHistory, nodeLogServices, parseNodeLogs, parseServiceLogs, serviceLogExpiry, sourcesForNode, withoutSuccessfulHealthChecks } from '../src/features/monitoring/serviceLogs.ts'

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

test('uses the source node ID when present and falls back to exact legacy names only', () => {
  const source = logs.sources[0]
  const identified = { ...source, node: 'new-display-name', node_id: 'i-api-a' }
  const legacy = { ...source, stream: 'stderr' }
  const other = { ...source, node_id: 'i-api-c' }
  const sources = [identified, other, legacy, logs.sources[1]]
  assert.deepEqual(sourcesForNode(sources, { id: 'i-api-a', name: 'api-a' }), [identified, legacy])
  assert.deepEqual(sourcesForNode(sources, { id: 'i-api-a' }), [identified])
  assert.deepEqual(sourcesForNode(sources), sources)
})

test('maps only confirmed service names to log sources', () => {
  assert.deepEqual(nodeLogServices([]), [])
  assert.deepEqual(nodeLogServices(['PostgreSQL', 'FastAPI', 'fastapi']), ['db', 'api'])
  assert.deepEqual(nodeLogServices(['HAProxy', 'Telegraf']), ['proxy'])
})

test('keeps older rows after rotation and uses log IDs to distinguish identical messages', () => {
  const source = { ...logs.sources[0], node_id: 'i-api-a' }
  const line = source.lines[0]
  const first = { ...line, id: '1' }
  const second = { ...line, id: '2' }
  const third = { ...line, id: '3' }
  const initial = mergeServiceLogHistory({ rows: [], snapshotKeys: new Set() }, [{ ...source, lines: [first, second] }])
  const next = mergeServiceLogHistory(initial, [{ ...source, lines: [second, third] }])
  assert.deepEqual(next.rows.map(({ id, position }) => [id, position]), [['1', 1], ['2', 2], ['3', 3]])
  assert.deepEqual(mergeServiceLogHistory(next, [{ ...source, lines: [] }]).rows, next.rows)
})

test('requires the selected stack, node and availability zone for Loki logs', () => {
  const nodeId = 'i-api-a'
  const zone = 'ap-northeast-2a'
  const source = { ...logs.sources[0], node_id: nodeId, lines: [{ ...logs.sources[0].lines[0], id: 'row-1' }] }
  const read = (payload) => parseNodeLogs(payload, 'amazon', nodeId, zone)
  const payload = { stack_id: 'amazon', node_id: nodeId, availability_zone: zone, source: 'loki',
    status: 'observed', reason: null, collected_at: logs.collected_at, sources: [source] }
  assert.deepEqual(read(payload), payload)
  assert.equal(read({ ...payload, stack_id: 'ubuntu' }), undefined)
  assert.equal(read({ ...payload, node_id: 'i-old' }), undefined)
  assert.equal(read({ ...payload, availability_zone: 'ap-northeast-2c' }), undefined)
  assert.equal(read({ ...payload, sources: [{ ...source, node_id: 'i-old' }] }), undefined)
  assert.equal(read({ ...payload, sources: [{ ...source, node_id: null }] }), undefined)
  assert.equal(read({ ...payload, sources: [{ ...source, lines: logs.sources[0].lines }] }), undefined)

  const partial = { ...payload, sources: [source, { ...source, stream: 'stderr', status: 'unavailable', lines: [] }] }
  assert.deepEqual(read(partial)?.sources.map(({ status }) => status), ['ok', 'unavailable'])
  assert.equal(read({ ...payload, sources: [] })?.status, 'observed')
  for (const status of ['preparing', 'unavailable', 'permission_denied', 'not_monitored']) {
    assert.equal(read({ ...payload, status, sources: [] })?.status, status)
  }
})

test('hides successful formatted GET and HEAD health probes while preserving failures and raw log text', () => {
  const nginx = (entry) => `10.0.0.1 - - [12/Dec/2026:11:02:13 +0900] "${entry}`
  const uvicorn = (entry) => `INFO:     10.0.0.2:47126 - "${entry}`
  const probes = [
    nginx('GET /healthz HTTP/1.1" 200 2 "-" "ELB-HealthChecker/2.0"'),
    nginx('HEAD /nginx_status?poll=1 HTTP/2.0" 204 0 "-" "-"'),
    uvicorn('GET /api/v1/utils/health-check/ HTTP/1.1" 200 OK'),
    uvicorn('HEAD /api/v1/utils/db-readiness/ HTTP/1.1" 200 OK'),
    '10.0.0.2:47126 - "GET /api/v1/utils/db-readiness HTTP/2" 200',
  ]
  const remaining = [
    uvicorn('GET /healthz HTTP/1.1" 302 Found'),
    nginx('GET /healthz HTTP/1.1" 503 7 "-" "ELB-HealthChecker/2.0"'),
    uvicorn('GET /api/v1/utils/db-readiness/ HTTP/1.1" 401 Unauthorized'),
    uvicorn('POST /api/v1/utils/health-check/ HTTP/1.1" 200 OK'),
    uvicorn('GET /api/v1/items/?return=/healthz HTTP/1.1" 200 OK'),
    'note about "GET /healthz HTTP/1.1" 200',
    '    <b>original text 2026-12-12T11:12:13Z</b>',
  ]
  const lines = [...probes, ...remaining].map((message, index) => ({ id: String(index), message, timestamp: logs.collected_at }))
  const source = { ...logs.sources[0], lines }
  const failure = logs.sources[1]
  const filtered = withoutSuccessfulHealthChecks([source, failure])
  assert.deepEqual(filtered[0].lines, lines.slice(probes.length))
  assert.deepEqual(filtered[1], failure)
  assert.equal(source.lines.length, probes.length + remaining.length)
})
