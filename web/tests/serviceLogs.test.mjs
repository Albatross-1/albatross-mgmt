import assert from 'node:assert/strict'
import { test } from 'node:test'
import { mergeServiceLogHistory, parseNodeLogs, parseServiceLogs, serviceLogExpiry, withoutSuccessfulHealthChecks } from '../src/features/monitoring/serviceLogs.ts'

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

test('EC2 logs never use a legacy VMware name to infer the selected instance', () => {
  const response = { ...logs, source: 'loki', node_id: 'i-web', availability_zone: 'ap-northeast-2a',
    status: 'observed', reason: null, sources: [{ ...logs.sources[0], node: 'i-web',
      lines: [{ id: 'a', timestamp: null, message: 'sample' }] }] }
  assert.equal(parseNodeLogs(response, 'amazon', 'i-web', 'ap-northeast-2a'), undefined)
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

test('Telegraf가 감싼 요청도 정상 헬스체크만 숨기고 실패와 업무 로그 원문은 보존한다', () => {
  const web = '127.0.0.1 - - [17/Dec/2026:19:48:30 +0900]'
  const api = '10.0.0.1:5000 - - [2026-12-17 19:48:30.123+09:00]'
  const messages = [
    web + ' \\"GET /healthz HTTP/1.1\\" 200 3 \\"-\\" \\"ELB-HealthChecker/2.0\\"',
    web + ' \\"HEAD /nginx_status?poll=1 HTTP/2\\" 204 0',
    api + ' \\"GET /api/v1/utils/health-check/ HTTP/1.1\\" 200 OK',
    'INFO:     127.0.0.1:47126 - \\"GET /api/v1/utils/db-readiness HTTP/1.1\\" 200 OK',
    web + ' \\"GET /healthz HTTP/1.1\\" 302 Found',
    api + ' \\"GET /api/v1/utils/health-check/ HTTP/1.1\\" 401 Unauthorized',
    web + ' \\"GET /nginx_status HTTP/1.1\\" 503 unavailable',
    api + ' \\"HEAD /api/v1/utils/db-readiness HTTP/1.1\\" 500',
    web + ' \\"POST /healthz HTTP/1.1\\" 200 OK',
    web + ' \\"GET /healthz-more HTTP/1.1\\" 200 OK',
    web + ' \\"GET /?next=/healthz HTTP/1.1\\" 200 OK',
    'retry \\"GET /healthz HTTP/1.1\\" 200 OK',
  ]
  const lines = messages.map((message, index) => ({ id: String(index), message, timestamp: logs.collected_at }))
  const [visible] = withoutSuccessfulHealthChecks([{ ...logs.sources[0], lines }])
  assert.deepEqual(visible.lines, lines.slice(4))
  assert.deepEqual(lines.map(line => line.message), messages)
})
