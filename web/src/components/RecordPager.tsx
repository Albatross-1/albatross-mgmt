import { ChevronLeft, ChevronRight } from 'lucide-react'
import './recordPager.css'

export function RecordPager({ label, page, pages, onPage }: {
  label: string; page: number; pages: number; onPage: (page: number) => void
}) {
  if (pages < 2) return null
  return <nav className="record-pager" aria-label={label}>
    <button type="button" className="btn btn-outline ops-button" aria-label={`${label} 이전 페이지`}
      disabled={page === 0} onClick={() => onPage(page - 1)}><ChevronLeft size={16} aria-hidden="true" /></button>
    <span role="status"><span className="visually-hidden">{label} 페이지 </span>{page + 1} / {pages}</span>
    <button type="button" className="btn btn-outline ops-button" aria-label={`${label} 다음 페이지`}
      disabled={page + 1 === pages} onClick={() => onPage(page + 1)}><ChevronRight size={16} aria-hidden="true" /></button>
  </nav>
}
