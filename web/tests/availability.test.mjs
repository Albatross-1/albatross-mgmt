import assert from 'node:assert/strict'
import { test } from 'node:test'
import { albAppResponse, albRouteObservation, emptyAlbTimeline, emptyServiceTimeline, latestAvailabilityEvents, observeAlb, observeServices } from '../src/availabilityTimeline.ts'

const east = { id: 'node-east', node_id: 'node-east', port: 8000, zone: 'ap-northeast-2a', state: 'healthy' }
const west = { id: 'node-west', node_id: 'node-west', port: 8000, zone: 'ap-northeast-2c', state: 'healthy' }
const edge = {
  arn: 'edge', groups: [{ arn: 'api', name: 'orders' }],
  listeners: [{ routes: [{ default: true, paths: [], hosts: [], other_conditions: [], forward: [{ group_arn: 'api', weight: 100 }] }] }],
}

function frame(at, targets, node = west, code = 200) {
  return {
    vpc_id: 'vpc-1',
    collected_at: new Date(at).toISOString(),
    edges: [edge],
    health: [{ group_arn: 'api', targets }],
    probes: node ? [{ edge_arn: edge.arn, outcome: 'observed', status_code: code, node_id: node.node_id, path: '/ready',
      started_at: new Date(at - 1).toISOString() }] : [],
  }
}

const kinds = (timeline) => timeline.events.map(({ kind }) => kind)

test('records an outage, verified other-AZ response and recovery independently of round robin', () => {
  let state = observeAlb(emptyAlbTimeline, frame(1, [east, west], east))
  state = observeAlb(state, frame(2, [east, west]))
  assert.deepEqual(kinds(state), [])

  const down = { ...east, state: 'unhealthy' }
  const outage = frame(3, [down, west])
  state = observeAlb(state, outage)
  assert.deepEqual(kinds(state), ['outage'])
  state = observeAlb(state, frame(5, [down, west]))
  assert.deepEqual(kinds(state), ['outage', 'different-az'])
  const [, witness] = state.events
  assert.deepEqual(
    [witness.nodeId, witness.responseNodeId, witness.responseZone, witness.path, witness.httpStatus],
    [east.node_id, west.node_id, west.zone, '/ready', 200],
  )

  assert.equal(observeAlb(state, outage), state)
  assert.equal(observeAlb(state, frame(2, [east, west])), state)
  state = observeAlb(state, frame(6, [down, west]))
  state = observeAlb(state, frame(7, [{ ...east, state: 'initial' }, west]))
  assert.deepEqual(kinds(state), ['outage', 'different-az'])

  state = observeAlb(state, frame(8, [east, west]))
  state = observeAlb(state, frame(9, [down, west]))
  state = observeAlb(state, frame(11, [down, west]))
  assert.deepEqual(kinds(state), ['outage', 'different-az', 'recovery', 'outage', 'different-az'])
})

test('requires a successful response from a uniquely registered healthy target in the failed group', () => {
  const down = { ...east, state: 'unhealthy' }
  const alternateGroup = { group_arn: 'web', targets: [west] }
  for (const observation of [
    frame(1, [down, { ...west, state: 'unhealthy.draining' }]),
    frame(1, [down, west], west, 503),
    { ...frame(1, [down, west]), probes: [{ ...frame(1, [down, west]).probes[0], outcome: 'unidentified' }] },
    { ...frame(1, [down]), edges: [{ ...edge, groups: [...edge.groups, { arn: 'web', name: 'frontend' }] }],
      health: [{ group_arn: 'api', targets: [down] }, alternateGroup] },
    { ...frame(1, [down, west]), edges: [{ ...edge, groups: [...edge.groups, { arn: 'web', name: 'frontend' }] }],
      health: [{ group_arn: 'api', targets: [down, west] }, alternateGroup] },
  ]) {
    assert.equal(kinds(observeAlb(emptyAlbTimeline, observation)).some((kind) => kind === 'alternative' || kind === 'different-az'), false)
  }
})

test('records a stopped ALB target and requires a proven other-AZ response and healthy return', () => {
  let state = observeAlb(emptyAlbTimeline, frame(1, [east, west], east))
  const stopped = { ...east, state: 'unused', reason: 'Target.InvalidState' }
  state = observeAlb(state, frame(2, [stopped, west], west, 503))
  assert.deepEqual(kinds(state), ['outage'])
  assert.equal(state.events[0].reason, 'Target.InvalidState')

  state = observeAlb(state, frame(4, [stopped, west]))
  assert.deepEqual(kinds(state), ['outage', 'different-az'])
  assert.deepEqual([state.events[1].responseNodeId, state.events[1].responseZone], [west.node_id, west.zone])
  state = observeAlb(state, frame(5, [{ ...east, state: 'initial', reason: 'Elb.InitialHealthChecking' }, west]))
  assert.deepEqual(kinds(state), ['outage', 'different-az'])
  state = observeAlb(state, frame(6, [east, west], east))
  assert.deepEqual(kinds(state), ['outage', 'different-az', 'recovery'])
})

test('unused targets without a stopped instance reason do not establish an outage or a route change', () => {
  for (const reason of [undefined, 'Target.NotInUse', 'Target.NotRegistered', 'Target.IpUnusable']) {
    const healthy = observeAlb(emptyAlbTimeline, frame(1, [east, west], east))
    const unused = observeAlb(healthy, frame(2, [{ ...east, state: 'unused', reason }, west]))
    assert.deepEqual(kinds(observeAlb(unused, frame(3, [east, west]))), [])
  }
})

test('labels same-zone evidence separately and clears ALB records after a VPC change', () => {
  const down = { ...east, state: 'unhealthy' }
  let state = observeAlb(emptyAlbTimeline, frame(1, [east, west]))
  state = observeAlb(state, frame(2, [down, { ...west, zone: east.zone }]))
  state = observeAlb(state, frame(4, [down, { ...west, zone: east.zone }]))
  assert.deepEqual(kinds(state), ['outage', 'alternative'])
  state = observeAlb(state, frame(5, [down, west]))
  assert.deepEqual(kinds(state), ['outage', 'alternative', 'different-az'])

  state = observeAlb(state, { ...frame(6, [east, west]), vpc_id: 'vpc-2' })
  assert.deepEqual(kinds(state), [])
})

test('does not turn a deregistration or a replacement at the same target address into recovery', () => {
  const down = { ...east, state: 'unhealthy' }
  const state = observeAlb(emptyAlbTimeline, frame(1, [down, west], null))
  const removed = observeAlb(state, frame(2, [west]))
  assert.deepEqual(kinds(observeAlb(removed, frame(3, [east, west]))), ['outage'])
  const replaced = observeAlb(state, frame(2, [{ ...east, node_id: 'replacement' }, west], null))
  assert.deepEqual(kinds(replaced), ['outage'])
})

const ingress = { id: 'proxy-a', node_id: 'proxy-a', port: 8180, zone: east.zone, state: 'healthy' }
const webInstances = [east, west].map(({ id, zone }) => ({ id, role: 'web', availability_zone: zone }))

function proxyFrame(at, a = east, origin = west, { conditional = false, proxy = true, code = 200 } = {}) {
  const observation = frame(at, [a], origin, code)
  const web = {
    arn: edge.arn,
    groups: [{ arn: 'proxy', name: 'stack-web-proxy' }, { arn: 'primary', name: 'stack-web' }, { arn: 'standby', name: 'stack-web-c' }],
    listeners: [{ routes: [
      { priority: 2, default: false, paths: ['/*'], hosts: [], other_conditions: conditional ? ['http-header'] : [],
        forward: [{ group_arn: 'proxy', weight: 1 }] },
      { priority: 20, default: false, paths: ['/*'], hosts: [], other_conditions: [],
        forward: [{ group_arn: 'primary', weight: 100 }, { group_arn: 'standby', weight: 0 }] },
    ] }],
  }
  return { ...observation, edges: [web], health: [
    { group_arn: 'proxy', targets: proxy ? [ingress] : [] },
    { group_arn: 'primary', targets: [a] }, { group_arn: 'standby', targets: [west] },
  ] }
}

test('exposes a confirmed app response during conditional HAProxy staging without claiming a route or failover', () => {
  const observation = proxyFrame(5, east, west, { conditional: true, proxy: false })
  const [loadBalancer] = observation.edges
  assert.equal(albRouteObservation(loadBalancer, observation, emptyAlbTimeline, 'web', webInstances), undefined)
  assert.equal(albAppResponse(loadBalancer, observation, 'web', webInstances).responseNodeId, west.id)
  assert.equal(albAppResponse(loadBalancer, observation, 'web', webInstances.map((node) => ({ ...node, role: 'api' }))), undefined)
  assert.equal(albAppResponse(loadBalancer, { ...observation, probes: [{ ...observation.probes[0], edge_arn: 'other-alb' }] },
    'web', webInstances), undefined)
})

test('uses the retained app health groups to prove a C response after A failed behind HAProxy', () => {
  const first = proxyFrame(1, east, east)
  const [loadBalancer] = first.edges
  let timeline = observeAlb(emptyAlbTimeline, first, webInstances)
  const baseline = albRouteObservation(loadBalancer, first, timeline, 'web', webInstances)
  assert.deepEqual(baseline.proxies.map(({ node_id }) => node_id), [ingress.id])
  assert.deepEqual(baseline.groups, ['proxy'])
  assert.equal(baseline.response.responseNodeId, east.id)
  assert.equal(baseline.activeZone, undefined)

  const down = { ...east, state: 'unhealthy' }
  timeline = observeAlb(timeline, proxyFrame(3, down), webInstances)
  assert.deepEqual(kinds(timeline), ['outage'])
  for (const invalid of [proxyFrame(5, down, west, { proxy: false }), proxyFrame(5, down, west, { code: 503 })]) {
    assert.deepEqual(kinds(observeAlb(timeline, invalid, webInstances)), ['outage'])
  }
  const recovered = proxyFrame(5, down)
  assert.equal(albRouteObservation(loadBalancer, recovered, observeAlb(emptyAlbTimeline, recovered, webInstances),
    'web', webInstances).confirmation, undefined)
  timeline = observeAlb(timeline, recovered, webInstances)
  assert.deepEqual(kinds(timeline), ['outage', 'different-az'])
  assert.equal(albRouteObservation(loadBalancer, recovered, timeline, 'web', webInstances).confirmation.responseNodeId, west.id)
})

test('uses service observations in time order and preserves an outage through unknown readings', () => {
  const services = (state) => new Map([[east.id, [{ node_id: east.id, name: 'FastAPI', state }]]])
  let state = observeServices(emptyServiceTimeline, 5, services('unhealthy'))
  assert.equal(observeServices(state, 4, services('healthy')), state)
  assert.equal(observeServices(state, NaN, services('healthy')), state)
  state = observeServices(state, 6, services('unknown'))
  state = observeServices(state, 7, services('healthy'))
  assert.deepEqual(kinds(state), ['outage', 'recovery'])
  assert.ok(state.events.every((event) => event.signal === 'prometheus' && event.name === 'FastAPI'))
})

test('keeps an observed service failure through a collection gap and waits for its own recovery', () => {
  const named = (kind, state) => ({ node_id: east.id, name: 'Gateway', kind, state })
  const services = (...checks) => new Map([[east.id, checks]])
  let state = observeServices(emptyServiceTimeline, 1, services(named('service', 'unhealthy'), named('collector', 'healthy')))
  state = observeServices(state, 2, services(named('collector', 'unhealthy')))
  state = observeServices(state, 3, new Map())
  state = observeServices(state, 4, services(named('collector', 'healthy')))
  assert.deepEqual(state.events.map(({ kind, signal }) => [kind, signal]), [
    ['outage', 'prometheus'], ['outage', 'collector'], ['recovery', 'collector'],
  ])
  state = observeServices(state, 5, services(named('service', 'unhealthy'), named('collector', 'healthy')))
  assert.equal(state.events.length, 3)
  state = observeServices(state, 6, services(named('service', 'healthy'), named('collector', 'healthy')))
  assert.deepEqual(state.events.map(({ kind, signal, at }) => [kind, signal, at]), [
    ['outage', 'prometheus', 1], ['outage', 'collector', 2], ['recovery', 'collector', 4], ['recovery', 'prometheus', 6],
  ])
})

test('shows the twelve most recent ALB and service events together with newest first', () => {
  const at = Array.from({ length: 15 }, (_, index) => index + 1)
  const service = { ...emptyServiceTimeline, events: at.filter((value) => value % 2).map((value) => ({ at: value })) }
  const alb = { ...emptyAlbTimeline, events: at.filter((value) => value % 2 === 0).map((value) => ({ at: value })) }
  assert.deepEqual(latestAvailabilityEvents(service, alb).map((event) => event.at), at.slice(-12).reverse())
  assert.equal(service.events[0].at, 1)
  assert.equal(alb.events[0].at, 2)
})

test('Web details retain a fallback when only HTTP health is available', async () => {
  const { readFile } = await import('node:fs/promises')
  const source = await readFile(new URL('../src/LiveOverview.tsx', import.meta.url), 'utf8')
  assert.match(source, /instance\.role === 'web' && !nginx && <p[^>]*>Nginx 재시작 정보 없음<\/p>/)
  assert.match(source, /services=\{nodeServices\}/)
  assert.match(source, /nginxRecovery\.nodes\[instance\.id\]/)
})
