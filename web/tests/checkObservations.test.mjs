import assert from 'node:assert/strict'
import test from 'node:test'
import { compareNodes, decisiveLabels, failedDbPeers, hasCheckObservations, nodeHeading, nodeReport, observationRows, observationScope,
  peerResultLabel, reasonLabels, scopeSummary, withParticle } from '../src/features/reports/checkObservations.ts'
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

test('the detail shows only the opened node and folds other DB nodes into a comparison', () => {
  const scope = observationScope(streaming, 'D-26', 'PostgreSQL', [writer, streaming, web])
  const { name, role, instanceId, status, selected, checkedAt } = scope.node
  assert.deepEqual([name, role, instanceId, status, selected, checkedAt], ['db-2', 'streaming', null, 'pass', true, '2026-12-15T01:00:00Z'])
  // web-1에는 D-26이 없으므로 DB 노드가 아니다. 지금 노드(db-2)는 비교 목록에 다시 넣지 않는다.
  assert.deepEqual(scope.peers.map((item) => [item.kind, item.node.name, item.node.role, item.same, item.diffs]), [
    ['loaded', 'db-1', 'writer', false, ['status', 'observations']],
  ])
  assert.equal(scope.peers[0].node.reason, 'log_statement가 기준과 달라 취약입니다.')
  assert.equal(scope.pending, false)
  assert.equal(nodeHeading(scope.node), 'db-2 · streaming · EC2 ID 없음')
  assert.equal(nodeHeading({ name: 'db-3' }), 'db-3 · EC2 ID 없음')
})

test('a single DB node has no comparison line', () => {
  const scope = observationScope(writer, 'D-26', 'PostgreSQL', [web])
  assert.deepEqual(scope.peers, [])
  assert.deepEqual(scopeSummary(scope), { sharedCount: 0, differs: [], differsLabel: '', failed: 0 })
})

test('same means verdict, observations and fix_snippet all match', () => {
  const snippet = { language: 'sql', title: '감사 기록 설정', lines: ["ALTER SYSTEM SET log_statement = 'ddl';"] }
  const node = (id, name, extra = {}) => ({ id, name, role: 'streaming', findings: [finding({ verdict_reason: name + ' 취약', observations: rows, fix_snippet: snippet, ...extra })] })
  const a = node('a', 'db-a', { role: 'writer' })
  const same = observationScope(a, 'D-26', 'PostgreSQL', [node('c', 'db-c')])
  // 판정 이유 문장은 노드 이름이 섞이므로 비교하지 않는다.
  assert.deepEqual(same.peers.map(({ same, diffs }) => [same, diffs]), [[true, []]])
  assert.deepEqual(scopeSummary(same), { sharedCount: 2, differs: [], differsLabel: '', failed: 0 })
  assert.equal(peerResultLabel(same.peers[0]), '같음')

  const changed = (extra) => observationScope(a, 'D-26', 'PostgreSQL', [node('c', 'db-c', extra)]).peers[0]
  assert.deepEqual(changed({ status: 'pass' }).diffs, ['status'])
  assert.deepEqual(changed({ observations: [{ ...rows[0], note: '다른 메모' }, rows[1], rows[2]] }).diffs, ['observations'])
  assert.deepEqual(changed({ observations: [rows[1], rows[0], rows[2]] }).diffs, ['observations'])
  assert.deepEqual(changed({ fix_snippet: { ...snippet, lines: ["ALTER SYSTEM SET log_statement = 'all';"] } }).diffs, ['snippet'])
  assert.deepEqual(changed({ fix_snippet: null }).diffs, ['snippet'])
  assert.equal(peerResultLabel(changed({ status: 'pass', fix_snippet: null })), '다름 · 판정, 수정할 부분')
  // 계약 밖 키는 비교에 들어가지 않는다.
  assert.deepEqual(changed({ observations: rows.map((row) => ({ ...row, extra: 'x' })) }).diffs, [])

  const differs = observationScope(a, 'D-26', 'PostgreSQL', [node('c', 'db-c', { status: 'pass' })])
  assert.deepEqual(scopeSummary(differs), { sharedCount: 0, differs: ['db-c'], differsLabel: 'db-c와 다름', failed: 0 })
})

test('mixed peers show the shared count and the differing nodes together', () => {
  const node = (id, name, extra = {}) => ({ id, name, findings: [finding({ verdict_reason: '취약', observations: rows, ...extra })] })
  const a = node('a', 'db-a')
  const scope = observationScope(a, 'D-26', 'PostgreSQL', [node('d', 'db-d', { status: 'pass' }), node('b', 'db-b'), node('c', 'db-c', { status: 'unknown' })])
  assert.deepEqual(scope.peers.map(({ node }) => node.name), ['db-b', 'db-c', 'db-d'])
  assert.deepEqual(scopeSummary(scope), { sharedCount: 2, differs: ['db-c', 'db-d'], differsLabel: 'db-c 외 1대와 다름', failed: 0 })
  // 불러오는 중에는 공통 수를 단정하지 않는다.
  assert.equal(scopeSummary({ ...scope, pending: true }).sharedCount, 0)
})

test('peers that failed to load are listed as not loaded', () => {
  const scope = observationScope(writer, 'D-26', 'PostgreSQL', [streaming],
    [{ id: 'i-0bbbbbbbbbbbbbbb3', name: 'db-3' }, { id: streaming.id, name: 'db-2' }, { id: writer.id, name: 'db-1' }])
  assert.deepEqual(scope.peers.map((item) => [item.kind, item.kind === 'failed' ? item.name : item.node.name]), [['loaded', 'db-2'], ['failed', 'db-3']])
  assert.equal(peerResultLabel(scope.peers[1]), '불러오지 못함')
  assert.deepEqual(scopeSummary(scope), { sharedCount: 0, differs: ['db-2'], differsLabel: 'db-2와 다름', failed: 1 })
  const runs = [
    { id: 'r1', node_id: 'n1', node_name: 'db-a', audit_scope: 'postgresql' },
    { id: 'r2', node_id: 'n2', node_name: 'auto-1', audit_scope: 'auto' },
    { id: 'r3', node_id: 'n3', node_name: 'old-1' },
    { id: 'r4', node_id: 'n4', node_name: 'web-1', audit_scope: 'nginx' },
    { id: 'r5', node_id: 'n5', node_name: 'db-c', audit_scope: 'postgresql' },
  ]
  const failed = failedDbPeers(runs, [{ id: 'r5' }])
  const db = observationScope(writer, 'D-26', 'PostgreSQL', [], failed)
  assert.equal(db.comparisonTitle, '다른 DB 노드 비교')
  assert.deepEqual(db.peers.map(({ name }) => name), ['auto-1', 'db-a', 'old-1'])
})

test('UNIX shows shell guidance without a role and compares Linux and automatic scans', () => {
  const snippet = { language: 'shell', title: '파일 권한 설정', lines: ['chmod 0644 -- /etc/passwd   # 현재: 666'] }
  const item = finding({ code: 'U-16', scope: 'Linux', verdict_reason: '권한 초과', fix_snippet: snippet,
    observations: [{ target: '/etc/passwd', current: '666', expected: '0644', ok: false, decisive: true }] })
  const server = { id: 'a', name: 'web-a', findings: [item] }
  const runs = ['linux', 'auto', 'postgresql', 'nginx'].map((audit_scope) =>
    ({ id: audit_scope, node_id: audit_scope, node_name: audit_scope, audit_scope }))
  const scope = observationScope(server, 'U-16', 'Linux', [writer, { ...server, id: 'b', name: 'web-b' }], failedDbPeers(runs, []))
  assert.equal(scope.comparisonTitle, '다른 서버 비교')
  assert.equal(nodeHeading(scope.node), 'web-a · EC2 ID 없음')
  assert.equal(scope.node.reason, item.verdict_reason)
  assert.equal(scope.node.rows[0].mark, '❌')
  assert.deepEqual(scope.node.snippet, snippet)
  assert.deepEqual(scope.peers.map((peer) => peer.kind === 'failed' ? peer.name : peer.node.name), ['auto', 'linux', 'web-b'])
})

test('the particle follows the last sound of the node name', () => {
  assert.deepEqual(['db-c', 'db-1', 'db-2', 'db-10', 'db-9', '원본', '서버', ''].map(withParticle),
    ['db-c와', 'db-1과', 'db-2와', 'db-10과', 'db-9와', '원본과', '서버와', '와'])
})

test('compareNodes reports each differing part in a fixed order', () => {
  const base = { status: 'fail', rows: observationRows(rows), snippet: null }
  assert.deepEqual(compareNodes(base, { ...base }), [])
  assert.deepEqual(compareNodes(base, { status: 'pass', rows: [], snippet: { language: 'sql', title: 't', lines: ['x'] } }), ['status', 'observations', 'snippet'])
})

test('items without the new fields keep the sentence-only view', () => {
  const old = { ...writer, id: 'i-0aaaaaaaaaaaaaaa3', name: 'db-3', findings: [finding()] }
  assert.equal(hasCheckObservations(old.findings[0]), false)
  assert.equal(observationScope(old, 'D-26', 'PostgreSQL', [{ ...streaming, findings: [finding()] }]), undefined)
  assert.equal(observationScope(old, 'WEB-16', 'Nginx'), undefined)
  // 다른 노드에만 새 필드가 있어도 지금 노드 기준으로 문장만 보여 준다.
  assert.equal(observationScope(old, 'D-26', 'PostgreSQL', [writer]), undefined)
  // 지금 노드에 필드가 있고 다른 노드에 없으면 그 노드는 다름으로 비교하고 카드에는 표 없음으로 표시한다.
  const mixed = observationScope(writer, 'D-26', 'PostgreSQL', [old])
  assert.deepEqual(mixed.peers.map(({ node, diffs }) => [node.missing, diffs]), [[true, ['observations']]])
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
