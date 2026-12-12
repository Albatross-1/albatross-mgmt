import assert from 'node:assert/strict'
import { test } from 'node:test'
import { albMapTopology } from '../src/features/overview/albMapTopology.ts'

const inventory = {
  vpc: { id: 'vpc-a' },
  subnets: [
    { id: 'public-a', availability_zone: 'a' },
    { id: 'private-a', availability_zone: 'a' },
    { id: 'private-c', availability_zone: 'c' },
  ],
  instances: [
    { id: 'i-web', subnet_id: 'private-a', availability_zone: 'a' },
    { id: 'i-api', subnet_id: 'private-c', availability_zone: null },
    { id: 'i-db', subnet_id: 'private-a', availability_zone: 'a' },
  ],
}
const rule = (group_arn, path) => ({ default: !path, paths: path ? [path] : [], hosts: [], other_conditions: [], forward: [{ group_arn }] })
const traffic = {
  vpc_id: 'vpc-a',
  edges: [
    { arn: 'alb-one', subnet_ids: ['public-a'], groups: [{ arn: 'api', name: 'API' }, { arn: 'web', name: 'Web' }, { arn: 'web-a', name: 'Web A' }],
      listeners: [{ routes: [rule('api', '/api/*'), rule('web'), rule('web-a', '/web-a/*')] }] },
    { arn: 'alb-two', subnet_ids: ['private-c'], groups: [{ arn: 'other', name: 'Other' }], listeners: [] },
  ],
  health: [
    { group_arn: 'api', targets: [{ node_id: 'i-api', zone: 'all', state: 'unhealthy' }] },
    { group_arn: 'web', targets: [{ node_id: 'i-web', zone: 'c', state: 'healthy' }, { node_id: null }] },
    { group_arn: 'web-a', targets: [{ node_id: 'i-web', state: 'unhealthy' }] },
    { group_arn: 'other', targets: [{ node_id: 'i-db' }] },
  ],
}

test('separates exact subnet attachments from registered EC2 location and listener paths', () => {
  const map = albMapTopology(inventory, traffic)
  assert.deepEqual([...map.attachments].map(([subnet, edges]) => [subnet, edges.map(({ arn }) => arn)]),
    [['public-a', ['alb-one']], ['private-c', ['alb-two']]])
  const zoneA = map.zones.get('a').find(({ edge }) => edge.arn === 'alb-one')
  const zoneC = map.zones.get('c').find(({ edge }) => edge.arn === 'alb-one')
  assert.deepEqual(zoneA.targets.map(({ node, routes, checks }) => [node.id, [...routes], checks.map(({ state }) => state)]),
    [['i-web', ['기본 경로', '/web-a/*'], ['healthy', 'unhealthy']]])
  assert.deepEqual(zoneC.targets.map(({ node, routes, checks }) => [node.id, [...routes], checks[0].state]),
    [['i-api', ['/api/*'], 'unhealthy']])
  assert.deepEqual(map.zones.get('c').find(({ edge }) => edge.arn === 'alb-two').targets, [])
  assert.equal(map.targetNodeIds.size, 3)
})

test('ignores ALB results for another VPC', () => {
  const map = albMapTopology(inventory, { ...traffic, vpc_id: 'another-vpc' })
  assert.equal(map.attachments.size + map.zones.size + map.targetNodeIds.size, 0)
})
