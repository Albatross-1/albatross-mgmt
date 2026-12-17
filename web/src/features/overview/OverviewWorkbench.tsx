import { X } from 'lucide-react' /* 서버 상세에 쓸 아이콘을 선택한다 */
import { useEffect, useRef } from 'react' /* 서버 상세에 필요한 React 기능을 불러온다 */
import type { ReactNode } from 'react' /* react에서 타입 정보만 가져온다 */
import type { ResourceSelection } from './ArchitectureMap' /* ArchitectureMap에서 타입 정보만 가져온다 */

export function OverviewWorkbench({ map, selection, children, onClose, detailTitle }: { /* 서버 상세의 OverviewWorkbench을 화면에 구성한다 */
  map: ReactNode; selection?: ResourceSelection; children: ReactNode; onClose: () => void; detailTitle?: string /* map 항목에 대응하는 값을 지정한다 */
}) { /* OverviewWorkbench의 처리 단계를 마친다 */
  const detail = useRef<HTMLElement>(null) /* 렌더링 사이에 상세 정보를 보관할 참조를 만든다 */
  const title = detailTitle ?? (selection?.kind === 'alb' ? 'ALB 상세' : '서비스 상세') /* 제목 값을 결정할 조건을 비교한다 */
  useEffect(() => { /* 서버 상세 상태와 외부 동작을 동기화한다 */
    if (!selection || !detail.current) return /* 선택 정보 조건이 성립하지 않는 경우를 처리한다 */
    if (window.matchMedia('(max-width: 870px)').matches) { /* window.matchMedia 조건에 따라 서버 상세 처리를 나눈다 */
      // A tall inspector centers on focus, leaving the selected service and its actions above the viewport.
      detail.current.focus({ preventScroll: true }) /* 서버 상세에서 focus을 호출한다 */
      detail.current.scrollIntoView({ block: 'start', inline: 'nearest' }) /* 서버 상세에서 scrollIntoView를 호출한다 */
    } else if (selection.kind === 'alb') detail.current.focus() /* selection.kind 값이 비교 기준과 일치하는지 확인한다 */
  }, [selection]) /* 서버 상세에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
  return <div className="console-map-workbench" data-detail-open={Boolean(selection)} /* 서버 상세 영역을 배치한다 */
    onKeyDown={(event) => { if (event.key === 'Escape' && selection) { event.stopPropagation(); onClose() } }}>{/* 서버 상세에서 키보드 입력을 처리한다 */}
    <div className="console-map-column">{map}</div>{/* 서버 상세 영역을 배치한다 */}
    <div className="console-map-detail" hidden={!selection}>{/* 서버 상세 영역을 배치한다 */}
      <section className="card panel console-inspector" id="resource-inspector" tabIndex={-1} aria-label={title} ref={detail}>{/* 서버 상세 구역을 배치한다 */}
        <header className="panel-heading"><h2>{title}</h2>{/* 서버 상세 머리글을 배치한다 */}
          <button className="console-close" type="button" aria-label="상세 닫기" onClick={onClose}><X size={19} aria-hidden="true" /></button>{/* 서버 상세 작업 버튼을 화면에 배치한다 */}
        </header>{/* 서버 상세 머리글을 닫는다 */}
        {children}{/* children을 화면에 표시한다 */}
      </section>{/* 서버 상세 구역을 닫는다 */}
    </div>{/* 서버 상세 영역을 닫는다 */}
  </div> /* 서버 상세 영역을 닫는다 */
} /* OverviewWorkbench의 처리 범위를 닫는다 */
