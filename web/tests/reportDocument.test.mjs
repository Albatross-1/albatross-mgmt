import assert from 'node:assert/strict'
import test from 'node:test'
import { counts, itemAction, remedyCommand, savedReport } from '../src/reportDocument.ts'

test('the report shows the current control and its own verification time', () => {
  const current = { code: 'WEB-16', scope: 'Nginx', status: 'pass', title: '서버 버전 제한', evidence: '버전 비표시', checked_at: '2026-11-26T07:00:01Z' }
  const report = savedReport({
    id: 'recheck',
    node_id: 'i-00000000000000001',
    node_name: 'Named node',
    requested_at: '2026-11-26T07:00:00Z',
    revision: 'pinned',
    report: { platform: { label: 'Linux' }, services: [], findings: [current] },
  }, '자동')
  assert.deepEqual(report.rows, [{ ...current, id: 'i-00000000000000001:Nginx:WEB-16', assetId: 'i-00000000000000001' }])
  assert.deepEqual(counts(report.rows), { pass: 1, fail: 0, unknown: 0, not_applicable: 0, total: 1 })
})

test('remediation labels and commands use the remediation flag', () => {
  const web16 = { code: 'WEB-16', assetId: 'web-01', guide: { remediable: true } }
  const web06 = { code: 'WEB-06', assetId: 'web-01', guide: { script: true, remediable: false } }
  const older = { ...web16, guide: { script: true } }
  assert.equal(itemAction(web16), '항목별 스크립트')
  assert.equal(itemAction(web06), '직접 조치')
  assert.equal(itemAction(older), '직접 조치')
  assert.equal(remedyCommand(web06), undefined)
  assert.equal(remedyCommand(older), undefined)
})

test('an inventory selector with pattern syntax cannot become a copied command', () => {
  const row = { code: 'WEB-16', assetId: 'web:secondary', guide: { remediable: true } }
  assert.equal(remedyCommand(row, true), undefined)
  assert.match(remedyCommand({ ...row, assetId: 'web-01' }, true), /--limit 'web-01' -e kisa_control=WEB-16 -e kisa_apply=true$/)
})
