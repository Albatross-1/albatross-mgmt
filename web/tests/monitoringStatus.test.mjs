import assert from 'node:assert/strict'
import { test } from 'node:test'
import { compareAvailabilityZones, computeStatus, monitoringForNode, parseNodeMonitoring, serviceStatus } from '../src/monitoringStatus.ts'

const a = { id: 'i-a', role: 'api', state: 'running', availability_zone: 'ap-northeast-2a' }
const c = { ...a, id: 'i-c', availability_zone: 'ap-northeast-2c' }
const healthy = { node_id: a.id, name: 'FastAPI', state: 'healthy', kind: 'service' }
const collector = { node_id: a.id, name: 'Telegraf', state: 'unhealthy', kind: 'collector' }

test('orders the main zones before the witness and sorts later zones by name', () => {
  assert.deepEqual(['ap-northeast-2e', 'ap-northeast-2b', 'ap-northeast-2d', 'ap-northeast-2a', 'ap-northeast-2c']
    .sort(compareAvailabilityZones), ['ap-northeast-2a', 'ap-northeast-2c', 'ap-northeast-2b', 'ap-northeast-2d', 'ap-northeast-2e'])
})

test('keeps AWS compute checks, observed service health and collector failures independent', () => {
  const impaired = { ...a, aws_status_checks: { status: 'observed', system: 'impaired', instance: 'ok' } }
  assert.match(computeStatus(impaired).label, /검사 이상/)
  assert.equal(serviceStatus(impaired, [collector, healthy]).tone, 'good')
  assert.equal(serviceStatus(a, [collector], { status: 'awaiting_samples' }).label, '첫 수집 대기')
  assert.equal(serviceStatus(a, [{ ...healthy, state: 'unhealthy' }]).tone, 'bad')
  assert.equal(computeStatus({ ...a, aws_status_checks: { status: 'permission_denied' } }).tone, 'muted')
  assert.equal(serviceStatus({ ...a, role: 'etcd' }, [healthy]), undefined)
})

test('isolates the failed AZ, rejects a mismatching node AZ, and preserves deployment evidence', () => {
  const zones = new Map([[a.availability_zone, { status: 'observed' }], [c.availability_zone, { status: 'unavailable' }]])
  const records = new Map([[c.id, { availability_zone: c.availability_zone, status: 'observed' }]])
  assert.equal(monitoringForNode(a, records, zones).status, 'observed')
  const failedZone = monitoringForNode(c, records, zones)
  assert.equal(failedZone.status, 'unavailable')
  assert.equal(serviceStatus(c, [{ ...healthy, node_id: c.id }], failedZone).label, '조회 불가')
  assert.equal(serviceStatus(c, [], failedZone, { state: 'not_deployed' }).label, '미배포')
  assert.deepEqual(monitoringForNode(a, new Map([[a.id, records.get(c.id)]]), zones), { status: 'unavailable' })
  assert.equal(parseNodeMonitoring({ status: 'observed', availability_zone: 9 }), undefined)
})
