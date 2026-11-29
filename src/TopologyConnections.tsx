import { useLayoutEffect, useRef, useState } from 'react'

type LinkKind = 'alb' | 'backup' | 'database' | 'nat' | 'shared-nat'
export type ArchitectureLink = {
  from: string
  to: string
  kind: LinkKind
  zone?: string
  crossZone?: boolean
}
type Box = { left: number; right: number; top: number; bottom: number; x: number; y: number }

function direct(from: Box, to: Box) {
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

function viaRail(from: Box, to: Box, x: number, side: 'left' | 'right') {
  return ['M', from[side], from.y, 'H', x, 'V', to.y, 'H', to[side]].join(' ')
}

export function TopologyConnections({ links, selectedAlb }: { links: ArchitectureLink[]; selectedAlb?: string }) {
  const layer = useRef<SVGSVGElement>(null)
  const [segments, setSegments] = useState<{ link: ArchitectureLink; d: string; endpoint?: { x: number; y: number } }[]>([])

  useLayoutEffect(() => {
    const canvas = layer.current?.parentElement
    if (!canvas) return
    const anchors = new Map(Array.from(canvas.querySelectorAll<HTMLElement>('[id]'), (element) => [element.id, element]))
    let lastGeometry: string | undefined
    let scheduledMeasure: number | undefined

    const measure = () => {
      const canvasBounds = canvas.getBoundingClientRect()
      const boxes = new Map<Element, Box>()
      const boundsFor = (element: Element): Box => {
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
        let d = direct(from, to)
        let endpoint: { x: number; y: number } | undefined

        if (link.kind === 'alb' || link.kind === 'shared-nat') {
          const zone = target.closest('.flow-zone')
          const subnet = target.closest('.flow-subnet')
          if (!zone || !subnet) return []
          const zoneBox = boundsFor(zone)
          const subnetBox = boundsFor(subnet)
          const center = canvasBounds.width / 2
          const stacked = Math.abs(zoneBox.x - center) < 4
          const side = zoneBox.x < center - 4 ? 'left' : 'right'
          if (link.kind === 'shared-nat') {
            const track = zoneBox[side] + (side === 'left' ? -7 : 7)
            const top = from.top - 7
            d = ['M', from.x, from.top, 'V', top, 'H', track, 'V', to.y, 'H', subnetBox[side]].join(' ')
          } else if (stacked) {
            endpoint = { x: to.left, y: to.y }
            d = viaRail(from, to, zoneBox.left - 7, 'left')
          } else {
            const track = from.bottom + 8
            const inner = side === 'left' ? 'right' : 'left'
            endpoint = { x: to[inner], y: to.y }
            d = ['M', from.x, from.bottom, 'V', track, 'H', center, 'V', endpoint.y, 'H', endpoint.x].join(' ')
          }
        } else if (link.kind === 'backup') {
          const sourceZone = source.closest('.flow-zone')
          if (sourceZone) {
            const box = boundsFor(sourceZone)
            const track = to.top - 8
            const stacked = Math.abs(box.x - canvasBounds.width / 2) < 4
            d = stacked
              ? ['M', from.left, from.y, 'H', box.left - 11, 'V', track, 'H', to.x, 'V', to.top].join(' ')
              : ['M', from.x, from.bottom, 'V', track, 'H', to.x, 'V', to.top].join(' ')
          }
        } else if (link.kind === 'nat' && area) {
          d = viaRail(from, to, boundsFor(area).right + 5, 'right')
        } else if (link.crossZone) {
          const sourceArea = source.closest('.flow-zone')
          const targetArea = target.closest('.flow-zone')
          if (sourceArea && targetArea) {
            const sourceBox = boundsFor(sourceArea)
            const targetBox = boundsFor(targetArea)
            if (sourceBox.left === targetBox.left) {
              d = viaRail(from, to, sourceBox.left - 5, 'left')
            } else {
              const rail = (targetBox.right + sourceBox.left) / 2
              const sourceSubnet = source.closest('.flow-subnet')
              const belowSubnet = sourceSubnet ? boundsFor(sourceSubnet).bottom + 4 : from.bottom + 4
              d = ['M', from.x, from.bottom, 'V', belowSubnet, 'H', rail, 'V', to.y, 'H', to.right].join(' ')
            }
          }
        }
        return [{ link, d, endpoint }]
      })
      const signature = next.map(({ link, d }) => [link.kind, link.from, link.to, d].join('|')).join(';')
      if (signature === lastGeometry) return
      lastGeometry = signature
      setSegments(next)
    }

    measure()
    const observer = new ResizeObserver(() => {
      if (scheduledMeasure !== undefined) return
      scheduledMeasure = requestAnimationFrame(() => {
        scheduledMeasure = undefined
        measure()
      })
    })
    observer.observe(canvas)
    canvas.querySelectorAll('.flow-zone').forEach((area) => observer.observe(area))
    for (const { from, to } of links) {
      const source = anchors.get(from)
      const target = anchors.get(to)
      if (source) observer.observe(source)
      if (target) observer.observe(target)
    }
    return () => {
      observer.disconnect()
      if (scheduledMeasure !== undefined) cancelAnimationFrame(scheduledMeasure)
    }
  }, [links])

  return <svg ref={layer} className="flow-map-lines" data-alb-selected={selectedAlb ? true : undefined} width="100%" height="100%" aria-hidden="true">
    {segments.map(({ link, d, endpoint }) => <g key={link.from + '>' + link.to} data-kind={link.kind} data-selected={link.from === selectedAlb || undefined}>
      <path d={d} data-kind={link.kind} data-from={link.from} data-to={link.to} />
      {endpoint && <circle cx={endpoint.x} cy={endpoint.y} r={2.5} />}
    </g>)}
  </svg>
}
