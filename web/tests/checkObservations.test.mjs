import assert from 'node:assert/strict'
import test from 'node:test'
import { decisiveLabels, hasCheckObservations, nodeHeading, nodeReport, observationNodes, observationRows, reasonLabels } from '../src/features/reports/checkObservations.ts'
import { savedReport } from '../src/features/reports/reportDocument.ts'
import { fixSnippet } from '../src/features/reports/fixSnippet.ts'
import { demoDbmsChecks, demoDbmsNodes } from '../src/features/demo/demoDbms.ts'

const finding = (extra = {}) => ({ code: 'D-26', scope: 'PostgreSQL', title: '감사 기록', status: 'fail', evidence: 'log_statement none',
  checked_at: '2026-12-15T01:00:00Z', ...extra })
const rows = [
  { target: 'log_statement', current: 'none', expected: 'ddl', ok: false, decisive: true, note: '노드별 설정' },
  { target: 'log_connections', current: 'on', expected: 'on', ok: true, decisive: false, note: null },
  { target: 'primary_conninfo', current: 'host=db-01 password=(값 숨김)', expected: null, ok: null, decisive: false, note: '' },
]
const writer = { id: 'i-0aaaaaaaaaaaaaaa1', name: 'db-1', role: 'writer', instanceId: 'i-0aaaaaaaaaaaaaaa1',
  findings: [finding({ verdict_reason: 'log_statement가 기준과 달라 취약입니다.', observations: rows })] }
const streaming = { id: 'i-0aaaaaaaaaaaaaaa2', name: 'db-2', role: 'streaming', instanceId: null,
  findings: [finding({ status: 'pass', verdict_reason: '기준을 충족해 양호입니다.', observations: [{ ...rows[0], current: 'ddl', ok: true }] })] }
const web = { id: 'web-1', name: 'web-1', findings: [{ ...finding(), code: 'WEB-16', scope: 'Nginx' }] }

test('rows show target, current, standard, mark and note with decisive rows flagged', () => {
  assert.deepEqual(observationRows(rows).map(({ target, current, expected, mark, markLabel, decisive, hidden, note }) =>
    [target, current, expected, mark, markLabel, decisive, hidden, note]), [
    ['log_statement', 'none', 'ddl', '❌', '위반', true, false, '노드별 설정'],
    ['log_connections', 'on', 'on', '✅', '충족', false, false, ''],
    ['primary_conninfo', 'host=db-01 password=(값 숨김)', '—', '—', '판단 불가', false, true, ''],
  ])
  assert.deepEqual([reasonLabels.fail, reasonLabels.pass, reasonLabels.unknown], ['취약 이유', '양호 이유', '수동 확인 이유'])
  assert.deepEqual([decisiveLabels.fail, decisiveLabels.pass, decisiveLabels.unknown], ['취약 원인', '양호 근거', '확인 필요'])
})

test('only the six contract fields reach the screen', () => {
  const [row] = observationRows([{ ...rows[0], password: 'hunter2SECRET', ok: 'true', decisive: 'yes' }])
  assert.equal(JSON.stringify(row).includes('hunter2SECRET'), false)
  assert.equal(row.mark, '—')
  assert.equal(row.decisive, false)
  assert.deepEqual(observationRows([null, 'bad', { current: 'x' }]), [])
  assert.deepEqual(observationRows(undefined), [])
})

test('two DB nodes are split per node with the selected node first', () => {
  const nodes = observationNodes(streaming, 'D-26', 'PostgreSQL', [writer, streaming, web])
  assert.deepEqual(nodes.map(({ name, role, instanceId, status, selected, checkedAt }) => [name, role, instanceId, status, selected, checkedAt]), [
    ['db-2', 'streaming', null, 'pass', true, '2026-12-15T01:00:00Z'],
    ['db-1', 'writer', 'i-0aaaaaaaaaaaaaaa1', 'fail', false, '2026-12-15T01:00:00Z'],
  ])
  assert.equal(nodes[1].reason, 'log_statement가 기준과 달라 취약입니다.')
  assert.equal(nodeHeading(nodes[0]), 'db-2 · streaming · EC2 ID 없음')
  assert.equal(nodeHeading({ name: 'db-3' }), 'db-3 · 역할 미확인 · EC2 ID 없음')
})

test('items without the new fields keep the sentence-only view', () => {
  const old = { ...writer, id: 'i-0aaaaaaaaaaaaaaa3', name: 'db-3', findings: [finding()] }
  assert.equal(hasCheckObservations(old.findings[0]), false)
  assert.deepEqual(observationNodes(old, 'D-26', 'PostgreSQL', [{ ...streaming, findings: [finding()] }]), [])
  assert.deepEqual(observationNodes(old, 'WEB-16', 'Nginx'), [])
  // 한 노드만 새 형식이면 나머지 노드는 표 없음으로 표시한다.
  const mixed = observationNodes(old, 'D-26', 'PostgreSQL', [writer])
  assert.deepEqual(mixed.map(({ missing }) => missing), [true, false])
  assert.equal(hasCheckObservations(finding({ verdict_reason: '  ', observations: [] })), false)
  assert.equal(hasCheckObservations(finding({ verdict_reason: '이유만 있음' })), true)
})

test('saved reports carry the DB role and EC2 ID of the selected node', () => {
  const detail = { id: 'run', node_id: writer.id, node_name: 'db-1', requested_at: '2026-12-15T01:00:00Z', revision: 'pinned',
    report: { platform: { label: 'Ubuntu 24.04' }, services: [], findings: writer.findings, dbms_role: 'writer' } }
  const report = savedReport(detail, 'DB', 'i-0aaaaaaaaaaaaaaa1')
  assert.equal(report.assets[0].role, 'writer')
  assert.equal(report.assets[0].instanceId, 'i-0aaaaaaaaaaaaaaa1')
  assert.deepEqual(report.rows[0].observations, rows)
  const plain = savedReport({ ...detail, report: { ...detail.report, dbms_role: null } }, 'DB')
  assert.equal('role' in plain.assets[0] || 'instanceId' in plain.assets[0], false)
  assert.deepEqual(nodeReport(detail, null), { id: writer.id, name: 'db-1', role: 'writer', instanceId: null, findings: writer.findings })
  assert.equal(nodeReport({ ...detail, report: null }), undefined)
})

test('demo samples follow the contract and hold no secrets', () => {
  const secrets = /SCRAM-SHA-256\$|md5[0-9a-f]{32}|postgres(?:ql)?:\/\/|-----BEGIN|password=(?!\(값 숨김\))|PGPASSWORD=(?!\(값 숨김\))|sslkey=(?!\(값 숨김\))/i
  assert.deepEqual(Object.values(demoDbmsNodes).map(({ role }) => role), ['writer', 'streaming'])
  for (const role of ['writer', 'streaming']) {
    const checks = demoDbmsChecks(role)
    assert.deepEqual(checks.map(({ code, status }) => [code, status]),
      [['D-26', 'fail'], ['D-01', 'pass'], ['D-03', 'fail'], ['D-25', 'unknown']])
    assert.deepEqual(checks.map(({ fix_snippet }) => fix_snippet?.language ?? null), ['sql', null, 'sql', 'json'])
    for (const item of checks) {
      if (item.fix_snippet) {
        assert.deepEqual(fixSnippet(item.fix_snippet), item.fix_snippet)
        assert.ok(item.fix_snippet.lines.length <= 20)
        assert.ok(item.fix_snippet.lines.every((line) => line.length <= 200))
        assert.doesNotMatch(item.fix_snippet.lines.join('\n'), /\bPASSWORD\s+E?'/i)
      }
      assert.ok(item.verdict_reason)
      assert.ok(item.observations.length <= 30)
      assert.ok(item.observations.some(({ decisive }) => decisive))
      for (const row of item.observations) {
        assert.deepEqual(Object.keys(row).sort(), ['current', 'decisive', 'expected', 'note', 'ok', 'target'])
      }
      assert.doesNotMatch(JSON.stringify(item), secrets)
    }
  }
})
