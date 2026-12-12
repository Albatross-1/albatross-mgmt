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
