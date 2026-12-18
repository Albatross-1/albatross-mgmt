import assert from 'node:assert/strict'
import { test } from 'node:test'
import { creditNotice, HomeAwsRequestError, HomeAwsResponseError, parseFreeTierSnapshot, parseHomeResources, storedFreeTierError } from '../src/features/home/homeAwsData.ts'

const timestamp = '2026-11-29T02:14:00Z'
const unknownUsage = { service: 'Amazon EC2', usage_type: null, operation: null, region: null, unit: 'Hrs',
  free_tier_type: null, actual_usage: null, forecast_usage: null, limit: 750 }

test('distinguishes this month not queried, a successful empty response, and omitted usage values', () => {
  const snapshot = { billing_month: '2026-11', collected_at: null, usages: [] }
  assert.deepEqual(parseFreeTierSnapshot({ ...snapshot, status: 'not_collected' }), snapshot)
  assert.deepEqual(parseFreeTierSnapshot({ ...snapshot, status: 'ready', collected_at: timestamp }).usages, [])
  assert.deepEqual(parseFreeTierSnapshot({ ...snapshot, status: 'ready', collected_at: timestamp, usages: [unknownUsage] }).usages, [unknownUsage])
  assert.throws(() => parseFreeTierSnapshot({ ...snapshot, status: 'ready' }))
  assert.throws(() => parseFreeTierSnapshot({ ...snapshot, status: 'not_collected', usages: [unknownUsage] }))
  assert.throws(() => parseFreeTierSnapshot({ ...snapshot, status: 'not_collected', billing_month: '2026-13' }))
})

test('keeps unavailable regions and counts distinct from an observed count of zero', () => {
  const counts = { vpcs: 2, subnets: 0, ec2_running: 0, ec2_other: 0, nat_gateways: 0, load_balancers: null }
  const ready = { region: 'ap-northeast-2', status: 'ready', collected_at: timestamp, counts }
  const unavailable = { region: 'ap-northeast-1', status: 'unavailable', collected_at: null, counts: null }
  assert.deepEqual(parseHomeResources({ regions: [ready, unavailable] }), [ready, unavailable])
  assert.throws(() => parseHomeResources({ regions: [{ ...ready, counts: { ...counts, subnets: -1 } }] }))
})

test('keeps the credit balance optional and distinguishes zero from unavailable', () => {
  const snapshot = { billing_month: '2026-11', status: 'ready', collected_at: timestamp, usages: [unknownUsage] }
  const credit = { status: 'ready', remaining_amount: 0, currency: 'USD', collected_at: timestamp }
  assert.equal(parseFreeTierSnapshot(snapshot).credit, undefined)
  assert.deepEqual(parseFreeTierSnapshot({ ...snapshot, credit }).credit, credit)
  assert.deepEqual(parseFreeTierSnapshot({ ...snapshot, credit: { ...credit, remaining_amount: null } }).credit, { status: 'unavailable' })
  assert.deepEqual(parseFreeTierSnapshot({ ...snapshot, credit: { status: 'unavailable' } }).usages, [unknownUsage])
})


test('stored usage distinguishes missing account, unavailable storage, invalid responses and network errors', () => {
  const account = storedFreeTierError(new HomeAwsRequestError(503, 'FREE_TIER_ACCOUNT_UNCONFIGURED'))
  const storage = storedFreeTierError(new HomeAwsRequestError(503, 'FREE_TIER_CACHE_UNAVAILABLE'))
  const invalid = storedFreeTierError(new HomeAwsResponseError())
  const network = storedFreeTierError(new Error('network error'))
  assert.match(account, /계정이 등록되지 않았습니다/)
  assert.match(storage, /기록에 접근할 수 없습니다/)
  assert.match(invalid, /응답 형식/)
  assert.equal(new Set([account, storage, invalid, network]).size, 4)
})

test('credit notices use only known reasons and retain saved usage when the balance is unavailable', () => {
  const stored = { status: 'ready', billing_month: '2026-11', collected_at: timestamp, usages: [unknownUsage] }
  for (const [reason, notice] of [['plan_not_found', /찾지 못/], ['access_denied', /권한/],
    ['no_balance', /제공하지/], ['retry_later', /다시 조회/], ['constructor', /이전 조회/], [undefined, /이전 조회/]]) {
    const result = parseFreeTierSnapshot({ ...stored, credit: { status: 'unavailable', reason } })
    assert.match(creditNotice(result.credit), notice)
    assert.deepEqual(result.usages, stored.usages)
  }
  assert.equal(creditNotice({ status: 'ready', remaining_amount: 0, currency: 'USD', collected_at: timestamp }), '')
})
