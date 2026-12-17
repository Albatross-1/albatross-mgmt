import type { AuditDetail, AuditRun, CheckObservation, DbmsRole, Finding, FixSnippet, Verdict } from '../audit/auditApi'
import { fixSnippet, sameSnippet } from './fixSnippet.ts'

// CCE-DBMS·CCE-UNIX 결과의 verdict_reason·observations·fix_snippet을 상세 화면의 "현재 상태"로 바꾼다.
// API가 이미 비밀값을 가려서 보내지만, 화면은 정해진 여섯 필드만 꺼내 쓰고 그 밖의 키는 버린다.

export type ObservationRow = {
  target: string
  current: string
  expected: string
  mark: '✅' | '❌' | '—'
  markLabel: '충족' | '위반' | '판단 불가'
  note: string
  decisive: boolean
  hidden: boolean
}

export type ObservationNode = {
  id: string
  name: string
  role?: DbmsRole | null
  instanceId?: string | null
  checkedAt?: string | null
  selected: boolean
  status: Verdict
  reason?: string
  rows: ObservationRow[]
  snippet: FixSnippet | null
  missing?: boolean
}

export type NodeReport = {
  id: string
  name: string
  role?: DbmsRole | null
  instanceId?: string | null
  findings: Finding[]
}

export const hiddenValue = '(값 숨김)'

export const reasonLabels = { fail: '취약 이유', pass: '양호 이유', unknown: '수동 확인 이유' } satisfies Record<Verdict, string>
export const decisiveLabels = { fail: '취약 원인', pass: '양호 근거', unknown: '확인 필요' } satisfies Record<Verdict, string>
export const roleLabels = { writer: 'writer', streaming: 'streaming' } satisfies Record<DbmsRole, string>

const text = (value: unknown) => typeof value === 'string' ? value : ''

export function hasCheckObservations(item: Pick<Finding, 'verdict_reason' | 'observations' | 'fix_snippet'> | undefined) {
  return Boolean(item && (text(item.verdict_reason).trim() || (Array.isArray(item.observations) && item.observations.length)
    || fixSnippet(item.fix_snippet)))
}

export function observationRows(items: readonly CheckObservation[] | null | undefined): ObservationRow[] {
  if (!Array.isArray(items)) return []
  return items.filter((item) => item && typeof item === 'object' && text(item.target)).map((item) => {
    const ok = item.ok === true ? true : item.ok === false ? false : null
    const row = { target: text(item.target), current: text(item.current), expected: text(item.expected) || '—', note: text(item.note) }
    return {
      ...row,
      mark: ok === true ? '✅' : ok === false ? '❌' : '—',
      markLabel: ok === true ? '충족' : ok === false ? '위반' : '판단 불가',
      decisive: item.decisive === true,
      hidden: Object.values(row).some((value) => value.includes(hiddenValue)),
    }
  })
}

export type PeerFailure = { id: string; name: string; auditScope?: AuditRun['audit_scope'] }

// 비교하는 세 부분. 판정 이유 문장은 노드 이름 등이 섞일 수 있어 비교하지 않는다.
export type DiffPart = 'status' | 'observations' | 'snippet'
export const diffLabels = { status: '판정', observations: '현재 상태', snippet: '수정할 부분' } satisfies Record<DiffPart, string>

export type PeerComparison =
  | { kind: 'loaded'; node: ObservationNode; same: boolean; diffs: DiffPart[] }
  | { kind: 'failed'; id: string; name: string }

// 상세 화면은 지금 연 보고서의 노드(node)만 펼쳐 보여 주고, 같은 항목을 점검한 다른 서버는 peers로 접어 둔다.
export type NodeScope = {
  comparisonTitle?: string
  node: ObservationNode
  peers: PeerComparison[]
  /** 다른 노드의 보고서를 아직 불러오는 중이다. */
  pending: boolean
}

const rowKey = (rows: readonly ObservationRow[]) =>
  JSON.stringify(rows.map(({ target, current, expected, mark, decisive, note }) => [target, current, expected, mark, decisive, note]))

export function compareNodes(base: ObservationNode, other: ObservationNode): DiffPart[] {
  const diffs: DiffPart[] = []
  if (base.status !== other.status) diffs.push('status')
  if (rowKey(base.rows) !== rowKey(other.rows)) diffs.push('observations')
  if (!sameSnippet(base.snippet, other.snippet)) diffs.push('snippet')
  return diffs
}

function toNode(report: NodeReport, item: Finding, isSelected: boolean): ObservationNode {
  return {
    id: report.id, name: report.name, role: report.role ?? null, instanceId: report.instanceId ?? null,
    checkedAt: item.checked_at ?? null, selected: isSelected, status: item.status,
    reason: text(item.verdict_reason).trim() || undefined, rows: observationRows(item.observations),
    snippet: fixSnippet(item.fix_snippet), missing: !hasCheckObservations(item),
  }
}

// 같은 항목(범위·코드)을 점검한 다른 노드를 이름순으로 비교한다. 그 항목이 없는 서버는 제외한다.
// 지금 노드에 새 필드가 없으면 보고서 단위로 문장만 보여 주도록 undefined를 돌려준다.
export function observationScope(selected: NodeReport, code: string, scope: string, peers: readonly NodeReport[] = [],
  failed: readonly PeerFailure[] = [], pending = false): NodeScope | undefined {
  const same = (item: Finding) => item.code === code && item.scope === scope
  const own = selected.findings.find(same)
  if (!own || !hasCheckObservations(own)) return
  const node = toNode(selected, own, true)
  const itemScope = scope.toLowerCase()
  if (itemScope !== 'postgresql') return { node, peers: [], pending: false }

  const unique = new Map(peers.filter(({ id }) => id !== selected.id).map((report) => [report.id, report]))
  const loaded = [...unique.values()].flatMap((report): PeerComparison[] => {
    const item = report.findings.find(same)
    if (!item) return []
    const other = toNode(report, item, false)
    const diffs = compareNodes(node, other)
    return [{ kind: 'loaded', node: other, same: !diffs.length, diffs }]
  })
  const missing = failed.filter(({ id, auditScope }) => id !== selected.id && !unique.has(id)
    && (!auditScope || auditScope === 'auto' || auditScope === itemScope))
    .map(({ id, name }): PeerComparison => ({ kind: 'failed', id, name }))
  const name = (item: PeerComparison) => item.kind === 'loaded' ? item.node.name : item.name
  const id = (item: PeerComparison) => item.kind === 'loaded' ? item.node.id : item.id
  const sorted = [...loaded, ...missing].sort((a, b) => name(a).localeCompare(name(b), 'ko') || id(a).localeCompare(id(b)))
  return { node, peers: sorted, pending, comparisonTitle: '다른 DB 노드 비교' }
}

// 한글 받침이나 받침으로 읽는 숫자(0·1·3·6·7·8)로 끝나면 '과', 그 밖에는 '와'를 붙인다.
export function withParticle(name: string) {
  const last = name.trim().slice(-1)
  const code = last.charCodeAt(0) - 0xac00
  const batchim = code >= 0 && code <= 11171 ? code % 28 !== 0 : '013678'.includes(last) && last !== ''
  return name + (batchim ? '과' : '와')
}

export type ScopeSummary = {
  /** 지금 노드를 포함해 판정·현재 상태·수정할 부분이 모두 같은 노드 수. 2 미만이면 0. */
  sharedCount: number
  /** 비교 결과가 다른 노드 이름. */
  differs: string[]
  /** 예: 'db-c와 다름', 'db-b 외 1대와 다름'. 다른 노드가 없으면 빈 문자열. */
  differsLabel: string
  failed: number
}

export function scopeSummary(scope: Pick<NodeScope, 'peers' | 'pending'>): ScopeSummary {
  const loaded = scope.peers.flatMap((item) => item.kind === 'loaded' ? [item] : [])
  const differs = loaded.filter(({ same }) => !same).map(({ node }) => node.name)
  const same = loaded.length - differs.length
  const failed = scope.peers.length - loaded.length
  const differsLabel = !differs.length ? '' : differs.length === 1 ? withParticle(differs[0]) + ' 다름' : `${differs[0]} 외 ${differs.length - 1}대와 다름`
  return { sharedCount: !scope.pending && same ? same + 1 : 0, differs, differsLabel, failed }
}

export function peerResultLabel(item: PeerComparison) {
  if (item.kind === 'failed') return '불러오지 못함'
  return item.same ? '같음' : '다름 · ' + item.diffs.map((part) => diffLabels[part]).join(', ')
}

export function nodeHeading(node: Pick<ObservationNode, 'name' | 'role' | 'instanceId'>) {
  return [node.name, node.role && roleLabels[node.role], node.instanceId ?? 'EC2 ID 없음'].filter(Boolean).join(' · ')
}

export function nodeReport(detail: AuditDetail, instanceId?: string | null): NodeReport | undefined {
  if (!detail.report) return
  return { id: detail.node_id, name: detail.node_name, role: detail.report.dbms_role ?? null, instanceId: instanceId ?? null,
    findings: detail.report.findings }
}

// 한 보고서에 여러 범위가 섞일 수 있어 실제 비교 대상은 항목을 열 때 observationScope에서 고른다.
export function failedDbPeers(runs: readonly Pick<AuditRun, 'id' | 'node_id' | 'node_name' | 'audit_scope'>[],
  loaded: readonly Pick<AuditRun, 'id'>[]): PeerFailure[] {
  const ok = new Set(loaded.map(({ id }) => id))
  return runs.filter(({ id }) => !ok.has(id))
    .map(({ node_id, node_name, audit_scope }) => ({ id: node_id, name: node_name, auditScope: audit_scope }))
}
