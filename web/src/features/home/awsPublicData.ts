export const healthServices = [
  { id: 'ec2', name: 'Amazon EC2' },
  { id: 'elb', name: 'Elastic Load Balancing' },
  { id: 's3', name: 'Amazon S3' },
  { id: 'fargate', name: 'AWS Fargate' },
] as const

export type HealthService = typeof healthServices[number]['id']
export type PublicHealthEvent = { title: string; at: string }

export const priceOffers = ['AWSELB', 'AmazonS3', 'AmazonVPC'] as const
export type PriceOffer = typeof priceOffers[number]
export type PublicPrices = { publishedAt: string; rates: Partial<Record<typeof priceRules[number]['key'], number>> }
const seoul = 'ap-northeast-2'
const priceRules = [
  { key: 'alb', offer: 'AWSELB', usage: 'APN2-LoadBalancerUsage', operation: 'LoadBalancing:Application', unit: 'Hrs', end: 'Inf' },
  { key: 'lcu', offer: 'AWSELB', usage: 'APN2-LCUUsage', operation: 'LoadBalancing:Application', unit: 'LCU-Hrs', end: 'Inf' },
  { key: 's3', offer: 'AmazonS3', usage: 'APN2-TimedStorage-ByteHrs', operation: '', unit: 'GB-Mo', end: '51200' },
  { key: 'ipv4', offer: 'AmazonVPC', usage: 'APN2-PublicIPv4:InUseAddress', operation: '', unit: 'Hrs', end: 'Inf' },
] as const

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}
}

export function parsePublicPrices(input: unknown, offer: PriceOffer): PublicPrices {
  const catalog = record(input)
  const { publicationDate } = catalog
  if (catalog.offerCode !== offer || typeof publicationDate !== 'string' || !Number.isFinite(Date.parse(publicationDate))) {
    throw new Error('Invalid AWS price file')
  }
  const products = Object.values(record(catalog.products)).map(record)
  const onDemand = record(record(catalog.terms).OnDemand)
  const rates: PublicPrices['rates'] = {}
  for (const rule of priceRules.filter(({ offer: offered }) => offered === offer)) {
    const matches = products.filter(({ attributes }) => {
      const fields = record(attributes)
      return fields.regionCode === seoul && fields.locationType === 'AWS Region'
        && fields.operation === rule.operation && fields.usagetype === rule.usage
        && (rule.key !== 's3' || fields.volumeType === 'Standard' && fields.storageClass === 'General Purpose')
    })
    const sku = matches.length === 1 ? matches[0].sku : undefined
    if (typeof sku !== 'string') continue

    const dimensions = Object.values(record(onDemand[sku])).flatMap((term) => Object.values(record(record(term).priceDimensions))).map(record)
    const tiers = dimensions.filter(({ unit, beginRange, endRange }) => unit === rule.unit && beginRange === '0' && endRange === rule.end)
    const usd = tiers.length === 1 ? record(tiers[0].pricePerUnit).USD : undefined
    if (typeof usd === 'string' && usd.trim() && Number.isFinite(Number(usd)) && Number(usd) >= 0) rates[rule.key] = Number(usd)
  }
  return { publishedAt: publicationDate, rates }
}

async function fetchPublic(url: string, signal: AbortSignal) {
  const response = await fetch(url, {
    mode: 'cors', credentials: 'omit', referrerPolicy: 'no-referrer',
    signal: AbortSignal.any([signal, AbortSignal.timeout(8000)]),
  })
  if (!response.ok) throw new Error('Public AWS feed unavailable')
  return response
}

export async function fetchPublicHealth(service: HealthService, signal: AbortSignal): Promise<PublicHealthEvent[]> {
  const response = await fetchPublic(`https://status.aws.amazon.com/rss/${service}-${seoul}.rss`, signal)
  const xml = new DOMParser().parseFromString(await response.text(), 'application/xml')
  const channel = xml.querySelector('rss > channel')
  if (!channel?.querySelector('title') || xml.querySelector('parsererror')) throw new Error('Invalid AWS Health feed')
  return Array.from(channel.querySelectorAll('item'), (item) => {
    const title = item.querySelector('title')?.textContent.trim()
    const date = Date.parse(item.querySelector('pubDate')?.textContent ?? '')
    if (!title || !Number.isFinite(date)) throw new Error('Invalid AWS Health event')
    return { title, at: new Date(date).toISOString() }
  }).sort((first, second) => second.at.localeCompare(first.at))
}

export async function fetchPublicPrices(offer: PriceOffer, signal: AbortSignal): Promise<PublicPrices> {
  const response = await fetchPublic(`https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/${offer}/current/${seoul}/index.json`, signal)
  return parsePublicPrices(await response.json(), offer)
}
