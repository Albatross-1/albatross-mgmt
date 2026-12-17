export const healthServices = [ /* AWS 공개 정보의 상태 검사 서비스 목록을 정한다 */
  { id: 'ec2', name: 'Amazon EC2' }, /* EC2를 AWS 공개 정보 처리에 사용한다 */
  { id: 'elb', name: 'Elastic Load Balancing' }, /* elb를 AWS 공개 정보 처리에 사용한다 */
  { id: 's3', name: 'Amazon S3' }, /* 이름을 AWS 공개 정보 처리에 사용한다 */
  { id: 'fargate', name: 'AWS Fargate' }, /* fargate를 AWS 공개 정보 처리에 사용한다 */
] as const /* const을 AWS 공개 정보 처리에 사용한다 */

export type HealthService = typeof healthServices[number]['id'] /* AWS 공개 정보에서 사용할 HealthService 타입을 정의한다 */
export type PublicHealthEvent = { title: string; at: string } /* AWS 공개 정보에서 사용할 PublicHealthEvent 타입을 정의한다 */

export const priceOffers = ['AWSELB', 'AmazonS3', 'AmazonVPC'] as const /* AWS 공개 정보의 priceOffers을 정한다 */
export type PriceOffer = typeof priceOffers[number] /* AWS 공개 정보에서 사용할 PriceOffer 타입을 정의한다 */
export type PublicPrices = { publishedAt: string; rates: Partial<Record<typeof priceRules[number]['key'], number>> } /* AWS 공개 정보에서 사용할 PublicPrices 타입을 정의한다 */
const seoul = 'ap-northeast-2' /* AWS 공개 정보의 seoul을 정한다 */
const priceRules = [ /* AWS 공개 정보의 priceRules을 정한다 */
  { key: 'alb', offer: 'AWSELB', usage: 'APN2-LoadBalancerUsage', operation: 'LoadBalancing:Application', unit: 'Hrs', end: 'Inf' }, /* 키를 AWS 공개 정보 처리에 사용한다 */
  { key: 'lcu', offer: 'AWSELB', usage: 'APN2-LCUUsage', operation: 'LoadBalancing:Application', unit: 'LCU-Hrs', end: 'Inf' }, /* 키를 AWS 공개 정보 처리에 사용한다 */
  { key: 's3', offer: 'AmazonS3', usage: 'APN2-TimedStorage-ByteHrs', operation: '', unit: 'GB-Mo', end: '51200' }, /* 키를 AWS 공개 정보 처리에 사용한다 */
  { key: 'ipv4', offer: 'AmazonVPC', usage: 'APN2-PublicIPv4:InUseAddress', operation: '', unit: 'Hrs', end: 'Inf' }, /* 키를 AWS 공개 정보 처리에 사용한다 */
] as const /* const을 AWS 공개 정보 처리에 사용한다 */

function record(value: unknown): Record<string, unknown> { /* 값을 받아 AWS 공개 정보의 record 작업을 처리한다 */
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {} /* AWS 공개 정보의 조건 충족 여부를 반환한다 */
} /* record의 처리 범위를 닫는다 */

export function parsePublicPrices(input: unknown, offer: PriceOffer): PublicPrices { /* AWS 공개 정보에서 public_prices을 해석한다 */
  const catalog = record(input) /* record 호출 결과를 카탈로그 값으로 사용한다 */
  const { publicationDate } = catalog /* AWS 공개 정보의 publicationDate를 정한다 */
  if (catalog.offerCode !== offer || typeof publicationDate !== 'string' || !Number.isFinite(Date.parse(publicationDate))) { /* AWS 공개 정보 값의 자료형을 검사한다 */
    throw new Error('Invalid AWS price file') /* AWS 공개 정보 오류를 호출한 곳에 전달한다 */
  } /* parsePublicPrices의 처리 범위를 닫는다 */
  const products = Object.values(record(catalog.products)).map(record) /* 각 항목을 변환해 products을 만든다 */
  const onDemand = record(record(catalog.terms).OnDemand) /* record 호출 결과를 onDemand 값으로 사용한다 */
  const rates: PublicPrices['rates'] = {} /* rates 항목을 모을 빈 공간을 준비한다 */
  for (const rule of priceRules.filter(({ offer: offered }) => offered === offer)) { /* AWS 공개 정보에서 규칙을 하나씩 처리한다 */
    const matches = products.filter(({ attributes }) => { /* matches 조건에 맞는 항목만 남긴다 */
      const fields = record(attributes) /* record 호출 결과를 fields 값으로 사용한다 */
      return fields.regionCode === seoul && fields.locationType === 'AWS Region' /* AWS 공개 정보의 조건 충족 여부를 반환한다 */
        && fields.operation === rule.operation && fields.usagetype === rule.usage /* fields.operation 조건도 함께 만족해야 한다 */
        && (rule.key !== 's3' || fields.volumeType === 'Standard' && fields.storageClass === 'General Purpose') /* rule.key 조건도 함께 만족해야 한다 */
    }) /* parsePublicPrices의 처리 범위를 닫는다 */
    const sku = matches.length === 1 ? matches[0].sku : undefined /* sku 값을 결정할 조건을 비교한다 */
    if (typeof sku !== 'string') continue /* AWS 공개 정보에서 값의 자료형이 맞는지 확인한다 */

    const dimensions = Object.values(record(onDemand[sku])).flatMap((term) => Object.values(record(record(term).priceDimensions))).map(record) /* 각 항목을 변환해 dimensions을 만든다 */
    const tiers = dimensions.filter(({ unit, beginRange, endRange }) => unit === rule.unit && beginRange === '0' && endRange === rule.end) /* tiers 조건에 맞는 항목만 남긴다 */
    const usd = tiers.length === 1 ? record(tiers[0].pricePerUnit).USD : undefined /* usd 값을 결정할 조건을 비교한다 */
    if (typeof usd === 'string' && usd.trim() && Number.isFinite(Number(usd)) && Number(usd) >= 0) rates[rule.key] = Number(usd) /* AWS 공개 정보에서 값의 자료형이 맞는지 확인한다 */
  } /* parsePublicPrices의 처리 범위를 닫는다 */
  return { publishedAt: publicationDate, rates } /* AWS 공개 정보 처리 결과를 호출부에 반환한다 */
} /* parsePublicPrices의 처리 범위를 닫는다 */

async function fetchPublic(url: string, signal: AbortSignal) { /* AWS 공개 정보에서 공개를 조회한다 */
  const response = await fetch(url, { /* 비동기 작업을 마친 뒤 응답을 받는다 */
    mode: 'cors', credentials: 'omit', referrerPolicy: 'no-referrer', /* 실행 모드 항목에 대응하는 값을 지정한다 */
    signal: AbortSignal.any([signal, AbortSignal.timeout(8000)]), /* 신호 항목에 대응하는 값을 지정한다 */
  }) /* fetchPublic의 처리 범위를 닫는다 */
  if (!response.ok) throw new Error('Public AWS feed unavailable') /* HTTP 응답이 성공 범위인지 확인한다 */
  return response /* 응답을 호출부에 반환한다 */
} /* fetchPublic의 처리 범위를 닫는다 */

export async function fetchPublicHealth(service: HealthService, signal: AbortSignal): Promise<PublicHealthEvent[]> { /* AWS 공개 정보에서 공개 상태 검사를 조회한다 */
  const response = await fetchPublic(`https://status.aws.amazon.com/rss/${service}-${seoul}.rss`, signal) /* 비동기 작업을 마친 뒤 응답을 받는다 */
  const xml = new DOMParser().parseFromString(await response.text(), 'application/xml') /* 비동기 작업을 마친 뒤 xml을 받는다 */
  const channel = xml.querySelector('rss > channel') /* channel 값을 결정할 조건을 비교한다 */
  if (!channel?.querySelector('title') || xml.querySelector('parsererror')) throw new Error('Invalid AWS Health feed') /* channel 조건이 성립하지 않는 경우를 처리한다 */
  return Array.from(channel.querySelectorAll('item'), (item) => { /* from 호출 결과를 반환한다 */
    const title = item.querySelector('title')?.textContent.trim() /* querySelector 호출 결과를 제목 값으로 사용한다 */
    const date = Date.parse(item.querySelector('pubDate')?.textContent ?? '') /* parse 호출 결과를 날짜 값으로 사용한다 */
    if (!title || !Number.isFinite(date)) throw new Error('Invalid AWS Health event') /* 제목 조건이 성립하지 않는 경우를 처리한다 */
    return { title, at: new Date(date).toISOString() } /* AWS 공개 정보 처리 결과를 호출부에 반환한다 */
  }).sort((first, second) => second.at.localeCompare(first.at)) /* AWS 공개 정보에서 사용할 콜백의 입력과 동작을 지정한다 */
} /* fetchPublicHealth의 처리 범위를 닫는다 */

export async function fetchPublicPrices(offer: PriceOffer, signal: AbortSignal): Promise<PublicPrices> { /* AWS 공개 정보에서 public_prices을 조회한다 */
  const response = await fetchPublic(`https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/${offer}/current/${seoul}/index.json`, signal) /* 비동기 작업을 마친 뒤 응답을 받는다 */
  return parsePublicPrices(await response.json(), offer) /* parsePublicPrices 호출 결과를 반환한다 */
} /* fetchPublicPrices의 처리 범위를 닫는다 */
