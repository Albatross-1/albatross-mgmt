import test from 'node:test'
import assert from 'node:assert/strict'
import { pendingFaults, loadReport } from '../src/features/recovery/drills.ts'
import { recoveryRunLabel } from '../src/features/recovery/manualRecovery.ts'
import { recoveryReport } from '../src/features/recovery/recoveryReport.ts'

const start = '2026-12-13T23:59:40+09:00'
const observed = '2026-12-13T23:59:55+09:00'
const queued = '2026-12-14T00:00:15+09:00'
const finish = '2026-12-14T00:01:05+09:00'
const drill = { run_id: 'drill-id', name: 'web-a', role: 'web', vpc: 'vpc-a', instance_id: 'i-a',
  kind: 'fault', incident_at: start, status: 'waiting', updated_at: start }

test('only unlinked simulations are shown as pending in their own VPC', () => {
  const records = pendingFaults([drill, { ...drill, recovery_id: 'linked' }, { ...drill, vpc: 'old' },
    { ...drill, status: 'recovered' }, { ...drill, kind: 'memory' }], 'vpc-a')
  assert.equal(records.length, 1)
  assert.match(recoveryRunLabel(records[0]), /모의 장애 · 복구 대기/)
  assert.equal(recoveryReport(records[0], [], 'test').rows[0][0], '장애 발생 (중지 확인)')
})

test('linked simulation spans midnight, keeps detection and original recovery stages', () => {
  const run = { ...pendingFaults([drill], 'vpc-a')[0], code: 'service_recovered', run_id: 'real-run',
    status: 'succeeded', created_at: queued, updated_at: finish, trigger_kind: 'automatic' }
  run.evidence.first_observed_at = observed
  const result = recoveryReport(run, [{at: queued, code:'queued'}, {at:finish, code:run.code}], 'test')
  assert.equal(result.total, 50)
  assert.equal(result.span, 85)
  assert.equal(result.timeline.length, 4)
  assert.equal(result.rows[1][0], '첫 장애 관측')
  assert.match(recoveryRunLabel(run), /모의 장애 · 자동/)
  assert.equal(Object.fromEntries(result.details)['시연·점검 ID'], drill.run_id)
})

test('maintenance report separates actual values from targets and requires verified cleanup', () => {
  const load = { ...drill, kind:'combined', settings:{cpu:60, memory:50, seconds:60}, created_at:start,
    status:'completed', code:'finished', recovery_id:'abc', updated_at:finish, samples:[
      {phase:'started', at:start, cpu:12, memory:29, alb:true, service:true},
      {phase:'stopped', at:finish, cpu:20, memory:30, alb:true, service:true},
    ] }
  const report = loadReport(load, 'test')
  assert.equal(report.elapsed, '확인')
  assert.equal(report.rows[1][2], 20)
  assert.equal(Object.fromEntries(report.details)['연결된 복구 ID'], 'abc')
  assert.equal(loadReport({...load, status:'verification_required'}, 'test').elapsed, '미확인')
})

test('server demonstration reports separate restart evidence and original node recovery', () => {
  const run = { action: 'start_ec2', status: 'succeeded', code: 'ec2_recovered', trigger_kind: 'automatic',
    evidence: { origin: 'simulation', incident_at: start }, created_at: observed, updated_at: finish }
  const report = recoveryReport(run, [{ at: observed, code: 'monitor_start' },
    { at: queued, code: 'ec2_running' }, { at: finish, code: 'ec2_recovered' }], 'test')
  assert.equal(report.span, 85)
  assert.match(report.rows[0][3], /EC2 중지/)
  assert.equal(report.rows[1][0], '자동 기동 요청')
  assert.match(report.rows[3][3], /HTTP 200/)
  assert.equal(recoveryRunLabel(run), '모의 장애 · 자동 · EC2 시작')
  assert.equal(recoveryRunLabel({ ...run, trigger_kind: 'manual', evidence: {}, code: 'ec2_started' }), '수동 · EC2 시작')
})
