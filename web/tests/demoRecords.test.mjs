import assert from 'node:assert/strict'
import test from 'node:test'
import { categoryCounts, combineRecords, demoReport, groupDemos } from '../src/features/incidents/demoRecords.ts'
import { recoveryRunsByServer } from '../src/features/recovery/recoveryReport.ts'

const node = { name: 'same', zone: 'az-c', id: 'i-current' }
const peer = { ...node, zone: 'az-a', id: 'i-peer' }
const event = (kind, second, extra = {}) => ({
  run_id: 'run-a', vpc_id: 'vpc-a', target: node, action: 'service', workload: 'web', kind,
  observed_at: '2026-12-15T00:47:' + String(second).padStart(2, '0') + 'Z', ...extra,
})

test('six events are one demo, local recovery does not prove an alternate AZ replied', () => {
  const received = [event('unverified', 17, { message: '다른 AZ 응답 미확인' }),
    event('service_up', 17, { response: { node, http_status: 200 } }), event('systemd_restart', 12),
    event('service_down', 9), event('accepted', 8), event('requested', 8)]
  const grouped = groupDemos(received)
  assert.equal(grouped.length, 1)
  assert.equal(grouped[0].status, 'verification_required')
  const result = demoReport(grouped[0], 'qa')
  assert.match(result.cause, /Nginx 서비스 중지/)
  assert.match(result.recovery, /3초 후 systemd 재시작 확인/)
  assert.equal(Object.fromEntries(result.details)['복구 근거'], result.recovery)
  assert.equal(Object.fromEntries(result.details)['중단 원인'], result.cause)
  assert.equal(result.duration, '9초')
  assert.equal(result.elapsed, '8초')
  assert.equal(result.peer, undefined)
  assert.equal(result.restored.response.http_status, 200)
  assert.equal(result.rows.length, 6)
  assert.equal(result.rows[0][0], '시연 요청')
  assert.equal(result.rows.at(-1)[0], '시연 관측 결과 확인 필요')
  assert.equal(result.detail, '다른 AZ 응답 미확인')
  assert.equal(received[0].kind, 'unverified')
})

test('server demo and Writer evidence are separate from recovery and service records', () => {
  const steps = [event('requested', 1), event('ec2_down', 3), event('db_promoted', 4, { standby: peer }),
    event('db_writer_verified', 6, { db_write: { node: peer, via: { name: 'api' } } }),
    event('ec2_running', 10), event('db_replica_rejoined', 11), event('completed', 12)]
  const [db] = groupDemos(steps.map(row => ({ ...row, action: 'ec2', workload: 'db' })))
  const [service] = groupDemos([event('requested', 8)])
  assert.equal(demoReport(service, 'qa').cause, undefined)
  assert.equal(demoReport(db, 'qa').cause, undefined)
  assert.equal(db.status, 'succeeded')
  assert.equal(service.status, 'running')
  assert.equal(demoReport(db, 'qa').peer.db_write.node.id, 'i-peer')
  assert.equal(demoReport(db, 'qa').elapsed, '8초')
  assert.deepEqual(categoryCounts([db, service, { action: 'restart_fastapi' }, { action: 'start_ec2' }], 3, 4),
    { demoService: 1, demoServer: 1, ec2: 1, service: 1, nginx: 3, database: 4 })
})

test('separate VPCs and same-named servers cannot share records or manufacture missing durations', () => {
  const records = groupDemos([event('failed', 9), event('completed', 8, { vpc_id: 'vpc-old' }),
    event('requested', 5, { target: peer }), event('requested', 4, { run_id: 'another' })])
  assert.equal(records.length, 4)
  const servers = recoveryRunsByServer(records)
  assert.equal(servers.length, 3)
  assert.equal(servers[0].failed, 1)
  assert.equal(servers[0].runs.length, 2)
  assert.equal(servers[1].vpc, 'vpc-old')
  const partial = demoReport(records[1], 'qa')
  assert.equal(partial.duration, '—')
  assert.equal(partial.elapsed, '—')
})

test('a verified server recovery keeps its AZ observations in one demo record', () => {
  const demo = groupDemos([event('requested', 1), event('completed', 12)].map(e => ({ ...e, action: 'ec2' })))
  const run = { action: 'start_ec2', run_id: 'r', code: 'ec2_recovered', trigger_kind: 'automatic',
    instance_id: node.id, vpc: 'vpc-a', status: 'succeeded', evidence: { origin: 'simulation', drill_id: 'run-a' } }
  const records = combineRecords([run], demo)
  assert.equal(records.length, 1)
  assert.equal(records[0].linkedRecovery, 'r')
  assert.match(demoReport(records[0], 'lab').details[1][1], /자동 복구/)
  assert.equal(combineRecords([{ ...run, vpc: 'different' }], demo).length, 2)
  assert.equal(categoryCounts([run, { ...run, action: 'restart_nginx' }], 0, 0).demoService, 1)
})

test('a manual EC2 start is linked only to its drill and records the operator request', () => {
  const demo = groupDemos([event('requested', 1), event('completed', 12)]
    .map(e => ({ ...e, action: 'ec2', manual_start: true })))
  const run = { action: 'start_ec2', run_id: 'r', code: 'ec2_started', trigger_kind: 'manual',
    created_at: event('requested', 6).observed_at, instance_id: node.id, vpc: 'vpc-a',
    status: 'succeeded', evidence: { origin: 'simulation', drill_id: 'run-a' } }
  const records = combineRecords([run], demo)
  assert.equal(records.length, 1)
  assert.deepEqual(records[0].events.map(e => e.kind), ['requested', 'manual_request', 'completed'])
  assert.match(demoReport(records[0], 'lab').details[1][1], /수동 복구/)
  assert.equal(combineRecords([{ ...run, trigger_kind: 'automatic' }], demo).length, 2)
})

test('keeps one manual request from waiting to completion and preserves unrelated records', () => {
  const demos = groupDemos([event('requested', 1), event('manual_request', 9)]
    .map(e => ({ ...e, action: 'ec2', manual_start: true })))
  const run = { action: 'start_ec2', run_id: 'r', code: 'preflight', trigger_kind: 'manual',
    created_at: event('requested', 9).observed_at, instance_id: node.id, vpc: 'vpc-a',
    status: 'running', evidence: { origin: 'simulation', drill_id: 'run-a' } }
  const records = combineRecords([run], demos)
  assert.equal(records.length, 1)
  assert.equal(records[0].events.length, 2)
  assert.equal(records[0].status, 'running')
  assert.match(demoReport(records[0], 'test').detail, /EC2 시작 진행 중/)
  assert.equal(combineRecords([{ ...run, evidence: {} }], demos).length, 2)
  assert.equal(combineRecords([{ ...run, instance_id: 'other' }], demos).length, 2)
  assert.equal(combineRecords([{ ...run, vpc: 'other' }], demos).length, 2)
})
