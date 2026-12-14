import assert from 'node:assert/strict'
import { test } from 'node:test'
import { serviceOutcome, terraformOutcome } from '../src/shared/operationJobNotices.ts'
import { emptyOperationToasts, operationToastLifetime, updateOperationToasts } from '../src/shared/operationToastState.ts'

const pending = { id: 'owned-run', title: '접수', status: 'pending' }
const success = { id: pending.id, title: '완료', status: 'success' }
const error = { id: pending.id, title: '실패', status: 'error' }
const publish = (toast, state = emptyOperationToasts) => updateOperationToasts(state, { toast })
const dismiss = (toast, state) => updateOperationToasts(state, { dismiss: toast.id, status: toast.status })
const withProgress = (completed) => ({ ...pending, subtitle: completed + '/3', progress: { completed, total: 3 } })

test('updates a running task in place, announces status once and ignores delayed or duplicate results', () => {
  const first = publish(withProgress(0))
  assert.equal(first.announcement.sequence, 1)
  assert.equal(first.announcement.status, 'pending')
  assert.equal(publish(withProgress(0), first), first)
  const next = publish(withProgress(2), first)
  assert.equal(next.cards.length, 1)
  assert.equal(next.cards[0].progress.completed, 2)
  assert.equal(next.announcement, first.announcement)
  const complete = publish(success, next)
  assert.deepEqual(complete.cards, [success])
  assert.equal(complete.announcement.sequence, 2)
  assert.equal(complete.announcement.status, 'success')
  assert.equal(publish(withProgress(3), complete), complete)
  assert.equal(publish(error, complete), complete)
  assert.equal(dismiss(pending, complete), complete)
})

test('a closed or expired progress notification stays closed until a result arrives', () => {
  const closed = dismiss(pending, publish(withProgress(0)))
  assert.deepEqual(closed.cards, [])
  assert.equal(publish(withProgress(2), closed), closed)
  const failed = publish(error, closed)
  assert.deepEqual(failed.cards, [error])
  assert.equal(failed.announcement.status, 'error')
  const dismissed = dismiss(error, failed)
  assert.equal(publish(error, dismissed), dismissed)
  assert.deepEqual(emptyOperationToasts.cards, [])
})

test('brief toasts have a reading interval and active progress stays visible', () => {
  assert.equal(operationToastLifetime(pending), 3500)
  assert.equal(operationToastLifetime(success), 3500)
  assert.equal(operationToastLifetime(error), 4000)
  assert.equal(operationToastLifetime(withProgress(0)), undefined)
  assert.equal(operationToastLifetime({ ...success, progress: { completed: 3, total: 3 } }), 3500)
})

test('Terraform completion requires AWS confirmation or successful destroy evidence', () => {
  const run = (status) => ({ status })
  for (const verification of ['waiting', 'delayed', 'unavailable', undefined]) {
    assert.equal(terraformOutcome(run('succeeded'), 'apply', verification), undefined)
  }
  assert.equal(terraformOutcome(run('succeeded'), 'apply', 'confirmed').title, '인프라 구성 완료')
  assert.equal(terraformOutcome(run('failed'), 'apply', 'waiting').status, 'error')
  assert.equal(terraformOutcome(run('canceled'), 'destroy', undefined).title, '인프라 삭제 취소')
  assert.equal(terraformOutcome(run('succeeded'), 'destroy', undefined, true).title, '인프라 삭제 대상 없음')
  assert.equal(terraformOutcome(run('succeeded'), 'destroy', undefined, false).title, '인프라 삭제 완료')
  assert.equal(terraformOutcome(run('succeeded'), 'destroy', undefined), undefined)
  assert.equal(terraformOutcome(run('running'), 'destroy', undefined, true), undefined)
})

test('service completion distinguishes already-running, already-stopped and failures', () => {
  const run = (action, status, events = []) => ({ action, status, events })
  assert.equal(serviceOutcome(run('start', 'succeeded', [{ code: 'already_running', status: 'succeeded' }])).title, '서비스 가동 변경 없음')
  assert.equal(serviceOutcome(run('stop', 'succeeded', [{ code: 'already_stopped', status: 'skipped' }])).title, '서비스 중지 변경 없음')
  assert.equal(serviceOutcome(run('stop', 'succeeded', [{ code: 'already_running', status: 'succeeded' }])).title, '서비스 중지 완료')
  assert.equal(serviceOutcome(run('start', 'failed')).status, 'error')
  assert.equal(serviceOutcome(run('stop', 'running')), undefined)
})
