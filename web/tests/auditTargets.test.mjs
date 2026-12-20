import test from 'node:test'
import assert from 'node:assert/strict'
import { auditTargetsForScope, repositoryForScope, repositoryScopes, unavailableSources } from '../src/features/audit/auditTargets.ts'

const targets = ['i-w1', 'i-w2', 'i-db', 'i-standby', 'i-api', 'vm-local', 'unknown'].map((id) => ({ id, name: 'same-label', allow_auditd_repair: false }))
const roles = new Map([['i-w1', 'web'], ['i-db', 'db'], ['i-standby', 'db_standby'], ['i-api', 'api']])
const services = new Map([
  ['i-w2', [{ name: 'Nginx', kind: 'service', state: 'unhealthy' }]],
  ['vm-local', [{ name: 'PostgreSQL', kind: 'service', state: 'healthy' }]],
  ['i-api', [{ name: 'Nginx', kind: 'service', state: 'healthy' }]],
  ['unknown', [{ name: 'Nginx', kind: 'collector', state: 'healthy' }]],
  ['unregistered', [{ name: 'PostgreSQL', kind: 'service', state: 'healthy' }]],
])
test('each repository selects its own scope and service targets, including EC2 aliases', () => {
  const repositories = ['dbms', 'web', 'unix'].map(id => ({ id }))
  const aliases = targets.map(t => ({ ...t, id: 'alias-' + t.id, instance_id: t.id }))
  for (const [key, scope, expected] of [
    ['web', 'nginx', ['i-w1', 'i-w2']],
    ['dbms', 'postgresql', ['i-db', 'i-standby', 'vm-local']],
    ['unix', 'linux', targets.map(t => t.id)],
  ]) {
    assert.equal(repositoryScopes[key], scope)
    assert.equal(repositoryForScope(repositories, scope).id, key)
    assert.deepEqual(auditTargetsForScope(aliases, repositoryScopes[key], roles, services).map(t => t.id), expected.map(id => 'alias-' + id))
  }
  assert.equal(repositoryForScope(repositories, 'auto').id, 'unix')
  assert.equal(repositoryForScope([{ id: 'unix' }], 'nginx'), undefined)
})

const ids = (scope) => auditTargetsForScope(targets, scope, roles, services).map(({ id }) => id)

test('Web and DB select only registered IDs confirmed by role or service evidence', () => {
  assert.deepEqual(ids('nginx'), ['i-w1', 'i-w2'])
  assert.deepEqual(ids('postgresql'), ['i-db', 'i-standby', 'vm-local'])
})

test('Unix and automatic scope keep all registered targets even if role discovery is unavailable', () => {
  assert.equal(auditTargetsForScope(targets, 'linux', new Map(), new Map()), targets)
  assert.equal(auditTargetsForScope(targets, 'auto', new Map(), new Map()), targets)
})

test('한 저장소만 동기화에 실패하면 이전 SHA를 최신으로 표시하거나 실행하지 않는다', () => {
  const repos = [
    { id: 'unix', name: 'CCE-UNIX', source: { revision: 'new' }, branch_status: 'ready' },
    { id: 'web', name: 'CCE-WEB', source: { revision: 'old' }, branch_status: 'unavailable' },
    { id: 'dbms', name: 'CCE-DBMS', source: null, branch_status: 'ready' },
  ]
  assert.deepEqual(unavailableSources(repos, 'auto'), ['CCE-WEB', 'CCE-DBMS'])
  assert.deepEqual(unavailableSources(repos, 'linux'), [])
  assert.deepEqual(unavailableSources(repos, 'nginx'), ['CCE-WEB'])
  assert.deepEqual(unavailableSources([], 'auto'), [])
})
