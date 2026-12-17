import assert from 'node:assert/strict'
import { test } from 'node:test'
import { previewRemoval, planRemoval, removeStack, discoverVpcs, readVpcTemplates, registerStack, updateStack } from '../src/features/stacks/stackRegistryApi.ts'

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

test('removal binds the reviewed bucket, plan and confirmation to one stack', async t => {
  const id = 'stack-0123456789ab'
  const signal = new AbortController().signal
  const item = { stack_id: id, status: 'destroyed', fingerprint: 'f'.repeat(64),
    backup: { bucket: 'fixture', versions: 8, markers: 1, removed: false } }
  const plan = { stack_id: id, bucket: 'fixture', digest: 'a'.repeat(64), actions: ['aws_s3_bucket.database'] }
  const replies = [item, plan, { stack_id: id, deleted: true }]
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json(replies.shift()))
  const preview = await previewRemoval(id, signal)
  await assert.rejects(removeStack(preview, id, true, signal), /삭제 계획/)
  const approved = await planRemoval(preview, signal)
  await assert.rejects(removeStack(preview, 'other', true, signal, approved))
  await assert.rejects(removeStack(preview, id, false, signal, approved))
  await assert.rejects(removeStack(preview, id, true, signal, { ...approved, bucket: 'another' }))
  await removeStack(preview, id, true, signal, approved)
  assert.equal(fetch.mock.calls.length, 3)
  assert.equal(fetch.mock.calls[1].arguments[0], '/api/stacks/' + id + '/deletion/plan')
  assert.deepEqual(JSON.parse(fetch.mock.calls[2].arguments[1].body), {
    stack_id: id, bucket: 'fixture', plan: plan.digest, fingerprint: item.fingerprint, permanent: true,
  })
})
