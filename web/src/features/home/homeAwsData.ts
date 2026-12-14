import { managementFetch } from '../../api/client.ts'
const countKeys = ['vpcs', 'subnets', 'ec2_running', 'ec2_other', 'nat_gateways', 'load_balancers'] as const
export type ResourceCounts = Record<typeof countKeys[number], number | null>
export type ResourceRegion = { region: string; collected_at: string | null; counts: ResourceCounts | null }

const usageLabels = ['service', 'usage_type', 'operation', 'region', 'unit', 'free_tier_type'] as const
const usageAmounts = ['actual_usage', 'forecast_usage', 'limit'] as const
export type FreeTierUsage = Record<typeof usageLabels[number], string | null> & Record<typeof usageAmounts[number], number | null>
export type FreeTierCredit = { status: 'ready'; remaining_amount: number; currency: string; collected_at: string }
  | { status: 'unavailable' }
export type FreeTierSnapshot = { billing_month: string; collected_at: string | null; usages: FreeTierUsage[]; credit?: FreeTierCredit }

export class HomeAwsRequestError extends Error {
  readonly status: number
  readonly code?: string

  constructor(status: number, code?: string) {
    super('AWS home request failed')
    this.status = status
    this.code = code
  }
}

export class HomeAwsResponseError extends Error {}

export function storedFreeTierError(error: unknown) {
  if (error instanceof HomeAwsResponseError) return '저장된 사용량 응답 형식을 확인하지 못했습니다.'
  const code = error instanceof HomeAwsRequestError ? error.code : undefined
  switch (code) {
    case 'FREE_TIER_ACCOUNT_UNCONFIGURED': return '무료 한도를 조회할 AWS 계정이 등록되지 않았습니다.'
    case 'FREE_TIER_ACCOUNT_MISMATCH': return '연결된 AWS 계정과 등록된 계정이 다릅니다.'
    case 'FREE_TIER_CACHE_UNAVAILABLE': return '저장된 무료 한도 기록에 접근할 수 없습니다.'
    case 'FREE_TIER_DISABLED': return '이 환경에서는 무료 한도 기록을 조회할 수 없습니다.'
    default: return '저장된 사용량을 불러오지 못했습니다. 연결 상태를 확인해 주세요.'
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function isTimestamp(value: unknown): value is string {
  return typeof value === 'string' && Number.isFinite(Date.parse(value))
}

function isCount(value: unknown): value is number | null {
  return value === null || typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
}

function isAmount(value: unknown): value is number | null {
  return value === null || typeof value === 'number' && Number.isFinite(value) && value >= 0
}

function isRegion(value: unknown): value is ResourceRegion {
  if (!isRecord(value) || typeof value.region !== 'string' || !value.region) return false
  const { collected_at, counts } = value
  if (value.status === 'unavailable') return counts === null && (collected_at === null || isTimestamp(collected_at))
  return value.status === 'ready' && isTimestamp(collected_at) && isRecord(counts) && countKeys.every((key) => isCount(counts[key]))
}

function isUsage(value: unknown): value is FreeTierUsage {
  return isRecord(value)
    && usageLabels.every((key) => value[key] === null || typeof value[key] === 'string')
    && usageAmounts.every((key) => isAmount(value[key]))
}

function parseFreeTierCredit(value: unknown): FreeTierCredit | undefined {
  if (!isRecord(value)) return undefined
  const { status, remaining_amount, currency, collected_at } = value
  if (status === 'ready' && typeof remaining_amount === 'number' && isAmount(remaining_amount)
    && typeof currency === 'string' && /^[A-Z]{3}$/.test(currency) && isTimestamp(collected_at)) {
    return { status, remaining_amount, currency, collected_at }
  }
  return { status: 'unavailable' }
}

export function parseHomeResources(value: unknown): ResourceRegion[] {
  if (!isRecord(value) || !Array.isArray(value.regions) || !value.regions.every(isRegion)) throw new Error('Invalid AWS resource summary')
  return value.regions
}

export function parseFreeTierSnapshot(value: unknown): FreeTierSnapshot {
  if (!isRecord(value) || typeof value.billing_month !== 'string' || !/^\d{4}-(0[1-9]|1[0-2])$/.test(value.billing_month)
    || !Array.isArray(value.usages) || !value.usages.every(isUsage)) throw new HomeAwsResponseError('Invalid AWS Free Tier snapshot')
  const { billing_month, collected_at, usages } = value
  if (value.status === 'not_collected' && collected_at === null && usages.length === 0) return { billing_month, collected_at, usages }
  if (value.status === 'ready' && isTimestamp(collected_at)) {
    const credit = parseFreeTierCredit(value.credit)
    return { billing_month, collected_at, usages, ...(credit && { credit }) }
  }
  throw new HomeAwsResponseError('Invalid AWS Free Tier collection state')
}

async function getJson(path: string, signal: AbortSignal, method: 'GET' | 'POST' = 'GET') {
  const timeout = AbortSignal.timeout(method === 'POST' ? 45_000 : 15_000)
  const response = await managementFetch(path, { method, signal: AbortSignal.any([signal, timeout]) })
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => undefined)
    const detail = isRecord(body) ? body.detail : undefined
    const code = isRecord(detail) && typeof detail.code === 'string' ? detail.code : undefined
    throw new HomeAwsRequestError(response.status, code)
  }
  return (response.json() as Promise<unknown>).catch((error) => {
    if (signal.aborted || timeout.aborted) throw error
    throw new HomeAwsResponseError('Invalid AWS home JSON')
  })
}

export async function fetchHomeResources(signal: AbortSignal) {
  return parseHomeResources(await getJson('/api/aws/resources/summary', signal))
}

export async function fetchStoredFreeTierUsage(signal: AbortSignal) {
  return parseFreeTierSnapshot(await getJson('/api/aws/free-tier-usage', signal))
}

export async function refreshFreeTierUsage(signal: AbortSignal) {
  return parseFreeTierSnapshot(await getJson('/api/aws/free-tier-usage/refresh', signal, 'POST'))
}
