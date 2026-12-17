import { useLayoutEffect, useRef, useState } from 'react' /* 구성도 연결선에 필요한 React 기능을 불러온다 */

type LinkKind = 'alb' | 'backup' | 'database' | 'nat' | 'shared-nat' /* 구성도 연결선에서 사용할 LinkKind 타입을 정의한다 */
export type ArchitectureLink = { /* 구성도 연결선에서 사용할 ArchitectureLink 타입을 정의한다 */
  from: string /* from 항목에 대응하는 값을 지정한다 */
  to: string /* to 항목에 대응하는 값을 지정한다 */
  kind: LinkKind /* 유형 항목에 대응하는 값을 지정한다 */
  zone?: string /* 영역 항목에 대응하는 값을 지정한다 */
  crossZone?: boolean /* crossZone 항목에 대응하는 값을 지정한다 */
} /* ArchitectureLink의 처리 범위를 닫는다 */
type NodeBounds = { left: number; right: number; top: number; bottom: number; x: number; y: number } /* 구성도 연결선에서 사용할 NodeBounds 타입을 정의한다 */

function directPath(from: NodeBounds, to: NodeBounds) { /* 두 노드의 경계 사이를 직접 잇는 경로를 계산한다 */
  if (Math.abs(to.y - from.y) < 20) { /* Math.abs 조건에 따라 구성도 연결선 처리를 나눈다 */
    const rightward = from.x < to.x /* rightward 값을 결정할 조건을 비교한다 */
    return ['M', rightward ? from.right : from.left, from.y, 'L', rightward ? to.left : to.right, to.y].join(' ') /* 구성도 연결선 처리 결과를 호출부에 반환한다 */
  } /* directPath의 처리 범위를 닫는다 */
  const down = from.y < to.y /* down 값을 결정할 조건을 비교한다 */
  const start = down ? from.bottom : from.top /* 조건에 맞춰 시작을 선택한다 */
  const end = down ? to.top : to.bottom /* 조건에 맞춰 종료를 선택한다 */
  const middle = (start + end) / 2 /* 구성도 연결선의 middle를 정한다 */
  return ['M', from.x, start, 'C', from.x, middle, to.x, middle, to.x, end].join(' ') /* 구성도 연결선 처리 결과를 호출부에 반환한다 */
} /* directPath의 처리 범위를 닫는다 */

function pathViaSideRail(from: NodeBounds, to: NodeBounds, x: number, side: 'left' | 'right') { /* 두 노드의 연결선을 카드 옆으로 우회시킨다 */
  return ['M', from[side], from.y, 'H', x, 'V', to.y, 'H', to[side]].join(' ') /* 구성도 연결선 처리 결과를 호출부에 반환한다 */
} /* pathViaSideRail의 처리 범위를 닫는다 */

export function TopologyConnections({ links, selectedAlb }: { links: ArchitectureLink[]; selectedAlb?: string }) { /* 구성도 연결선의 TopologyConnections을 화면에 구성한다 */
  const layer = useRef<SVGSVGElement>(null) /* 렌더링 사이에 layer을 보관할 참조를 만든다 */
  const [segments, setSegments] = useState<{ link: ArchitectureLink; pathData: string; endpoint?: { x: number; y: number } }[]>([]) /* segments을 화면 상태로 두고 갱신 함수를 받는다 */

  useLayoutEffect(() => { /* 구성도 연결선 상태와 외부 동작을 동기화한다 */
    const canvas = layer.current?.parentElement /* 구성도 연결선의 canvas을 정한다 */
    if (!canvas) return /* canvas 조건이 성립하지 않는 경우를 처리한다 */
    const anchors = new Map(Array.from(canvas.querySelectorAll<HTMLElement>('[id]'), (element) => [element.id, element])) /* anchors 항목을 키별로 관리한다 */
    const scrollport = links.some(({ kind }) => kind === 'backup') ? canvas.querySelector('.flow-vpc-scroll') : null /* scrollport 조건을 만족하는 항목을 찾는다 */
    let lastGeometry: string | undefined /* let을 TopologyConnections 처리에 사용한다 */
    let scheduledMeasure: number | undefined /* let을 TopologyConnections 처리에 사용한다 */

    const measure = () => { /* 구성도 연결선에서 사용할 measure 함수를 정의한다 */
      const canvasBounds = canvas.getBoundingClientRect() /* getBoundingClientRect 호출 결과를 canvasBounds 값으로 사용한다 */
      const boxes = new Map<Element, NodeBounds>() /* boxes 항목을 키별로 관리한다 */
      const boundsFor = (element: Element): NodeBounds => { /* 구성도 연결선에서 사용할 boundsFor 함수를 정의한다 */
        const existing = boxes.get(element) /* get 호출 결과를 existing 값으로 사용한다 */
        if (existing) return existing /* existing 조건에 해당하면 여기서 결과를 반환한다 */
        const rect = element.getBoundingClientRect() /* getBoundingClientRect 호출 결과를 rect 값으로 사용한다 */
        const left = Math.round(rect.left - canvasBounds.left) /* round 호출 결과를 왼쪽 값으로 사용한다 */
        const top = Math.round(rect.top - canvasBounds.top) /* round 호출 결과를 위쪽 값으로 사용한다 */
        const width = Math.round(rect.width) /* round 호출 결과를 너비 값으로 사용한다 */
        const height = Math.round(rect.height) /* round 호출 결과를 높이 값으로 사용한다 */
        const box = { left, right: left + width, top, bottom: top + height, x: left + width / 2, y: top + height / 2 } /* 구성도 연결선의 box을 정한다 */
        boxes.set(element, box) /* boxes을 저장한다 */
        return box /* box을 호출부에 반환한다 */
      } /* boundsFor의 처리 범위를 닫는다 */
      const next = links.flatMap((link) => { /* 다음 값을 결정할 조건을 비교한다 */
        const source = anchors.get(link.from) /* get 호출 결과를 원본 값으로 사용한다 */
        const target = anchors.get(link.to) /* get 호출 결과를 대상 값으로 사용한다 */
        if (!source || !target) return [] /* 원본 조건에 해당하면 여기서 결과를 반환한다 */
        const from = boundsFor(source) /* boundsFor 호출 결과를 from 값으로 사용한다 */
        const to = boundsFor(target) /* boundsFor 호출 결과를 to 값으로 사용한다 */
        const area = link.zone ? anchors.get('topology-az:' + link.zone)?.closest('.flow-zone') : undefined /* topology-az: 항목을 읽어 영역 값으로 사용한다 */
        let pathData = directPath(from, to) /* directPath 호출 결과를 경로 데이터 값으로 사용한다 */
        let endpoint: { x: number; y: number } | undefined /* let을 measure 처리에 사용한다 */

        if (link.kind === 'alb' || link.kind === 'shared-nat') { /* link.kind 값이 비교 기준과 일치하는지 확인한다 */
          const zone = target.closest('.flow-zone') /* closest 호출 결과를 영역 값으로 사용한다 */
          if (!zone) return [] /* 영역 조건에 해당하면 여기서 결과를 반환한다 */
          const zoneBox = boundsFor(zone) /* boundsFor 호출 결과를 zoneBox 값으로 사용한다 */
          const isNat = link.kind === 'shared-nat' /* isNat 값을 결정할 조건을 비교한다 */
          // Both sources leave through their bottom edge, using separate tracks in the gap above the zones.
          const track = zoneBox.top - (isNat ? 9 : 21) /* 조건에 맞춰 track을 선택한다 */
          const rail = isNat ? zoneBox.right + 4 : zoneBox.left - 4 /* 조건에 맞춰 rail을 선택한다 */
          endpoint = { x: isNat ? to.right : to.left, y: to.y } /* 조건에 맞춰 엔드포인트를 선택한다 */
          pathData = ['M', from.x, from.bottom, 'V', track, 'H', rail, 'V', endpoint.y, 'H', endpoint.x].join(' ') /* 구성도 연결선의 경로 데이터를 정한다 */
        } else if (link.kind === 'backup') { /* link.kind 값이 비교 기준과 일치하는지 확인한다 */
          const viewport = scrollport?.getBoundingClientRect() /* 구성도 연결선의 viewport을 정한다 */
          const sourceX = from.x + canvasBounds.left /* 구성도 연결선의 sourceX을 정한다 */
          if (viewport && (sourceX < viewport.left || sourceX > viewport.right)) return [] /* viewport 조건에 해당하면 여기서 결과를 반환한다 */
          const track = to.top - 8 /* 구성도 연결선의 track을 정한다 */
          pathData = ['M', from.x, from.bottom, 'V', track, 'H', to.x, 'V', to.top].join(' ') /* 구성도 연결선의 경로 데이터를 정한다 */
        } else if (link.kind === 'nat' && area) { /* link.kind 값이 비교 기준과 일치하는지 확인한다 */
          pathData = pathViaSideRail(from, to, boundsFor(area).right + 5, 'right') /* pathViaSideRail 호출 결과를 경로 데이터 값으로 사용한다 */
        } else if (link.crossZone) { /* link.crossZone 조건에 따라 구성도 연결선 처리를 나눈다 */
          const sourceArea = source.closest('.flow-zone') /* closest 호출 결과를 원본 영역 값으로 사용한다 */
          const targetArea = target.closest('.flow-zone') /* closest 호출 결과를 대상 영역 값으로 사용한다 */
          if (sourceArea && targetArea) { /* 원본 영역 조건에 따라 구성도 연결선 처리를 나눈다 */
            const sourceBox = boundsFor(sourceArea) /* boundsFor 호출 결과를 sourceBox 값으로 사용한다 */
            const targetBox = boundsFor(targetArea) /* boundsFor 호출 결과를 targetBox 값으로 사용한다 */
            if (sourceBox.left === targetBox.left) { /* sourceBox.left 값이 비교 기준과 일치하는지 확인한다 */
              pathData = pathViaSideRail(from, to, sourceBox.left - 5, 'left') /* pathViaSideRail 호출 결과를 경로 데이터 값으로 사용한다 */
            } else { /* 구성도 연결선에서 앞 조건에 해당하지 않는 경우를 처리한다 */
              const rightward = sourceBox.x < targetBox.x /* rightward 값을 결정할 조건을 비교한다 */
              const rail = rightward ? (sourceBox.right + targetBox.left) / 2 : (targetBox.right + sourceBox.left) / 2 /* 조건에 맞춰 rail을 선택한다 */
              const sourceSubnet = source.closest('.flow-subnet') /* closest 호출 결과를 원본 서브넷 값으로 사용한다 */
              const belowSubnet = sourceSubnet ? boundsFor(sourceSubnet).bottom + 4 : from.bottom + 4 /* 조건에 맞춰 belowSubnet을 선택한다 */
              pathData = ['M', from.x, from.bottom, 'V', belowSubnet, 'H', rail, 'V', to.y, 'H', rightward ? to.left : to.right].join(' ') /* 조건에 맞춰 경로 데이터를 선택한다 */
            } /* measure의 처리 범위를 닫는다 */
          } /* measure의 처리 범위를 닫는다 */
        } /* measure의 처리 범위를 닫는다 */
        return [{ link, pathData, endpoint }] /* 구성도 연결선 처리 결과를 호출부에 반환한다 */
      }) /* measure의 처리 범위를 닫는다 */
      const signature = next.map(({ link, pathData }) => [link.kind, link.from, link.to, pathData].join('|')).join(';') /* 각 항목을 변환해 서명을 만든다 */
      if (signature === lastGeometry) return /* 서명 값이 비교 기준과 일치하는지 확인한다 */
      lastGeometry = signature /* 구성도 연결선의 lastGeometry를 정한다 */
      setSegments(next) /* Segments을 새 상태로 갱신한다 */
    } /* measure의 처리 범위를 닫는다 */

    measure() /* 구성도 연결선에서 measure를 호출한다 */
    const scheduleMeasure = () => { /* 구성도 연결선에서 사용할 scheduleMeasure 함수를 정의한다 */
      if (scheduledMeasure !== undefined) return /* scheduledMeasure 값이 있는지 확인한다 */
      scheduledMeasure = requestAnimationFrame(() => { /* scheduledMeasure 값을 결정할 조건을 비교한다 */
        scheduledMeasure = undefined /* scheduledMeasure 값이 아직 없음을 나타낸다 */
        measure() /* 구성도 연결선에서 measure를 호출한다 */
      }) /* scheduleMeasure의 처리 범위를 닫는다 */
    } /* scheduleMeasure의 처리 범위를 닫는다 */
    const observer = new ResizeObserver(scheduleMeasure) /* 구성도 연결선의 observer을 정한다 */
    observer.observe(canvas) /* 구성도 연결선에서 observe를 호출한다 */
    canvas.querySelectorAll('.flow-zone').forEach((area) => observer.observe(area)) /* 구성도 연결선에서 querySelectorAll을 호출한다 */
    for (const { from, to } of links) { /* 구성도 연결선에서 { from, to }를 하나씩 처리한다 */
      const source = anchors.get(from) /* get 호출 결과를 원본 값으로 사용한다 */
      const target = anchors.get(to) /* get 호출 결과를 대상 값으로 사용한다 */
      if (source) observer.observe(source) /* 원본 조건에 따라 구성도 연결선 처리를 나눈다 */
      if (target) observer.observe(target) /* 대상 조건에 따라 구성도 연결선 처리를 나눈다 */
    } /* TopologyConnections의 처리 범위를 닫는다 */
    if (scrollport) { /* scrollport 조건에 따라 구성도 연결선 처리를 나눈다 */
      observer.observe(scrollport) /* 구성도 연결선에서 observe를 호출한다 */
      scrollport.addEventListener('scroll', scheduleMeasure, { passive: true }) /* 구성도 연결선에서 처리할 브라우저 이벤트를 등록한다 */
    } /* TopologyConnections의 처리 범위를 닫는다 */
    return () => { /* 구성도 연결선 의존 값이 바뀌거나 화면을 떠날 때 정리한다 */
      observer.disconnect() /* 구성도 연결선에서 disconnect을 호출한다 */
      scrollport?.removeEventListener('scroll', scheduleMeasure) /* 더 이상 필요 없는 구성도 연결선 이벤트 연결을 해제한다 */
      if (scheduledMeasure !== undefined) cancelAnimationFrame(scheduledMeasure) /* scheduledMeasure 값이 있는지 확인한다 */
    } /* TopologyConnections의 처리 범위를 닫는다 */
  }, [links]) /* 구성도 연결선에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  const groups = new Map<string, typeof segments>() /* 그룹 목록 항목을 키별로 관리한다 */
  for (const segment of segments) { /* 구성도 연결선에서 segment을 하나씩 처리한다 */
    const key = segment.link.kind + '/' + segment.link.from /* 구성도 연결선의 키를 정한다 */
    const group = groups.get(key) /* get 호출 결과를 그룹 값으로 사용한다 */
    if (group) group.push(segment) /* 그룹 조건에 따라 구성도 연결선 처리를 나눈다 */
    else groups.set(key, [segment]) /* 앞의 조건이 맞지 않을 때 적용할 값을 선택한다 */
  } /* TopologyConnections의 처리 범위를 닫는다 */
  return <svg ref={layer} className="flow-map-lines" data-alb-selected={selectedAlb ? true : undefined} width="100%" height="100%" aria-hidden="true">{/* 구성도 연결선의 장식 요소를 화면 읽기 순서에서 뺀다 */}
    {[...groups].map(([key, group]) => <g key={key} data-kind={group[0].link.kind} data-selected={group[0].link.from === selectedAlb || undefined}>{/* 구성도 연결선 값과 기대값을 비교한다 */}
      {group.map(({ link, pathData, endpoint }) => <g key={link.to}>{/* 그룹을 순서대로 화면에 표시한다 */}
        <path d={pathData} data-kind={link.kind} data-from={link.from} data-to={link.to} />{/* 구성도 연결선 경로를 배치한다 */}
        {endpoint && <circle cx={endpoint.x} cy={endpoint.y} r={2.5} />}{/* 표시 조건에 맞는 구성도 연결선 내용만 렌더링한다 */}
      </g>)}{/* 구성도 연결선 도형 그룹을 닫는다 */}
    </g>)}{/* 구성도 연결선 도형 그룹을 닫는다 */}
  </svg> /* 구성도 연결선 벡터 그림을 닫는다 */
} /* TopologyConnections의 처리 범위를 닫는다 */
