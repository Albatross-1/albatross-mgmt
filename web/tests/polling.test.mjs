import assert from 'node:assert/strict'
import { test } from 'node:test'
import { setImmediate } from 'node:timers/promises'
import { startPolling } from '../src/observations/polling.ts'

test('refresh bursts request one follow-up and closing cancels the in-flight read', async (t) => {
  const previous = globalThis.window
  globalThis.window = globalThis
  t.after(() => { if (previous) globalThis.window = previous; else delete globalThis.window })
  const pending = []
  const poll = startPolling((signal) => new Promise((done) => pending.push({ signal, done })))
  poll.refresh()
  poll.refresh()
  assert.equal(pending.length, 1)
  pending[0].done(60_000)
  await setImmediate()
  assert.equal(pending.length, 2)
  poll.refresh()
  poll.stop()
  assert.equal(pending[1].signal.aborted, true)
  pending[1].done(0)
  await setImmediate()
  assert.equal(pending.length, 2)
})

test('a missing optional endpoint can stop automatic reads until a manual refresh', async (t) => {
  const previous = globalThis.window
  globalThis.window = globalThis
  t.after(() => { if (previous) globalThis.window = previous; else delete globalThis.window })
  let requests = 0
  const poll = startPolling(async () => { requests++ })
  await setImmediate()
  assert.equal(requests, 1)
  poll.refresh()
  await setImmediate()
  poll.stop()
  assert.equal(requests, 2)
})

test('a hidden page aborts reads and drops pending refreshes, including stale completions', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const oldWindow = globalThis.window
  const oldDocument = globalThis.document
  const page = new EventTarget()
  page.hidden = true
  globalThis.document = page
  globalThis.window = globalThis
  const reads = []
  const poll = startPolling((signal) => new Promise((done) => reads.push({ signal, done })))
  t.after(() => {
    poll.stop()
    if (oldWindow) globalThis.window = oldWindow; else delete globalThis.window
    if (oldDocument) globalThis.document = oldDocument; else delete globalThis.document
  })
  function hide(hidden) {
    page.hidden = hidden
    page.dispatchEvent(new Event('visibilitychange'))
  }
  assert.equal(reads.length, 0)
  hide(false)
  t.mock.timers.tick(150)
  poll.refresh()
  hide(true)
  assert.ok(reads[0].signal.aborted)
  poll.refresh()
  assert.equal(reads.length, 1)
  hide(false)
  t.mock.timers.tick(150)
  reads[0].done(0)
  await setImmediate()
  assert.equal(reads.length, 2)
  assert.equal(reads[1].signal.aborted, false)
  reads[1].done(60_000)
  await setImmediate()
  hide(true)
  hide(false)
  poll.stop()
  t.mock.timers.tick(60_001)
  assert.equal(reads.length, 2)
})
