import assert from 'node:assert/strict'
import { test } from 'node:test'
import { batchNotice, beginBatch, submitScans, updateBatch } from '../src/features/audit/auditBatch.ts'

function run(node, state = 'queued', id = 'run-' + node) {
  return { id, node_id: node, node_name: node, state, kind: 'scan' }
}

function poll(batch, ...items) {
  return updateBatch(batch, new Map(items.map((item) => [item.id, item])))
}

test('all targets share one toast and count finished servers, not check names or earlier reports', () => {
  const batch = beginBatch(['a', 'b', 'c'].map((name) => run(name)))
  assert.deepEqual(batchNotice(batch).progress, { completed: 0, total: 3 })
  const report = { ...run('a', 'succeeded'), report: { findings: [{ status: 'fail' }] } }
  const running = { ...run('c', 'running'), progress: { stage: 'checking', codes: ['U01', 'U02'] } }
  const first = poll(batch, run('b'), running, report, run('b', 'succeeded', 'old'))
  assert.equal(batchNotice(first).subtitle, '서버 1/3대 · 33%')
  assert.equal(batchNotice(first).status, 'pending')
  assert.match(batchNotice(first, true).subtitle, /조회 지연/)
  assert.deepEqual(batchNotice(poll(first, report, run('b'), running)), batchNotice(first))
  const done = batchNotice(poll(first, run('b', 'succeeded'), run('c', 'succeeded')))
  assert.equal(done.id, batchNotice(batch).id)
  assert.equal(done.title, 'CCE 점검 완료')
  assert.equal(done.status, 'success')
  assert.equal(done.progress, undefined)
  assert.match(done.subtitle, /3\/3대 · 100%/)
})

test('partial execution errors wait for all jobs and preserve the failed count', () => {
  const batch = beginBatch([run('db'), run('web')])
  const pending = poll(batch, run('db', 'failed'), run('web', 'running'))
  assert.equal(batchNotice(pending).subtitle, '서버 1/2대 · 50% · 실패 1대')
  assert.equal(batchNotice(pending).status, 'pending')
  const done = batchNotice(poll(pending, run('web', 'succeeded')))
  assert.equal(done.status, 'error')
  assert.equal(done.title, 'CCE 점검 일부 실행 실패')
  assert.match(done.subtitle, /실패 1대/)
  assert.equal(batchNotice(poll(pending, run('web', 'failed'))).title, 'CCE 점검 실행 실패')
})

test('a single server shows the actual stage, missing or replaced results never count as success', () => {
  let batch = beginBatch([run('web')])
  const running = { ...run('web', 'running'), progress: { stage: 'staging' } }
  batch = poll(batch, running)
  assert.equal(batchNotice(batch).subtitle, 'web · 스크립트 전송')
  batch = poll(batch, run('web', 'succeeded', 'other'))
  assert.equal(batchNotice(batch).status, 'pending')
  batch = poll(batch, run('another', 'succeeded', 'run-web'))
  assert.equal(batchNotice(batch).status, 'pending')
  assert.equal(batchNotice(poll(batch, run('web', 'succeeded'))).status, 'success')
  assert.equal(batchNotice(poll(batch)).title, 'CCE 점검 결과 확인 필요')
})

test('one selection respects the ten-node POST limit, de-duplicates and accepts unordered runs', async () => {
  const selected = Array.from({ length: 23 }, (_, i) => 'node' + i)
  const sizes = []
  const result = await submitScans([...selected, 'node0'], async (ids) => {
    sizes.push(ids.length)
    return ids.map((name) => run(name)).reverse()
  })
  assert.deepEqual(sizes, [10, 10, 3])
  assert.equal(result.total, 23)
  assert.equal(result.accepted.length, 23)
  assert.equal(result.error, undefined)
})

test('partial submission tracks only confirmed run IDs with one notice and never retries a POST', async () => {
  const selected = Array.from({ length: 21 }, (_, i) => 'node' + i)
  let posts = 0
  const result = await submitScans(selected, async (ids) => {
    if (++posts === 2) throw new Error('조회 오류')
    return ids.map((name) => run(name))
  })
  assert.equal(posts, 2)
  assert.match(result.error, /21대 중 10대/)
  const batch = beginBatch(result.accepted, result.total)
  assert.equal(batchNotice(batch).status, 'pending')
  assert.deepEqual(batchNotice(batch).progress, { completed: 0, total: 21 })
  const done = batchNotice(poll(batch, ...result.accepted.map((job) => run(job.node_id, 'succeeded'))))
  assert.equal(done.title, 'CCE 점검 결과 확인 필요')
  assert.match(done.subtitle, /접수 미확인 11대/)
})

test('a rejected or mismatched first submission does not create progress', async () => {
  await assert.rejects(submitScans(['a'], async () => { throw new Error('작업 중') }), /작업 중/)
  await assert.rejects(submitScans(['a'], async () => [run('b')]), /접수 내역/)
  await assert.rejects(submitScans(['a', 'b'], async () => [run('a'), run('a')]), /접수 내역/)
})
