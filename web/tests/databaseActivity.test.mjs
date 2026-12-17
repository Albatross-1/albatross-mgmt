import test from 'node:test'
import assert from 'node:assert/strict'
import { databaseRows, readActivity } from '../src/features/monitoring/databaseActivity.ts'
import { parseNodeLogs } from '../src/features/monitoring/serviceLogs.ts'

const sample = { role: 'secondary', received_lsn: '0/300', replay_lsn: '0/250', pending_bytes: 176,
  replication: 'streaming', observed_at: '2026-12-17T12:29:01Z', last_replayed_at: '2026-12-17T12:28:59Z', sql_logging: true }
const snapshot = { stack_id: 'test', node_id: 'i-a', availability_zone: 'zone-a', source: 'loki',
  status: 'observed', reason: null, collected_at: '2026-12-17T12:29:12Z', database: sample, sources: [] }

test('현재 노드와 AZ가 일치하는 경우에만 최근 PostgreSQL 관측을 읽는다', () => {
  const parse = (data) => parseNodeLogs(data, 'test', 'i-a', 'zone-a')
  assert.deepEqual(parse(snapshot).database, sample)
  for (const invalid of [{stack_id:'alt'}, {node_id:'i-b'}, {availability_zone:'zone-c'}]) {
    assert.equal(parse({...snapshot,...invalid}), undefined)
  }
  for (const invalid of [{role:'writer'}, {received_lsn:'bad'}, {replication:'not-ready'}, {pending_bytes:-1},
    {observed_at:'2026-12-17T12:28:26Z'}, {observed_at:'2026-12-17T12:30:00Z'}]) {
    assert.equal(readActivity({...sample,...invalid}, snapshot.collected_at), undefined)
  }
  assert.equal(parse({...snapshot,database:null}).database, undefined)
})

test('스트림이 다른 SQL과 WAL도 시간 순으로 표시하고 비우기 기준 순번은 유지한다', () => {
  const rows = [12, 9, 9, 11].map((n,i)=>({timestamp:'2026-12-17T12:29:' + String(n).padStart(2,'0') + 'Z',position:i+1}))
  assert.deepEqual(databaseRows(rows).map(row=>row.position), [2,3,4,1])
  assert.equal(rows[0].position,1)
})
