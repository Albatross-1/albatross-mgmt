import assert from 'node:assert/strict'
import test from 'node:test'
import { counts, remedyCommand, savedReport } from '../src/reportDocument.ts'

test('all unobserved baseline controls remain visible with their previous verdict', () => {
  const prior = { code: 'WEB-16', scope: 'Nginx', status: 'fail', title: '서버 버전 제한', evidence: '버전 표시' }
  const report = savedReport({
    id: 'recheck',
    node_id: 'web',
    node_name: 'Named node',
    requested_at: '2026-11-26T07:00:00Z',
    revision: 'pinned',
    previous_id: 'origin',
    previous_findings: [prior, { ...prior, code: 'WEB-04', status: 'pass' }, { ...prior, code: 'WEB-08', status: 'unknown' }],
    report: { platform: { label: 'Linux' }, services: [], findings: [] },
  }, '자동')
  assert.deepEqual(report.rows.map(({ status, previous }) => [status, previous]), [
    ['unknown', 'fail'], ['unknown', 'pass'], ['unknown', 'unknown'],
  ])
  assert.equal(counts(report.rows).improved, 0)
  assert.equal(counts(report.rows).unknown, 3)
})

test('an inventory selector with pattern syntax cannot become a copied command', () => {
  const row = { code: 'WEB-16', assetId: 'web:secondary', guide: { script: true } }
  assert.equal(remedyCommand(row, true), undefined)
  assert.match(remedyCommand({ ...row, assetId: 'web-01' }, true), /--limit 'web-01' -e kisa_control=WEB-16 -e kisa_apply=true$/)
})
