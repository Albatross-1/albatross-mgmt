// Run against the isolated console benchmark API, using the production FE build.
const assert = require('node:assert/strict')
const { chromium } = require('playwright')

const origin = process.env.BENCHMARK_ORIGIN
const timeout = 20_000
const section = '.ansible-deployment'
const metric = '.console-metric-plot svg'
const logs = '.console-service-logs[aria-label="Loki 로그"]'
const byId = (id) => 'button[id="topology-node:' + id + '"]'

async function trace() {
  const response = await fetch(origin + '/api/_benchmark')
  assert.equal(response.status, 200)
  return response.json()
}

async function startMarks(page) {
  await page.evaluate(() => {
    window.benchmarkStart = performance.now()
    performance.clearResourceTimings()
  })
}

async function paint(page, selector, text) {
  await page.waitForFunction(({ selector, text }) => {
    const node = document.querySelector(selector)
    return node?.getClientRects().length && (text === undefined || node.textContent.includes(text))
  }, { selector, text }, { timeout, polling: 'raf' })
  return page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => {
    requestAnimationFrame(() => resolve(Math.round(performance.now() - (window.benchmarkStart ?? 0))))
  })))
}

async function overview(page, id) {
  return paint(page, byId(id) + ' .node-service-state[data-tone="good"] [aria-label="응답 확인"]')
}

async function inspectNode(page, id, empty = false) {
  await startMarks(page)
  await page.locator(byId(id)).click()
  const [instruments, logOutput] = await Promise.all([
    paint(page, metric),
    empty ? paint(page, logs, '최근 30분 동안 정상 헬스체크 외에 표시할 로그가 없습니다.')
      : paint(page, logs + ' .console-service-log-rows li'),
  ])
  if (empty) {
    assert.equal(await page.locator(logs + ' .console-service-log-rows li').count(), 0)
    assert.doesNotMatch(await page.locator(logs).innerText(), /fixture AZ log/)
  }
  return { metric: instruments, logs: logOutput }
}

function compact({ trace: entries, memoryKiB }) {
  const summary = {}
  for (const entry of entries) {
    const className = entry.kind === 'api'
      ? entry.name.replace(/\/i-[a-f0-9]+/g, '/:node').replace(/\/demo-[a-f0-9]+/g, '/:stack')
        .replace(/\/[a-f0-9]{8}-[a-f0-9-]{27,}/g, '/:run') : entry.kind
    if (entry.kind === 'api' && !/inventory\/aws|metrics|\/logs$|traffic\/alb|failover-demo|\/ansible/.test(className)) continue
    const group = summary[className] ??= { count: 0, ms: 0 }
    group.count++
    group.ms = Math.round((group.ms + entry.ms) * 10) / 10
    if (entry.status && entry.status >= 400) group.errors = (group.errors ?? 0) + 1
  }
  return { summary, memoryKiB }
}

async function deployment(page, action) {
  const run = page.locator(section + ' .deployment-latest')
  const previous = await run.getAttribute('data-run-id', { timeout: 350 }).catch(() => null)
  const btn = page.locator(section).getByRole('button', { name: action === 'start' ? '서비스 가동' : '서비스 중지', exact: true })
  await startMarks(page)
  const accepted = page.waitForResponse((response) =>
    response.request().method() === 'POST' && response.url().endsWith('/ansible/deployments'), { timeout })
  await btn.click()
  const response = await accepted
  assert.equal(response.status(), 202, (await response.text()).slice(0, 240))
  const body = await response.json()
  assert.notEqual(body.run_id, previous)
  const requestMs = Math.round(response.request().timing().responseEnd)
  const progress = await paint(page, section + ' .ansible-run strong', action === 'start' ? '가동 실행 중' : '중지 실행 중')
  const runDetails = page.locator(section + ' [data-run-id="' + body.run_id + '"] summary').first()
  await runDetails.click()
  const labels = action === 'start' ? ['PostgreSQL', 'FastAPI', 'Nginx'] : ['Nginx 중지', 'FastAPI 중지', 'PostgreSQL 중지']
  const stages = await Promise.all(labels.map((name) => paint(page, section + ' .deployment-stages', name)))
  const finish = await paint(page, section + ' .ansible-run strong', action === 'start' ? '가동 중' : '중지 확인')
  return { requestMs, progress, stages, finish }
}

async function failover(page) {
  const panel = page.locator('.node-failover-demo')
  const posts = []
  const capture = request => {
    if (request.method() === 'POST' && request.url().includes('/failover-demo')) posts.push(request.url())
  }
  page.on('request', capture)
  const confirmation = panel.getByRole('alertdialog')
  await panel.getByRole('button', { name: '서비스 복구 시연', exact: true }).waitFor()
  assert.equal(await panel.getByRole('button', { name: '모의 서비스 중지', exact: true }).count(), 0)
  assert.equal(posts.length, 0)
  await panel.getByRole('button', { name: '서버 복구 시연', exact: true }).click({ timeout })
  await confirmation.waitFor()
  assert.match(await confirmation.innerText(), /EC2를 중지하고 모니터링 시스템의 자동 복구를 확인합니다/)
  await startMarks(page)
  const accepted = page.waitForResponse((response) =>
    response.request().method() === 'POST' && response.url().endsWith('/failover-demo'), { timeout })
  await panel.getByRole('button', { name: '시연 시작' }).click()
  const response = await accepted
  assert.equal(response.status(), 202, (await response.text()).slice(0, 240))
  const requestMs = Math.round(response.request().timing().responseEnd)
  const result = '.availability-drill-result'
  const progress = await paint(page, result + '[data-phase="running"]')
  const details = panel.locator(result + ' details')
  await details.waitFor()
  assert.equal(await details.evaluate(el => el.open), false)
  await details.locator('summary').click()
  assert.equal(await details.evaluate(el => el.open), true)
  const [stopped, alternate] = await Promise.all([
    paint(page, result + ' .demo-details', '중지 관측'), paint(page, result + ' .demo-details', '다른 AZ 응답'),
  ])
  assert.equal(await panel.getByRole('button', { name: '지금 복구' }).count(), 0)
  const monitorStart = await paint(page, result, '모니터링 서버의 EC2 시작 요청')
  const [resumed, recovered, finish] = await Promise.all([
    paint(page, result, 'EC2 재기동'), paint(page, result, '응답 복귀'), paint(page, result, '전환·복구 확인'),
  ])
  await page.locator('.node-status-line').filter({ hasText: '응답 복귀' }).first().waitFor()
  page.off('request', capture)
  assert.deepEqual(posts, [response.url()])
  return { requestMs, progress, stopped, alternate, monitorStart, resumed, recovered, finish }
}

async function checkReadiness(page, meta, path) {
  // Keep the first GET open until the dialog is visible. This scenario must
  // never dispatch, including when the current DB writer changes mid-review.
  let release
  let hold = new Promise(resolve => { release = resolve })
  const panel = page.locator('.node-failover-demo')
  const dialog = panel.getByRole('alertdialog')
  const start = dialog.getByRole('button', { name: '시연 시작' })
  let primary
  let peer
  let posts = 0
  await page.route('**/api/inventory/aws*', async route => {
    const response = await route.fetch()
    const data = await response.json()
    const members = data.instances.filter(n => n.role === 'web')
    for (const node of members) node.role = 'db'
    const target = members.find(n => n.id === meta.first)
    const other = members.find(n => n.id !== meta.first)
    primary ??= { id: target.id, name: target.name, zone: target.availability_zone }
    peer ??= { id: other.id, name: other.name, zone: other.availability_zone }
    await route.fulfill({ response, json: data })
  })
  await page.route('**/api/stacks/*/failover-demo*', async route => {
    if (route.request().method() !== 'GET') {
      posts++
      return route.abort()
    }
    const scope = Object.fromEntries(new URL(route.request().url()).searchParams)
    await hold
    const permitted = primary.id === scope.node_id
    return route.fulfill({ json: { stack_id: meta.stack, vpc_id: scope.vpc_id, scope,
      workloads: { db: { target: permitted ? primary : null, primary, standby: permitted ? peer : null,
        autonomous_recovery: true, service_enabled: permitted, ec2_enabled: permitted,
        message: permitted ? null : '대기 DB입니다.' } } } })
  })
  await page.goto(path)
  await overview(page, meta.first)
  const node = page.locator(byId(meta.first))
  assert.equal(await node.locator('.node-request-activity').count(), 0)
  await node.click()
  await panel.getByRole('heading', { name: '모의 장애', exact: true }).waitFor()
  await panel.getByRole('button', { name: '모의 서버 중지' }).click()
  await dialog.getByText('상태 확인 중', { exact: true }).waitFor()
  assert.equal(await start.isDisabled(), true)
  release()
  await dialog.locator('.demo-confirm-target').first().waitFor()
  assert.equal(await start.isEnabled(), true)
  await node.locator('.node-leader').waitFor()
  await dialog.getByRole('button', { name: '취소' }).click()
  // Reopening after a successful read must still require fresh readiness.
  hold = new Promise(resolve => { release = resolve })
  await panel.getByRole('button', { name: '모의 서버 중지' }).click()
  await dialog.getByText('상태 확인 중', { exact: true }).waitFor()
  assert.equal(await start.isDisabled(), true)
  release()
  await dialog.getByText('자동 복구 준비 완료').waitFor()
  assert.equal(await start.isEnabled(), true)
  ;[primary, peer] = [peer, primary]
  await dialog.getByText(/대상이 바뀌었습니다/).waitFor()
  assert.equal(await start.isDisabled(), true)
  await page.locator(byId(primary.id) + ' .node-leader').waitFor()
  assert.equal(await node.locator('.node-leader').count(), 0)
  await dialog.getByRole('button', { name: '취소' }).click()
  assert.equal(posts, 0)
  console.log(JSON.stringify({ pendingClick: 'passed', primaryChange: 'passed', posts }))
}

async function checkReadErrors(page, meta, path) {
  await page.route('**/api/stacks/*/nodes/*/logs*', (route) => route.fulfill({ status: 503, json: { detail: 'fixture failure' } }))
  await page.goto(path)
  await overview(page, meta.first)
  await page.locator(byId(meta.first)).click()
  await paint(page, logs, '로그를 불러오지 못했습니다.')
  assert.equal(await page.locator(logs + ' .console-service-log-rows li').count(), 0)
  await page.route('**/api/team-setup/aws', (route) => route.fulfill({ json: { connected: false, session_expired: true } }))
  await page.reload()
  await page.getByText('AWS 로그인 세션이 만료됐습니다.').waitFor()
  assert.equal(await page.locator(byId(meta.first)).count(), 0)
  console.log(JSON.stringify({ lokiFailure: 'passed', expiredLogin: 'passed' }))
}

async function checkHomePricing(page) {
  // The pricing and billing links must work even when the public feeds are offline.
  await page.route(/^https:\/\/(status\.aws\.amazon\.com|pricing\.us-east-1\.amazonaws\.com)\//, route => route.abort())
  const menu = page.getByRole('navigation', { name: '관리 메뉴' })
  const home = menu.getByRole('link', { name: '홈', exact: true })
  await home.click()
  await page.getByRole('heading', { name: '이번 달 무료 한도 사용량' }).waitFor()
  await page.getByRole('link', { name: 'AWS 요금 보기' }).click()
  await page.waitForFunction(() => document.activeElement?.id === 'home-prices')
  assert.equal(await home.getAttribute('aria-current'), 'page')
  assert.equal(await menu.getByRole('link', { name: 'AWS 비용' }).count(), 0)
  const bill = page.getByRole('link', { name: 'AWS 청구서 열기' })
  assert.equal(await bill.getAttribute('href'), 'https://console.aws.amazon.com/billing/home#/bills')
}

// Exercise only the isolated API. Abort any accidental mutation before it can run.
async function checkReadBudget(page, meta, path) {
  const reads = []
  let writes = 0
  let hasVpc = true
  let busy = false
  const count = ending => reads.filter(url => url.pathname.endsWith(ending)).length
  await page.route('**/api/**', async route => {
    const request = route.request()
    if (request.method() !== 'GET') {
      writes++
      return route.abort()
    }
    const url = new URL(request.url())
    reads.push(url)
    if (url.pathname.endsWith('/inventory/aws') && !hasVpc) {
      const response = await route.fetch()
      const data = await response.json()
      return route.fulfill({ response, json: { ...data, vpc: null, instances: [], subnets: [] } })
    }
    if (url.pathname.endsWith('/ansible/deployments')) {
      const response = await route.fetch()
      const data = await response.json()
      const compact = url.searchParams.get('latest_only') === 'true'
      const runs = ['latest', 'previous'].map(run_id => ({
        stack_id: meta.stack, run_id, source_revision: data.source_revision, events: [],
        created_at: new Date().toISOString(), status: 'succeeded', action: 'start',
      }))
      return route.fulfill({ response, json: { ...data, runs: compact ? runs.slice(0, 1) : runs, previous_count: 1 } })
    }
    if (url.pathname.endsWith('/terraform/execution')) {
      return route.fulfill({ json: { enabled: true, busy, destroy_allowed: true } })
    }
    if (url.pathname.endsWith('/terraform/configurations')) {
      return route.fulfill({ json: { configurations: [{ id: 'default', label: 'Fixture' }] } })
    }
    if (url.pathname.endsWith('/audit/catalog')) {
      return route.fulfill({ json: { ready: false, checks: [], targets: [], repositories: [], scopes: [] } })
    }
    return route.continue()
  })
  await page.goto(path)
  await overview(page, meta.first)
  const history = page.locator(section + ' .deployment-history')
  await history.locator('summary').first().waitFor()
  assert.equal(count('/inventory/vmware'), 0)
  const summary = page.locator('.console-live-summary')
  assert.deepEqual(await summary.locator('h2').allTextContents(), ['AWS 인스턴스', 'AWS EC2 검사', '서비스 응답'])
  assert.doesNotMatch(await summary.innerText(), /VMware/)
  const instances = await page.locator('.flow-node[id^="topology-node:"]').count()
  assert.ok(instances > 0)
  assert.equal(await summary.locator('strong').first().innerText(), instances + '대')
  assert.equal(count('/ansible/deployments'), 1)
  assert.equal(reads.find(url => url.pathname.endsWith('/ansible/deployments')).search, '?latest_only=true')
  await history.locator('summary').first().click()
  await history.locator('[data-run-id="previous"]').waitFor()
  assert.equal(count('/ansible/deployments'), 2)
  await history.locator('summary').first().click()
  await inspectNode(page, meta.first)
  await page.waitForTimeout(5_500)
  for (const path of ['/terraform/execution', '/audit/catalog', '/failover-demo']) assert.equal(count(path), 1, path)
  assert.equal(count('/ansible/deployments'), 2)
  assert.equal(count('/operations/runs'), 0)
  assert.ok(count('/logs') >= 2 && count('/service-health') >= 2)
  const select = name => page.getByRole('button', { name, exact: true })
  await select('인프라 구성').click()
  await page.locator('dialog[open] select').first().waitFor()
  assert.equal(count('/terraform/execution'), 2)
  await page.keyboard.press('Escape')
  await select('인프라 삭제').click()
  const confirm = select('삭제 실행')
  await confirm.waitFor()
  assert.equal(count('/terraform/execution'), 3)
  busy = true
  await page.locator('dialog[open] button:disabled').filter({ hasText: '삭제 실행' }).waitFor()
  await page.keyboard.press('Escape')
  busy = false
  const visibility = hidden => page.evaluate(hidden => {
    if (hidden) Object.defineProperty(document, 'hidden', { configurable: true, value: true })
    else delete document.hidden
    document.dispatchEvent(new Event('visibilitychange'))
  }, hidden)
  await visibility(true)
  const apiReads = () => reads.filter(url => !['/api/auth/session', '/api/team-setup/aws'].includes(url.pathname)).length
  const paused = apiReads()
  await page.waitForTimeout(5_500)
  assert.equal(apiReads(), paused, 'Background tab kept polling')
  const resumed = page.waitForResponse(response => response.url().includes('/ansible/deployments?latest_only=true'))
  await visibility(false)
  await resumed
  assert.equal(count('/ansible/deployments'), 3)
  hasVpc = false
  const inventory = page.waitForResponse(response => response.url().includes('/inventory/aws'))
  await page.reload()
  await inventory
  await page.waitForTimeout(500)
  assert.equal(count('/ansible/deployments'), 3)
  await page.route('**/api/stacks', route => route.fulfill({ json: { stacks: [], default_stack_id: null } }))
  await page.route('**/api/team-setup/aws', route => route.fulfill({ json: { connected: false } }))
  const setup = page.waitForResponse(response => response.url().endsWith('/team-setup/aws'))
  await page.reload()
  await setup
  await page.getByRole('heading', { name: '운영 현황', exact: true }).first().waitFor()
  assert.equal(count('/inventory/vmware'), 0)
  assert.equal(await summary.count(), 0)
  await checkHomePricing(page)
  assert.equal(writes, 0)
  console.log(JSON.stringify({ idleReads: 'passed', tabResume: 'passed', history: 'passed', executionLock: 'passed', absentVpc: 'passed', writes }))
}

async function main() {
  const meta = await trace()
  const live = Boolean(meta.alternateAz)
  const browser = await chromium.launch({
    args: ['--disable-background-networking'],
  })
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })
    page.setDefaultTimeout(timeout)
    const path = origin + '/?stack_id=' + meta.stack + '#overview'
    if (process.env.BENCHMARK_MODE === 'reads' && !live) return await checkReadBudget(page, meta, path)
    if (process.env.BENCHMARK_MODE === 'readiness' && !live) return await checkReadiness(page, meta, path)
    if (process.env.BENCHMARK_MODE === 'checks') return await checkReadErrors(page, meta, path)
    if (process.env.BENCHMARK_MODE === 'recovery' && !live) {
      await page.goto(path)
      await overview(page, meta.first)
      await inspectNode(page, meta.first)
      console.log(JSON.stringify({ recovery: await failover(page) }))
      return
    }
    const readings = []
    const passes = process.env.BENCHMARK_MODE === 'operations' ? 0 : 3
    for (let pass = 0; pass < passes; pass++) {
      if (page.url() === path) await page.reload({ waitUntil: 'domcontentloaded' })
      else await page.goto(path, { waitUntil: 'commit' })
      const initial = await overview(page, meta.first)
      const first = await inspectNode(page, meta.first)
      const awsData = compact(await trace())
      if (live) {
        const alternateAz = await inspectNode(page, meta.alternateAz)
        readings.push({ initial, ...first, alternateAz, firstTrace: awsData, alternateTrace: compact(await trace()) })
        continue
      }
      const alternate = page.getByRole('button', { name: /^Fixture B/ }).filter({ hasNotText: 'VPC 설정' }).first()
      await startMarks(page)
      await alternate.click()
      await page.waitForFunction(() => location.search.includes('fixture-second'))
      assert.equal(await page.locator(byId(meta.first)).count(), 0, 'The previous stack is visible after selection')
      const switched = await overview(page, meta.second)
      const second = await inspectNode(page, meta.second, true)
      // Fixture B deliberately has monitoring but no deployment registration.
      if (pass === 0) {
        const blocked = page.locator(section)
        await blocked.getByRole('button', { name: '서비스 가동', exact: true }).click()
        await blocked.getByText('Ansible 실행기가 아직 배포 목록을 만들지 않았습니다.', { exact: true }).waitFor()
      }
      readings.push({ initial, ...first, switched, second, firstTrace: awsData, switchTrace: compact(await trace()) })
    }
    console.log(JSON.stringify({ readings }))
    if (live) return
    await page.goto(path, { waitUntil: 'commit' })
    await overview(page, meta.first)
    await paint(page, section + ' .ansible-run strong', '가동 준비 완료')
    const start = await deployment(page, 'start')
    const stop = await deployment(page, 'stop')
    console.log(JSON.stringify({ start, stop, trace: compact(await trace()) }))
    await inspectNode(page, meta.first)
    const ec2 = await failover(page)
    console.log(JSON.stringify({ ec2, trace: compact(await trace()) }))
  } finally {
    await browser.close()
  }
}

main().catch((error) => { console.error(error); process.exitCode = 1 })
