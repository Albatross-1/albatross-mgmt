import { Activity, CircleDollarSign, FileText, House, Network, ShieldCheck } from 'lucide-react'
import { useEffect, useRef, useSyncExternalStore } from 'react'
import type { ReactNode } from 'react'
import { ConsoleFooter } from './components/ConsoleFooter'

const pages = [
  { id: 'home', label: '홈', icon: House },
  { id: 'overview', label: '운영 현황', icon: Network },
  { id: 'incidents', label: '장애 타임라인', icon: Activity },
  { id: 'audit', label: 'CCE 점검', icon: ShieldCheck },
  { id: 'reports', label: '보고서', icon: FileText },
  { id: 'costs', label: 'AWS 비용', icon: CircleDollarSign },
] as const

type Page = typeof pages[number]['id']

function subscribeToHash(callback: () => void) {
  window.addEventListener('hashchange', callback)
  return () => window.removeEventListener('hashchange', callback)
}

export function useRoute(defaultPage: 'overview' | 'home' = 'overview') {
  const hash = useSyncExternalStore(subscribeToHash, () => window.location.hash)
  const [heading, section, record] = hash.split('/')
  const page = pages.find(({ id }) => `#${id}` === heading && (id !== 'home' || defaultPage === 'home'))?.id ?? defaultPage
  const incidentReport = page === 'reports' && section === 'incident'
  return { page, incidentReport, incidentId: page === 'incidents' ? section : incidentReport ? record : undefined }
}

export function navigate(page: Page) {
  window.location.hash = page
}

export function ReportSections({ incident = false }: { incident?: boolean }) {
  return (
    <nav className="report-sections" aria-label="보고서 종류">
      <a href="#reports" aria-current={incident ? undefined : 'page'}>현재 CCE 결과</a>
      <a href="#reports/incident" aria-current={incident ? 'page' : undefined}>사고 보고서</a>
    </nav>
  )
}

export function AppShell({ page, environment, children, account }: { page: Page; environment: 'dev' | 'prod'; children: ReactNode; account?: ReactNode }) {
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
      <header className="sitebar">
        <div className="sitebar-inner">
          <a className="brand" href={dev ? '#overview' : '#home'} aria-label={dev ? 'Albatross 운영 현황' : 'Albatross 홈'}>
            <img src="/albatross.svg" alt="" width="32" height="32" />
            <strong>Albatross</strong>
          </a>
          <nav aria-label="관리 메뉴" className={`nav navigation${dev ? '' : ' navigation-prod'}`}>
            {pages.filter(({ id }) => !dev || id !== 'home').map(({ id, label, icon: Icon }) => (
              <a className="nav-link" key={id} href={`#${id}`} aria-current={id === page ? 'page' : undefined}>
                <Icon size={18} aria-hidden="true" />
                <span>{label}</span>
              </a>
            ))}
          </nav>
          <div className="sitebar-actions">
            <span className={`app-environment${dev ? ' is-demo' : ''}`}><span className="status-dot" />{dev ? '데모' : '운영'}</span>
            {account}
          </div>
        </div>
      </header>
      <main id="main-content" className="workspace" ref={main} tabIndex={-1}>{children}</main>
      <ConsoleFooter dev={dev} />
    </div>
  )
}
