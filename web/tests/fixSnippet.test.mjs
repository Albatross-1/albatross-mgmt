import assert from 'node:assert/strict'
import test from 'node:test'
import { fixSnippet, sameSnippet, snippetCopyText, snippetLines } from '../src/features/reports/fixSnippet.ts'
import { hasCheckObservations, observationScope, scopeSummary } from '../src/features/reports/checkObservations.ts'
import { demoDbmsChecks } from '../src/features/demo/demoDbms.ts'

const demo = (role, code) => demoDbmsChecks(role).find((item) => item.code === code).fix_snippet

test('only a well-formed snippet reaches the screen', () => {
  const good = { language: 'sql', title: '감사 기록 설정 적용', lines: ['SELECT 1;'] }
  assert.deepEqual(fixSnippet({ ...good, extra: 'x' }), good)
  for (const bad of [null, undefined, 'sql', { ...good, language: 'yaml' }, { ...good, title: ' ' }, { ...good, title: 1 },
    { ...good, lines: [] }, { ...good, lines: 'SELECT 1;' }, { ...good, lines: ['a', 2] }, { ...good, lines: ['a\nb'] }]) {
    assert.equal(fixSnippet(bad), null)
  }
})

test('comment lines are dimmed and caution lines are flagged', () => {
  const lines = snippetLines(demo('writer', 'D-03'))
  assert.deepEqual(lines.map(({ kind, caution }) => [kind, caution]),
    [['comment', false], ['comment', false], ['code', true], ['code', true]])
  assert.equal(lines[2].code, `ALTER ROLE "app" VALID UNTIL '2027-03-15';`)
  assert.match(lines[2].comment, /^ {3}-- 현재: 만료일 미설정, .*주의! /)
  const collector = snippetLines({ language: 'sql', title: 't', lines: ['-- 실행: 모든 노드', '-- 주의! logging_collector=on은 … (현재: off)'] })
  assert.deepEqual(collector.map(({ kind, caution }) => [kind, caution]), [['comment', false], ['comment', true]])
})

test('copy keeps only the lines to run, without trailing comments', () => {
  assert.equal(snippetCopyText(demo('streaming', 'D-26')), [
    "ALTER SYSTEM SET log_connections = 'on';",
    "ALTER SYSTEM SET log_statement = 'ddl';",
    'SELECT pg_reload_conf();',
  ].join('\n'))
  // JSON은 // 주석을 빼야 그대로 붙여 넣을 수 있다. 값 안의 / 는 자르지 않는다.
  assert.equal(snippetCopyText(demo('writer', 'D-25')),
    '"D-25": {"minimum_version_num": {"16": "<postgresql.org/support/security 기준 최신 마이너 번호(숫자)>"}}')
  const url = { language: 'json', title: 't', lines: ['"url": "http://example.test/a--b"   // 현재: 없음'] }
  assert.equal(snippetCopyText(url), '"url": "http://example.test/a--b"')
  const ini = { language: 'ini', title: 't', lines: ['  # 머리 주석', 'log_statement = ddl   # 현재: none', '', 'plain = 1'] }
  assert.equal(snippetCopyText(ini), 'log_statement = ddl\nplain = 1')
  // 주석만 있으면 복사할 줄이 없다.
  assert.equal(snippetCopyText({ language: 'sql', title: 't', lines: ['-- 주의! 직접 켜세요'] }), '')
})

test('demo writer and streaming nodes compare per item, not by snippet alone', () => {
  const report = (id, role) => ({ id, name: id, role, findings: demoDbmsChecks(role).map((item) => ({ ...item, scope: 'PostgreSQL', title: item.label })) })
  const writer = report('db-01', 'writer')
  const streaming = report('db-02', 'streaming')
  const compare = (code) => {
    const scope = observationScope(writer, code, 'PostgreSQL', [streaming])
    return { diffs: scope.peers[0].diffs, ...scopeSummary(scope) }
  }
  // 조각이 같아도 현재 상태가 다르면 '노드 2대 공통'을 붙이지 않는다.
  for (const code of ['D-03', 'D-25', 'D-26', 'D-01']) {
    const result = compare(code)
    assert.equal(result.sharedCount, result.diffs.length ? 0 : 2, code)
    assert.equal(result.differsLabel, result.diffs.length ? 'db-02와 다름' : '', code)
  }
  assert.ok(compare('D-26').diffs.includes('snippet'))
  assert.equal(sameSnippet(null, null), true)
  assert.equal(sameSnippet(demo('writer', 'D-03'), demo('writer', 'D-03')), true)
  assert.equal(sameSnippet(demo('writer', 'D-26'), demo('streaming', 'D-26')), false)
})

test('a finding that only carries a snippet still counts as new-style', () => {
  assert.equal(hasCheckObservations({ fix_snippet: demo('writer', 'D-03') }), true)
  assert.equal(hasCheckObservations({ fix_snippet: { language: 'yaml', title: 't', lines: ['a'] } }), false)
  assert.equal(hasCheckObservations({ verdict_reason: null, observations: [], fix_snippet: null }), false)
})
