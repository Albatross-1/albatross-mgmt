import { CircleDollarSign, FileText, Network, ShieldCheck } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'

const pages = [
  { id: 'overview', label: '운영 현황', icon: Network },
  { id: 'audit', label: 'CCE 점검', icon: ShieldCheck },
  { id: 'reports', label: '보고서', icon: FileText },
  { id: 'costs', label: 'AWS 비용', icon: CircleDollarSign },
] as const

type Page = typeof pages[number]['id']

function currentPage(): Page {
  return pages.find(({ id }) => `#${id}` === window.location.hash)?.id ?? 'overview'
}

export function usePage() {
  const [page, setPage] = useState(currentPage)
  useEffect(() => {
    const onHashChange = () => setPage(currentPage())
    window.addEventListener('hashchange', onHashChange)
    return () => window.removeEventListener('hashchange', onHashChange)
  }, [])
  return page
}

export function navigate(page: Page) {
  window.location.hash = page
}

export function AppShell({ page, environment, children }: { page: Page; environment: 'dev' | 'prod'; children: ReactNode }) {
  const main = useRef<HTMLElement>(null)
  const previousPage = useRef(page)
  const dev = environment === 'dev'
  useEffect(() => {
    if (previousPage.current === page) return
    previousPage.current = page
    window.scrollTo(0, 0)
    main.current?.querySelector<HTMLHeadingElement>('h1:not([hidden] h1)')?.focus({ preventScroll: true })
  }, [page])

  return (
    <div className="shell">
      <a className="skip-link" href="#main-content" onClick={(event) => { event.preventDefault(); main.current?.focus() }}>본문으로 이동</a>
      <aside className="sidebar">
        <div className="brand-row">
          <a className="brand" href="#overview" aria-label="Albatross 운영 현황">
            <img src="/albatross.svg" alt="" width="36" height="36" />
            <strong>Albatross</strong>
          </a>
          <span className={`badge tag ${dev ? 'demo-tag' : 'muted'}`}><span className="status-dot" />{dev ? '데모' : '운영'}</span>
        </div>
        <nav aria-label="관리 메뉴" className="nav navigation">
          {pages.map(({ id, label, icon: Icon }) => (
            <a className="nav-link" key={id} href={`#${id}`} aria-current={id === page ? 'page' : undefined}>
              <Icon size={18} aria-hidden="true" />
              <span>{label}</span>
            </a>
          ))}
        </nav>
      </aside>
      <main id="main-content" className="workspace" ref={main} tabIndex={-1}>{children}</main>
    </div>
  )
}
