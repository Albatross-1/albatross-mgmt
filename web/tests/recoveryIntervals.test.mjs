import assert from 'node:assert/strict'
import test from 'node:test'
import { recoveryIntervals } from '../src/features/recovery/recoveryIntervals.ts'

test('복구 그래프는 KST와 단계 간격을 표와 공유하고 동시에 끝난 단계도 표시한다', () => {
  const gaps = ['—', 1, 36, 3, 4, 57, 11, 5, 0]
  const clocks = ['21:28:51', '21:28:52', '21:29:28', '21:29:31', '21:29:35', '21:30:32', '21:30:43', '21:30:48', '21:30:48']
  const { stages, maximum, ticks, path } = recoveryIntervals(gaps.map((s, i) => ['단계' + i, '2026. 12. 17. ' + clocks[i], s, 'db']))
  assert.deepEqual(stages.map(step => step.clock), clocks)
  assert.deepEqual(stages.map(step => step.seconds), [null, ...gaps.slice(1)])
  assert.equal(maximum, 57)
  assert.deepEqual(ticks, [60, 45, 30, 15, 0])
  assert.equal(stages[5].y, 5)
  assert.equal(stages[8].y, 100)
  assert.equal((path.match(/ C /g) ?? []).length, 8)
  assert.notEqual(stages[7].x, stages[8].x)
  assert.equal(stages.at(-1).value, '0초')
  assert.equal(stages.reduce((total, step) => total + step.seconds, 0), 117)
})

test('값이 없는 구간은 실제 0초와 구분한다', () => {
  const { stages, maximum, path } = recoveryIntervals([['첫 관측', '23:59:59', '—'], ['다음', '기록 없음', '—'], ['동시', '00:00:00', 0]])
  assert.equal(maximum, 0)
  assert.doesNotMatch(path, / C |NaN|Infinity/)
  assert.deepEqual(stages.map(step => step.value), ['시작', '—', '0초'])
  assert.equal(stages[1].clock, '—')
})

test('앞에 복구 요청이 합쳐져도 선택한 단계와 동일 시각의 별개 관측을 구분한다', () => {
  const at = '2026-12-17T12:30:48.104Z'
  const events = ['ec2_down', 'db_promoted', 'completed'].map(kind => ({ kind, observed_at: at }))
  const from = list => recoveryIntervals(list.map(({ kind }, i) => [kind, '21:30:48', i ? 0 : '—']), list).stages
  const selected = from(events)[1].id
  const after = from([{ kind: 'manual_request', observed_at: '2026-12-17T12:29:00Z' }, ...events, events[1]])
  assert.equal(after[2].id, selected)
  assert.equal(new Set(after.map(stage => stage.id)).size, after.length)
  assert.equal(after.find(stage => stage.id === selected).name, 'db_promoted')
})
