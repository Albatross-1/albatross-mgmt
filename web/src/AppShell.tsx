import { Activity, FileText, House, Network, ShieldCheck } from 'lucide-react' /* 공통 화면에 쓸 아이콘을 선택한다 */
import { useEffect, useRef, useSyncExternalStore } from 'react' /* 공통 화면에 필요한 React 기능을 불러온다 */
import type { ReactNode } from 'react' /* react에서 타입 정보만 가져온다 */
import { ConsoleFooter } from './components/ConsoleFooter' /* 공통 화면에 필요한 ConsoleFooter 모듈을 불러온다 */

const pages = [ /* 공통 화면의 페이지 목록을 정한다 */
  { id: 'home', label: '홈', icon: House }, /* home를 공통 화면 처리에 사용한다 */
  { id: 'overview', label: '운영 현황', icon: Network }, /* ‘운영 현황’ 문구를 공통 화면에 포함한다 */
  { id: 'incidents', label: '장애 타임라인', icon: Activity }, /* ‘장애 타임라인’ 문구를 공통 화면에 포함한다 */
  { id: 'audit', label: 'CCE 점검', icon: ShieldCheck }, /* ‘점검’ 문구를 공통 화면에 포함한다 */
  { id: 'reports', label: '보고서', icon: FileText }, /* ‘보고서’ 문구를 공통 화면에 포함한다 */
] as const /* const을 공통 화면 처리에 사용한다 */

type Page = typeof pages[number]['id'] /* 공통 화면에서 사용할 Page 타입을 정의한다 */

function subscribeToHash(callback: () => void) { /* callback을 받아 공통 화면의 subscribeToHash 작업을 처리한다 */
  window.addEventListener('hashchange', callback) /* 공통 화면에서 처리할 브라우저 이벤트를 등록한다 */
  return () => window.removeEventListener('hashchange', callback) /* 더 이상 필요 없는 공통 화면 이벤트 연결을 해제한다 */
} /* subscribeToHash의 처리 범위를 닫는다 */

export function useRoute(defaultPage: 'overview' | 'home' = 'overview') { /* 공통 화면에서 경로를 관리한다 */
  const hash = useSyncExternalStore(subscribeToHash, () => window.location.hash) /* 공통 화면에서 해시를 관리할 훅을 호출한다 */
  const [heading, section, record] = hash.split('/') /* split 호출 결과를 heading 값으로 사용한다 */
  const page = pages.find(({ id }) => `#${id}` === heading && (id !== 'home' || defaultPage === 'home'))?.id ?? defaultPage /* 페이지 조건을 만족하는 항목을 찾는다 */
  const incidentReport = page === 'reports' && section === 'incident' /* 사고 보고서 값을 결정할 조건을 비교한다 */
  return { page, incidentReport, incidentId: page === 'incidents' ? section : incidentReport ? record : undefined } /* 공통 화면의 조건 충족 여부를 반환한다 */
} /* useRoute의 처리 범위를 닫는다 */

export function navigate(page: Page) { /* 페이지를 받아 공통 화면의 navigate 작업을 처리한다 */
  window.location.hash = page /* 공통 화면의 window.location.hash을 정한다 */
} /* navigate의 처리 범위를 닫는다 */

export function ReportSections({ incident = false }: { incident?: boolean }) { /* 공통 화면의 ReportSections을 화면에 구성한다 */
  return ( /* 공통 화면 처리 결과를 호출부에 반환한다 */
    <nav className="report-sections" aria-label="보고서 종류">{/* 공통 화면 탐색 메뉴를 배치한다 */}
      <a href="#reports" aria-current={incident ? undefined : 'page'}>현재 CCE 결과</a>{/* ‘현재 CCE 결과’ 링크를 표시한다 */}
      <a href="#reports/incident" aria-current={incident ? 'page' : undefined}>사고 보고서</a>{/* ‘사고 보고서’ 링크를 표시한다 */}
    </nav> /* 공통 화면 탐색 메뉴를 닫는다 */
  ) /* ReportSections의 인수 구성을 마친다 */
} /* ReportSections의 처리 범위를 닫는다 */

export function AppShell({ page, environment, children, account }: { page: Page; environment: 'dev' | 'prod'; children: ReactNode; account?: ReactNode }) { /* 공통 화면의 AppShell을 화면에 구성한다 */
  const main = useRef<HTMLElement>(null) /* 렌더링 사이에 main을 보관할 참조를 만든다 */
  const previousPage = useRef(page) /* 렌더링 사이에 이전 페이지를 보관할 참조를 만든다 */
  const dev = environment === 'dev' /* dev 값을 결정할 조건을 비교한다 */
  useEffect(() => { /* 공통 화면 상태와 외부 동작을 동기화한다 */
    if (previousPage.current === page) return /* previousPage.current 값이 비교 기준과 일치하는지 확인한다 */
    previousPage.current = page /* 공통 화면의 previousPage.current을 정한다 */
    window.scrollTo(0, 0) /* 공통 화면에서 scrollTo를 호출한다 */
    main.current?.querySelector<HTMLHeadingElement>('h1:not([hidden] h1)')?.focus({ preventScroll: true }) /* main을 AppShell 처리에 사용한다 */
  }, [page]) /* 공통 화면에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  return ( /* 공통 화면 처리 결과를 호출부에 반환한다 */
    <div className="shell">{/* 공통 화면 영역을 배치한다 */}
      <a className="skip-link" href="#main-content" onClick={(event) => { event.preventDefault(); main.current?.focus() }}>본문으로 이동</a>{/* ‘본문으로 이동’ 링크를 표시한다 */}
      <header className="sitebar">{/* 공통 화면 머리글을 배치한다 */}
        <div className="sitebar-inner">{/* 공통 화면 영역을 배치한다 */}
          <a className="brand" href={dev ? '#overview' : '#home'} aria-label={dev ? 'Albatross 운영 현황' : 'Albatross 홈'}>{/* 공통 화면 링크를 배치한다 */}
            <img src="/albatross.svg" alt="" width="32" height="32" />{/* 공통 화면 img을 배치한다 */}
            <strong>Albatross</strong>{/* 공통 화면 강조 문구를 배치한다 */}
          </a>{/* 공통 화면 링크를 닫는다 */}
          <nav aria-label="관리 메뉴" className="nav navigation">{/* 공통 화면 탐색 메뉴를 배치한다 */}
            {pages.filter(({ id }) => !dev || id !== 'home').map(({ id, label, icon: Icon }) => ( /* 공통 화면에서 사용할 콜백의 입력과 동작을 지정한다 */
              <a className="nav-link" key={id} href={`#${id}`} aria-current={id === page ? 'page' : undefined}>{/* 공통 화면 링크를 배치한다 */}
                <Icon size={18} aria-hidden="true" />{/* 공통 화면의 장식 요소를 화면 읽기 순서에서 뺀다 */}
                <span>{label}</span>{/* 라벨을 문구에 표시한다 */}
              </a> /* 공통 화면 링크를 닫는다 */
            ))}{/* AppShell의 처리 범위를 닫는다 */}
          </nav>{/* 공통 화면 탐색 메뉴를 닫는다 */}
          <div className="sitebar-actions">{/* 공통 화면 영역을 배치한다 */}
            <span className={`app-environment${dev ? ' is-demo' : ''}`}><span className="status-dot" />{dev ? '데모' : '운영'}</span>{/* dev를 문구에 표시한다 */}
            {account}{/* 계정을 화면에 표시한다 */}
          </div>{/* 공통 화면 영역을 닫는다 */}
        </div>{/* 공통 화면 영역을 닫는다 */}
      </header>{/* 공통 화면 머리글을 닫는다 */}
      <main id="main-content" className="workspace" ref={main} tabIndex={-1}>{children}</main>{/* 공통 화면 본문을 배치한다 */}
      <ConsoleFooter dev={dev} />{/* 공통 화면에서 ConsoleFooter을 렌더링한다 */}
    </div> /* 공통 화면 영역을 닫는다 */
  ) /* AppShell의 인수 구성을 마친다 */
} /* AppShell의 처리 범위를 닫는다 */
