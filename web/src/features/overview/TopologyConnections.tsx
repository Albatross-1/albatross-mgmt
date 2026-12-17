import { useLayoutEffect, useRef, useState } from 'react'

type LinkKind = 'alb' | 'backup' | 'database' | 'nat' | 'shared-nat'
export type ArchitectureLink = {
  from: string
  to: string
  kind: LinkKind
  zone?: string
  crossZone?: boolean
}
type NodeBounds = { left: number; right: number; top: number; bottom: number; x: number; y: number }

function directPath(from: NodeBounds, to: NodeBounds) {
  if (Math.abs(to.y - from.y) < 20) {
    const rightward = from.x < to.x
    return ['M', rightward ? from.right : from.left, from.y, 'L', rightward ? to.left : to.right, to.y].join(' ')
  }
  const down = from.y < to.y
  const start = down ? from.bottom : from.top
  const end = down ? to.top : to.bottom
  const middle = (start + end) / 2
  return ['M', from.x, start, 'C', from.x, middle, to.x, middle, to.x, end].join(' ')
}

function pathViaSideRail(from: NodeBounds, to: NodeBounds, x: number, side: 'left' | 'right') {
  return ['M', from[side], from.y, 'H', x, 'V', to.y, 'H', to[side]].join(' ')
}

export function TopologyConnections({ links, selectedAlb }: { links: ArchitectureLink[]; selectedAlb?: string }) {
  const layer = useRef<SVGSVGElement>(null)
  const [segments, setSegments] = useState<{ link: ArchitectureLink; pathData: string; endpoint?: { x: number; y: number } }[]>([])

  useLayoutEffect(() => {
    const canvas = layer.current?.parentElement
    if (!canvas) return
    const anchors = new Map(Array.from(canvas.querySelectorAll<HTMLElement>('[id]'), (element) => [element.id, element]))
    const scrollport = links.some(({ kind }) => kind === 'backup') ? canvas.querySelector('.flow-vpc-scroll') : null
    let lastGeometry: string | undefined
    let scheduledMeasure: number | undefined

    const measure = () => {
      const canvasBounds = canvas.getBoundingClientRect()
      const boxes = new Map<Element, NodeBounds>()
      const boundsFor = (element: Element): NodeBounds => {
        const existing = boxes.get(element)
        if (existing) return existing
        const rect = element.getBoundingClientRect()
        const left = Math.round(rect.left - canvasBounds.left)
        const top = Math.round(rect.top - canvasBounds.top)
        const width = Math.round(rect.width)
        const height = Math.round(rect.height)
        const box = { left, right: left + width, top, bottom: top + height, x: left + width / 2, y: top + height / 2 }
        boxes.set(element, box)
        return box
      }
      const next = links.flatMap((link) => {
        const source = anchors.get(link.from)
        const target = anchors.get(link.to)
        if (!source || !target) return []
        const from = boundsFor(source)
        const to = boundsFor(target)
        const area = link.zone ? anchors.get('topology-az:' + link.zone)?.closest('.flow-zone') : undefined
        let pathData = directPath(from, to)
        let endpoint: { x: number; y: number } | undefined

        if (link.kind === 'alb' || link.kind === 'shared-nat') {
          const zone = target.closest('.flow-zone')
          if (!zone) return []
          const zoneBox = boundsFor(zone)
          const isNat = link.kind === 'shared-nat'
          // Both sources leave through their bottom edge, using separate tracks in the gap above the zones.
          const track = zoneBox.top - (isNat ? 9 : 21)
          const rail = isNat ? zoneBox.right + 4 : zoneBox.left - 4
          endpoint = { x: isNat ? to.right : to.left, y: to.y }
          pathData = ['M', from.x, from.bottom, 'V', track, 'H', rail, 'V', endpoint.y, 'H', endpoint.x].join(' ')
        } else if (link.kind === 'backup') {
          const viewport = scrollport?.getBoundingClientRect()
          const sourceX = from.x + canvasBounds.left
          if (viewport && (sourceX < viewport.left || sourceX > viewport.right)) return []
          const track = to.top - 8
          pathData = ['M', from.x, from.bottom, 'V', track, 'H', to.x, 'V', to.top].join(' ')
        } else if (link.kind === 'nat' && area) {
          pathData = pathViaSideRail(from, to, boundsFor(area).right + 5, 'right')
        } else if (link.crossZone) {
          const sourceArea = source.closest('.flow-zone')
          const targetArea = target.closest('.flow-zone')
          if (sourceArea && targetArea) {
            const sourceBox = boundsFor(sourceArea)
            const targetBox = boundsFor(targetArea)
            if (sourceBox.left === targetBox.left) {
              pathData = pathViaSideRail(from, to, sourceBox.left - 5, 'left')
            } else {
              const rightward = sourceBox.x < targetBox.x
              const rail = rightward ? (sourceBox.right + targetBox.left) / 2 : (targetBox.right + sourceBox.left) / 2
              const sourceSubnet = source.closest('.flow-subnet')
              const belowSubnet = sourceSubnet ? boundsFor(sourceSubnet).bottom + 4 : from.bottom + 4
              pathData = ['M', from.x, from.bottom, 'V', belowSubnet, 'H', rail, 'V', to.y, 'H', rightward ? to.left : to.right].join(' ')
            }
          }
        }
        return [{ link, pathData, endpoint }]
      })
      const signature = next.map(({ link, pathData }) => [link.kind, link.from, link.to, pathData].join('|')).join(';')
      if (signature === lastGeometry) return
      lastGeometry = signature
      setSegments(next)
    }

    measure()
    const scheduleMeasure = () => {
      if (scheduledMeasure !== undefined) return
      scheduledMeasure = requestAnimationFrame(() => {
        scheduledMeasure = undefined
        measure()
      })
    }
    const observer = new ResizeObserver(scheduleMeasure)
    observer.observe(canvas)
    canvas.querySelectorAll('.flow-zone').forEach((area) => observer.observe(area))
    for (const { from, to } of links) {
      const source = anchors.get(from)
      const target = anchors.get(to)
      if (source) observer.observe(source)
      if (target) observer.observe(target)
    }
    if (scrollport) {
      observer.observe(scrollport)
      scrollport.addEventListener('scroll', scheduleMeasure, { passive: true })
    }
    return () => {
      observer.disconnect()
      scrollport?.removeEventListener('scroll', scheduleMeasure)
      if (scheduledMeasure !== undefined) cancelAnimationFrame(scheduledMeasure)
    }
  }, [links])

  const groups = new Map<string, typeof segments>()
  for (const segment of segments) {
    const key = segment.link.kind + '/' + segment.link.from
    const group = groups.get(key)
    if (group) group.push(segment)
    else groups.set(key, [segment])
  }
  return <svg ref={layer} className="flow-map-lines" data-alb-selected={selectedAlb ? true : undefined} width="100%" height="100%" aria-hidden="true">
    {[...groups].map(([key, group]) => <g key={key} data-kind={group[0].link.kind} data-selected={group[0].link.from === selectedAlb || undefined}>
      {group.map(({ link, pathData, endpoint }) => <g key={link.to}>
        <path d={pathData} data-kind={link.kind} data-from={link.from} data-to={link.to} />
        {endpoint && <circle cx={endpoint.x} cy={endpoint.y} r={2.5} />}
      </g>)}
    </g>)}
  </svg>
}
