import test from 'node:test'
import assert from 'node:assert/strict'
import { recoveryReport, recoveryRunsByServer, seconds, summaryFigures } from '../src/features/recovery/recoveryReport.ts'
import { recoveryRunLabel } from '../src/features/recovery/manualRecovery.ts'

const stamps = ['52:53.800', '52:54.500', '52:56.800', '53:03.900', '53:15.600', '53:30.400']
const codes = ['queued','preflight','connecting','service_check','target_health_pending','service_recovered']
const events = stamps.map((s, i) => ({ at: '2026-12-13T17:' + s + '+09:00', code: codes[i] }))
const run = {
  run_id: 'sample', instance_id: 'i-test', role: 'api', vpc: 'vpc-test', action: 'restart_fastapi',
  status: 'succeeded', code: codes.at(-1), created_at: events[0].at, updated_at: events.at(-1).at,
  trigger_kind: 'manual', evidence: { server_name: 'api-a', service_state: 'unhealthy', target_states: ['unhealthy'] },
}
test('FastAPI manual recovery intervals add up to the 37 seconds shown in the timeline and reports', () => {
  const report = recoveryReport(run, events, 'stack')
  assert.equal(report.name, 'api-a')
  assert.equal(report.mode, '수동')
  assert.match(recoveryRunLabel(run), /수동.*FastAPI/)
  assert.equal(report.total, 37)
  assert.equal(report.duration, '37초')
  assert.deepEqual(report.rows.map(row => row[2]), ['—',1,2,7,12,15])
  assert.equal(report.rows.slice(1).reduce((sum, row) => sum + row[2], 0), report.total)
  assert.equal(Object.fromEntries(report.details)['처리 시간 (초)'], 37)
  assert.equal(report.evidence.length, 2)
})
test('automatic detection is distinct from queue time and unfinished work has no final duration', () => {
  const sample = { ...run, status: 'running', trigger_kind: 'automatic', evidence: {
    observed_at: run.created_at, first_observed_at: '2026-12-13T08:52:34Z',
  } }
  const report = recoveryReport(sample, [], 'stack')
  assert.equal(report.mode, '자동')
  assert.match(report.detected, /17:52:34/)
  assert.equal(report.name, '이름 미기록')
  assert.equal(report.total, null)
  assert.equal(report.duration, '진행 중')
})
test('EC2 starts do not invent service failures or timing evidence', () => {
  const report = recoveryReport({ ...run, action: 'start_ec2', evidence: undefined }, undefined, 'stack')
  assert.deepEqual(report.evidence, [])
  assert.equal(report.detected, '기록 없음')
  assert.equal(report.span, null)
  assert.equal(seconds('bad', run.created_at), null)
  assert.equal(seconds(run.updated_at, run.created_at), null)
  assert.equal(seconds('2026-12-12T23:59:59.999Z','2026-12-13T00:00:01Z'), 2)
})

test('first observation, wait and processing intervals match the automatic FastAPI example', () => {
  const at = time => '2026-12-13T21:' + time + '+09:00'
  const log = ['47:29','47:30','47:32','47:39','47:51','48:01'].map((time,i) => ({ at: at(time), code: codes[i] }))
  const auto = { ...run, created_at: at('47:29'), updated_at: at('48:01'), trigger_kind: 'automatic',
    evidence: { ...run.evidence, first_observed_at: at('47:12'), server_name: 'api-c' } }
  const result = recoveryReport(auto, log, 'stack')
  assert.equal(result.total, 32)
  assert.equal(result.wait, 17)
  assert.equal(result.span, 49)
  assert.equal(result.rows[0][0], '첫 장애 관측')
  assert.deepEqual(result.rows.map(r => r[2]), ['—',17,1,2,7,12,10])
  assert.equal(recoveryReport({ ...auto, status: 'failed' }, log, 'stack').span, null)
  assert.equal(log.length, 6)
})
test('manual reports do not claim that a preflight timestamp is outage onset', () => {
  const manual = recoveryReport({ ...run, evidence: { observed_at: run.created_at } }, events, 'stack')
  assert.equal(manual.rows[0][0], '접수 전 상태 확인')
  assert.equal(manual.wait, 0)
  assert.equal(manual.span, manual.total)
})
test('summary denominator excludes pending work and includes results requiring verification', () => {
  const summary = { total: 15, succeeded: 11, failed: 1, unverified: 1, mean_seconds: 31.57 }
  assert.deepEqual(summaryFigures(summary), { pending: 2, rate: '84.6%', mean: '31.6초' })
  assert.deepEqual(summaryFigures({ total: 1, succeeded: 0, failed: 0, unverified: 0, mean_seconds: null }),
    { pending: 1, rate: '—', mean: '—' })
})


test('server recovery groups use EC2 IDs and keep latest and failed runs under their own server', () => {
  const later = '2026-12-13T18:00:00+09:00'
  const newest = { ...run, run_id: 'two', created_at: later, status: 'failed', evidence: undefined }
  const differentServer = { ...run, run_id: 'other', instance_id: 'i-other', status: 'verification_required' }
  const [first, second] = recoveryRunsByServer([run, differentServer, newest])
  assert.equal(first.name, 'api-a')
  assert.equal(second.name, 'api-a')
  assert.deepEqual(first.runs.map(({ run_id }) => run_id), ['two', 'sample'])
  assert.deepEqual(second.runs.map(({ run_id }) => run_id), ['other'])
  assert.deepEqual([first.failed, second.failed], [1, 0])
})
