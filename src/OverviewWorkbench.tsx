import { X } from 'lucide-react'
import { useEffect, useRef } from 'react'
import type { ReactNode } from 'react'
import type { ResourceSelection } from './ArchitectureMap'

export function OverviewWorkbench({ map, selection, children, onClose }: {
  map: ReactNode; selection?: ResourceSelection; children: ReactNode; onClose: () => void
}) {
  const detail = useRef<HTMLElement>(null)
  useEffect(() => {
    if (selection && window.matchMedia('(max-width: 870px)').matches) detail.current?.focus()
  }, [selection])
  return <div className="console-map-workbench" data-detail-open={Boolean(selection)}
    onKeyDown={(event) => { if (event.key === 'Escape' && selection) { event.stopPropagation(); onClose() } }}>
    <div className="console-map-column">{map}</div>
    <div className="console-map-detail" hidden={!selection}>
      <section className="card panel console-inspector" id="resource-inspector" tabIndex={-1} aria-label="서비스 상세" ref={detail}>
        <header className="panel-heading"><h2>서비스 상세</h2>
          <button className="console-close" type="button" aria-label="상세 닫기" onClick={onClose}><X size={19} aria-hidden="true" /></button>
        </header>
        {children}
      </section>
    </div>
  </div>
}
