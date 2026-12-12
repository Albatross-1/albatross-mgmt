import assert from 'node:assert/strict'
import { test } from 'node:test'
import { networkChartLimit } from '../src/features/monitoring/networkChartScale.ts'

test('low network traffic stays on the same scale as samples come and go', () => {
  assert.equal(networkChartLimit(0), 250_000)
  assert.equal(networkChartLimit(35_600), networkChartLimit(55_000))
  assert.equal(55_000 / networkChartLimit(55_000) * 100, 22)
})

test('network axis grows in steps and includes each larger peak', () => {
  assert.equal(networkChartLimit(250_000), 250_000)
  assert.equal(networkChartLimit(250_001), 500_000)
  assert.equal(networkChartLimit(499_999), 500_000)
  assert.equal(networkChartLimit(500_001), 1_000_000)
})
