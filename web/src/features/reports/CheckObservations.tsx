import { Server } from 'lucide-react'
import { formatDateTime } from '../../utils/time'
import { decisiveLabels, nodeHeading, peerResultLabel, reasonLabels, roleLabels, scopeSummary } from './checkObservations'
import type { NodeScope, ObservationNode, PeerComparison, ScopeSummary } from './checkObservations'
import { FixSnippetBlock } from './FixSnippetBlock'

const reasonTones = { fail: 'bad', pass: 'good', unknown: 'muted' } as const

// 판정 이유와 수정할 부분은 늘 보이고, 현재 상태 표는 "자세히 보기"로 펼친다.
// summary: 지금 노드에서만 넘긴다. 수정할 부분 머리에 '노드 N대 공통'과 'db-c와 다름'을 붙인다.
function NodeState({ node, summary }: { node: ObservationNode; summary?: ScopeSummary }) {
  return (
    <article className="check-node" aria-label={nodeHeading(node)}>
      <header className="check-node-head">
        <Server size={15} aria-hidden="true" />
        <strong>{node.name}</strong>
        <span className={`check-role${node.role ? ' ' + node.role : ''}`}>{node.role ? roleLabels[node.role] : '역할 미확인'}</span>
        <code>{node.instanceId ?? 'EC2 ID 없음'}</code>
        {node.checkedAt && <time dateTime={node.checkedAt}>점검 {formatDateTime(Date.parse(node.checkedAt))} KST</time>}
      </header>
      {node.reason && <p className={`check-reason ${reasonTones[node.status]}`}>
        <span>{reasonLabels[node.status]}</span>{node.reason}
      </p>}
      {/* 다른 항목으로 옮겨도 이전 복사 안내가 남지 않도록 조각 내용을 key로 쓴다. */}
      {node.snippet && <FixSnippetBlock key={JSON.stringify(node.snippet)} snippet={node.snippet}
        sharedCount={summary?.sharedCount} differsLabel={summary?.differsLabel} />}
      {node.missing
        ? <details className="check-details"><summary>자세히 보기</summary>
          <p className="check-empty">이 노드의 결과에는 현재 상태 표가 없습니다. 위 현황·근거 문장을 확인하세요.</p>
        </details>
        : node.rows.length > 0 ? <details className="check-details"><summary>자세히 보기<small>현재 상태 {node.rows.length}행</small></summary>
          <div className="check-table-scroll" role="region" tabIndex={0} aria-label={node.name + ' 현재 상태 표'}>
            <table className="check-table">
              <thead><tr>{['대상', '현재값', '기준', '판정', '메모'].map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
              <tbody>{node.rows.map((row, index) => (
                <tr key={index} className={row.decisive ? 'check-decisive' : undefined}
                  title={row.hidden ? '비밀값은 (값 숨김)으로 가려 표시합니다.' : undefined}>
                  <th scope="row">{row.target}</th>
                  <td>{row.current}</td>
                  <td>{row.expected}</td>
                  <td className="check-mark"><span role="img" aria-label={row.markLabel}>{row.mark}</span></td>
                  <td>
                    {row.decisive && <strong className={`check-cause ${reasonTones[node.status]}`}>← {decisiveLabels[node.status]}</strong>}
                    {row.note && <span>{row.note}</span>}
                  </td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        </details> : !node.reason && !node.snippet && <p className="check-empty">표시할 현재 상태가 없습니다.</p>}
    </article>
  )
}

function peerKey(item: PeerComparison) {
  return item.kind === 'loaded' ? item.node.id : item.id
}

// 접힌 줄에는 노드마다 이름·역할·점검 시각·비교 결과를 보여 주고, 펼치면 다른 노드의 카드를 보여 준다.
function PeerComparisons({ scope, summary }: { scope: NodeScope; summary: ScopeSummary }) {
  const { peers, pending } = scope
  if (!peers.length) return pending ? <p className="check-peers-pending" role="status">다른 DB 노드 비교 · 비교 중…</p> : null
  const loaded = peers.flatMap((item) => item.kind === 'loaded' ? [item] : [])
  return (
    <details className="check-peers">
      <summary>
        <span className="check-peers-title">
          다른 DB 노드 비교<small>{peers.length}대</small>
          {pending && <small role="status">비교 중…</small>}
          {summary.differsLabel && <strong className="check-differs">{summary.differsLabel}</strong>}
        </span>
        {peers.map((item) => item.kind === 'loaded'
          ? <span key={peerKey(item)} className="check-peer-row">
            <strong>{item.node.name}</strong>
            <span className={`check-role${item.node.role ? ' ' + item.node.role : ''}`}>{item.node.role ? roleLabels[item.node.role] : '역할 미확인'}</span>
            {item.node.checkedAt
              ? <time dateTime={item.node.checkedAt}>점검 {formatDateTime(Date.parse(item.node.checkedAt))} KST</time>
              : <span className="check-peer-time">점검 시각 없음</span>}
            <span className={`check-peer-result ${item.same ? 'same' : 'differs'}`}>{peerResultLabel(item)}</span>
          </span>
          : <span key={peerKey(item)} className="check-peer-row">
            <strong>{item.name}</strong>
            <span className="check-role">역할 미확인</span>
            <span className="check-peer-time">점검 시각 없음</span>
            <span className="check-peer-result failed">{peerResultLabel(item)}</span>
          </span>)}
      </summary>
      <div className="check-peer-cards">
        {loaded.map((item) => <NodeState key={item.node.id} node={item.node} />)}
        {loaded.length < peers.length && <p className="check-empty">불러오지 못한 노드는 카드가 없습니다. 보고서 목록에서 그 서버를 다시 선택하세요.</p>}
      </div>
    </details>
  )
}

export function CheckObservations({ scope }: { scope?: NodeScope }) {
  if (!scope) return null
  const summary = scopeSummary(scope)
  return (
    <section className="check-state" aria-label="현재 상태">
      <h4>현재 상태</h4>
      <NodeState node={scope.node} summary={summary} />
      <PeerComparisons scope={scope} summary={summary} />
    </section>
  )
}
