import test from 'node:test'
import assert from 'node:assert/strict'
import { paginate } from '../src/components/pagination.ts'

const rows = Array.from({ length: 13 }, (_, number) => `row-${number + 1}`)

test('keeps page offsets stable as records are refreshed and clamps a missing page', () => {
  const middle = paginate(rows, 1, 5)
  assert.deepEqual(middle, { page: 1, pages: 3, first: 5, items: rows.slice(5, 10) })
  assert.equal(paginate(['new', ...rows], 1, 5).page, 1)
  assert.deepEqual(paginate(rows.slice(0, 6), 2, 5), { page: 1, pages: 2, first: 5, items: rows.slice(5, 6) })
  assert.deepEqual(paginate([], 3, 5), { page: 0, pages: 1, first: 0, items: [] })
})
