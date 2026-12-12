import assert from 'node:assert/strict'
import { test } from 'node:test'
import { discoverVpcs, readVpcTemplates, registerStack, updateStack } from '../src/features/stacks/stackRegistryApi.ts'

test('VPC discovery preserves the requested region and distinguishes denied and empty responses', async (t) => {
  const fetch = t.mock.method(globalThis, 'fetch', async (path) => path.endsWith('ap-northeast-2')
    ? Response.json({ detail: { code: 'aws_discovery_unavailable', message: 'AWS 조회 권한을 확인하세요.' } }, { status: 503 })
    : Response.json({ vpcs: [] }))
  const signal = new AbortController().signal
  await assert.rejects(discoverVpcs('ap-northeast-2', signal), /AWS 조회 권한을 확인하세요/)
  assert.deepEqual(await discoverVpcs('us-west-2', signal), [])
  assert.equal(fetch.mock.calls[1].arguments[0], '/api/stacks/vpcs?region=us-west-2')
  assert.equal(fetch.mock.calls[1].arguments[1].signal, signal)
})

test('observational registration, rename and configuration attachment submit separate changes', async (t) => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({ stack_id: 'selected-stack' }))
  const signal = new AbortController().signal
  const input = { display_name: '운영 VPC', region: 'ap-northeast-2', vpc_mode: 'existing', vpc_id: 'vpc-0123456789abcdef0' }
  await registerStack(input, signal)
  await updateStack('selected-stack', { display_name: '새 이름' }, signal)
  await updateStack('selected-stack', { configuration_id: 'existing-vpc-security-group' }, signal)
  assert.deepEqual(fetch.mock.calls.map(({ arguments: [path, request] }) => [path, request.method, JSON.parse(request.body)]), [
    ['/api/stacks', 'POST', input],
    ['/api/stacks/selected-stack', 'PATCH', { display_name: '새 이름' }],
    ['/api/stacks/selected-stack', 'PATCH', { configuration_id: 'existing-vpc-security-group' }],
  ])
})

test('a malformed template response is distinct from a supported empty catalog', async (t) => {
  const responses = [Response.json({ configurations: [{ id: 'default', label: '기본' }] }), Response.json({ configurations: [] })]
  t.mock.method(globalThis, 'fetch', async () => responses.shift())
  const signal = new AbortController().signal
  await assert.rejects(readVpcTemplates(signal), /Terraform 구성 목록/)
  assert.deepEqual(await readVpcTemplates(signal), [])
})
