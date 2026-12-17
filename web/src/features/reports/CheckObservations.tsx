import { Server } from 'lucide-react' /* 점검 근거에 쓸 아이콘을 선택한다 */
import { formatDateTime } from '../../utils/time' /* 점검 근거에 필요한 time 모듈을 불러온다 */
import { decisiveLabels, nodeHeading, peerResultLabel, reasonLabels, roleLabels, scopeSummary } from './checkObservations' /* 점검 근거에 필요한 checkObservations 모듈을 불러온다 */
import type { NodeScope, ObservationNode, PeerComparison, ScopeSummary } from './checkObservations' /* checkObservations에서 타입 정보만 가져온다 */
import { FixSnippetBlock } from './FixSnippetBlock' /* 점검 근거에 필요한 FixSnippetBlock 모듈을 불러온다 */

const reasonTones = { fail: 'bad', pass: 'good', unknown: 'muted' } as const /* 점검 근거의 reasonTones을 정한다 */

// 판정 이유와 수정할 부분은 늘 보이고, 현재 상태 표는 "자세히 보기"로 펼친다.
// summary: 지금 노드에서만 넘긴다. 수정할 부분 머리에 '노드 N대 공통'과 'db-c와 다름'을 붙인다.
function NodeState({ node, summary }: { node: ObservationNode; summary?: ScopeSummary }) { /* 점검 근거의 NodeState를 화면에 구성한다 */
  return ( /* 점검 근거 처리 결과를 호출부에 반환한다 */
    <article className="check-node" aria-label={nodeHeading(node)}>{/* 점검 근거 항목을 배치한다 */}
      <header className="check-node-head">{/* 점검 근거 머리글을 배치한다 */}
        <Server size={15} aria-hidden="true" />{/* 점검 근거의 장식 요소를 화면 읽기 순서에서 뺀다 */}
        <strong>{node.name}</strong>{/* node.name를 강조 문구에 표시한다 */}
        {node.role && <span className={`check-role ${node.role}`}>{roleLabels[node.role]}</span>}{/* 표시 조건에 맞는 점검 근거 내용만 렌더링한다 */}
        <code>{node.instanceId ?? 'EC2 ID 없음'}</code>{/* node.instanceId를 코드 표시에 표시한다 */}
        {node.checkedAt && <time dateTime={node.checkedAt}>점검 {formatDateTime(Date.parse(node.checkedAt))} KST</time>}{/* 표시 조건에 맞는 점검 근거 내용만 렌더링한다 */}
      </header>{/* 점검 근거 머리글을 닫는다 */}
      {node.reason && <p className={`check-reason ${reasonTones[node.status]}`}>{/* 표시 조건에 맞는 점검 근거 내용만 렌더링한다 */}
        <span>{reasonLabels[node.status]}</span>{node.reason}{/* node.reason을 문구에 표시한다 */}
      </p>}{/* 점검 근거 문단을 닫는다 */}
      {/* 다른 항목으로 옮겨도 이전 복사 안내가 남지 않도록 조각 내용을 key로 쓴다. */}
      {node.snippet && <FixSnippetBlock key={JSON.stringify(node.snippet)} snippet={node.snippet} /* 표시 조건에 맞는 점검 근거 내용만 렌더링한다 */
        sharedCount={summary?.sharedCount} differsLabel={summary?.differsLabel} />}{/* sharedCount을 하위 컴포넌트에 전달한다 */}
      {node.missing /* 노드를 NodeState 처리에 사용한다 */
        ? <details className="check-details"><summary>자세히 보기</summary>{/* 점검 근거 조건이 참일 때 사용할 값을 정한다 */}
          <p className="check-empty">이 점검 결과에는 현재 상태 표가 없습니다. 위 현황·근거 문장을 확인하세요.</p>{/* 점검 근거 문단을 배치한다 */}
        </details> /* 점검 근거 상세 영역을 닫는다 */
        : node.rows.length > 0 ? <details className="check-details"><summary>자세히 보기<small>현재 상태 {node.rows.length}행</small></summary>{/* 점검 근거 조건이 거짓일 때 사용할 값을 정한다 */}
          <div className="check-table-scroll" role="region" tabIndex={0} aria-label={node.name + ' 현재 상태 표'}>{/* 점검 근거 영역을 배치한다 */}
            <table className="check-table">{/* 점검 근거 표를 배치한다 */}
              <thead><tr>{['대상', '현재값', '기준', '판정', '메모'].map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>{/* 점검 근거 표 머리글을 배치한다 */}
              <tbody>{node.rows.map((row, index) => ( /* 점검 근거 표 본문을 배치한다 */
                <tr key={index} className={row.decisive ? 'check-decisive' : undefined} /* 점검 근거 행을 배치한다 */
                  title={row.hidden ? '비밀값은 (값 숨김)으로 가려 표시합니다.' : undefined}>{/* 제목을 하위 컴포넌트에 전달한다 */}
                  <th scope="row">{row.target}</th>{/* 점검 근거 제목 셀을 배치한다 */}
                  <td>{row.current}</td>{/* row.current을 셀에 표시한다 */}
                  <td>{row.expected}</td>{/* row.expected를 셀에 표시한다 */}
                  <td className="check-mark"><span role="img" aria-label={row.markLabel}>{row.mark}</span></td>{/* row.mark을 셀에 표시한다 */}
                  <td>{/* 점검 근거 셀을 배치한다 */}
                    {row.decisive && <strong className={`check-cause ${reasonTones[node.status]}`}>← {decisiveLabels[node.status]}</strong>}{/* 표시 조건에 맞는 점검 근거 내용만 렌더링한다 */}
                    {row.note && <span>{row.note}</span>}{/* 표시 조건에 맞는 점검 근거 내용만 렌더링한다 */}
                  </td>{/* 점검 근거 셀을 닫는다 */}
                </tr> /* 점검 근거 행을 닫는다 */
              ))}</tbody>{/* tbody를 NodeState 처리에 사용한다 */}
            </table>{/* 점검 근거 표를 닫는다 */}
          </div>{/* 점검 근거 영역을 닫는다 */}
        </details> : !node.reason && !node.snippet && <p className="check-empty">표시할 현재 상태가 없습니다.</p>}{/* 점검 근거 상세 영역을 닫는다 */}
    </article> /* 점검 근거 항목을 닫는다 */
  ) /* NodeState의 인수 구성을 마친다 */
} /* NodeState의 처리 범위를 닫는다 */

function peerKey(item: PeerComparison) { /* 항목을 받아 점검 근거의 peerKey 작업을 처리한다 */
  return item.kind === 'loaded' ? item.node.id : item.id /* 점검 근거의 조건 충족 여부를 반환한다 */
} /* peerKey의 처리 범위를 닫는다 */

// 접힌 줄에는 노드마다 이름·역할·점검 시각·비교 결과를 보여 주고, 펼치면 다른 노드의 카드를 보여 준다.
function PeerComparisons({ scope, summary }: { scope: NodeScope; summary: ScopeSummary }) { /* 점검 근거의 PeerComparisons을 화면에 구성한다 */
  const { peers, pending, comparisonTitle } = scope /* 점검 근거의 peers을 정한다 */
  if (!peers.length) return pending ? <p className="check-peers-pending" role="status">{comparisonTitle} · 비교 중…</p> : null /* peers.length 조건에 해당하면 여기서 결과를 반환한다 */
  const loaded = peers.flatMap((item) => item.kind === 'loaded' ? [item] : []) /* loaded 값을 결정할 조건을 비교한다 */
  return ( /* 점검 근거 처리 결과를 호출부에 반환한다 */
    <details className="check-peers">{/* 점검 근거 상세 영역을 배치한다 */}
      <summary>{/* 점검 근거 펼침 제목을 배치한다 */}
        <span className="check-peers-title">{/* 점검 근거 문구를 배치한다 */}
          {comparisonTitle}<small>{peers.length}대</small>{/* comparisonTitle를 화면에 표시한다 */}
          {pending && <small role="status">비교 중…</small>}{/* 표시 조건에 맞는 점검 근거 내용만 렌더링한다 */}
          {summary.differsLabel && <strong className="check-differs">{summary.differsLabel}</strong>}{/* 표시 조건에 맞는 점검 근거 내용만 렌더링한다 */}
        </span>{/* 점검 근거 문구를 닫는다 */}
        {peers.map((item) => item.kind === 'loaded' /* peers을 순서대로 화면에 표시한다 */
          ? <span key={peerKey(item)} className="check-peer-row">{/* 점검 근거 조건이 참일 때 사용할 값을 정한다 */}
            <strong>{item.node.name}</strong>{/* item.node.name를 강조 문구에 표시한다 */}
            {item.node.role && <span className={`check-role ${item.node.role}`}>{roleLabels[item.node.role]}</span>}{/* 표시 조건에 맞는 점검 근거 내용만 렌더링한다 */}
            {item.node.checkedAt /* 항목을 PeerComparisons 처리에 사용한다 */
              ? <time dateTime={item.node.checkedAt}>점검 {formatDateTime(Date.parse(item.node.checkedAt))} KST</time> /* 점검 근거 조건이 참일 때 사용할 값을 정한다 */
              : <span className="check-peer-time">점검 시각 없음</span>}{/* 점검 근거 조건이 거짓일 때 사용할 값을 정한다 */}
            <span className={`check-peer-result ${item.same ? 'same' : 'differs'}`}>{peerResultLabel(item)}</span>{/* 점검 근거 문구를 배치한다 */}
          </span> /* 점검 근거 문구를 닫는다 */
          : <span key={peerKey(item)} className="check-peer-row">{/* 점검 근거 조건이 거짓일 때 사용할 값을 정한다 */}
            <strong>{item.name}</strong>{/* item.name를 강조 문구에 표시한다 */}
            <span className="check-peer-time">점검 시각 없음</span>{/* ‘점검 시각 없음’ 문구를 표시한다 */}
            <span className="check-peer-result failed">{peerResultLabel(item)}</span>{/* 점검 근거 문구를 배치한다 */}
          </span>)}{/* 점검 근거 문구를 닫는다 */}
      </summary>{/* 점검 근거 펼침 제목을 닫는다 */}
      <div className="check-peer-cards">{/* 점검 근거 영역을 배치한다 */}
        {loaded.map((item) => <NodeState key={item.node.id} node={item.node} />)}{/* loaded를 순서대로 화면에 표시한다 */}
        {loaded.length < peers.length && <p className="check-empty">결과를 불러오지 못한 경우 보고서 목록에서 해당 서버를 다시 선택하세요.</p>}{/* 표시 조건에 맞는 점검 근거 내용만 렌더링한다 */}
      </div>{/* 점검 근거 영역을 닫는다 */}
    </details> /* 점검 근거 상세 영역을 닫는다 */
  ) /* PeerComparisons의 인수 구성을 마친다 */
} /* PeerComparisons의 처리 범위를 닫는다 */

export function CheckObservations({ scope }: { scope?: NodeScope }) { /* 점검 근거에서 관측 목록을 점검한다 */
  if (!scope) return null /* 범위 조건에 해당하면 여기서 결과를 반환한다 */
  const summary = scopeSummary(scope) /* scopeSummary 호출 결과를 요약 값으로 사용한다 */
  return ( /* 점검 근거 처리 결과를 호출부에 반환한다 */
    <section className="check-state" aria-label="현재 상태">{/* 점검 근거 구역을 배치한다 */}
      <h4>현재 상태</h4>{/* ‘현재 상태’ 세부 제목을 표시한다 */}
      <NodeState node={scope.node} summary={summary} />{/* 점검 근거에서 NodeState를 렌더링한다 */}
      <PeerComparisons scope={scope} summary={summary} />{/* 점검 근거에서 PeerComparisons을 렌더링한다 */}
    </section> /* 점검 근거 구역을 닫는다 */
  ) /* CheckObservations의 인수 구성을 마친다 */
} /* CheckObservations의 처리 범위를 닫는다 */
