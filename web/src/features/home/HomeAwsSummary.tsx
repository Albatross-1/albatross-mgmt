import { ArrowUpRight, Cloud, Gauge, LoaderCircle, RefreshCw, TriangleAlert } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { fetchHomeResources, fetchStoredFreeTierUsage, HomeAwsRequestError, HomeAwsResponseError, refreshFreeTierUsage, storedFreeTierError } from './homeAwsData'
import type { FreeTierSnapshot, FreeTierUsage, ResourceRegion } from './homeAwsData'
import { LoadingRows } from '../../components/PanelLoading'
import { formatDateTime } from '../../utils/time'

const countsToShow = [
  ['ec2_running', '실행 중 EC2'],
  ['ec2_other', '그 외 EC2'],
  ['vpcs', 'VPC'],
  ['subnets', '서브넷'],
  ['load_balancers', '로드 밸런서'],
  ['nat_gateways', 'NAT 게이트웨이'],
] as const
const usageUnits = new Map([['Hrs', '시간'], ['Hours', '시간'], ['Requests', '요청'], ['Request', '요청'], ['GB-Mo', 'GB·월']])
const number = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 2 })
const formatAmount = (value: number | null) => value === null ? '—' : number.format(value)
const usageOrder = ({ limit, actual_usage }: FreeTierUsage) => limit !== null && limit > 0 && actual_usage !== null ? actual_usage / limit : -1
const shownUsageCount = 3

export function HomeLoading({ label }: { label: string }) {
  return <span className="home-loading" role="status"><LoaderCircle size={16} aria-hidden="true" />
    <span className="visually-hidden">{label}</span></span>
}

function HomeWarning({ children }: { children: string }) {
  return <p className="home-account-error" role="status"><TriangleAlert size={15} aria-hidden="true" />{children}</p>
}

function refreshError(error: unknown, hasSnapshot: boolean) {
  if (error instanceof HomeAwsResponseError) return storedFreeTierError(error)
  const code = error instanceof HomeAwsRequestError ? error.code : undefined
  switch (code) {
    case 'FREE_TIER_REFRESH_IN_PROGRESS': return '다른 조회가 진행 중입니다. 잠시 후 다시 시도하세요.'
    case 'FREE_TIER_AWS_FORBIDDEN': return '관리 서버의 AWS 무료 한도 조회 권한을 확인해 주세요.'
    case 'FREE_TIER_ACCOUNT_MISMATCH':
    case 'FREE_TIER_ACCOUNT_UNCONFIGURED': return '관리 서버에 등록된 AWS 계정을 확인해 주세요.'
    case 'FREE_TIER_MONTH_CHANGED': return 'AWS 청구월이 바뀌었습니다. 사용량 조회를 다시 눌러 주세요.'
    default: return hasSnapshot ? '새 사용량을 불러오지 못했습니다. 마지막 조회 결과를 표시합니다.'
      : 'AWS에서 사용량을 불러오지 못했습니다.'
  }
}

function FreeTierRow({ item }: { item: FreeTierUsage }) {
  const service = item.service || '서비스 이름 미제공'
  const unit = usageUnits.get(item.unit ?? '') ?? item.unit
  const qualifiers = [item.usage_type || item.operation, item.region, item.free_tier_type].filter(Boolean)

  return <li className="home-usage-item">
    <div>
      <strong>{service}</strong>
      <span className="mono">{formatAmount(item.actual_usage)} / {formatAmount(item.limit)} {unit}</span>
    </div>
    {item.limit !== null && item.limit > 0 && item.actual_usage !== null
      && <meter min={0} max={item.limit} value={Math.min(item.actual_usage, item.limit)} aria-label={`${service} 무료 한도 사용량`} />}
    {(qualifiers.length > 0 || item.forecast_usage !== null) && <div>
      {qualifiers.length > 0 && <small>{qualifiers.join(' · ')}</small>}
      {item.forecast_usage !== null && <small>월말 예상 {number.format(item.forecast_usage)} {unit}</small>}
    </div>}
  </li>
}

function UsageRows({ items }: { items: FreeTierUsage[] }) {
  return <ul className="home-usage-list">{items.map((item, index) =>
    <FreeTierRow key={JSON.stringify([item.service, item.usage_type, item.operation, item.region, item.free_tier_type, index])} item={item} />)}</ul>
}

function FreeTierCreditBalance({ usage }: { usage?: FreeTierSnapshot }) {
  const credit = usage?.credit
  const amount = credit?.status === 'ready'
    ? new Intl.NumberFormat('en-US', { style: 'currency', currency: credit.currency }).format(credit.remaining_amount)
    : undefined

  return <div className="home-credit">
    <div>
      <h3>Free Tier 크레딧 잔액</h3>
      <div role="status">
        {credit?.status === 'ready' ? <>
          <strong className="mono">{amount}</strong>
          <time dateTime={credit.collected_at}>{formatDateTime(Date.parse(credit.collected_at))} KST 조회</time>
        </> : <small>{credit?.status === 'unavailable' ? 'AWS에서 잔액을 확인할 수 없습니다.' : '잔액은 사용량을 조회하면 함께 확인됩니다.'}</small>}
      </div>
    </div>
    <a href="https://console.aws.amazon.com/billing/home#/credits" target="_blank" rel="noreferrer">
      크레딧 사용 내역 <ArrowUpRight size={13} aria-hidden="true" />
    </a>
  </div>
}

function HomeAwsSummary({ enabled, checking, resources, resourcesError, usage, usageError, usageLoading, refreshing, onRefresh }: {
  enabled: boolean
  checking: boolean
  resources?: ResourceRegion[]
  resourcesError: boolean
  usage?: FreeTierSnapshot
  usageError?: string
  usageLoading: boolean
  refreshing: boolean
  onRefresh: () => void
}) {
  const items = [...(usage?.usages ?? [])].sort((left, right) => usageOrder(right) - usageOrder(left))

  return <div className="home-account">
    <section className="card panel home-account-card" aria-labelledby="home-aws-resources">
      <header className="home-public-heading">
        <div>
          <h2 id="home-aws-resources"><Cloud size={19} aria-hidden="true" /> 내 AWS 리소스</h2>
          <p>서버에 연결된 AWS 계정 · 등록 리전</p>
        </div>
      </header>
      {!enabled && !checking ? <p className="subtle">AWS 계정을 연결하면 리소스가 표시됩니다.</p>
        : resourcesError ? <HomeWarning>리소스 정보를 불러오지 못했습니다.</HomeWarning>
          : !resources ? <div className="home-resource-placeholder"><LoadingRows label="AWS 리소스 조회 중" count={6} /></div>
          : resources.length === 0 ? <p className="subtle">등록된 AWS 리전이 없습니다.</p>
            : resources.map(({ region, collected_at, counts }) => <section key={region} className="home-account-region">
              <div className="home-region-heading">
                <h3>{region === 'ap-northeast-2' && '서울 · '}<code>{region}</code></h3>
                {collected_at && <time className="home-account-time mono" dateTime={collected_at}>{formatDateTime(Date.parse(collected_at))} KST</time>}
              </div>
              {counts ? <dl className="home-resource-counts">{countsToShow.map(([name, label]) => <div key={name}>
                <dt>{label}</dt><dd>{counts[name] === null ? <span aria-label="미확인">—</span> : number.format(counts[name])}</dd>
              </div>)}</dl> : <HomeWarning>이 리전의 리소스를 확인하지 못했습니다.</HomeWarning>}
            </section>)}
    </section>

    <section className="card panel home-account-card" aria-labelledby="home-free-tier">
      <header className="home-public-heading">
        <div>
          <h2 id="home-free-tier"><Gauge size={19} aria-hidden="true" /> 이번 달 무료 한도 사용량</h2>
          {usage ? <p>{usage.billing_month.replace('-', '년 ')}월{usage.collected_at && <>
            {' · '}<time dateTime={usage.collected_at}>마지막 조회 {formatDateTime(Date.parse(usage.collected_at))} KST</time>
          </>}</p> : <p className="home-account-period" aria-hidden="true" />}
        </div>
        <div className="home-usage-action">
          <button type="button" className="btn btn-outline ops-button home-usage-refresh" onClick={onRefresh}
            disabled={!enabled || refreshing || usageLoading} aria-busy={refreshing} aria-describedby="home-usage-cost">
            <RefreshCw size={15} aria-hidden="true" /> 사용량 조회
          </button>
          <small id="home-usage-cost">조회 비용 $0</small>
        </div>
      </header>
      {!enabled && !checking && <p className="subtle">AWS 계정을 연결하면 저장된 사용량이 표시됩니다.</p>}
      {usageError && <HomeWarning>{usageError}</HomeWarning>}
      {enabled && <FreeTierCreditBalance usage={usage} />}
      {(checking || usageLoading) && <LoadingRows label="저장된 무료 한도 사용량 조회 중" />}
      {usage && (usage.collected_at === null ? <p className="subtle">이번 달에 조회한 기록이 없습니다.</p>
        : items.length === 0 ? <p className="subtle">AWS에서 반환한 무료 한도 항목이 없습니다.</p>
          : <>
            <UsageRows items={items.slice(0, shownUsageCount)} />
            {items.length > shownUsageCount && <details className="home-usage-more">
              <summary>다른 항목 {number.format(items.length - shownUsageCount)}개 보기</summary>
              <UsageRows items={items.slice(shownUsageCount)} />
            </details>}
          </>)}
    </section>
  </div>
}

export function HomeAwsOverview({ enabled, checking }: { enabled: boolean; checking: boolean }) {
  const [resources, setResources] = useState<ResourceRegion[]>()
  const [resourcesError, setResourcesError] = useState(false)
  const [usage, setUsage] = useState<FreeTierSnapshot>()
  const [usageError, setUsageError] = useState<string>()
  const [usageLoading, setUsageLoading] = useState(enabled)
  const [refreshing, setRefreshing] = useState(false)
  const active = useRef<AbortController | null>(null)
  const pendingRefresh = useRef(false)

  useEffect(() => {
    if (!enabled) return
    const controller = new AbortController()
    active.current = controller
    const { signal } = controller
    void fetchHomeResources(signal).then((regions) => {
      if (!signal.aborted) setResources(regions)
    }, () => {
      if (!signal.aborted) setResourcesError(true)
    })
    void fetchStoredFreeTierUsage(signal).then((snapshot) => {
      if (!signal.aborted) setUsage(snapshot)
    }, (error: unknown) => {
      if (!signal.aborted) setUsageError(storedFreeTierError(error))
    }).finally(() => {
      if (!signal.aborted) setUsageLoading(false)
    })
    return () => controller.abort()
  }, [enabled])

  async function refresh() {
    const signal = active.current?.signal
    if (!signal || signal.aborted || pendingRefresh.current || usageLoading) return
    pendingRefresh.current = true
    setRefreshing(true)
    setUsageError(undefined)
    try {
      const snapshot = await refreshFreeTierUsage(signal)
      if (!snapshot.collected_at) throw new HomeAwsResponseError('AWS Free Tier refresh returned no collection time')
      if (!signal.aborted) setUsage(snapshot)
    } catch (error) {
      if (!signal.aborted) {
        if (error instanceof HomeAwsRequestError && error.code === 'FREE_TIER_MONTH_CHANGED') setUsage(undefined)
        setUsageError(refreshError(error, Boolean(usage?.collected_at)))
      }
    } finally {
      pendingRefresh.current = false
      if (!signal.aborted) setRefreshing(false)
    }
  }

  return <HomeAwsSummary enabled={enabled} checking={checking} resources={resources} resourcesError={resourcesError} usage={usage} usageError={usageError}
    usageLoading={usageLoading} refreshing={refreshing} onRefresh={() => void refresh()} />
}
