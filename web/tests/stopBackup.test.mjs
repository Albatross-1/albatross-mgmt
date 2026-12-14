import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { stopBackup, stopBackupNextStep, stopBackupReasons } from '../src/features/ansible/stopBackup.ts'
import { destroyBackup } from '../src/features/terraform/destroyBackup.ts'
import { serviceOutcome } from '../src/shared/operationJobNotices.ts'

const id = 'a'.repeat(32)
const at = '2026-12-14T03:00:00+00:00'
const run = (status, ...events) => ({ action: 'stop', status,
  events: events.map((event, index) => ({ seq: index + 1, step: 'stop_backup', ...event })) })
const started = { status: 'running', code: 'backup_running' }

test('shows the backup ID and time from the stop, including one kept from an earlier stop', () => {
  assert.deepEqual(stopBackup(run('succeeded', started, { status: 'succeeded', code: 'backup_verified', backup_id: id, backup_at: at })),
    { status: 'succeeded', backupId: id, at, earlier: false })
  assert.equal(stopBackup(run('succeeded', { status: 'succeeded', code: 'earlier_backup_kept', backup_id: id, backup_at: null })).earlier, true)
})

test('a failed backup explains the reason and the next step without failing the stop', () => {
  const stopped = run('succeeded', started, { status: 'failed', code: 'backup_upload_failed' },
    { step: 'postgresql_stop', status: 'succeeded', code: 'stop_verified' })
  assert.deepEqual(stopBackup(stopped), { status: 'failed', reason: stopBackupReasons.backup_upload_failed })
  assert.equal(stopBackupNextStep, '이 상태로는 인프라 삭제가 막힙니다. 서비스 가동 후 다시 중지하세요.')
  assert.deepEqual(serviceOutcome(stopped), { title: '서비스 중지 완료', status: 'success' })
})

test('distinguishes a running, interrupted and skipped backup', () => {
  assert.deepEqual(stopBackup(run('running', started)), { status: 'running' })
  assert.equal(stopBackup(run('failed', started)).status, 'failed')
  assert.match(stopBackup(run('succeeded', started, { status: 'skipped', code: 'backup_disabled' })).reason, /꺼진/)
})

test('starts, single DB stops and runs from older workers show nothing', () => {
  assert.equal(stopBackup({ ...run('succeeded', started), action: 'start' }), undefined)
  assert.equal(stopBackup(run('succeeded', { step: 'postgresql_stop', status: 'succeeded', code: 'stop_verified' })), undefined)
})

test('the delete progress distinguishes the stop-time backup', () => {
  const events = [{ seq: 1, step: 'destroy', status: 'queued' },
    { seq: 2, step: 'backup_database', status: 'succeeded', evidence: 'stop_backup_reused', aws_id: id, observed_at: at }]
  const deleted = { run_id: 'run-1', stack_id: 'amazon', source: 'dashboard', status: 'running', updated_at: at, events }
  assert.deepEqual(destroyBackup(deleted), { status: 'succeeded', backupId: id, checkedAt: at, previous: false, atStop: true })
})

test('every stop failure code from the worker has the same web message', () => {
  const source = readFileSync(new URL('../../api/app/ansible_workflow.py', import.meta.url), 'utf8')
  const start = source.indexOf('BACKUP_REASONS = {')
  const reasons = [...source.slice(start, source.indexOf('\n}', start)).matchAll(/^ {4}"([a-z_]+)": "(.+)",$/gm)]
  assert.deepEqual(stopBackupReasons, Object.fromEntries(reasons.map((match) => [match[1], match[2]])))
})
