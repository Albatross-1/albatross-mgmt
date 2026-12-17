import assert from 'node:assert/strict'
import { existsSync } from 'node:fs'
import { test } from 'node:test'
import { serviceIdentity } from '../src/components/serviceMarks.ts'
import { routingLabel, backupScheduleLabel } from '../src/observations/resourceLabels.ts'

test('ALB combines matching groups and reports mixed or missing attributes separately', () => {
  const web = { name: 'web', load_balancing_algorithm: 'round_robin' }
  const api = { name: 'api', load_balancing_algorithm: 'least_outstanding_requests' }
  assert.equal(routingLabel([web, { ...web, name: 'api' }]), '라운드 로빈 (Round Robin)')
  assert.equal(routingLabel([web, api]), 'web · 라운드 로빈 (Round Robin)\napi · 미처리 요청 최소 (Least Outstanding Requests)')
  assert.equal(routingLabel([{ ...api, load_balancing_algorithm: 'weighted_random' }]), '가중 무작위 (Weighted Random)')
  assert.equal(routingLabel([{ name: 'web' }]), '확인 불가')
  assert.match(routingLabel([web, { name: 'api', load_balancing_algorithm: null }]), /api · 확인 불가/)
  assert.equal(routingLabel([]), '대상 그룹 없음')
})

test('an observed timer overrides Ansible defaults, including disabled timers', () => {
  const configured = '*-*-* 03:00:00 Asia/Seoul'
  const actual = { enabled: true, status: 'active', on_calendar: '*-*-* 18:30:00 Asia/Seoul' }
  assert.equal(backupScheduleLabel(null, configured), '매일 03:00 KST · Ansible 설정')
  assert.equal(backupScheduleLabel(actual, configured), '매일 18:30 KST')
  assert.equal(backupScheduleLabel({ ...actual, enabled: false }, configured), '자동 실행 꺼짐')
  assert.equal(backupScheduleLabel({ ...actual, status: 'inactive' }, configured), '자동 실행 꺼짐')
  assert.equal(backupScheduleLabel(null), '주기 미확인')
})

test('service names resolve to bundled SVGs without constructing paths from unknown names', () => {
  for (const name of ['Nginx', 'FastAPI', 'PostgreSQL', 'Grafana', 'Loki', 'Prometheus']) {
    const { mark } = serviceIdentity(' ' + name.toUpperCase() + ' ')
    assert.ok(existsSync(new URL('../public/service-marks/' + mark + '.svg', import.meta.url)))
  }
  assert.equal(serviceIdentity('../custom'), undefined)
})
