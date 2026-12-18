import { managementFetch } from '../../api/client.ts' /* 홈 AWS 요약에 필요한 client.ts 모듈을 불러온다 */
const countKeys = ['vpcs', 'subnets', 'ec2_running', 'ec2_other', 'nat_gateways', 'load_balancers'] as const /* 홈 AWS 요약의 countKeys을 정한다 */
export type ResourceCounts = Record<typeof countKeys[number], number | null> /* 홈 AWS 요약에서 사용할 ResourceCounts 타입을 정의한다 */
export type ResourceRegion = { region: string; collected_at: string | null; counts: ResourceCounts | null } /* 홈 AWS 요약에서 사용할 ResourceRegion 타입을 정의한다 */

const usageLabels = ['service', 'usage_type', 'operation', 'region', 'unit', 'free_tier_type'] as const /* 홈 AWS 요약의 사용량 라벨 목록을 정한다 */
const usageAmounts = ['actual_usage', 'forecast_usage', 'limit'] as const /* 홈 AWS 요약의 usageAmounts을 정한다 */
export type FreeTierUsage = Record<typeof usageLabels[number], string | null> & Record<typeof usageAmounts[number], number | null> /* 홈 AWS 요약에서 사용할 FreeTierUsage 타입을 정의한다 */
export type FreeTierCredit = { status: 'ready'; remaining_amount: number; currency: string; collected_at: string } /* 홈 AWS 요약에서 사용할 FreeTierCredit 타입을 정의한다 */
  | { status: 'unavailable'; reason?: keyof typeof creditMessages } /* 상태를 FreeTierCredit 처리에 사용한다 */
export type FreeTierSnapshot = { billing_month: string; collected_at: string | null; usages: FreeTierUsage[]; credit?: FreeTierCredit } /* 홈 AWS 요약에서 사용할 FreeTierSnapshot 타입을 정의한다 */

export class HomeAwsRequestError extends Error { /* 홈 AWS 요약 관련 데이터와 동작을 HomeAwsRequestError 클래스에 모은다 */
  readonly status: number /* readonly를 HomeAwsRequestError 처리에 사용한다 */
  readonly code?: string /* readonly를 HomeAwsRequestError 처리에 사용한다 */

  constructor(status: number, code?: string) { /* 홈 AWS 요약에서 constructor을 호출한다 */
    super('AWS home request failed') /* 홈 AWS 요약에서 super을 호출한다 */
    this.status = status /* 홈 AWS 요약의 this.status을 정한다 */
    this.code = code /* 홈 AWS 요약의 this.code를 정한다 */
  } /* HomeAwsRequestError의 처리 범위를 닫는다 */
} /* HomeAwsRequestError의 처리 범위를 닫는다 */

export class HomeAwsResponseError extends Error {} /* 홈 AWS 요약 관련 데이터와 동작을 HomeAwsResponseError 클래스에 모은다 */

export function storedFreeTierError(error: unknown) { /* 오류를 받아 홈 AWS 요약의 storedFreeTierError 작업을 처리한다 */
  if (error instanceof HomeAwsResponseError) return '저장된 사용량 응답 형식을 확인하지 못했습니다.' /* 오류 조건에 해당하면 여기서 결과를 반환한다 */
  const code = error instanceof HomeAwsRequestError ? error.code : undefined /* 조건에 맞춰 코드를 선택한다 */
  switch (code) { /* 홈 AWS 요약 입력값에 따라 처리할 경우를 나눈다 */
    case 'FREE_TIER_ACCOUNT_UNCONFIGURED': return '무료 한도를 조회할 AWS 계정이 등록되지 않았습니다.' /* 'FREE_TIER_ACCOUNT_UNCONFIGURED' 값에 해당하는 처리를 선택한다 */
    case 'FREE_TIER_ACCOUNT_MISMATCH': return '연결된 AWS 계정과 등록된 계정이 다릅니다.' /* 'FREE_TIER_ACCOUNT_MISMATCH' 값에 해당하는 처리를 선택한다 */
    case 'FREE_TIER_CACHE_UNAVAILABLE': return '저장된 무료 한도 기록에 접근할 수 없습니다.' /* 'FREE_TIER_CACHE_UNAVAILABLE' 값에 해당하는 처리를 선택한다 */
    case 'FREE_TIER_DISABLED': return '이 환경에서는 무료 한도 기록을 조회할 수 없습니다.' /* 'FREE_TIER_DISABLED' 값에 해당하는 처리를 선택한다 */
    default: return '저장된 사용량을 불러오지 못했습니다. 연결 상태를 확인해 주세요.' /* 기본 값에 표시할 문구를 연결한다 */
  } /* storedFreeTierError의 처리 범위를 닫는다 */
} /* storedFreeTierError의 처리 범위를 닫는다 */

function isRecord(value: unknown): value is Record<string, unknown> { /* 홈 AWS 요약에서 record 조건을 확인한다 */
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value) /* Boolean 호출 결과를 반환한다 */
} /* isRecord의 처리 범위를 닫는다 */

function isTimestamp(value: unknown): value is string { /* 홈 AWS 요약에서 timestamp 조건을 확인한다 */
  return typeof value === 'string' && Number.isFinite(Date.parse(value)) /* 홈 AWS 요약의 조건 충족 여부를 반환한다 */
} /* isTimestamp의 처리 범위를 닫는다 */

function isCount(value: unknown): value is number | null { /* 홈 AWS 요약에서 count 조건을 확인한다 */
  return value === null || typeof value === 'number' && Number.isSafeInteger(value) && value >= 0 /* 홈 AWS 요약의 조건 충족 여부를 반환한다 */
} /* isCount의 처리 범위를 닫는다 */

function isAmount(value: unknown): value is number | null { /* 홈 AWS 요약에서 amount 조건을 확인한다 */
  return value === null || typeof value === 'number' && Number.isFinite(value) && value >= 0 /* 홈 AWS 요약의 조건 충족 여부를 반환한다 */
} /* isAmount의 처리 범위를 닫는다 */

function isRegion(value: unknown): value is ResourceRegion { /* 홈 AWS 요약에서 region 조건을 확인한다 */
  if (!isRecord(value) || typeof value.region !== 'string' || !value.region) return false /* isRecord 조건에 해당하면 여기서 결과를 반환한다 */
  const { collected_at, counts } = value /* 홈 AWS 요약의 수집 시각을 정한다 */
  if (value.status === 'unavailable') return counts === null && (collected_at === null || isTimestamp(collected_at)) /* value.status 값이 있는지 확인한다 */
  return value.status === 'ready' && isTimestamp(collected_at) && isRecord(counts) && countKeys.every((key) => isCount(counts[key])) /* 홈 AWS 요약의 조건 충족 여부를 반환한다 */
} /* isRegion의 처리 범위를 닫는다 */

function isUsage(value: unknown): value is FreeTierUsage { /* 홈 AWS 요약에서 usage 조건을 확인한다 */
  return isRecord(value) /* isRecord 호출 결과를 반환한다 */
    && usageLabels.every((key) => value[key] === null || typeof value[key] === 'string') /* string 값이 있는지 확인한다 */
    && usageAmounts.every((key) => isAmount(value[key])) /* usageAmounts.every 조건도 함께 만족해야 한다 */
} /* isUsage의 처리 범위를 닫는다 */

function parseFreeTierCredit(value: unknown): FreeTierCredit | undefined { /* 홈 AWS 요약에서 free_tier_credit을 해석한다 */
  if (!isRecord(value)) return undefined /* isRecord 값이 있는지 확인한다 */
  const { status, remaining_amount, currency, collected_at } = value /* 홈 AWS 요약의 상태를 정한다 */
  if (status === 'ready' && typeof remaining_amount === 'number' && isAmount(remaining_amount) /* 홈 AWS 요약 값의 자료형을 검사한다 */
    && typeof currency === 'string' && /^[A-Z]{3}$/.test(currency) && isTimestamp(collected_at)) { /* string 조건도 함께 만족해야 한다 */
    return { status, remaining_amount, currency, collected_at } /* 홈 AWS 요약 처리 결과를 호출부에 반환한다 */
  } /* parseFreeTierCredit의 처리 범위를 닫는다 */
  if (status === 'unavailable' && typeof value.reason === 'string' && Object.hasOwn(creditMessages, value.reason)) {
    return { status, reason: value.reason as keyof typeof creditMessages }
  }
  return { status: 'unavailable' } /* 홈 AWS 요약 처리 결과를 호출부에 반환한다 */
} /* parseFreeTierCredit의 처리 범위를 닫는다 */

export function parseHomeResources(value: unknown): ResourceRegion[] { /* 홈 AWS 요약에서 home_resources을 해석한다 */
  if (!isRecord(value) || !Array.isArray(value.regions) || !value.regions.every(isRegion)) throw new Error('Invalid AWS resource summary') /* isRecord 조건이 성립하지 않는 경우를 처리한다 */
  return value.regions /* value.regions을 호출부에 반환한다 */
} /* parseHomeResources의 처리 범위를 닫는다 */

export function parseFreeTierSnapshot(value: unknown): FreeTierSnapshot { /* 홈 AWS 요약에서 free_tier_snapshot을 해석한다 */
  if (!isRecord(value) || typeof value.billing_month !== 'string' || !/^\d{4}-(0[1-9]|1[0-2])$/.test(value.billing_month) /* 홈 AWS 요약 값의 자료형을 검사한다 */
    || !Array.isArray(value.usages) || !value.usages.every(isUsage)) throw new HomeAwsResponseError('Invalid AWS Free Tier snapshot') /* 앞 조건이 거짓이면 이 조건도 검사한다 */
  const { billing_month, collected_at, usages } = value /* 홈 AWS 요약의 billing_month을 정한다 */
  if (value.status === 'not_collected' && collected_at === null && usages.length === 0) return { billing_month, collected_at, usages } /* value.status 값이 있는지 확인한다 */
  if (value.status === 'ready' && isTimestamp(collected_at)) { /* value.status 값이 비교 기준과 일치하는지 확인한다 */
    const credit = parseFreeTierCredit(value.credit) /* parseFreeTierCredit 호출 결과를 credit 값으로 사용한다 */
    return { billing_month, collected_at, usages, ...(credit && { credit }) } /* 홈 AWS 요약 처리 결과를 호출부에 반환한다 */
  } /* parseFreeTierSnapshot의 처리 범위를 닫는다 */
  throw new HomeAwsResponseError('Invalid AWS Free Tier collection state') /* 홈 AWS 요약 오류를 호출한 곳에 전달한다 */
} /* parseFreeTierSnapshot의 처리 범위를 닫는다 */

async function getJson(path: string, signal: AbortSignal, method: 'GET' | 'POST' = 'GET') { /* 홈 AWS 요약에서 json을 가져온다 */
  const timeout = AbortSignal.timeout(method === 'POST' ? 45_000 : 15_000) /* 제한 시간 값을 결정할 조건을 비교한다 */
  const response = await managementFetch(path, { method, signal: AbortSignal.any([signal, timeout]) }) /* 비동기 작업을 마친 뒤 응답을 받는다 */
  if (!response.ok) { /* HTTP 응답이 성공 범위인지 확인한다 */
    const body: unknown = await response.json().catch(() => undefined) /* 비동기 작업을 마친 뒤 본문을 받는다 */
    const detail = isRecord(body) ? body.detail : undefined /* 조건에 맞춰 상세 정보를 선택한다 */
    const code = isRecord(detail) && typeof detail.code === 'string' ? detail.code : undefined /* 코드 값을 결정할 조건을 비교한다 */
    throw new HomeAwsRequestError(response.status, code) /* 홈 AWS 요약 오류를 호출한 곳에 전달한다 */
  } /* getJson의 처리 범위를 닫는다 */
  return (response.json() as Promise<unknown>).catch((error) => { /* 홈 AWS 요약 처리 결과를 호출부에 반환한다 */
    if (signal.aborted || timeout.aborted) throw error /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
    throw new HomeAwsResponseError('Invalid AWS home JSON') /* 홈 AWS 요약 오류를 호출한 곳에 전달한다 */
  }) /* getJson의 처리 범위를 닫는다 */
} /* getJson의 처리 범위를 닫는다 */

export async function fetchHomeResources(signal: AbortSignal) { /* 홈 AWS 요약에서 home_resources을 조회한다 */
  return parseHomeResources(await getJson('/api/aws/resources/summary', signal)) /* parseHomeResources 호출 결과를 반환한다 */
} /* fetchHomeResources의 처리 범위를 닫는다 */

export async function fetchStoredFreeTierUsage(signal: AbortSignal) { /* 홈 AWS 요약에서 stored_free_tier_usage를 조회한다 */
  return parseFreeTierSnapshot(await getJson('/api/aws/free-tier-usage', signal)) /* parseFreeTierSnapshot 호출 결과를 반환한다 */
} /* fetchStoredFreeTierUsage의 처리 범위를 닫는다 */

export async function refreshFreeTierUsage(signal: AbortSignal) { /* 홈 AWS 요약에서 free_tier_usage를 새로 고친다 */
  return parseFreeTierSnapshot(await getJson('/api/aws/free-tier-usage/refresh', signal, 'POST')) /* parseFreeTierSnapshot 호출 결과를 반환한다 */
} /* refreshFreeTierUsage의 처리 범위를 닫는다 */

// 잔액 미제공과 실제 잔액 0달러를 구분하고 사유가 없는 이전 기록도 읽는다.
const creditMessages = {
  plan_not_found: 'AWS에서 이 계정의 Free Tier 플랜을 찾지 못했습니다.',
  access_denied: 'Free Tier 플랜 조회 권한이 필요합니다.',
  no_balance: '이 계정의 Free Tier 플랜에서 잔액을 제공하지 않습니다.',
  retry_later: '잔액 조회가 지연됐습니다. 잠시 후 사용량을 다시 조회하세요.',
}

export function creditNotice(credit?: FreeTierCredit) {
  if (!credit) return '사용량을 조회하면 크레딧 잔액도 함께 조회합니다.'
  if (credit.status === 'ready') return ''
  return credit.reason ? creditMessages[credit.reason] : '이전 조회에 잔액 정보가 없습니다. ‘사용량 조회’를 눌러 갱신하세요.'
}
