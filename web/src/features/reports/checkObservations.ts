import type { AuditDetail, CheckObservation, DbmsRole, Finding, FixSnippet, Verdict } from '../audit/auditApi'
import { fixSnippet } from './fixSnippet.ts'

// CCE-DBMS 결과의 verdict_reason·observations·fix_snippet을 상세 화면의 "현재 상태"로 바꾼다.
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

// 선택한 노드를 맨 위에 두고, 같은 항목(범위·코드)을 점검한 다른 노드를 이름순으로 붙인다.
// 다른 노드에 그 항목이 없으면 DB 노드가 아니므로 넣지 않는다.
export function observationNodes(selected: NodeReport, code: string, scope: string, peers: readonly NodeReport[] = []): ObservationNode[] {
  const same = (item: Finding) => item.code === code && item.scope === scope
  const node = (report: NodeReport, isSelected: boolean): ObservationNode | undefined => {
    const item = report.findings.find(same)
    if (!item) return
    return {
      id: report.id, name: report.name, role: report.role ?? null, instanceId: report.instanceId ?? null,
      checkedAt: item.checked_at ?? null, selected: isSelected, status: item.status,
      reason: text(item.verdict_reason).trim() || undefined, rows: observationRows(item.observations),
      snippet: fixSnippet(item.fix_snippet), missing: !hasCheckObservations(item),
    }
  }
  const first = node(selected, true)
  if (!first) return []
  const unique = new Map(peers.filter(({ id }) => id !== selected.id).map((report) => [report.id, report]))
  const others = [...unique.values()].map((report) => node(report, false))
    .filter((item): item is ObservationNode => Boolean(item))
    .sort((a, b) => a.name.localeCompare(b.name, 'ko') || a.id.localeCompare(b.id))
  const nodes = [first, ...others]
  // 어느 노드에도 새 필드가 없으면 지금처럼 문장만 보여 준다.
  return nodes.some(({ missing }) => !missing) ? nodes : []
}

export function nodeHeading(node: Pick<ObservationNode, 'name' | 'role' | 'instanceId'>) {
  return [node.name, node.role ? roleLabels[node.role] : '역할 미확인', node.instanceId ?? 'EC2 ID 없음'].join(' · ')
}

export function nodeReport(detail: AuditDetail, instanceId?: string | null): NodeReport | undefined {
  if (!detail.report) return
  return { id: detail.node_id, name: detail.node_name, role: detail.report.dbms_role ?? null, instanceId: instanceId ?? null,
    findings: detail.report.findings }
}
