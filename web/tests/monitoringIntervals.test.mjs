import assert from 'node:assert/strict'
import { test } from 'node:test'
import { intervalLabel, nodeIntervals } from '../src/features/monitoring/monitoringIntervals.ts'

const values = { collection: '7s', prometheus_scrape: '19s', loki_flush: '31s' }
const inventory = { stack_id: 'alpha', monitoring_intervals: values }

test('지표와 로그에 각자 적용된 주기를 표시하고 Prometheus 조회 주기를 구분한다', () => {
  assert.deepEqual(intervalLabel('metrics', values), { value: '7s', title: 'Telegraf 지표 수집 주기 7s · Prometheus 수집 주기 19s' })
  assert.deepEqual(intervalLabel('logs', values), { value: '31s', title: 'Loki 로그 전송 주기 31s' })
  assert.equal(intervalLabel('logs', { loki_flush: '250ms' }).value, '250ms')
})

test('이전 VPC나 다른 수집 방식의 호스트에는 주기를 표시하지 않는다', () => {
  for (const role of ['web', 'api', 'db', 'db_standby', 'db_restore']) assert.equal(nodeIntervals(inventory, 'alpha', role), values)
  assert.equal(nodeIntervals(inventory, 'beta', 'web'), undefined)
  assert.equal(nodeIntervals(inventory, 'alpha', 'monitoring'), undefined)
  assert.equal(nodeIntervals(undefined, 'alpha', 'web'), undefined)
  assert.equal(nodeIntervals({ stack_id: 'alpha' }, 'alpha', 'db'), undefined)
})

test('일부 값만 알거나 구버전 API이면 확인되지 않은 주기는 생략한다', () => {
  for (const value of [undefined, null, '', '0s', 'abc', 45, {}, '1s extra']) {
    assert.equal(intervalLabel('metrics', { collection: value, prometheus_scrape: '20s' }), undefined)
    assert.equal(intervalLabel('logs', { collection: '7s', loki_flush: value }), undefined)
  }
})
