import { ArrowUpRight, Coins, TriangleAlert } from 'lucide-react' /* AWS 단가에 쓸 아이콘을 선택한다 */
import { useEffect, useState } from 'react' /* AWS 단가에 필요한 React 기능을 불러온다 */
import { fetchPublicPrices, priceOffers } from './awsPublicData' /* AWS 단가에 필요한 awsPublicData 모듈을 불러온다 */
import type { PriceOffer, PublicPrices } from './awsPublicData' /* awsPublicData에서 타입 정보만 가져온다 */
import { HomeLoading } from './HomeAwsSummary' /* AWS 단가에 필요한 HomeAwsSummary 모듈을 불러온다 */

const dollars = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 6 }) /* AWS 단가의 dollars을 정한다 */
const publishedDate = new Intl.DateTimeFormat('ko-KR', { dateStyle: 'medium', timeZone: 'Asia/Seoul' }) /* AWS 단가의 publishedDate를 정한다 */
const rows = [ /* AWS 단가의 조회한 행을 정한다 */
  { id: 'alb', offer: 'AWSELB', label: 'ALB 기본 단가', unit: '/ 시간' }, /* ‘기본 단가’ 문구를 AWS 단가에 포함한다 */
  { id: 'lcu', offer: 'AWSELB', label: 'ALB 용량 단가', unit: '/ LCU·시간' }, /* ‘용량 단가’ 문구를 AWS 단가에 포함한다 */
  { id: 's3', offer: 'AmazonS3', label: 'S3 Standard 저장', detail: '월 첫 50 TB', unit: '/ GB·월' }, /* ‘저장’ 문구를 AWS 단가에 포함한다 */
  { id: 'ipv4', offer: 'AmazonVPC', label: '퍼블릭 IPv4', detail: '사용 중인 주소', unit: '/ 주소·시간' }, /* ‘퍼블릭’ 문구를 AWS 단가에 포함한다 */
] as const /* const을 AWS 단가 처리에 사용한다 */

export function AwsPricingPanel() { /* AWS 단가의 AwsPricingPanel을 화면에 구성한다 */
  const [prices, setPrices] = useState<Partial<Record<PriceOffer, PublicPrices | null>>>({}) /* prices을 화면 상태로 두고 갱신 함수를 받는다 */

  useEffect(() => { /* AWS 단가 상태와 외부 동작을 동기화한다 */
    const controller = new AbortController() /* AWS 단가 요청을 취소할 제어 객체를 만든다 */
    const { signal } = controller /* AWS 단가의 신호를 정한다 */
    for (const offer of priceOffers) { /* AWS 단가에서 offer을 하나씩 처리한다 */
      const update = (result: PublicPrices | null) => { /* AWS 단가에서 사용할 갱신 함수를 정의한다 */
        if (!signal.aborted) setPrices((previous) => ({ ...previous, [offer]: result })) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } /* update의 처리 범위를 닫는다 */
      void fetchPublicPrices(offer, signal).then(update, () => update(null)) /* AWS 단가 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
    } /* AwsPricingPanel의 처리 범위를 닫는다 */
    return () => controller.abort() /* 이전 AWS 단가 요청을 중단한다 */
  }, []) /* AWS 단가에서 같은 작업을 매번 다시 만들지 않는다 */

  return <section className="card panel home-public-card" aria-labelledby="home-prices">{/* AWS 단가 구역을 배치한다 */}
    <header className="home-public-heading">{/* AWS 단가 머리글을 배치한다 */}
      <div>{/* AWS 단가 영역을 배치한다 */}
        <h2 id="home-prices" tabIndex={-1}><Coins size={19} aria-hidden="true" /> AWS 요금표</h2>{/* AWS 단가의 장식 요소를 화면 읽기 순서에서 뺀다 */}
        <p>서울 리전 · 온디맨드 정가 · USD</p>{/* ‘서울 리전 · 온디맨드 정가 · USD’ 문단을 표시한다 */}
      </div>{/* AWS 단가 영역을 닫는다 */}
      <div className="home-usage-action">{/* AWS 단가 영역을 배치한다 */}
        <a href="https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/using-the-aws-price-list-bulk-api-fetching-price-list-files-manually.html" /* AWS 단가 링크를 배치한다 */
          target="_blank" rel="noreferrer">AWS 공개 요금 원본 <ArrowUpRight size={14} aria-hidden="true" /></a>{/* AWS 단가의 대상을 정한다 */}
        <small>요금표 조회 무료</small>{/* ‘요금표 조회 무료’ 보조 설명을 표시한다 */}
      </div>{/* AWS 단가 영역을 닫는다 */}
    </header>{/* AWS 단가 머리글을 닫는다 */}
    <ul className="home-feed">{/* AWS 단가 목록을 배치한다 */}
      {rows.map((row) => { /* 조회한 행을 순서대로 화면에 표시한다 */
        const data = prices[row.offer] /* 지정한 위치에서 데이터를 읽는다 */
        const price = data?.rates[row.id] /* AWS 단가의 price를 정한다 */
        return <li className="home-feed-row" key={row.id}>{/* AWS 단가 목록 항목을 배치한다 */}
          <span><strong>{row.label}</strong>{'detail' in row && <small>{row.detail}</small>}</span>{/* row.label을 문구에 표시한다 */}
          {data === undefined ? <HomeLoading label={`${row.label} 조회 중`} /> /* 표시 조건에 맞는 AWS 단가 내용만 렌더링한다 */
            : !data || price === undefined ? <span className="home-health-icon" title="단가를 불러오지 못했습니다">{/* AWS 단가 조건이 거짓일 때 사용할 값을 정한다 */}
              <TriangleAlert size={17} aria-hidden="true" /><span className="visually-hidden">단가 조회 실패</span></span> /* ‘단가 조회 실패’ TriangleAlert을 표시한다 */
              : <span className="home-price" title={`요금표 게시 ${publishedDate.format(Date.parse(data.publishedAt))}`}>{/* AWS 단가 조건이 거짓일 때 사용할 값을 정한다 */}
                <strong className="mono">{dollars.format(price)}</strong> <small>{row.unit}</small></span>}{/* row.unit을 강조 문구에 표시한다 */}
        </li> /* AWS 단가 목록 항목을 닫는다 */
      })}{/* AwsPricingPanel의 처리 범위를 닫는다 */}
    </ul>{/* AWS 단가 목록을 닫는다 */}
    <footer className="home-public-note home-billing-note">{/* AWS 단가 바닥글을 배치한다 */}
      <div>{/* AWS 단가 영역을 배치한다 */}
        <strong>실제 청구액</strong>{/* ‘실제 청구액’ 강조 문구를 표시한다 */}
        <small>크레딧이 반영된 청구서는 AWS 콘솔에서 무료로 확인할 수 있습니다.</small>{/* AWS 단가 보조 설명을 배치한다 */}
        <small><a href="https://aws.amazon.com/aws-cost-management/aws-cost-explorer/pricing/" target="_blank" rel="noreferrer">Cost Explorer API</a>{/* AWS 단가 보조 설명을 배치한다 */}
          {' · 기본 결제 보기 요청당 $0.01'}</small>{/* ‘기본 결제 보기 요청당’ 문구를 AWS 단가에 포함한다 */}
      </div>{/* AWS 단가 영역을 닫는다 */}
      <a className="btn btn-outline ops-button" href="https://console.aws.amazon.com/billing/home#/bills" target="_blank" rel="noreferrer">{/* AWS 단가 링크를 배치한다 */}
        AWS 청구서 열기 <ArrowUpRight size={14} aria-hidden="true" />{/* ‘청구서 열기’ 문구를 AWS 단가에 포함한다 */}
      </a>{/* AWS 단가 링크를 닫는다 */}
    </footer>{/* AWS 단가 바닥글을 닫는다 */}
  </section> /* AWS 단가 구역을 닫는다 */
} /* AwsPricingPanel의 처리 범위를 닫는다 */
