import test from 'node:test'
import assert from 'node:assert/strict'
import { auditTargetsForScope } from '../src/features/audit/auditTargets.ts'

const targets = ['i-w1', 'i-w2', 'i-db', 'i-standby', 'i-api', 'vm-local', 'unknown'].map((id) => ({ id, name: 'same-label', allow_auditd_repair: false }))
const roles = new Map([['i-w1', 'web'], ['i-db', 'db'], ['i-standby', 'db_standby'], ['i-api', 'api']])
const services = new Map([
  ['i-w2', [{ name: 'Nginx', kind: 'service', state: 'unhealthy' }]],
  ['vm-local', [{ name: 'PostgreSQL', kind: 'service', state: 'healthy' }]],
  ['i-api', [{ name: 'Nginx', kind: 'service', state: 'healthy' }]],
  ['unknown', [{ name: 'Nginx', kind: 'collector', state: 'healthy' }]],
  ['unregistered', [{ name: 'PostgreSQL', kind: 'service', state: 'healthy' }]],
])
const ids = (scope) => auditTargetsForScope(targets, scope, roles, services).map(({ id }) => id)

test('Web and DB select only registered IDs confirmed by role or service evidence', () => {
  assert.deepEqual(ids('nginx'), ['i-w1', 'i-w2'])
  assert.deepEqual(ids('postgresql'), ['i-db', 'i-standby', 'vm-local'])
})

test('Unix and automatic scope keep all registered targets even if role discovery is unavailable', () => {
  assert.equal(auditTargetsForScope(targets, 'linux', new Map(), new Map()), targets)
  assert.equal(auditTargetsForScope(targets, 'auto', new Map(), new Map()), targets)
})
