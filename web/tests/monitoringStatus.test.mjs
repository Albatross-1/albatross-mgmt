import assert from 'node:assert/strict'
import { test } from 'node:test'
import { compareAvailabilityZones, computeStatus, monitoringForNode, parseNodeMonitoring, serviceObservationsForDisplay, serviceStatus } from '../src/features/monitoring/monitoringStatus.ts'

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

test('shows a verified service stop even when an earlier Prometheus check is healthy', () => {
  const stopped = { state: 'stopped', vpc_id: 'vpc-test', observed_at: '2026-12-11T07:05:40Z' }
  for (const role of ['web', 'api', 'db', 'db_standby']) {
    assert.equal(serviceStatus({ ...a, role }, [collector, healthy], { status: 'observed' }, stopped).label, '중지 확인')
  }
  const monitoring = { status: 'observed' }
  const monitor = { ...a, role: 'monitoring' }
  const stopping = { ...stopped, state: 'stopping', observed_at: null }
  assert.equal(serviceStatus(a, [healthy], monitoring, stopping).label, '중지 실행 중')
  assert.equal(serviceStatus(a, [healthy], monitoring, { ...stopped, observed_at: null }).label, '응답 확인')
  assert.equal(serviceStatus(monitor, [healthy], monitoring, stopped).label, '응답 확인')
  assert.deepEqual(serviceObservationsForDisplay(a, [collector, healthy], monitoring, stopping), [collector])
  assert.deepEqual(serviceObservationsForDisplay(a, [collector, healthy], monitoring, stopped), [collector])
  assert.deepEqual(serviceObservationsForDisplay(monitor, [healthy], monitoring, stopped), [healthy])
  assert.deepEqual(serviceObservationsForDisplay(a, [healthy], monitoring, { ...stopped, state: 'running' }), [healthy])
  assert.deepEqual(serviceObservationsForDisplay(a, [collector, healthy], { status: 'unavailable', reason: 'scrape_failed' }), [collector])
  assert.deepEqual(serviceObservationsForDisplay(a, [collector, healthy], { status: 'unavailable' }), [])
})

test('distinguishes transitions and stopped instances from unknown or stale service checks', () => {
  for (const [state, tone, label] of [
    ['pending', 'blue', '시작 중'], ['stopping', 'warning', '중지 중'], ['stopped', 'bad', '중지됨'],
    ['shutting-down', 'warning', '삭제 중'], ['terminated', 'bad', '삭제됨'],
  ]) {
    const node = { ...a, state }
    assert.equal(computeStatus(node).tone, tone)
    assert.equal(computeStatus(node).label, label)
    assert.equal(serviceStatus(node, [healthy]).tone, tone)
    assert.deepEqual(serviceObservationsForDisplay(node, [healthy]), [])
  }
  assert.equal(serviceStatus(a, [healthy]).tone, 'good')
  assert.equal(serviceStatus(a, [healthy], { status: 'unavailable' }).tone, 'muted')
  assert.equal(serviceStatus(a, [healthy], undefined, { state: 'stopping' }).tone, 'warning')
  assert.equal(serviceStatus(a, [healthy], undefined, { state: 'stopped', observed_at: 'seen' }).tone, 'bad')
  assert.notEqual(computeStatus({ ...a, state: 'stopping' }).icon, computeStatus({ ...a, state: 'shutting-down' }).icon)
})
