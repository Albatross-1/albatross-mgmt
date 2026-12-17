import { X } from 'lucide-react' /* 서버 상세에 쓸 아이콘을 선택한다 */
import { useLayoutEffect, useRef } from 'react' /* 서버 상세에 필요한 React 기능을 불러온다 */
import type { ReactNode } from 'react' /* react에서 타입 정보만 가져온다 */
import { WorkloadMark } from '../../components/visuals' /* 구성도와 같은 서비스 로고를 쓴다 */
import type { ResourceSelection } from './ArchitectureMap' /* 구성도에서 선택한 자원 유형을 받는다 */
import { inspectorTitle } from '../../observations/resourceLabels'
import './inspector.css' /* 상세 패널 안에서만 간격과 줄바꿈을 맞춘다 */

export function OverviewWorkbench({ map, selection, children, onClose, detailTitle, selectedNode }: { /* 서버 상세의 OverviewWorkbench을 화면에 구성한다 */
  map: ReactNode; selection?: ResourceSelection; children: ReactNode; onClose: () => void; detailTitle?: string /* 선택한 자원과 상세 내용을 함께 받는다 */
  selectedNode?: { name: string; workloads: readonly string[] } /* 서버를 선택했을 때만 제목에 서비스와 서버명을 넣는다 */
}) { /* OverviewWorkbench의 처리 단계를 마친다 */
  const detail = useRef<HTMLElement>(null) /* 렌더링 사이에 상세 정보를 보관할 참조를 만든다 */
  const title = detailTitle ?? inspectorTitle(selection?.kind) /* 제목 값을 결정할 조건을 비교한다 */
  useLayoutEffect(() => {
    const panel = detail.current
    if (!selection || !panel) return
    const narrow = window.matchMedia('(max-width: 870px)').matches
    if (narrow || selection.kind === 'alb') panel.focus({ preventScroll: true })

    // 하단 노드를 선택해도 고정 메뉴가 상세 제목과 접속 버튼을 가리지 않도록 한다.
    const headerHeight = Number.parseFloat(getComputedStyle(document.documentElement).scrollPaddingBlockStart) || 0
    const top = panel.getBoundingClientRect().top
    if (narrow || top < headerHeight || top >= window.innerHeight - headerHeight) {
      panel.scrollIntoView({ block: 'start', inline: 'nearest', behavior: 'instant' })
    }
  }, [selection])
  return <div className="console-map-workbench" data-detail-open={Boolean(selection)} /* 서버 상세 영역을 배치한다 */
    onKeyDown={(event) => { if (event.key === 'Escape' && selection) { event.stopPropagation(); onClose() } }}>{/* 서버 상세에서 키보드 입력을 처리한다 */}
    <div className="console-map-column">{map}</div>{/* 서버 상세 영역을 배치한다 */}
    <div className="console-map-detail" hidden={!selection}>{/* 서버 상세 영역을 배치한다 */}
      <section className="card panel console-inspector" id="resource-inspector" tabIndex={-1} aria-label={title} ref={detail}>{/* 서버 상세 구역을 배치한다 */}
        <header className="panel-heading inspector-heading">{/* 닫기 버튼을 이름의 길이에 상관없이 오른쪽에 둔다 */}
          <h2>{title}</h2>{/* 서비스와 ALB, EC2의 상세 제목을 구분한다 */}
          {selection?.kind === 'node' && selectedNode && <div className="inspector-identity">{/* 선택한 서버 정보만 제목에 붙인다 */}
            {selectedNode.workloads.length > 0 && <span className="inspector-workload">{/* 서비스가 없으면 서버명만 표시한다 */}
              <WorkloadMark names={selectedNode.workloads} />{/* 구성도에서 보던 로고를 이어서 보여 준다 */}
              <strong>{selectedNode.workloads.join(' · ')}</strong>{/* 한 서버에 설치된 서비스를 함께 나열한다 */}
            </span>}{/* 서비스명과 서버명을 각각 줄바꿈할 수 있게 나눈다 */}
            <bdi className="inspector-host">{selectedNode.name}</bdi>{/* 서버명의 문자 방향이 제목에 영향을 주지 않게 한다 */}
          </div>}{/* 네트워크 자원에는 서버 정보를 표시하지 않는다 */}
          <button className="console-close" type="button" aria-label="상세 닫기" onClick={onClose}><X size={19} aria-hidden="true" /></button>{/* 서버 상세 작업 버튼을 화면에 배치한다 */}
        </header>{/* 서버 상세 머리글을 닫는다 */}
        {children}{/* children을 화면에 표시한다 */}
      </section>{/* 서버 상세 구역을 닫는다 */}
    </div>{/* 서버 상세 영역을 닫는다 */}
  </div> /* 서버 상세 영역을 닫는다 */
} /* OverviewWorkbench의 처리 범위를 닫는다 */
