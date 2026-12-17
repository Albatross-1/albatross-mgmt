import type { AuditDetail, AuditRun, CheckObservation, DbmsRole, Finding, FixSnippet, Verdict } from '../audit/auditApi' /* auditApi에서 타입 정보만 가져온다 */
import { fixSnippet, sameSnippet } from './fixSnippet.ts' /* 점검 결과에 필요한 fixSnippet.ts 모듈을 불러온다 */

// CCE-DBMS·CCE-UNIX 결과의 verdict_reason·observations·fix_snippet을 상세 화면의 "현재 상태"로 바꾼다.
// API가 이미 비밀값을 가려서 보내지만, 화면은 정해진 여섯 필드만 꺼내 쓰고 그 밖의 키는 버린다.

export type ObservationRow = { /* 점검 결과에서 사용할 ObservationRow 타입을 정의한다 */
  target: string /* 대상 항목에 대응하는 값을 지정한다 */
  current: string /* 현재 항목에 대응하는 값을 지정한다 */
  expected: string /* 예상 항목에 대응하는 값을 지정한다 */
  mark: '✅' | '❌' | '—' /* mark 항목에 대응하는 값을 지정한다 */
  markLabel: '충족' | '위반' | '판단 불가' /* markLabel 값에 표시할 문구를 연결한다 */
  note: string /* note 항목에 대응하는 값을 지정한다 */
  decisive: boolean /* decisive 항목에 대응하는 값을 지정한다 */
  hidden: boolean /* hidden 항목에 대응하는 값을 지정한다 */
} /* ObservationRow의 처리 범위를 닫는다 */

export type ObservationNode = { /* 점검 결과에서 사용할 ObservationNode 타입을 정의한다 */
  id: string /* ID 항목에 대응하는 값을 지정한다 */
  name: string /* 이름 항목에 대응하는 값을 지정한다 */
  role?: DbmsRole | null /* 역할 항목에 대응하는 값을 지정한다 */
  instanceId?: string | null /* 인스턴스 ID 항목에 대응하는 값을 지정한다 */
  checkedAt?: string | null /* 확인 시각 항목에 대응하는 값을 지정한다 */
  selected: boolean /* 선택한 항목에 대응하는 값을 지정한다 */
  status: Verdict /* 상태 항목에 대응하는 값을 지정한다 */
  reason?: string /* 사유 항목에 대응하는 값을 지정한다 */
  rows: ObservationRow[] /* 조회한 행 항목에 대응하는 값을 지정한다 */
  snippet: FixSnippet | null /* snippet 항목에 대응하는 값을 지정한다 */
  missing?: boolean /* 누락된 항목에 대응하는 값을 지정한다 */
} /* ObservationNode의 처리 범위를 닫는다 */

export type NodeReport = { /* 점검 결과에서 사용할 NodeReport 타입을 정의한다 */
  id: string /* ID 항목에 대응하는 값을 지정한다 */
  name: string /* 이름 항목에 대응하는 값을 지정한다 */
  role?: DbmsRole | null /* 역할 항목에 대응하는 값을 지정한다 */
  instanceId?: string | null /* 인스턴스 ID 항목에 대응하는 값을 지정한다 */
  findings: Finding[] /* 항목별 판정 항목에 대응하는 값을 지정한다 */
} /* NodeReport의 처리 범위를 닫는다 */

export const hiddenValue = '(값 숨김)' /* 점검 결과의 hiddenValue를 정한다 */

export const reasonLabels = { fail: '취약 이유', pass: '양호 이유', unknown: '수동 확인 이유' } satisfies Record<Verdict, string> /* 점검 결과의 사유 라벨 목록을 정한다 */
export const decisiveLabels = { fail: '취약 원인', pass: '양호 근거', unknown: '확인 필요' } satisfies Record<Verdict, string> /* 점검 결과의 decisiveLabels을 정한다 */
export const roleLabels = { writer: 'writer', streaming: 'streaming' } satisfies Record<DbmsRole, string> /* 점검 결과의 역할 라벨 목록을 정한다 */

const text = (value: unknown) => typeof value === 'string' ? value : '' /* 점검 결과에서 사용할 문자열 함수를 정의한다 */

export function hasCheckObservations(item: Pick<Finding, 'verdict_reason' | 'observations' | 'fix_snippet'> | undefined) { /* 점검 결과에서 check_observations 조건을 확인한다 */
  return Boolean(item && (text(item.verdict_reason).trim() || (Array.isArray(item.observations) && item.observations.length) /* Boolean 호출 결과를 반환한다 */
    || fixSnippet(item.fix_snippet))) /* 앞 조건이 거짓이면 이 조건도 검사한다 */
} /* hasCheckObservations의 처리 범위를 닫는다 */

export function observationRows(items: readonly CheckObservation[] | null | undefined): ObservationRow[] { /* 항목 목록을 받아 점검 결과의 observationRows 작업을 처리한다 */
  if (!Array.isArray(items)) return [] /* Array.isArray 조건에 해당하면 여기서 결과를 반환한다 */
  return items.filter((item) => item && typeof item === 'object' && text(item.target)).map((item) => { /* filter 호출 결과를 반환한다 */
    const ok = item.ok === true ? true : item.ok === false ? false : null /* ok 값을 결정할 조건을 비교한다 */
    const row = { target: text(item.target), current: text(item.current), expected: text(item.expected) || '—', note: text(item.note) } /* 행 값을 결정할 조건을 비교한다 */
    return { /* 점검 결과 처리 결과를 호출부에 반환한다 */
      ...row, /* 점검 결과에서 앞 단계의 결과에 row, 처리를 이어 간다 */
      mark: ok === true ? '✅' : ok === false ? '❌' : '—', /* mark 항목에 대응하는 값을 지정한다 */
      markLabel: ok === true ? '충족' : ok === false ? '위반' : '판단 불가', /* markLabel 값에 표시할 문구를 연결한다 */
      decisive: item.decisive === true, /* decisive 항목에 대응하는 값을 지정한다 */
      hidden: Object.values(row).some((value) => value.includes(hiddenValue)), /* hidden 항목에 대응하는 값을 지정한다 */
    } /* observationRows의 처리 범위를 닫는다 */
  }) /* observationRows의 처리 범위를 닫는다 */
} /* observationRows의 처리 범위를 닫는다 */

export type PeerFailure = { id: string; name: string; auditScope?: AuditRun['audit_scope'] } /* 점검 결과에서 사용할 PeerFailure 타입을 정의한다 */

// 비교하는 세 부분. 판정 이유 문장은 노드 이름 등이 섞일 수 있어 비교하지 않는다.
export type DiffPart = 'status' | 'observations' | 'snippet' /* 점검 결과에서 사용할 DiffPart 타입을 정의한다 */
export const diffLabels = { status: '판정', observations: '현재 상태', snippet: '수정할 부분' } satisfies Record<DiffPart, string> /* 점검 결과의 diffLabels을 정한다 */

export type PeerComparison = /* 점검 결과에서 사용할 PeerComparison 타입을 정의한다 */
  | { kind: 'loaded'; node: ObservationNode; same: boolean; diffs: DiffPart[] } /* 유형을 PeerComparison 처리에 사용한다 */
  | { kind: 'failed'; id: string; name: string } /* 유형을 PeerComparison 처리에 사용한다 */

// 상세 화면은 지금 연 보고서의 노드(node)만 펼쳐 보여 주고, 같은 항목을 점검한 다른 서버는 peers로 접어 둔다.
export type NodeScope = { /* 점검 결과에서 사용할 NodeScope 타입을 정의한다 */
  comparisonTitle?: string /* comparisonTitle 항목에 대응하는 값을 지정한다 */
  node: ObservationNode /* 노드 항목에 대응하는 값을 지정한다 */
  peers: PeerComparison[] /* peers 항목에 대응하는 값을 지정한다 */
  /** 다른 노드의 보고서를 아직 불러오는 중이다. */
  pending: boolean /* 대기 중인 항목에 대응하는 값을 지정한다 */
} /* NodeScope의 처리 범위를 닫는다 */

const rowKey = (rows: readonly ObservationRow[]) => /* 점검 결과에서 사용할 행 키 함수를 정의한다 */
  JSON.stringify(rows.map(({ target, current, expected, mark, decisive, note }) => [target, current, expected, mark, decisive, note])) /* 점검 결과에서 stringify를 호출한다 */

export function compareNodes(base: ObservationNode, other: ObservationNode): DiffPart[] { /* 점검 결과에서 노드 목록을 비교한다 */
  const diffs: DiffPart[] = [] /* diffs 항목을 모을 빈 공간을 준비한다 */
  if (base.status !== other.status) diffs.push('status') /* base.status 값이 비교 기준과 일치하는지 확인한다 */
  if (rowKey(base.rows) !== rowKey(other.rows)) diffs.push('observations') /* 행 키 값이 비교 기준과 일치하는지 확인한다 */
  if (!sameSnippet(base.snippet, other.snippet)) diffs.push('snippet') /* sameSnippet 조건이 성립하지 않는 경우를 처리한다 */
  return diffs /* diffs을 호출부에 반환한다 */
} /* compareNodes의 처리 범위를 닫는다 */

function toNode(report: NodeReport, item: Finding, isSelected: boolean): ObservationNode { /* 보고서, 항목을 받아 점검 결과의 toNode 작업을 처리한다 */
  return { /* 점검 결과 처리 결과를 호출부에 반환한다 */
    id: report.id, name: report.name, role: report.role ?? null, instanceId: report.instanceId ?? null, /* ID 항목에 대응하는 값을 지정한다 */
    checkedAt: item.checked_at ?? null, selected: isSelected, status: item.status, /* 확인 시각 항목에 대응하는 값을 지정한다 */
    reason: text(item.verdict_reason).trim() || undefined, rows: observationRows(item.observations), /* 사유 항목에 대응하는 값을 지정한다 */
    snippet: fixSnippet(item.fix_snippet), missing: !hasCheckObservations(item), /* snippet 항목에 대응하는 값을 지정한다 */
  } /* toNode의 처리 범위를 닫는다 */
} /* toNode의 처리 범위를 닫는다 */

// 같은 항목(범위·코드)을 점검한 다른 노드를 이름순으로 비교한다. 그 항목이 없는 서버는 제외한다.
// 지금 노드에 새 필드가 없으면 보고서 단위로 문장만 보여 주도록 undefined를 돌려준다.
export function observationScope(selected: NodeReport, code: string, scope: string, peers: readonly NodeReport[] = [], /* 선택한, 코드를 받아 점검 결과의 observationScope 작업을 처리한다 */
  failed: readonly PeerFailure[] = [], pending = false): NodeScope | undefined { /* 점검 결과의 실패를 정한다 */
  const same = (item: Finding) => item.code === code && item.scope === scope /* 점검 결과에서 사용할 same 함수를 정의한다 */
  const own = selected.findings.find(same) /* own 조건을 만족하는 항목을 찾는다 */
  if (!own || !hasCheckObservations(own)) return /* own 조건이 성립하지 않는 경우를 처리한다 */
  const node = toNode(selected, own, true) /* toNode 호출 결과를 노드 값으로 사용한다 */
  const itemScope = scope.toLowerCase() /* toLowerCase 호출 결과를 항목 범위 값으로 사용한다 */
  if (itemScope !== 'postgresql') return { node, peers: [], pending: false } /* PostgreSQL 조건에 해당하면 여기서 결과를 반환한다 */

  const unique = new Map(peers.filter(({ id }) => id !== selected.id).map((report) => [report.id, report])) /* unique 항목을 키별로 관리한다 */
  const loaded = [...unique.values()].flatMap((report): PeerComparison[] => { /* loaded 값을 결정할 조건을 비교한다 */
    const item = report.findings.find(same) /* 항목 조건을 만족하는 항목을 찾는다 */
    if (!item) return [] /* 항목 조건에 해당하면 여기서 결과를 반환한다 */
    const other = toNode(report, item, false) /* toNode 호출 결과를 other 값으로 사용한다 */
    const diffs = compareNodes(node, other) /* compareNodes 호출 결과를 diffs 값으로 사용한다 */
    return [{ kind: 'loaded', node: other, same: !diffs.length, diffs }] /* 점검 결과 처리 결과를 호출부에 반환한다 */
  }) /* observationScope의 처리 범위를 닫는다 */
  const missing = failed.filter(({ id, auditScope }) => id !== selected.id && !unique.has(id) /* 누락된 조건에 맞는 항목만 남긴다 */
    && (!auditScope || auditScope === 'auto' || auditScope === itemScope)) /* 점검 범위 조건도 함께 만족해야 한다 */
    .map(({ id, name }): PeerComparison => ({ kind: 'failed', id, name })) /* 점검 결과에서 map을 호출한다 */
  const name = (item: PeerComparison) => item.kind === 'loaded' ? item.node.name : item.name /* 점검 결과에서 사용할 이름 함수를 정의한다 */
  const id = (item: PeerComparison) => item.kind === 'loaded' ? item.node.id : item.id /* 점검 결과에서 사용할 ID 함수를 정의한다 */
  const sorted = [...loaded, ...missing].sort((a, b) => name(a).localeCompare(name(b), 'ko') || id(a).localeCompare(id(b))) /* sorted를 지정한 순서로 정렬한다 */
  return { node, peers: sorted, pending, comparisonTitle: '다른 DB 노드 비교' } /* 점검 결과 처리 결과를 호출부에 반환한다 */
} /* observationScope의 처리 범위를 닫는다 */

// 한글 받침이나 받침으로 읽는 숫자(0·1·3·6·7·8)로 끝나면 '과', 그 밖에는 '와'를 붙인다.
export function withParticle(name: string) { /* 이름을 받아 점검 결과의 withParticle 작업을 처리한다 */
  const last = name.trim().slice(-1) /* trim 호출 결과를 마지막 값으로 사용한다 */
  const code = last.charCodeAt(0) - 0xac00 /* charCodeAt 호출 결과를 코드 값으로 사용한다 */
  const batchim = code >= 0 && code <= 11171 ? code % 28 !== 0 : '013678'.includes(last) && last !== '' /* batchim 값을 결정할 조건을 비교한다 */
  return name + (batchim ? '과' : '와') /* 점검 결과 처리 결과를 호출부에 반환한다 */
} /* withParticle의 처리 범위를 닫는다 */

export type ScopeSummary = { /* 점검 결과에서 사용할 ScopeSummary 타입을 정의한다 */
  /** 지금 노드를 포함해 판정·현재 상태·수정할 부분이 모두 같은 노드 수. 2 미만이면 0. */
  sharedCount: number /* sharedCount 항목에 대응하는 값을 지정한다 */
  /** 비교 결과가 다른 노드 이름. */
  differs: string[] /* differs 항목에 대응하는 값을 지정한다 */
  /** 예: 'db-c와 다름', 'db-b 외 1대와 다름'. 다른 노드가 없으면 빈 문자열. */
  differsLabel: string /* differsLabel 항목에 대응하는 값을 지정한다 */
  failed: number /* 실패 항목에 대응하는 값을 지정한다 */
} /* ScopeSummary의 처리 범위를 닫는다 */

export function scopeSummary(scope: Pick<NodeScope, 'peers' | 'pending'>): ScopeSummary { /* 범위를 받아 점검 결과의 scopeSummary 작업을 처리한다 */
  const loaded = scope.peers.flatMap((item) => item.kind === 'loaded' ? [item] : []) /* loaded 값을 결정할 조건을 비교한다 */
  const differs = loaded.filter(({ same }) => !same).map(({ node }) => node.name) /* differs 조건에 맞는 항목만 남긴다 */
  const same = loaded.length - differs.length /* 항목 수를 읽어 same 계산에 쓴다 */
  const failed = scope.peers.length - loaded.length /* 항목 수를 읽어 실패 계산에 쓴다 */
  const differsLabel = !differs.length ? '' : differs.length === 1 ? withParticle(differs[0]) + ' 다름' : `${differs[0]} 외 ${differs.length - 1}대와 다름` /* differsLabel 값을 결정할 조건을 비교한다 */
  return { sharedCount: !scope.pending && same ? same + 1 : 0, differs, differsLabel, failed } /* 점검 결과 처리 결과를 호출부에 반환한다 */
} /* scopeSummary의 처리 범위를 닫는다 */

export function peerResultLabel(item: PeerComparison) { /* 항목을 받아 점검 결과의 peerResultLabel 작업을 처리한다 */
  if (item.kind === 'failed') return '불러오지 못함' /* item.kind 조건에 해당하면 여기서 결과를 반환한다 */
  return item.same ? '같음' : '다름 · ' + item.diffs.map((part) => diffLabels[part]).join(', ') /* 점검 결과 처리 결과를 호출부에 반환한다 */
} /* peerResultLabel의 처리 범위를 닫는다 */

export function nodeHeading(node: Pick<ObservationNode, 'name' | 'role' | 'instanceId'>) { /* 노드를 받아 점검 결과의 nodeHeading 작업을 처리한다 */
  return [node.name, node.role && roleLabels[node.role], node.instanceId ?? 'EC2 ID 없음'].filter(Boolean).join(' · ') /* 점검 결과 처리 결과를 호출부에 반환한다 */
} /* nodeHeading의 처리 범위를 닫는다 */

export function nodeReport(detail: AuditDetail, instanceId?: string | null): NodeReport | undefined { /* 상세 정보, 인스턴스 ID를 받아 점검 결과의 nodeReport 작업을 처리한다 */
  if (!detail.report) return /* detail.report 조건이 성립하지 않는 경우를 처리한다 */
  return { id: detail.node_id, name: detail.node_name, role: detail.report.dbms_role ?? null, instanceId: instanceId ?? null, /* 점검 결과 처리 결과를 호출부에 반환한다 */
    findings: detail.report.findings } /* 항목별 판정 항목에 대응하는 값을 지정한다 */
} /* nodeReport의 처리 범위를 닫는다 */

// 한 보고서에 여러 범위가 섞일 수 있어 실제 비교 대상은 항목을 열 때 observationScope에서 고른다.
export function failedDbPeers(runs: readonly Pick<AuditRun, 'id' | 'node_id' | 'node_name' | 'audit_scope'>[], /* 실행 목록을 받아 점검 결과의 failedDbPeers 작업을 처리한다 */
  loaded: readonly Pick<AuditRun, 'id'>[]): PeerFailure[] { /* loaded 항목에 대응하는 값을 지정한다 */
  const ok = new Set(loaded.map(({ id }) => id)) /* ok 항목의 중복을 없앤다 */
  return runs.filter(({ id }) => !ok.has(id)) /* filter 호출 결과를 반환한다 */
    .map(({ node_id, node_name, audit_scope }) => ({ id: node_id, name: node_name, auditScope: audit_scope })) /* 점검 결과에서 map을 호출한다 */
} /* failedDbPeers의 처리 범위를 닫는다 */
