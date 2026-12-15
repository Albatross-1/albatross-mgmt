import { Server } from 'lucide-react'
import { formatDateTime } from '../../utils/time'
import { decisiveLabels, nodeHeading, reasonLabels, roleLabels } from './checkObservations'
import type { ObservationNode } from './checkObservations'
import { FixSnippetBlock } from './FixSnippetBlock'
import { sharedSnippet } from './fixSnippet.ts'

const reasonTones = { fail: 'bad', pass: 'good', unknown: 'muted' } as const

// 판정 이유와 수정할 부분은 늘 보이고, 현재 상태 표는 "자세히 보기"로 펼친다.
// snippetShared: 모든 노드의 조각이 같아 이 노드에서 한 번만 보여 줄 때의 노드 수. 0이면 다른 노드 카드에서 생략한다.
function NodeState({ node, showNode, snippetShared }: { node: ObservationNode; showNode: boolean; snippetShared?: number }) {
  return (
    <article className="check-node" aria-label={nodeHeading(node)}>
      {showNode && <header className="check-node-head">
        <Server size={15} aria-hidden="true" />
        <strong>{node.name}</strong>
        <span className={`check-role${node.role ? ' ' + node.role : ''}`}>{node.role ? roleLabels[node.role] : '역할 미확인'}</span>
        <code>{node.instanceId ?? 'EC2 ID 없음'}</code>
        {node.checkedAt && <time dateTime={node.checkedAt}>점검 {formatDateTime(Date.parse(node.checkedAt))} KST</time>}
      </header>}
      {node.reason && <p className={`check-reason ${reasonTones[node.status]}`}>
        <span>{reasonLabels[node.status]}</span>{node.reason}
      </p>}
      {/* 다른 항목으로 옮겨도 이전 복사 안내가 남지 않도록 조각 내용을 key로 쓴다. */}
      {node.snippet && snippetShared !== 0 && <FixSnippetBlock key={JSON.stringify(node.snippet)} snippet={node.snippet}
        sharedCount={snippetShared} />}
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

export function CheckObservations({ nodes, peerError }: { nodes: ObservationNode[]; peerError?: string }) {
  if (!nodes.length) return null
  const shared = sharedSnippet(nodes.map(({ snippet }) => snippet))
  return (
    <section className="check-state" aria-label="현재 상태">
      <h4>현재 상태{nodes.length > 1 && <small>노드 {nodes.length}대</small>}</h4>
      {nodes.map((node, index) => <NodeState key={node.id} node={node} showNode
        snippetShared={shared ? (index ? 0 : nodes.length) : undefined} />)}
      {peerError && <p className="check-empty" role="status">{peerError}</p>}
    </section>
  )
}
