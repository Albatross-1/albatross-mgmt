import { useLayoutEffect, useRef, useState } from 'react'

type LinkKind = 'alb' | 'database' | 'nat'
export type ArchitectureLink = {
  from: string
  to: string
  kind: LinkKind
  rail?: 'left' | 'right'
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

export function TopologyConnections({ links }: { links: ArchitectureLink[] }) {
  const layer = useRef<SVGSVGElement>(null)
  const [segments, setSegments] = useState<{ link: ArchitectureLink; d: string }[]>([])

  useLayoutEffect(() => {
    const canvas = layer.current?.parentElement
    if (!canvas) return
    const anchors = new Map(Array.from(canvas.querySelectorAll<HTMLElement>('[id]'), (element) => [element.id, element]))
    const areas = [...canvas.querySelectorAll<HTMLElement>('.flow-zone')]
    let lastGeometry: string | undefined

    const measure = () => {
      const canvasBounds = canvas.getBoundingClientRect()
      const boundsFor = (element: Element): Box => {
        const rect = element.getBoundingClientRect()
        const left = Math.round(rect.left - canvasBounds.left)
        const top = Math.round(rect.top - canvasBounds.top)
        const width = Math.round(rect.width)
        const height = Math.round(rect.height)
        return { left, right: left + width, top, bottom: top + height, x: left + width / 2, y: top + height / 2 }
      }
      const next = links.flatMap((link) => {
        const source = anchors.get(link.from)
        const target = anchors.get(link.to)
        if (!source || !target) return []
        const from = boundsFor(source)
        const to = boundsFor(target)
        const area = link.zone ? anchors.get('topology-az:' + link.zone)?.closest('.flow-zone') : undefined
        let d = direct(from, to)

        if (link.to.startsWith('topology-igw:') && link.kind === 'nat') {
          const alb = canvas.querySelector('.flow-alb')
          const sourceArea = source.closest('.flow-zone')
          if (alb && sourceArea) {
            const albBox = boundsFor(alb)
            const areaBox = boundsFor(sourceArea)
            const side = sourceArea === areas[0] ? 'left' : 'right'
            const outward = side === 'left' ? -1 : 1
            const port = to.x + outward * 26
            const aboveAlb = (albBox.top + to.bottom) / 2
            const stacked = areas.length > 1 && boundsFor(areas[0]).left === boundsFor(areas[1]).left
            if (stacked) {
              const rail = areaBox[side] + outward * 5
              d = ['M', from[side], from.y, 'H', rail, 'V', aboveAlb, 'H', port, 'V', to.bottom].join(' ')
            } else {
              const rail = albBox[side] + outward * 16
              const belowAlb = albBox.bottom + 6
              const bend = (from.top + belowAlb) / 2
              d = ['M', from.x, from.top, 'C', from.x, bend, rail, bend, rail, belowAlb,
                'V', aboveAlb, 'H', port, 'V', to.bottom].join(' ')
            }
          }
        } else if (link.rail && area) {
          const bounds = boundsFor(area)
          const stackedTargets = from.bottom < to.top && [...area.querySelectorAll('.flow-node')].some((node) => {
            if (node === target) return false
            const other = boundsFor(node)
            return other.bottom <= to.top && other.top > from.bottom && to.x > other.left && to.x < other.right
          })
          if (link.kind === 'nat' || stackedTargets) {
            const rail = link.rail === 'left' ? bounds.left - 5 : bounds.right + 5
            d = viaRail(from, to, rail, link.rail)
          }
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
        return [{ link, d }]
      })
      const signature = next.map(({ link, d }) => [link.from, link.to, d].join('|')).join(';')
      if (signature === lastGeometry) return
      lastGeometry = signature
      setSegments(next)
    }

    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(canvas)
    areas.forEach((area) => observer.observe(area))
    for (const { from, to } of links) {
      const source = anchors.get(from)
      const target = anchors.get(to)
      if (source) observer.observe(source)
      if (target) observer.observe(target)
    }
    return () => observer.disconnect()
  }, [links])

  return <svg ref={layer} className="flow-map-lines" width="100%" height="100%" aria-hidden="true">
    <g>{segments.map(({ link, d }) => <path key={link.from + '>' + link.to} d={d}
      data-kind={link.kind} data-from={link.from} data-to={link.to} />)}</g>
  </svg>
}
