import assert from 'node:assert/strict'
import { test } from 'node:test'
import { postTerraform, putTerraform } from '../src/features/terraform/terraformActionApi.ts'
import { validTerraformSourcePath } from '../src/features/terraform/terraformSourceFiles.ts'

test('new files use a relative Terraform path inside the selected configuration', () => {
  for (const path of ['main.tf', 'variables.tf.json', 'modules/network/main.tf']) {
    assert.equal(validTerraformSourcePath(path), true, path)
  }
  for (const path of ['../main.tf', '/main.tf', 'C:/main.tf', 'modules/../main.tf', 'modules\\main.tf',
    'modules//main.tf', '.terraform/main.tf', 'terraform.tfstate', 'secrets.auto.tfvars.json', 'main.tf\n']) {
    assert.equal(validTerraformSourcePath(path), false, path)
  }
})

test('persisting source sends only the scoped draft and direct destroy sends an empty body', async (t) => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({ status: 'ready' }))
  const source = '/api/stacks/amazon/terraform/source'
  const input = { configuration_id: 'target-v2-amazon', path: 'modules/network/main.tf', content: '# example', create: false }
  await putTerraform(source, input, new AbortController().signal)
  await postTerraform('/api/stacks/amazon/terraform/destroy')
  const [[putPath, fileRequest], [destroyPath, destroyRequest]] = fetch.mock.calls.map(({ arguments: args }) => args)
  assert.equal(putPath, source)
  assert.equal(fileRequest.method, 'PUT')
  assert.deepEqual(JSON.parse(fileRequest.body), input)
  assert.equal(destroyPath, '/api/stacks/amazon/terraform/destroy')
  assert.equal(destroyRequest.method, 'POST')
  assert.equal(destroyRequest.body, undefined)
  for (const request of [fileRequest, destroyRequest]) {
    assert.equal(request.headers['X-Albatross-Terraform'], '1')
    assert.equal(request.headers['Content-Type'], 'application/json')
  }
})

test('a rejected file save or destroy preserves the error message from the API', async (t) => {
  const responses = [
    Response.json({ detail: { code: 'state_busy', message: '작업이 진행 중입니다.' } }, { status: 409 }),
    Response.json({ detail: '저장할 파일을 찾을 수 없습니다.' }, { status: 404 }),
  ]
  t.mock.method(globalThis, 'fetch', async () => responses.shift())
  await assert.rejects(postTerraform('/api/stacks/amazon/terraform/destroy'), {
    status: 409, code: 'state_busy', message: '작업이 진행 중입니다.',
  })
  await assert.rejects(putTerraform('/api/stacks/amazon/terraform/source', {}, new AbortController().signal), {
    status: 404, message: '저장할 파일을 찾을 수 없습니다.',
  })
})
