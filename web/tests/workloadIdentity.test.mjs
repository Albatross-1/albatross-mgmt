import assert from 'node:assert/strict'
import { test } from 'node:test'
import { runningServiceNames, webNodesFirst } from '../src/features/overview/workloadIdentity.ts'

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

test('failed services stay out of the card, title and NGINX ordering', () => {
  for (const name of ['Nginx', 'FastAPI']) {
    const names = runningServiceNames(node, [check(name, { state: 'unhealthy' })])
    assert.deepEqual(names, [])
    const input = [{ id: 'other' }, node]
    assert.deepEqual(webNodesFirst(input, new Map([[node.id, names]])), input)
    assert.deepEqual(runningServiceNames(node, [check(name, { state: 'unhealthy' }), check('PostgreSQL')]), ['PostgreSQL'])
  }
})

test('places confirmed NGINX nodes first and keeps the other servers in inventory order', () => {
  const nodes = [{ id: 'api' }, { id: 'unknown', role: 'web' }, { id: 'web' }, { id: 'edge' }]
  const workloads = new Map([['api', ['FastAPI']], ['web', ['NGINX']], ['edge', ['FastAPI', 'NGINX']]])
  assert.deepEqual(webNodesFirst(nodes, workloads).map(({ id }) => id), ['web', 'edge', 'api', 'unknown'])
  assert.deepEqual(nodes.map(({ id }) => id), ['api', 'unknown', 'web', 'edge'])
})
