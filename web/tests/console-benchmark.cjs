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
  return paint(page, byId(id) + ' .node-status-line[data-tone="good"] .node-status-value', '응답 확인')
}

async function inspectNode(page, id, empty = false) {
  await startMarks(page)
  await page.locator(byId(id)).click()
  const [instruments, logOutput] = await Promise.all([
    paint(page, metric),
    empty ? paint(page, logs, '최근 30분에 확인된 로그가 없습니다.')
      : paint(page, logs + ' .console-service-log-rows li'),
  ])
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
  await panel.getByRole('button', { name: '모의 서비스 중지', exact: true }).click({ timeout })
  await confirmation.waitFor()
  assert.match(await confirmation.innerText(), /Nginx 강제 종료 후 systemd가 재시작을 시도/)
  assert.doesNotMatch(await confirmation.innerText(), /[0-9]+(분|초) 뒤|자동 시작을 예약/)
  await confirmation.getByRole('button', { name: '취소' }).click()
  assert.equal(posts.length, 0)
  await panel.getByRole('button', { name: '모의 서버 중지', exact: true }).click({ timeout })
  await confirmation.waitFor()
  assert.match(await confirmation.innerText(), /EC2 중지 후 모니터링 서버가 재기동을 시도/)
  await startMarks(page)
  const accepted = page.waitForResponse((response) =>
    response.request().method() === 'POST' && response.url().endsWith('/failover-demo'), { timeout })
  await panel.getByRole('button', { name: '시연 시작' }).click()
  const response = await accepted
  assert.equal(response.status(), 202, (await response.text()).slice(0, 240))
  const requestMs = Math.round(response.request().timing().responseEnd)
  const result = '.availability-drill-result'
  const progress = await paint(page, result, '시연 중')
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
  await page.locator('.node-status-line').filter({ hasText: '시연 · 응답 복귀' }).first().waitFor()
  page.off('request', capture)
  assert.deepEqual(posts, [response.url()])
  return { requestMs, progress, stopped, alternate, monitorStart, resumed, recovered, finish }
}

async function checkReadErrors(page, meta, path) {
  await page.route('**/api/stacks/*/nodes/*/logs', (route) => route.fulfill({ status: 503, json: { detail: 'fixture failure' } }))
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
