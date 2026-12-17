import { Activity, ArrowRight, ArrowUpRight, ChevronRight, CircleMinus, Cloud, TriangleAlert } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { AwsPricingPanel } from './AwsPricingPanel'
import { fetchPublicHealth, healthServices } from './awsPublicData'
import type { HealthService, PublicHealthEvent } from './awsPublicData'
import { HomeAwsOverview, HomeLoading } from './HomeAwsSummary'
import { ManagementHostMetrics } from './ManagementHostMetrics'
import silkPoster from '../../login-preview/blue-silk.webp'
import type { ManagedStack } from '../stacks/stackScope'
import { LoadingRows } from '../../components/PanelLoading'
import { formatDateTime } from '../../utils/time'
import '../../managementHome.css'

function usePublicHealth() {
  const [health, setHealth] = useState<Partial<Record<HealthService, PublicHealthEvent[] | null>>>({})

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    for (const { id } of healthServices) {
      const update = (result: PublicHealthEvent[] | null) => {
        if (!signal.aborted) setHealth((previous) => ({ ...previous, [id]: result }))
      }
      void fetchPublicHealth(id, signal).then(update, () => update(null))
    }
    return () => controller.abort()
  }, [])

  return health
}

export function ManagementHome({ stacks, directoryLoading, directoryError, onSelectStack, awsNotice, awsAvailable, awsChecking, awsVersion }: {
  stacks: ManagedStack[]; directoryLoading: boolean; directoryError?: string; onSelectStack: (id: string) => void
  awsNotice: ReactNode; awsAvailable: boolean; awsChecking: boolean; awsVersion: number
}) {
  const health = usePublicHealth()

  return <div id="home" className="page management-home">
    <section className="home-lead" aria-labelledby="home-title">
      <img src={silkPoster} alt="" className="home-silk" width="940" height="600" />
      <div className="home-intro">
        <h1 id="home-title" tabIndex={-1}>Albatross 홈</h1>
        <p>내 AWS 리소스와 이번 달 무료 한도, 서울 리전 요금표를 확인하세요.</p>
        <div className="home-intro-actions">
          <a className="btn btn-solid ops-button home-primary" href="#overview">운영 현황 열기 <ArrowRight size={16} aria-hidden="true" /></a>
          <a className="btn btn-outline ops-button" href="#home-prices">AWS 요금 보기</a>
        </div>
      </div>
      <section className="home-environments" aria-labelledby="home-environments">
        <h2 id="home-environments">관리 환경</h2>
        <div className="home-environment-body">
        {directoryLoading && !stacks.length ? <LoadingRows label="관리 환경 조회 중" count={2} />
          : directoryError && !stacks.length ? <p className="subtle">관리 환경을 불러오지 못했습니다.</p>
            : !stacks.length ? <p className="subtle">등록된 환경이 없습니다.</p>
              : <ul>{stacks.map(({ stack_id, display_name, project, region }) => <li key={stack_id}>
                <a href={`?stack_id=${encodeURIComponent(stack_id)}#overview`} onClick={(event) => {
                  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
                  event.preventDefault()
                  onSelectStack(stack_id)
                }}>
                  <span className="home-resource-icon"><Cloud size={18} aria-hidden="true" /></span>
                  <span><strong>{display_name}</strong><small><span>{project}</span><code>{region}</code></small></span>
                  <ChevronRight size={16} aria-hidden="true" />
                </a>
              </li>)}</ul>}
        </div>
      </section>
    </section>

    <ManagementHostMetrics />
    {awsNotice}
    <HomeAwsOverview key={`${awsVersion}:${awsAvailable}`} enabled={awsAvailable} checking={awsChecking} />

    <div className="home-public">
      <AwsPricingPanel />
      <section className="card panel home-public-card" aria-labelledby="home-health">
        <header className="home-public-heading">
          <div>
            <h2 id="home-health"><Activity size={19} aria-hidden="true" /> AWS 공개 공지</h2>
            <p>서울 리전 · AWS 서비스 상태</p>
          </div>
          <a href="https://health.aws.amazon.com/health/status" target="_blank" rel="noreferrer">AWS Health <ArrowUpRight size={14} aria-hidden="true" /></a>
        </header>
        <ul className="home-feed home-feed-notices">
          {healthServices.map(({ id, name }) => {
            const result = health[id]
            const event = result?.[0]
            return <li key={id}>
              <div className="home-feed-row">
                <strong>{name}</strong>
                {result === undefined ? <HomeLoading label={`${name} 공개 공지 조회 중`} />
                  : result === null ? <span className="home-health-icon" title="공개 공지를 불러오지 못했습니다">
                    <TriangleAlert size={17} aria-hidden="true" /><span className="visually-hidden">조회 실패</span></span>
                    : event ? <time dateTime={event.at}>{formatDateTime(Date.parse(event.at))}</time>
                      : <span className="home-health-icon" title="최근 공개 공지 없음"><CircleMinus size={17} aria-hidden="true" />
                        <span className="visually-hidden">최근 공개 공지 없음</span></span>}
              </div>
              {event && <p>{event.title}</p>}
            </li>
          })}
        </ul>
        <p className="home-public-note">AWS가 공개한 서비스 공지입니다. 계정별 이벤트는 AWS Health에서 확인하세요.</p>
      </section>

    </div>
  </div>
}
