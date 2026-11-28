import { Activity, ArrowRight, ArrowUpRight, ChevronRight, CircleMinus, Cloud, Coins, TriangleAlert } from 'lucide-react'
import { useEffect, useState } from 'react'
import { fetchPublicHealth, fetchPublicPrices, healthServices, priceOffers } from './awsPublicData'
import type { HealthService, PriceOffer, PublicHealthEvent, PublicPrices } from './awsPublicData'
import { HomeAwsOverview, HomeLoading } from './HomeAwsSummary'
import silkPoster from './login-preview/blue-silk.webp'
import type { ManagedStack } from './stackScope'
import { formatDateTime } from './time'
import './managementHome.css'

type SourceResult<T> = { data: T } | { error: true }
type SourceResults<Key extends string, Data> = Partial<Record<Key, SourceResult<Data>>>

const dollars = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', minimumFractionDigits: 2, maximumFractionDigits: 6 })
const publishedDate = new Intl.DateTimeFormat('ko-KR', { dateStyle: 'medium', timeZone: 'Asia/Seoul' })
const priceRows = [
  { id: 'alb', offer: 'AWSELB', label: 'ALB 기본 단가', unit: '/ 시간' },
  { id: 'lcu', offer: 'AWSELB', label: 'ALB 용량 단가', unit: '/ LCU·시간' },
  { id: 's3', offer: 'AmazonS3', label: 'S3 Standard 저장', detail: '월 첫 50 TB', unit: '/ GB·월' },
] as const

function usePublicSources() {
  const [health, setHealth] = useState<SourceResults<HealthService, PublicHealthEvent[]>>({})
  const [prices, setPrices] = useState<SourceResults<PriceOffer, PublicPrices>>({})

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    function load<T>(source: Promise<T>, setResult: (result: SourceResult<T>) => void) {
      void source.then((data) => {
        if (!signal.aborted) setResult({ data })
      }, () => {
        if (!signal.aborted) setResult({ error: true })
      })
    }
    for (const { id } of healthServices) {
      load(fetchPublicHealth(id, signal), (result) => setHealth((previous) => ({ ...previous, [id]: result })))
    }
    for (const offer of priceOffers) {
      load(fetchPublicPrices(offer, signal), (result) => setPrices((previous) => ({ ...previous, [offer]: result })))
    }
    return () => controller.abort()
  }, [])

  return { health, prices }
}

export function ManagementHome({ stacks, directoryLoading, directoryError, onSelectStack }: {
  stacks: ManagedStack[]; directoryLoading: boolean; directoryError?: string; onSelectStack: (id: string) => void
}) {
  const { health, prices } = usePublicSources()

  return <div className="page management-home">
    <section className="home-lead" aria-labelledby="home-title">
      <img src={silkPoster} alt="" className="home-silk" width="940" height="600" />
      <div className="home-intro">
        <h1 id="home-title" tabIndex={-1}>Albatross 홈</h1>
        <p>내 AWS 리소스와 이번 달 무료 한도 사용량을 확인하세요.</p>
        <a className="btn btn-solid ops-button home-primary" href="#overview">운영 현황 열기 <ArrowRight size={16} aria-hidden="true" /></a>
      </div>
      <section className="home-environments" aria-labelledby="home-environments">
        <h2 id="home-environments">관리 환경</h2>
        {directoryLoading ? <HomeLoading label="관리 환경 조회 중" />
          : directoryError ? <p className="subtle">관리 환경을 불러오지 못했습니다.</p>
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
      </section>
    </section>

    <HomeAwsOverview />

    <div className="home-public">
      <section className="card panel home-public-card" aria-labelledby="home-health">
        <header className="home-public-heading">
          <div>
            <h2 id="home-health"><Activity size={19} aria-hidden="true" /> AWS 공개 공지</h2>
            <p>서울 리전 · AWS 서비스 상태</p>
          </div>
          <a href="https://health.aws.amazon.com/health/status" target="_blank" rel="noreferrer">AWS Health <ArrowUpRight size={14} aria-hidden="true" /></a>
        </header>
        <ul className="home-feed">
          {healthServices.map(({ id, name }) => {
            const result = health[id]
            const event = result && 'data' in result ? result.data[0] : undefined
            return <li key={id}>
              <div className="home-feed-row">
                <strong>{name}</strong>
                {!result ? <HomeLoading label={`${name} 공개 공지 조회 중`} />
                  : 'error' in result ? <span className="home-health-icon" title="공개 공지를 불러오지 못했습니다">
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

      <section className="card panel home-public-card" aria-labelledby="home-prices">
        <header className="home-public-heading">
          <div>
            <h2 id="home-prices"><Coins size={19} aria-hidden="true" /> AWS 공개 요금</h2>
            <p>서울 리전 · 온디맨드 정가 · USD</p>
          </div>
          <a href="https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/using-the-aws-price-list-bulk-api-fetching-price-list-files-manually.html"
            target="_blank" rel="noreferrer">AWS Price List <ArrowUpRight size={14} aria-hidden="true" /></a>
        </header>
        <ul className="home-feed">
          {priceRows.map((row) => {
            const result = prices[row.offer]
            const data = result && 'data' in result ? result.data : undefined
            const price = data?.rates[row.id]
            return <li className="home-feed-row" key={row.id}>
              <span><strong>{row.label}</strong>{'detail' in row && <small>{row.detail}</small>}</span>
              {!result ? <HomeLoading label={`${row.label} 조회 중`} />
                : !data || price === undefined ? <span className="home-health-icon" title="단가를 확인하지 못했습니다">
                  <TriangleAlert size={17} aria-hidden="true" /><span className="visually-hidden">단가 미확인</span></span>
                  : <span className="home-price" title={`요금표 게시 ${publishedDate.format(Date.parse(data.publishedAt))}`}>
                    <strong className="mono">{dollars.format(price)}</strong> <small>{row.unit}</small></span>}
            </li>
          })}
        </ul>
        <p className="home-public-note">공개 단가입니다. 실제 청구액은 사용량과 계정 조건에 따라 달라집니다.
          <span className="home-cost-note">청구액 조회는 기본 결제 보기 기준 $0.01/요청 · <a
            href="https://aws.amazon.com/aws-cost-management/aws-cost-explorer/pricing/" target="_blank" rel="noreferrer">Cost Explorer API 요금</a></span>
        </p>
      </section>
    </div>
  </div>
}
