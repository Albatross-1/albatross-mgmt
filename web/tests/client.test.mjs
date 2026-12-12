import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ApiError, jsonPost, requestJson } from '../src/api/client.ts'
import { postTerraform, TerraformRequestError } from '../src/features/terraform/terraformActionApi.ts'

test('Ansible preserves scoped actions, idempotency and the readiness reason without retrying', async (t) => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({
    detail: { code: 'service_not_ready', reason_code: 'inventory_mismatch', message: '대상이 다릅니다.' },
  }, { status: 409 }))
  const init = jsonPost({ action: 'start' }, 'operation-1', { 'X-Albatross-Ansible': '1' })
  await assert.rejects(requestJson('/api/stacks/a/ansible/deployments', 'fallback', init),
    (e) => e instanceof ApiError && e.status === 409 && e.code === 'service_not_ready'
      && e.reasonCode === 'inventory_mismatch' && e.message === '대상이 다릅니다.')
  assert.equal(fetch.mock.callCount(), 1)
  const [url, options] = fetch.mock.calls[0].arguments
  assert.equal(url, '/api/stacks/a/ansible/deployments')
  assert.equal(options.credentials, 'same-origin')
  assert.equal(options.cache, 'no-store')
  assert.equal(options.method, 'POST')
  assert.equal(options.headers['Idempotency-Key'], 'operation-1')
  assert.equal(options.headers['X-Albatross-Ansible'], '1')
  assert.deepEqual(JSON.parse(options.body), { action: 'start' })
})

test('Terraform keeps the command header, empty destroy body and validation messages', async (t) => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({
    detail: [{ msg: '필수' }, { msg: '범위' }],
  }, { status: 422 }))
  await assert.rejects(postTerraform('/api/stacks/a/terraform/destroy'),
    (e) => e instanceof TerraformRequestError && e.status === 422 && e.message === '필수 · 범위')
  const options = fetch.mock.calls[0].arguments[1]
  assert.equal(options.headers['X-Albatross-Terraform'], '1')
  assert.equal(options.body, undefined)
  assert.equal(fetch.mock.callCount(), 1)
})

test('valid null, malformed JSON, and a proxy failure are distinct', async (t) => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json(null))
  assert.equal(await requestJson('/api/x', 'fallback'), null)
  await assert.rejects(requestJson('/api/x', 'fallback', { invalidResponse: 'empty' }), /empty/)
  fetch.mock.mockImplementation(async () => new Response('invalid'))
  await assert.rejects(requestJson('/api/x', 'invalid response'), /invalid response/)
  fetch.mock.mockImplementation(async () => new Response('<html>', { status: 502 }))
  await assert.rejects(requestJson('/api/x', 'failed'), (e) => e.status === 502 && e.message === 'failed')
})

test('aborting a stale read keeps the original cancellation', async (t) => {
  const signal = AbortSignal.abort()
  t.mock.method(globalThis, 'fetch', async (_, init) => init.signal.throwIfAborted())
  await assert.rejects(requestJson('/api/x', 'failed', { signal, networkError: 'network' }),
    (e) => e === signal.reason)
})
