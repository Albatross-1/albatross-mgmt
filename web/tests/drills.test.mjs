import test from 'node:test'
import assert from 'node:assert/strict'
import { recoveryHistoryRuns, loadReport } from '../src/features/recovery/drills.ts'
import { recoveryRunLabel } from '../src/features/recovery/manualRecovery.ts'
import { recoveryReport } from '../src/features/recovery/recoveryReport.ts'

const start = '2026-12-13T23:59:40+09:00'
const observed = '2026-12-13T23:59:55+09:00'
const queued = '2026-12-14T00:00:15+09:00'
const finish = '2026-12-14T00:01:05+09:00'
const drill = { run_id: 'drill-id', name: 'web-a', role: 'web', vpc: 'vpc-a', instance_id: 'i-a',
  kind: 'fault', incident_at: start, status: 'waiting', updated_at: start }

test('only unlinked simulations are shown as pending in their own VPC', () => {
  const records = recoveryHistoryRuns([], [drill, { ...drill, recovery_id: 'linked' }, { ...drill, vpc: 'old' },
    { ...drill, status: 'recovered' }, { ...drill, kind: 'memory' }], 'vpc-a')
  assert.equal(records.length, 1)
  assert.match(recoveryRunLabel(records[0]), /모의 장애 · 복구 대기/)
  assert.equal(recoveryReport(records[0], [], 'test').rows[0][0], '장애 발생 (중지 확인)')
})

test('linked simulation spans midnight, keeps detection and original recovery stages', () => {
  const run = { ...recoveryHistoryRuns([], [drill], 'vpc-a')[0], code: 'service_recovered', run_id: 'real-run',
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

const requested = '2026-12-13T23:59:37+09:00'
const confirmed = '2026-12-14T00:00:10+09:00'
const apiDrill = { ...drill, role: 'api', name:'api-c', created_at:requested, samples:[{ at:start, service:false }] }
const apiRun = { run_id:'recovery-id', instance_id:drill.instance_id, vpc:drill.vpc, role:'api', action:'restart_fastapi',
  code:'service_recovered', status:'succeeded', created_at:queued, updated_at:finish, trigger_kind:'automatic',
  evidence:{ origin:'simulation', incident_at:start, drill_id:drill.run_id, first_observed_at:observed,
    observed_at:confirmed, service_state:'unhealthy', ec2_state:'running', target_states:['unhealthy'] } }

test('linked service stop keeps request, two observed failures, queue and recovery in order', () => {
  const history = recoveryHistoryRuns([apiRun], [apiDrill], drill.vpc)
  assert.equal(history.length, 1)
  const events = Object.freeze([{ at:queued, code:'queued' }, { at:finish, code:'service_recovered' }])
  const report = recoveryReport(history[0], events, 'test')
  assert.match(report.cause, /모의 중지.*FastAPI/)
  assert.match(report.stop, /systemctl stop fastapi\.service.*inactive/)
  assert.deepEqual(report.timeline.map(row => row.code),
    ['drill_requested', 'observed', 'detected', 'confirmed', 'queued', 'service_recovered'])
  assert.deepEqual(report.rows.map(row => row[2]), ['—', 3, 15, 15, 5, 50])
  assert.equal(report.span, 85)
  const details = Object.fromEntries(report.details)
  assert.equal(details['중단 원인'], report.cause)
  assert.equal(details['중지 근거'], report.stop)
  assert.equal(details['접수 당시 EC2'], '실행 중')
  assert.equal(details['접수 당시 ALB'], '응답 실패')
  assert.equal(apiRun.evidence.drill_requested_at, undefined)
  assert.deepEqual(recoveryReport(recoveryHistoryRuns(history, [], drill.vpc)[0], events, 'test'), report)
})

test('wrong scope, mismatched stops or repeated samples never add evidence to a recovery', () => {
  for (const patch of [{vpc:'old'}, {role:'web'}, {instance_id:'i-b'}, {kind:'memory'},
      {recovery_id:'other'}, {run_id:'other'}, {incident_at:queued}]) {
    const history = recoveryHistoryRuns([apiRun], [{ ...apiDrill, status:'recovered', ...patch }], drill.vpc)
    assert.equal(history.length, 1)
    assert.equal(history[0].evidence.drill_requested_at, undefined)
    assert.equal(recoveryReport(history[0], [], 'test').stop, undefined)
  }
  const report = recoveryReport({ ...apiRun, evidence:{ ...apiRun.evidence, drill_requested_at:finish,
    observed_at:observed } }, [], 'test')
  assert.equal(report.timeline.some(s => ['confirmed','drill_requested'].includes(s.code)), false)
  assert.equal(recoveryHistoryRuns([apiRun], [apiDrill], 'old').length, 0)
})

test('pending and externally restored services show verified facts without inventing a repair job', () => {
  const [pending] = recoveryHistoryRuns([], [{ ...apiDrill, role:'web' }], drill.vpc)
  const report = recoveryReport(pending, [], 'test')
  assert.match(report.stop, /nginx\.service/)
  assert.deepEqual(report.timeline.map(s => s.code), ['drill_requested','service_down'])
  assert.deepEqual(report.evidence, [])
  const [external] = recoveryHistoryRuns([], [{ ...apiDrill, role:'db', status:'external', updated_at:finish }], drill.vpc)
  const restored = recoveryReport(external, undefined, 'test')
  assert.match(restored.stop, /patroni\.service/)
  assert.match(restored.cause, /PostgreSQL/)
  assert.equal(restored.mode, '복구 방법 미확인')
  assert.equal(restored.span, 85)
  assert.equal(restored.rows.at(-1)[0], '정상 응답 확인')
  assert.doesNotMatch(JSON.stringify(restored), /ALB|복구 접수|자동 복구|수동 복구/)
})

test('a failure during a load test or real outage is not proof of its cause', () => {
  for (const origin of ['maintenance', undefined]) {
    const { drill_id, ...evidence } = apiRun.evidence
    const report = recoveryReport({ ...apiRun, evidence:{ ...evidence, origin,
      incident_at:origin ? start : undefined, service_stop_confirmed:true } }, [], 'test')
    assert.match(report.cause, /원인 미확정/)
    assert.equal(report.stop, undefined)
    assert.doesNotMatch(JSON.stringify(report), /모의 중지|systemctl/)
  }
  assert.equal(recoveryReport({ ...apiRun, evidence:{service_state:'healthy'} }, [], 'test').cause, undefined)
  assert.equal(recoveryReport({ ...apiRun, action:'start_ec2' }, [], 'test').cause, undefined)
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
