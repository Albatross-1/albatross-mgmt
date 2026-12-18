import assert from 'node:assert/strict'
import { test } from 'node:test'
import { postTerraform, putTerraform } from '../src/features/terraform/terraformActionApi.ts'
import { rootFolderError, validTerraformSourcePath } from '../src/features/terraform/terraformSourceFiles.ts'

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

test('the editor keeps empty directories and nested scripts in the same tree', async () => {
  const { directoryTree, newEntryError, parentPath } = await import('../src/features/terraform/terraformSourceFiles.ts')
  const files = [{ path: 'main.tf' }, { path: 'boot/setup.sh' }, { path: 'monitoring/grafana/rules.yml' }]
  const folders = ['boot', 'modules', 'modules/db', 'monitoring', 'monitoring/grafana']
  const tree = directoryTree(files, folders)
  assert.equal(tree.directories.get('modules').directories.get('db').files.length, 0)
  assert.equal(tree.directories.get('monitoring').directories.get('grafana').files[0].name, 'rules.yml')
  assert.equal(directoryTree(files, []).directories.get('boot').files[0].name, 'setup.sh')
  assert.equal(parentPath('main.tf'), '')
  assert.equal(parentPath('modules/db/init.sh'), 'modules/db')
  assert.equal(newEntryError('modules/db/template.tftpl', 'file', folders, files), '')
  assert.equal(newEntryError('modules/db/scripts', 'directory', folders, files), '')
  assert.match(newEntryError('modules/api/main.tf', 'file', folders, files), /상위 폴더/)
  assert.match(newEntryError('modules/db', 'directory', folders, files), /같은 이름/)
  assert.match(newEntryError('boot/setup.sh', 'file', folders, files), /같은 이름/)
})

test('editor paths exclude hidden files, credentials, state and operational inputs at all levels', () => {
  for (const path of ['monitoring/setup.sh.tftpl', 'modules/db/init.sh', 'app/server.conf', 'monitoring/grafana/dash.json',
    'monitoring/status.py', 'src_node/index.js', 'app/styles.css', 'Dockerfile', 'src/main.go', 'tests/example.tftest.hcl', 'ansible/install.yaml']) {
    assert.equal(validTerraformSourcePath(path), true, path)
  }
  for (const path of ['.pki', '..', 'modules/.terraform', 'private-keys', 'modules/secrets', 'boot/credentials',
    'etc/Vault', 'settings/.aws', 'a/b/', 'a//b', 'x'.repeat(121), 'a/'.repeat(12) + 'a']) {
    assert.equal(validTerraformSourcePath(path, 'directory'), false, path)
    assert.equal(validTerraformSourcePath(path + '/config.yaml'), false, path)
  }
  for (const path of ['env/vars.yml', 'dev.tfvars.json', 'dev.auto.TFVARS.JSON', 'terraform.tfstate.backup.json',
    'albatross-stack.json', 'test.tfplan.json', 'other/secret.yaml', 'token.ini', 'foo.pem.json', 'modules/id_rsa.conf',
    'project.multipass', 'main.tf.bak', 'data.dump', 'app/node_modules/index.js', 'test.private_key.yml', 'private-key.pem', 'a/'.repeat(13) + 'main.tf']) {
    assert.equal(validTerraformSourcePath(path), false, path)
  }
  assert.equal(validTerraformSourcePath('a/'.repeat(12) + 'main.tf'), true)
})

test('최상위 Terraform 폴더는 기존 구성과 보호 경로를 덮어쓰지 않는다', () => {
  for (const name of ['test11_dynamoDB', '12-demo', 'lab.v2', 'a'.repeat(64)])
    assert.equal(rootFolderError(name, []), '', name)
  for (const name of ['', 'target-v2-amazon', 'worktree', 'default', 'PERSISTENT', '.git', 'a/b', '..',
    'a.', '_new', 'a'.repeat(65), 'a\n', 'keys', 'tfstate', 'abc.tfvars', 'a.pem', 'albatross-stack.json'])
    assert.ok(rootFolderError(name, [{ id: 'target-v2-amazon' }]), name)
})
