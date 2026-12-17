import assert from 'node:assert/strict'
import { test } from 'node:test'
import { albStatus } from '../src/features/overview/albTargetStatus.ts'

test('ALB distinguishes stopped instances from ordinary unused targets', () => {
  assert.deepEqual(albStatus({ state: 'unused', reason: 'Target.InvalidState' }), { label: 'EC2 요청 불가', tone: 'bad' })
  assert.deepEqual(albStatus({ state: 'unused', reason: 'Target.NotInUse' }), { label: '미사용', tone: 'muted' })
})

test('ALB renders measured target health without inferring a failover', () => {
  for (const [state, tone] of Object.entries({
    healthy: 'good', unhealthy: 'bad', 'unhealthy.draining': 'bad', initial: 'blue',
    draining: 'blue', unavailable: 'muted', unknown: 'muted',
  })) assert.equal(albStatus({ state }).tone, tone, state)
  assert.equal(albStatus({ state: 'future-state' }).label, 'future-state')
})

test('Web details retain a fallback when only HTTP health is available', async () => {
  const { readFile } = await import('node:fs/promises')
  const source = await readFile(new URL('../src/features/overview/LiveOverview.tsx', import.meta.url), 'utf8')
  const details = await readFile(new URL('../src/features/overview/components/InstanceDetails.tsx', import.meta.url), 'utf8')
  assert.match(details, /instance\.role === 'web' && !nginx && <p[^>]*>Nginx 재시작 정보 없음<\/p>/)
  assert.match(source, /services=\{nodeServices\}/)
  assert.match(source, /nginxRecovery\.nodes\[instance\.id\]/)
})
