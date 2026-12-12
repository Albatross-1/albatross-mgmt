import { ArrowUpRight, Coins, TriangleAlert } from 'lucide-react'
import { useEffect, useState } from 'react'
import { fetchPublicPrices, priceOffers } from './awsPublicData'
import type { PriceOffer, PublicPrices } from './awsPublicData'
import { HomeLoading } from './HomeAwsSummary'
import '../../managementHome.css'

const dollars = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 6 })
const publishedDate = new Intl.DateTimeFormat('ko-KR', { dateStyle: 'medium', timeZone: 'Asia/Seoul' })
const rows = [
  { id: 'alb', offer: 'AWSELB', label: 'ALB 기본 단가', unit: '/ 시간' },
  { id: 'lcu', offer: 'AWSELB', label: 'ALB 용량 단가', unit: '/ LCU·시간' },
  { id: 's3', offer: 'AmazonS3', label: 'S3 Standard 저장', detail: '월 첫 50 TB', unit: '/ GB·월' },
  { id: 'ipv4', offer: 'AmazonVPC', label: '퍼블릭 IPv4', detail: '사용 중인 주소', unit: '/ 주소·시간' },
] as const

export function AwsPricingPanel() {
  const [prices, setPrices] = useState<Partial<Record<PriceOffer, PublicPrices | null>>>({})

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    for (const offer of priceOffers) {
      const update = (result: PublicPrices | null) => {
        if (!signal.aborted) setPrices((previous) => ({ ...previous, [offer]: result }))
      }
      void fetchPublicPrices(offer, signal).then(update, () => update(null))
    }
    return () => controller.abort()
  }, [])

  return <section className="card panel home-public-card" aria-labelledby="home-prices">
    <header className="home-public-heading">
      <div>
        <h2 id="home-prices"><Coins size={19} aria-hidden="true" /> AWS 요금표</h2>
        <p>서울 리전 · 온디맨드 정가 · USD</p>
      </div>
      <div className="home-usage-action">
        <a href="https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/using-the-aws-price-list-bulk-api-fetching-price-list-files-manually.html"
          target="_blank" rel="noreferrer">AWS 공개 요금 원본 <ArrowUpRight size={14} aria-hidden="true" /></a>
        <small>요금표 조회 무료</small>
      </div>
    </header>
    <ul className="home-feed">
      {rows.map((row) => {
        const data = prices[row.offer]
        const price = data?.rates[row.id]
        return <li className="home-feed-row" key={row.id}>
          <span><strong>{row.label}</strong>{'detail' in row && <small>{row.detail}</small>}</span>
          {data === undefined ? <HomeLoading label={`${row.label} 조회 중`} />
            : !data || price === undefined ? <span className="home-health-icon" title="단가를 불러오지 못했습니다">
              <TriangleAlert size={17} aria-hidden="true" /><span className="visually-hidden">단가 조회 실패</span></span>
              : <span className="home-price" title={`요금표 게시 ${publishedDate.format(Date.parse(data.publishedAt))}`}>
                <strong className="mono">{dollars.format(price)}</strong> <small>{row.unit}</small></span>}
        </li>
      })}
    </ul>
    <footer className="home-public-note home-billing-note">
      <div>
        <strong>실제 청구액</strong>
        <small>크레딧이 반영된 청구서는 AWS 콘솔에서 무료로 확인할 수 있습니다.</small>
        <small><a href="https://aws.amazon.com/aws-cost-management/aws-cost-explorer/pricing/" target="_blank" rel="noreferrer">Cost Explorer API</a>
          {' · 기본 결제 보기 요청당 $0.01'}</small>
      </div>
      <a className="btn btn-outline ops-button" href="https://console.aws.amazon.com/billing/home#/bills" target="_blank" rel="noreferrer">
        AWS 청구서 열기 <ArrowUpRight size={14} aria-hidden="true" />
      </a>
    </footer>
  </section>
}
