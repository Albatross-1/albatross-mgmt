import assert from 'node:assert/strict'
import test from 'node:test'
import { counts, findingSummary, itemAction, itemCode, latestReportsByNode, remedyCommand, savedReport, reportVersionAvailable } from '../src/features/reports/reportDocument.ts'

test('only KISA rows reach counts and download data even with mixed historical reports', () => {
  const findings = ['U-01', 'D-08', 'WEB-16', 'linux.auditd.service', 'linux.scap', 'xccdf_rule', 'fastapi.headers', 'U-01-extra']
    .map((code) => ({ code, scope: 'Linux', status: 'fail', title: code, evidence: code, cce: 'CCE-12345-6' }))
  const detail = { node_id: 'web-a', report: { platform: { label: 'Linux' }, services: [], findings } }
  const report = savedReport(detail, '자동')
  assert.deepEqual(report.rows.map(itemCode), ['U-01', 'D-08', 'WEB-16'])
  assert.equal(counts(report.rows).fail, 3)
  assert.equal(detail.report.findings.length, 8)
  detail.report.findings = findings.slice(3)
  assert.equal(savedReport(detail, '자동').rows.length, 0)
})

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
  const row = { code: 'WEB-16', assetId: 'web:secondary', guide: { remediable: true, fix_revision: 'b'.repeat(40) } }
  assert.equal(remedyCommand(row, true), undefined)
  assert.match(remedyCommand({ ...row, assetId: 'web-01' }, true), /--limit 'web-01' -e kisa_control=WEB-16 -e kisa_cce_sha=b{40} -e kisa_apply=true$/)
})

test('journald-only U-21 is counted separately from unknown findings', () => {
  const finding = { code: 'U-21', scope: 'Linux', title: 'syslog 설정 권한', status: 'unknown',
    assessment: 'not_applicable', evidence: 'journald만 가동 중입니다.' }
  const report = savedReport({
    id: 'journald', node_id: 'node-01', requested_at: '2026-12-10T00:00:00Z',
    revision: 'pinned', report: { platform: { label: 'Linux' }, services: [], findings: [finding] },
  }, 'UNIX')
  assert.equal(report.rows[0].assessment, 'not_applicable')
  assert.deepEqual(counts(report.rows), { pass: 0, fail: 0, unknown: 0, not_applicable: 1, total: 1 })
})

test('UNIX remediation commands carry only a validated snapshot SHA', () => {
  const sha = 'a'.repeat(40)
  const row = { code: 'U-01', assetId: 'web-a', guide: { remediable: true, fix_revision: sha } }
  assert.equal(remedyCommand(row), `ansible-playbook -i deployment.json remediate-kisa.yml --limit 'web-a' -e kisa_control=U-01 -e kisa_cce_sha=${sha}`)
  assert.equal(remedyCommand({ ...row, guide: { remediable: true } }), undefined)
  assert.equal(remedyCommand({ ...row, guide: { remediable: true, fix_revision: 'bad; argument' } }), undefined)
  assert.match(remedyCommand({ ...row, code: 'linux.auditd.service' }, true), /kisa_control=linux\.auditd\.service .* -e kisa_apply=true$/)
})

test('DBMS remediation commands need the CCE-DBMS snapshot SHA', () => {
  const sha = 'b'.repeat(40)
  const row = { code: 'D-08', assetId: 'db-a', guide: { remediable: true, fix_revision: sha } }
  assert.equal(remedyCommand(row), `ansible-playbook -i deployment.json remediate-kisa.yml --limit 'db-a' -e kisa_control=D-08 -e kisa_cce_sha=${sha}`)
  assert.equal(remedyCommand({ ...row, guide: { remediable: true } }), undefined)
})

test('report choices use the latest success per server ID even with retries and duplicate names', () => {
  const completed = { id: 'a2', node_id: 'node-a', node_name: 'web', state: 'succeeded' }
  const other = { ...completed, id: 'b1', node_id: 'node-b' }
  const runs = [
    { ...completed, id: 'a4', state: 'running' },
    { ...completed, id: 'a3', state: 'failed' },
    completed, other, { ...completed, id: 'a1' },
  ]
  assert.deepEqual(latestReportsByNode(runs), [completed, other])
  assert.deepEqual(latestReportsByNode(runs.slice(0, 2)), [])
})

test('the detail panel uses recorded evidence, remediation and check in reading order', () => {
  const evidence = '실제 점검 결과\n'.repeat(80) + '끝'
  const guide = { remediation: '설정 안내\n  두 번째 줄', check: '  현재 값과 정책 대조', method: 'automatic' }
  const row = { status: 'fail', guide, evidence }
  assert.deepEqual(findingSummary(row), { label: '취약 근거', evidence, remedy: guide.remediation, check: guide.check })
  assert.equal(findingSummary({ ...row, status: 'pass' }).remedy, undefined)
  assert.equal(findingSummary({ ...row, status: 'pass' }).check, guide.check)
})

test('a missing guide or evidence cannot turn into a made-up cause or action', () => {
  const item = findingSummary({ status: 'fail', evidence: '  ' })
  assert.equal(item.evidence, '저장된 점검 근거가 없습니다.')
  assert.equal(item.remedy, '등록된 조치 방법이 없습니다.')
  assert.match(item.check, /다시 점검/)
})

test('manual, unconfirmed, excluded and error results do not imply a vulnerability', () => {
  for (const [assessment, label] of [['manual', '확인할 내용'], ['error', '점검 오류'],
    ['not_applicable', '제외 사유'], [undefined, '미확인 사유']]) {
    const item = findingSummary({ status: 'unknown', assessment, evidence: '근거', guide: {
      check: '점검 기준', remediation: '취약할 때의 조치', method: 'automatic',
    } })
    assert.equal(item.label, label)
    assert.equal(item.remedy, undefined)
    assert.equal(item.check, assessment === 'not_applicable' ? undefined : '점검 기준')
  }
})

test('조치와 재점검은 최신 main과 달라도 서버에 보관된 점검 버전을 쓴다', () => {
  const versions = { unix: 'a'.repeat(40), web: 'b'.repeat(40), dbms: 'c'.repeat(40) }
  const detail = {
    revision: 'old', snapshot_available: true,
    report: { source_revisions: versions, platform: { label: 'Linux' }, services: [], findings: [] },
  }
  assert.equal(reportVersionAvailable(detail, 'new'), true)
  assert.equal(reportVersionAvailable({ ...detail, snapshot_available: false }, 'old'), false)
  assert.equal(reportVersionAvailable({ revision: 'old' }, 'new'), false)
  assert.equal(reportVersionAvailable({ revision: 'old' }, 'old'), true)
  assert.deepEqual(savedReport(detail, '자동').sources, [
    { name: 'CCE-UNIX', revision: versions.unix },
    { name: 'CCE-WEB', revision: versions.web },
    { name: 'CCE-DBMS', revision: versions.dbms },
  ])
})
