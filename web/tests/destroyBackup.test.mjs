import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { destroyBackup, destroyBackupErrors, failedDestroyBackup, skipBackupRequest } from '../src/features/terraform/destroyBackup.ts'

const id = 'a'.repeat(32)
const at = '2026-12-14T03:00:00Z'
const run = (status, ...events) => ({
  run_id: 'run-1', stack_id: 'amazon', source: 'dashboard', status, updated_at: at,
  events: [{ seq: 1, step: 'destroy', status: 'queued' }, ...events.map((event, index) => ({ seq: index + 2, observed_at: at, ...event }))],
})
const backup = (status, evidence, aws_id) => ({ step: 'backup_database', status, evidence, aws_id })

test('shows the verified backup ID and time, including a backup from the previous delete', () => {
  const verified = run('running', backup('running'), backup('succeeded', 'backup_verified', id), { step: 'destroy', status: 'running' })
  assert.deepEqual(destroyBackup(verified), { status: 'succeeded', backupId: id, checkedAt: at, previous: false })
  assert.equal(destroyBackup(run('succeeded', backup('succeeded', 'previous_backup_reused', id))).previous, true)
})

test('distinguishes a running, skipped, failed and interrupted backup', () => {
  assert.deepEqual(destroyBackup(run('running', backup('running'))), { status: 'running' })
  assert.deepEqual(destroyBackup(run('failed', backup('running'))), { status: 'failed' })
  assert.deepEqual(destroyBackup(run('failed', backup('running'), backup('failed', 'backup_timeout'))), { status: 'failed' })
  assert.match(destroyBackup(run('running', backup('skipped', 'database_not_installed'))).reason, /설치 전/)
  assert.match(destroyBackup(run('running', { step: 'skip_backup', status: 'succeeded' })).reason, /승인/)
})

test('stacks without the backup step keep their existing progress', () => {
  assert.equal(destroyBackup(run('succeeded')), undefined)
  assert.equal(destroyBackup(undefined), undefined)
  assert.equal(destroyBackup({ ...run('failed', backup('failed', 'backup_failed')), source: 'vmware-cli' }), undefined)
})

test('deletion without a backup is offered only after a recorded backup failure', () => {
  const failed = run('failed', backup('running'), backup('failed', 'backup_upload_failed'), { step: 'destroy', status: 'failed', evidence: 'backup_upload_failed' })
  assert.equal(failedDestroyBackup(failed).reason, destroyBackupErrors.backup_upload_failed)
  for (const other of [undefined, run('succeeded', backup('succeeded', 'backup_verified', id)), run('failed', backup('running')),
    run('failed', backup('succeeded', 'backup_verified', id), { step: 'destroy', status: 'failed', evidence: 'destroy_failed' }),
    { ...failed, status: 'running' }]) {
    assert.equal(failedDestroyBackup(other), undefined)
    assert.equal(skipBackupRequest(other, '실습 스택', '실습 스택'), undefined)
  }
})

test('the stack name must be typed exactly', () => {
  const failed = run('failed', backup('failed', 'backup_failed'))
  for (const typed of ['', '실습', '실습 스택 ', 'amazon']) assert.equal(skipBackupRequest(failed, '실습 스택', typed), undefined)
  assert.deepEqual(skipBackupRequest(failed, '실습 스택', '실습 스택'),
    { skip_backup: { failed_run_id: 'run-1', stack_name: '실습 스택' } })
})

test('every failure code from the management API has a web message', () => {
  const source = readFileSync(new URL('../../api/app/terraform_destroy_backup.py', import.meta.url), 'utf8')
  const messages = source.slice(source.indexOf('MESSAGES = {'), source.indexOf('# 결과는 정해진'))
  const codes = [...messages.matchAll(/^ {4}"([a-z_]+)":/gm)].map((match) => match[1])
  assert.deepEqual(Object.keys(destroyBackupErrors).sort(), codes.sort())
})
