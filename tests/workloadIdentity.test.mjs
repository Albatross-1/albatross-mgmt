import assert from 'node:assert/strict'
import { test } from 'node:test'
import { runningServiceNames } from '../src/workloadIdentity.ts'

const node = { id: 'i-current', state: 'running', name: 'web-fastapi', role: 'web' }
const check = (name, fields = {}) => ({ node_id: node.id, kind: 'service', state: 'healthy', name, ...fields })

test('does not treat EC2 role tags, another node, or an active collector as a running service', () => {
  assert.deepEqual(runningServiceNames(node, [
    check('Nginx', { node_id: 'i-old-node' }),
    check('Telegraf', { kind: 'collector' }),
    check('FastAPI', { state: 'unhealthy' }),
    check('PostgreSQL', { state: 'unknown' }),
  ]), [])
})

test('reports multiple responding services on the same EC2 and deduplicates their names', () => {
  assert.deepEqual(runningServiceNames(node, [check('nginx'), check('FastAPI'), check('NGINX')]), ['NGINX', 'FastAPI'])
})

test('ignores previously successful observations for a stopped or pending instance', () => {
  for (const state of ['stopped', 'pending', 'terminated']) {
    assert.deepEqual(runningServiceNames({ ...node, state }, [check('nginx')]), [])
  }
})
