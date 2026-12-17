import assert from 'node:assert/strict'
import test from 'node:test'
import { folderNginxAccess, nginxAccess } from '../src/features/overview/nginxAccess.ts'

const url = 'https://app.example.test'
const web = 'i-11111111'
const api = 'i-22222222'
const endpoint = { url, vpc_id: 'vpc-a', edge_arn: 'alb1', group_arn: 'web' }
const topology = { stack_id: 's', source: 'terraform-state', nginx_access: { [web]: endpoint } }
const listener = { protocol: 'HTTPS', port: 443, routes: [{ default: true, forward: [{ group_arn: 'web' }] }] }
const edge = { arn: 'alb1', scheme: 'internet-facing', groups: [{ arn: 'web' }], listeners: [listener] }
const traffic = { stack_id: 's', vpc_id: 'vpc-a', edges: [edge], probes: [],
  health: [{ group_arn: 'web', targets: [{ node_id: web }] }] }

test('Nginx opens the public domain on loopback consoles without requiring a probe', () => {
  assert.equal(nginxAccess('s', 'vpc-a', web, topology, traffic), url)
  assert.equal(nginxAccess('s', 'vpc-a', api, topology, traffic), undefined)
  assert.equal(nginxAccess('s', 'vpc-a', web, { ...topology, stack_id: 'previous' }, traffic), undefined)
  assert.equal(nginxAccess('s', 'vpc-b', web, topology, { ...traffic, vpc_id: 'vpc-b' }), undefined)
  for (const change of [
    { stack_id: 'other' }, { vpc_id: 'other' }, { edges: [{ ...edge, scheme: 'internal' }] },
    { edges: [{ ...edge, arn: 'other' }] }, { edges: [{ ...edge, listeners: [{ ...listener, port: 80 }] }] },
    { edges: [{ ...edge, listeners: [{ ...listener, routes: [] }] }] },
    { health: [{ group_arn: 'other', targets: [{ node_id: web }] }] },
    { health: [{ group_arn: 'web', targets: [{ node_id: api }] }] },
  ]) assert.equal(nginxAccess('s', 'vpc-a', web, topology, { ...traffic, ...change }), undefined)
})

test('old probe-based deployments retain only a successful HTTPS origin for the selected target', () => {
  const observed = { ...traffic, example_origin: url, probes: [
    { edge_arn: 'alb1', path: '/healthz', outcome: 'observed', status_code: 200 },
  ] }
  assert.equal(nginxAccess('s', 'vpc-a', web, undefined, observed), url)
  assert.equal(nginxAccess('s', 'vpc-a', api, undefined, observed), undefined)
  assert.equal(nginxAccess('s', 'vpc-a', web, undefined, { ...observed, probes: [] }), undefined)
  for (const origin of ['http://wrong.test', 'https://s.albatross.localhost', 'javascript:alert(1)', 'https://a.test/#x', 'https://xn--.example.test']) {
    assert.equal(nginxAccess('s', 'vpc-a', web, undefined, { ...observed, example_origin: origin }), undefined)
  }
})

test('folder links follow the active stack and EC2 IDs, never instance names or other outputs', () => {
  const state = { ...topology, resources: [
    { kind: 'aws_instance', enabled: true, aws_id: web },
    { kind: 'aws_instance', enabled: false, aws_id: api },
    { kind: 'aws_instance', enabled: true, aws_id: 'i-33333333' },
  ], nginx_access: { [web]: { url }, [api]: { url }, 'i-33333333': { url: 'https://bad.example.test:443/path' } } }
  assert.deepEqual(folderNginxAccess('s', state), [{ id: web, url }])
  assert.deepEqual(folderNginxAccess('other', state), [])
  assert.deepEqual(folderNginxAccess('s', { ...state, source: 'terraform-expected' }), [])
  assert.deepEqual(folderNginxAccess('s', { ...state, nginx_access: undefined }), [])
})
