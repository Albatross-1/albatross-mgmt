import assert from 'node:assert/strict'
import { existsSync } from 'node:fs'
import { test } from 'node:test'
import { serviceIdentity } from '../src/components/serviceMarks.ts'
import { routingLabel, backupScheduleLabel, inspectorTitle, connectivityLabel, exposureLabel } from '../src/observations/resourceLabels.ts'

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

test('resource panels describe the selected kind and preserve unknown AWS values', () => {
  for (const [kind, title] of Object.entries({
    vpc: 'VPC 상세', zone: '가용 영역 상세', subnet: '서브넷 상세', nat: 'NAT 게이트웨이 상세',
    alb: 'ALB 상세', s3: 'S3 백업 상세', node: '서비스 상세',
  })) assert.equal(inspectorTitle(kind), title)
  assert.equal(inspectorTitle(), '리소스 상세')
  assert.equal(connectivityLabel('public'), '퍼블릭')
  assert.equal(connectivityLabel('private'), '프라이빗')
  assert.equal(exposureLabel('internet-facing'), '인터넷 연결')
  assert.equal(exposureLabel('internal'), '내부 전용')
  assert.equal(exposureLabel('unknown'), 'unknown')
  assert.equal(connectivityLabel(null), null)
})
