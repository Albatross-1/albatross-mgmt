import { ArrowUpRight, Cloud, Gauge, LoaderCircle, RefreshCw, TriangleAlert } from 'lucide-react' /* AWS 사용량에 쓸 아이콘을 선택한다 */
import { useEffect, useRef, useState } from 'react' /* AWS 사용량에 필요한 React 기능을 불러온다 */
import { fetchHomeResources, fetchStoredFreeTierUsage, HomeAwsRequestError, HomeAwsResponseError, refreshFreeTierUsage, storedFreeTierError } from './homeAwsData' /* AWS 사용량에 필요한 homeAwsData 모듈을 불러온다 */
import type { FreeTierSnapshot, FreeTierUsage, ResourceRegion } from './homeAwsData' /* homeAwsData에서 타입 정보만 가져온다 */
import { LoadingRows } from '../../components/PanelLoading' /* AWS 사용량에 필요한 PanelLoading 모듈을 불러온다 */
import { formatDateTime } from '../../utils/time' /* AWS 사용량에 필요한 time 모듈을 불러온다 */

const countsToShow = [ /* AWS 사용량의 countsToShow를 정한다 */
  ['ec2_running', '실행 중 EC2'], /* ‘실행 중’ 문구를 AWS 사용량에 포함한다 */
  ['ec2_other', '그 외 EC2'], /* ‘그 외’ 문구를 AWS 사용량에 포함한다 */
  ['vpcs', 'VPC'], /* VPC 목록을 AWS 사용량 처리에 사용한다 */
  ['subnets', '서브넷'], /* ‘서브넷’ 문구를 AWS 사용량에 포함한다 */
  ['load_balancers', '로드 밸런서'], /* ‘로드 밸런서’ 문구를 AWS 사용량에 포함한다 */
  ['nat_gateways', 'NAT 게이트웨이'], /* ‘게이트웨이’ 문구를 AWS 사용량에 포함한다 */
] as const /* const을 AWS 사용량 처리에 사용한다 */
const usageUnits = new Map([['Hrs', '시간'], ['Hours', '시간'], ['Requests', '요청'], ['Request', '요청'], ['GB-Mo', 'GB·월']]) /* usageUnits 항목을 키별로 관리한다 */
const number = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 2 }) /* AWS 사용량의 number을 정한다 */
const formatAmount = (value: number | null) => value === null ? '—' : number.format(value) /* AWS 사용량에서 사용할 formatAmount 함수를 정의한다 */
const usageOrder = ({ limit, actual_usage }: FreeTierUsage) => limit !== null && limit > 0 && actual_usage !== null ? actual_usage / limit : -1 /* AWS 사용량에서 사용할 usageOrder 함수를 정의한다 */
const shownUsageCount = 3 /* AWS 사용량의 shownUsageCount을 정한다 */

export function HomeLoading({ label }: { label: string }) { /* AWS 사용량의 HomeLoading을 화면에 구성한다 */
  return <span className="home-loading" role="status"><LoaderCircle size={16} aria-hidden="true" />{/* AWS 사용량의 장식 요소를 화면 읽기 순서에서 뺀다 */}
    <span className="visually-hidden">{label}</span></span> /* 라벨을 문구에 표시한다 */
} /* HomeLoading의 처리 범위를 닫는다 */

function HomeWarning({ children }: { children: string }) { /* AWS 사용량의 HomeWarning을 화면에 구성한다 */
  return <p className="home-account-error" role="status"><TriangleAlert size={15} aria-hidden="true" />{children}</p> /* AWS 사용량의 장식 요소를 화면 읽기 순서에서 뺀다 */
} /* HomeWarning의 처리 범위를 닫는다 */

function refreshError(error: unknown, hasSnapshot: boolean) { /* AWS 사용량에서 오류를 새로 고친다 */
  if (error instanceof HomeAwsResponseError) return storedFreeTierError(error) /* 오류 조건에 해당하면 여기서 결과를 반환한다 */
  const code = error instanceof HomeAwsRequestError ? error.code : undefined /* 조건에 맞춰 코드를 선택한다 */
  switch (code) { /* AWS 사용량 입력값에 따라 처리할 경우를 나눈다 */
    case 'FREE_TIER_REFRESH_IN_PROGRESS': return '다른 조회가 진행 중입니다. 잠시 후 다시 시도하세요.' /* 'FREE_TIER_REFRESH_IN_PROGRESS' 값에 해당하는 처리를 선택한다 */
    case 'FREE_TIER_AWS_FORBIDDEN': return '관리 서버의 AWS 무료 한도 조회 권한을 확인해 주세요.' /* 'FREE_TIER_AWS_FORBIDDEN' 값에 해당하는 처리를 선택한다 */
    case 'FREE_TIER_ACCOUNT_MISMATCH': /* 'FREE_TIER_ACCOUNT_MISMATCH' 값에 해당하는 처리를 선택한다 */
    case 'FREE_TIER_ACCOUNT_UNCONFIGURED': return '관리 서버에 등록된 AWS 계정을 확인해 주세요.' /* 'FREE_TIER_ACCOUNT_UNCONFIGURED' 값에 해당하는 처리를 선택한다 */
    case 'FREE_TIER_MONTH_CHANGED': return 'AWS 청구월이 바뀌었습니다. 사용량 조회를 다시 눌러 주세요.' /* 'FREE_TIER_MONTH_CHANGED' 값에 해당하는 처리를 선택한다 */
    default: return hasSnapshot ? '새 사용량을 불러오지 못했습니다. 마지막 조회 결과를 표시합니다.' /* 기본 값에 표시할 문구를 연결한다 */
      : 'AWS에서 사용량을 불러오지 못했습니다.' /* AWS 사용량 조건이 거짓일 때 사용할 값을 정한다 */
  } /* refreshError의 처리 범위를 닫는다 */
} /* refreshError의 처리 범위를 닫는다 */

function FreeTierRow({ item }: { item: FreeTierUsage }) { /* AWS 사용량의 FreeTierRow를 화면에 구성한다 */
  const service = item.service || '서비스 이름 미제공' /* 서비스 값을 결정할 조건을 비교한다 */
  const unit = usageUnits.get(item.unit ?? '') ?? item.unit /* get 호출 결과를 unit 값으로 사용한다 */
  const qualifiers = [item.usage_type || item.operation, item.region, item.free_tier_type].filter(Boolean) /* qualifiers 조건에 맞는 항목만 남긴다 */

  return <li className="home-usage-item">{/* AWS 사용량 목록 항목을 배치한다 */}
    <div>{/* AWS 사용량 영역을 배치한다 */}
      <strong>{service}</strong>{/* 서비스를 강조 문구에 표시한다 */}
      <span className="mono">{formatAmount(item.actual_usage)} / {formatAmount(item.limit)} {unit}</span>{/* AWS 사용량 문구를 배치한다 */}
    </div>{/* AWS 사용량 영역을 닫는다 */}
    {item.limit !== null && item.limit > 0 && item.actual_usage !== null /* 표시 조건에 맞는 AWS 사용량 내용만 렌더링한다 */
      && <meter min={0} max={item.limit} value={Math.min(item.actual_usage, item.limit)} aria-label={`${service} 무료 한도 사용량`} />}{/* AWS 사용량 조건도 함께 만족해야 한다 */}
    {(qualifiers.length > 0 || item.forecast_usage !== null) && <div>{/* 표시 조건에 맞는 AWS 사용량 내용만 렌더링한다 */}
      {qualifiers.length > 0 && <small>{qualifiers.join(' · ')}</small>}{/* 표시 조건에 맞는 AWS 사용량 내용만 렌더링한다 */}
      {item.forecast_usage !== null && <small>월말 예상 {number.format(item.forecast_usage)} {unit}</small>}{/* 표시 조건에 맞는 AWS 사용량 내용만 렌더링한다 */}
    </div>}{/* AWS 사용량 영역을 닫는다 */}
  </li> /* AWS 사용량 목록 항목을 닫는다 */
} /* FreeTierRow의 처리 범위를 닫는다 */

function UsageRows({ items }: { items: FreeTierUsage[] }) { /* AWS 사용량의 UsageRows을 화면에 구성한다 */
  return <ul className="home-usage-list">{items.map((item, index) => /* AWS 사용량 목록을 배치한다 */
    <FreeTierRow key={JSON.stringify([item.service, item.usage_type, item.operation, item.region, item.free_tier_type, index])} item={item} />)}</ul> /* AWS 사용량에서 FreeTierRow를 렌더링한다 */
} /* UsageRows의 처리 범위를 닫는다 */

function FreeTierCreditBalance({ usage }: { usage?: FreeTierSnapshot }) { /* AWS 사용량의 FreeTierCreditBalance를 화면에 구성한다 */
  const credit = usage?.credit /* AWS 사용량의 credit을 정한다 */
  const amount = credit?.status === 'ready' /* 수량 값을 결정할 조건을 비교한다 */
    ? new Intl.NumberFormat('en-US', { style: 'currency', currency: credit.currency }).format(credit.remaining_amount) /* AWS 사용량 조건이 참일 때 사용할 값을 정한다 */
    : undefined /* AWS 사용량 조건이 거짓일 때 사용할 값을 정한다 */

  return <div className="home-credit">{/* AWS 사용량 영역을 배치한다 */}
    <div>{/* AWS 사용량 영역을 배치한다 */}
      <h3>Free Tier 크레딧 잔액</h3>{/* AWS 사용량 항목 제목을 배치한다 */}
      <div role="status">{/* AWS 사용량 영역을 배치한다 */}
        {credit?.status === 'ready' ? <>{/* 표시 조건에 맞는 AWS 사용량 내용만 렌더링한다 */}
          <strong className="mono">{amount}</strong>{/* 수량을 강조 문구에 표시한다 */}
          <time dateTime={credit.collected_at}>{formatDateTime(Date.parse(credit.collected_at))} KST 조회</time>{/* AWS 사용량 시각을 배치한다 */}
        </> : <small>{credit?.status === 'unavailable' ? 'AWS에서 잔액을 확인할 수 없습니다.' : '잔액은 사용량을 조회하면 함께 확인됩니다.'}</small>}{/* AWS 사용량에서 여러 요소를 추가 태그 없이 묶는다 */}
      </div>{/* AWS 사용량 영역을 닫는다 */}
    </div>{/* AWS 사용량 영역을 닫는다 */}
    <a href="https://console.aws.amazon.com/billing/home#/credits" target="_blank" rel="noreferrer">{/* AWS 사용량 링크를 배치한다 */}
      크레딧 사용 내역 <ArrowUpRight size={13} aria-hidden="true" />{/* ‘크레딧 사용 내역’ 문구를 AWS 사용량에 포함한다 */}
    </a>{/* AWS 사용량 링크를 닫는다 */}
  </div> /* AWS 사용량 영역을 닫는다 */
} /* FreeTierCreditBalance의 처리 범위를 닫는다 */

function HomeAwsSummary({ enabled, checking, resources, resourcesError, usage, usageError, usageLoading, refreshing, onRefresh }: { /* AWS 사용량의 HomeAwsSummary를 화면에 구성한다 */
  enabled: boolean /* 사용 여부 항목에 대응하는 값을 지정한다 */
  checking: boolean /* checking 항목에 대응하는 값을 지정한다 */
  resources?: ResourceRegion[] /* 리소스 목록 항목에 대응하는 값을 지정한다 */
  resourcesError: boolean /* 리소스 목록 오류 항목에 대응하는 값을 지정한다 */
  usage?: FreeTierSnapshot /* 사용량 항목에 대응하는 값을 지정한다 */
  usageError?: string /* 사용량 오류 항목에 대응하는 값을 지정한다 */
  usageLoading: boolean /* 사용량 로딩 여부 항목에 대응하는 값을 지정한다 */
  refreshing: boolean /* refreshing 항목에 대응하는 값을 지정한다 */
  onRefresh: () => void /* onRefresh 호출에 필요한 인수를 정한다 */
}) { /* HomeAwsSummary의 처리 단계를 마친다 */
  const items = [...(usage?.usages ?? [])].sort((left, right) => usageOrder(right) - usageOrder(left)) /* 항목 목록을 지정한 순서로 정렬한다 */

  return <div className="home-account">{/* AWS 사용량 영역을 배치한다 */}
    <section className="card panel home-account-card" aria-labelledby="home-aws-resources">{/* AWS 사용량 구역을 배치한다 */}
      <header className="home-public-heading">{/* AWS 사용량 머리글을 배치한다 */}
        <div>{/* AWS 사용량 영역을 배치한다 */}
          <h2 id="home-aws-resources"><Cloud size={19} aria-hidden="true" /> 내 AWS 리소스</h2>{/* ‘내 AWS 리소스’ 구역 제목을 표시한다 */}
          <p>서버에 연결된 AWS 계정 · 등록 리전</p>{/* ‘서버에 연결된 AWS 계정 · 등록 리전’ 문단을 표시한다 */}
        </div>{/* AWS 사용량 영역을 닫는다 */}
      </header>{/* AWS 사용량 머리글을 닫는다 */}
      {!enabled && !checking ? <p className="subtle">AWS 계정을 연결하면 리소스가 표시됩니다.</p> /* 표시 조건에 맞는 AWS 사용량 내용만 렌더링한다 */
        : resourcesError ? <HomeWarning>리소스 정보를 불러오지 못했습니다.</HomeWarning> /* AWS 사용량 조건이 거짓일 때 사용할 값을 정한다 */
          : !resources ? <div className="home-resource-placeholder"><LoadingRows label="AWS 리소스 조회 중" count={6} /></div> /* AWS 사용량 조건이 거짓일 때 사용할 값을 정한다 */
          : resources.length === 0 ? <p className="subtle">등록된 AWS 리전이 없습니다.</p> /* AWS 사용량 조건이 거짓일 때 사용할 값을 정한다 */
            : resources.map(({ region, collected_at, counts }) => <section key={region} className="home-account-region">{/* AWS 사용량 조건이 거짓일 때 사용할 값을 정한다 */}
              <div className="home-region-heading">{/* AWS 사용량 영역을 배치한다 */}
                <h3>{region === 'ap-northeast-2' && '서울 · '}<code>{region}</code></h3>{/* AWS 사용량 항목 제목을 배치한다 */}
                {collected_at && <time className="home-account-time mono" dateTime={collected_at}>{formatDateTime(Date.parse(collected_at))} KST</time>}{/* 표시 조건에 맞는 AWS 사용량 내용만 렌더링한다 */}
              </div>{/* AWS 사용량 영역을 닫는다 */}
              {counts ? <dl className="home-resource-counts">{countsToShow.map(([name, label]) => <div key={name}>{/* 표시 조건에 맞는 AWS 사용량 내용만 렌더링한다 */}
                <dt>{label}</dt><dd>{counts[name] === null ? <span aria-label="미확인">—</span> : number.format(counts[name])}</dd>{/* AWS 사용량 항목명을 배치한다 */}
              </div>)}</dl> : <HomeWarning>이 리전의 리소스를 확인하지 못했습니다.</HomeWarning>}{/* AWS 사용량 영역을 닫는다 */}
            </section>)}{/* AWS 사용량 구역을 닫는다 */}
    </section>{/* AWS 사용량 구역을 닫는다 */}

    <section className="card panel home-account-card" aria-labelledby="home-free-tier">{/* AWS 사용량 구역을 배치한다 */}
      <header className="home-public-heading">{/* AWS 사용량 머리글을 배치한다 */}
        <div>{/* AWS 사용량 영역을 배치한다 */}
          <h2 id="home-free-tier"><Gauge size={19} aria-hidden="true" /> 이번 달 무료 한도 사용량</h2>{/* ‘이번 달 무료 한도 사용량’ 구역 제목을 표시한다 */}
          {usage ? <p>{usage.billing_month.replace('-', '년 ')}월{usage.collected_at && <>{/* 표시 조건에 맞는 AWS 사용량 내용만 렌더링한다 */}
            {' · '}<time dateTime={usage.collected_at}>마지막 조회 {formatDateTime(Date.parse(usage.collected_at))} KST</time>{/* ‘마지막 조회’ 문구를 AWS 사용량에 포함한다 */}
          </>}</p> : <p className="home-account-period" aria-hidden="true" />}{/* AWS 사용량에서 여러 요소를 추가 태그 없이 묶는다 */}
        </div>{/* AWS 사용량 영역을 닫는다 */}
        <div className="home-usage-action">{/* AWS 사용량 영역을 배치한다 */}
          <button type="button" className="btn btn-outline ops-button home-usage-refresh" onClick={onRefresh} /* AWS 사용량 작업 버튼을 화면에 배치한다 */
            disabled={!enabled || refreshing || usageLoading} aria-busy={refreshing} aria-describedby="home-usage-cost">{/* AWS 사용량에서 조작을 막을 조건을 지정한다 */}
            <RefreshCw size={15} aria-hidden="true" /> 사용량 조회
          </button>{/* 1행 AWS 사용량의 장식 요소를 화면 읽기 순서에서 뺀다 · AWS 사용량 버튼을 닫는다 */}
          <small id="home-usage-cost">조회 비용 $0</small>{/* ‘조회 비용 $0’ 보조 설명을 표시한다 */}
        </div>{/* AWS 사용량 영역을 닫는다 */}
      </header>{/* AWS 사용량 머리글을 닫는다 */}
      {!enabled && !checking && <p className="subtle">AWS 계정을 연결하면 저장된 사용량이 표시됩니다.</p>}{/* 표시 조건에 맞는 AWS 사용량 내용만 렌더링한다 */}
      {usageError && <HomeWarning>{usageError}</HomeWarning>}{/* 표시 조건에 맞는 AWS 사용량 내용만 렌더링한다 */}
      {enabled && <FreeTierCreditBalance usage={usage} />}{/* 표시 조건에 맞는 AWS 사용량 내용만 렌더링한다 */}
      {(checking || usageLoading) && <LoadingRows label="저장된 무료 한도 사용량 조회 중" />}{/* 표시 조건에 맞는 AWS 사용량 내용만 렌더링한다 */}
      {usage && (usage.collected_at === null ? <p className="subtle">이번 달에 조회한 기록이 없습니다.</p> /* 표시 조건에 맞는 AWS 사용량 내용만 렌더링한다 */
        : items.length === 0 ? <p className="subtle">AWS에서 반환한 무료 한도 항목이 없습니다.</p> /* AWS 사용량 조건이 거짓일 때 사용할 값을 정한다 */
          : <>{/* AWS 사용량 조건이 거짓일 때 사용할 값을 정한다 */}
            <UsageRows items={items.slice(0, shownUsageCount)} />{/* AWS 사용량에서 UsageRows을 렌더링한다 */}
            {items.length > shownUsageCount && <details className="home-usage-more">{/* 표시 조건에 맞는 AWS 사용량 내용만 렌더링한다 */}
              <summary>다른 항목 {number.format(items.length - shownUsageCount)}개 보기</summary>{/* AWS 사용량 펼침 제목을 배치한다 */}
              <UsageRows items={items.slice(shownUsageCount)} />{/* AWS 사용량에서 UsageRows을 렌더링한다 */}
            </details>}{/* AWS 사용량 상세 영역을 닫는다 */}
          </>)}{/* AWS 사용량에서 여러 요소를 추가 태그 없이 묶는다 */}
    </section>{/* AWS 사용량 구역을 닫는다 */}
  </div> /* AWS 사용량 영역을 닫는다 */
} /* HomeAwsSummary의 처리 범위를 닫는다 */

export function HomeAwsOverview({ enabled, checking }: { enabled: boolean; checking: boolean }) { /* AWS 사용량의 HomeAwsOverview를 화면에 구성한다 */
  const [resources, setResources] = useState<ResourceRegion[]>() /* 리소스 목록을 화면 상태로 두고 갱신 함수를 받는다 */
  const [resourcesError, setResourcesError] = useState(false) /* 리소스 목록 오류를 화면 상태로 두고 갱신 함수를 받는다 */
  const [usage, setUsage] = useState<FreeTierSnapshot>() /* 사용량을 화면 상태로 두고 갱신 함수를 받는다 */
  const [usageError, setUsageError] = useState<string>() /* 사용량 오류를 화면 상태로 두고 갱신 함수를 받는다 */
  const [usageLoading, setUsageLoading] = useState(enabled) /* 사용량 로딩 여부를 화면 상태로 두고 갱신 함수를 받는다 */
  const [refreshing, setRefreshing] = useState(false) /* refreshing을 화면 상태로 두고 갱신 함수를 받는다 */
  const active = useRef<AbortController | null>(null) /* 렌더링 사이에 활성을 보관할 참조를 만든다 */
  const pendingRefresh = useRef(false) /* 렌더링 사이에 pendingRefresh을 보관할 참조를 만든다 */

  useEffect(() => { /* AWS 사용량 상태와 외부 동작을 동기화한다 */
    if (!enabled) return /* 사용 여부 조건이 성립하지 않는 경우를 처리한다 */
    const controller = new AbortController() /* AWS 사용량 요청을 취소할 제어 객체를 만든다 */
    active.current = controller /* AWS 사용량의 active.current을 정한다 */
    const { signal } = controller /* AWS 사용량의 신호를 정한다 */
    void fetchHomeResources(signal).then((regions) => { /* AWS 사용량 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
      if (!signal.aborted) setResources(regions) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    }, () => { /* AWS 사용량에서 사용할 콜백의 입력과 동작을 지정한다 */
      if (!signal.aborted) setResourcesError(true) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    }) /* HomeAwsOverview의 처리 범위를 닫는다 */
    void fetchStoredFreeTierUsage(signal).then((snapshot) => { /* AWS 사용량 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
      if (!signal.aborted) setUsage(snapshot) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    }, (error: unknown) => { /* AWS 사용량에서 사용할 콜백의 입력과 동작을 지정한다 */
      if (!signal.aborted) setUsageError(storedFreeTierError(error)) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    }).finally(() => { /* AWS 사용량 비동기 요청의 마무리 작업을 지정한다 */
      if (!signal.aborted) setUsageLoading(false) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    }) /* HomeAwsOverview의 처리 범위를 닫는다 */
    return () => controller.abort() /* 이전 AWS 사용량 요청을 중단한다 */
  }, [enabled]) /* AWS 사용량에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  async function refresh() { /* AWS 사용량에서 refresh 작업을 처리한다 */
    const signal = active.current?.signal /* AWS 사용량의 신호를 정한다 */
    if (!signal || signal.aborted || pendingRefresh.current || usageLoading) return /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    pendingRefresh.current = true /* pendingRefresh.current을 참으로 설정한다 */
    setRefreshing(true) /* Refreshing을 새 상태로 갱신한다 */
    setUsageError(undefined) /* 사용량 오류를 새 상태로 갱신한다 */
    try { /* AWS 사용량 작업 중 발생할 예외를 이 범위에서 처리한다 */
      const snapshot = await refreshFreeTierUsage(signal) /* 비동기 작업을 마친 뒤 스냅샷을 받는다 */
      if (!snapshot.collected_at) throw new HomeAwsResponseError('AWS Free Tier refresh returned no collection time') /* snapshot.collected_at 조건이 성립하지 않는 경우를 처리한다 */
      if (!signal.aborted) setUsage(snapshot) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    } catch (error) { /* AWS 사용량에서 처리 중 발생한 오류를 받아 처리한다 */
      if (!signal.aborted) { /* 취소되지 않은 요청만 후속 처리를 진행한다 */
        if (error instanceof HomeAwsRequestError && error.code === 'FREE_TIER_MONTH_CHANGED') setUsage(undefined) /* 오류 값이 있는지 확인한다 */
        setUsageError(refreshError(error, Boolean(usage?.collected_at))) /* 사용량 오류를 새 상태로 갱신한다 */
      } /* refresh의 처리 범위를 닫는다 */
    } finally { /* AWS 사용량 성공 여부와 관계없이 마무리한다 */
      pendingRefresh.current = false /* pendingRefresh.current을 거짓으로 설정한다 */
      if (!signal.aborted) setRefreshing(false) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    } /* refresh의 처리 범위를 닫는다 */
  } /* refresh의 처리 범위를 닫는다 */

  return <HomeAwsSummary enabled={enabled} checking={checking} resources={resources} resourcesError={resourcesError} usage={usage} usageError={usageError} /* AWS 사용량에서 HomeAwsSummary를 렌더링한다 */
    usageLoading={usageLoading} refreshing={refreshing} onRefresh={() => void refresh()} /> /* 사용량 로딩 여부를 하위 컴포넌트에 전달한다 */
} /* HomeAwsOverview의 처리 범위를 닫는다 */
