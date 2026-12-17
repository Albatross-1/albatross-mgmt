import { X } from 'lucide-react' /* 서버 상세에 쓸 아이콘을 선택한다 */
import { useEffect, useRef } from 'react' /* 서버 상세에 필요한 React 기능을 불러온다 */
import type { ReactNode } from 'react' /* react에서 타입 정보만 가져온다 */
import { WorkloadMark } from '../../components/visuals' /* 구성도와 같은 서비스 로고를 쓴다 */
import type { ResourceSelection } from './ArchitectureMap' /* 구성도에서 선택한 자원 유형을 받는다 */
import './inspector.css' /* 상세 패널 안에서만 간격과 줄바꿈을 맞춘다 */

export function OverviewWorkbench({ map, selection, children, onClose, detailTitle, selectedNode }: { /* 서버 상세의 OverviewWorkbench을 화면에 구성한다 */
  map: ReactNode; selection?: ResourceSelection; children: ReactNode; onClose: () => void; detailTitle?: string /* 선택한 자원과 상세 내용을 함께 받는다 */
  selectedNode?: { name: string; workloads: readonly string[] } /* 서버를 선택했을 때만 제목에 서비스와 서버명을 넣는다 */
}) { /* OverviewWorkbench의 처리 단계를 마친다 */
  const detail = useRef<HTMLElement>(null) /* 렌더링 사이에 상세 정보를 보관할 참조를 만든다 */
  const title = detailTitle ?? (selection?.kind === 'alb' ? 'ALB 상세' : '서비스 상세') /* 제목 값을 결정할 조건을 비교한다 */
  useEffect(() => { /* 서버 상세 상태와 외부 동작을 동기화한다 */
    if (!selection || !detail.current) return /* 선택 정보 조건이 성립하지 않는 경우를 처리한다 */
    if (window.matchMedia('(max-width: 870px)').matches) { /* window.matchMedia 조건에 따라 서버 상세 처리를 나눈다 */
      // 좁은 화면에서는 상세 패널의 제목부터 보이도록 초점 이동과 스크롤을 분리한다.
      detail.current.focus({ preventScroll: true }) /* 서버 상세에서 focus을 호출한다 */
      detail.current.scrollIntoView({ block: 'start', inline: 'nearest' }) /* 서버 상세에서 scrollIntoView를 호출한다 */
    } else if (selection.kind === 'alb') detail.current.focus() /* selection.kind 값이 비교 기준과 일치하는지 확인한다 */
  }, [selection]) /* 서버 상세에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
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
