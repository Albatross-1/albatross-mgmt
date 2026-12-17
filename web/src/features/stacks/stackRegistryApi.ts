import { requestJson } from '../../api/client.ts' /* 스택 등록에 필요한 client.ts 모듈을 불러온다 */
import type { ManagedStack } from './stackScope' /* stackScope에서 타입 정보만 가져온다 */

export type VpcMode = 'new' | 'existing' | 'terraform' /* 스택 등록에서 사용할 VpcMode 타입을 정의한다 */
export type VpcTemplate = { id: string; label: string; vpc_modes: VpcMode[] } /* 스택 등록에서 사용할 VpcTemplate 타입을 정의한다 */
export type DiscoveredVpc = { vpc_id: string; name: string | null; cidr_block: string | null; already_registered: boolean } /* 스택 등록에서 사용할 DiscoveredVpc 타입을 정의한다 */

export type StackRegistration = { /* 스택 등록에서 사용할 StackRegistration 타입을 정의한다 */
  display_name: string /* 표시 이름 항목에 대응하는 값을 지정한다 */
  region: string /* 리전 항목에 대응하는 값을 지정한다 */
} & ({ vpc_mode?: never; vpc_id?: never } | { vpc_mode: 'existing'; vpc_id: string }) /* 새 스택에는 아직 Terraform 구성이나 VPC가 없다 */

const root = '/api/stacks' /* 루트를 현재 값에 맞춰 구성한다 */

async function request<T>(path: string, signal: AbortSignal, fallback: string, options?: RequestInit): Promise<T> { /* 경로, 신호를 받아 스택 등록의 request 작업을 처리한다 */
  return requestJson<T>(root + path, fallback, { ...options, signal, networkError: fallback, invalidResponse: fallback }) /* 스택 등록 처리 결과를 호출부에 반환한다 */
} /* request의 처리 범위를 닫는다 */

export async function readVpcRegions(signal: AbortSignal, terraformOnly = false) { /* 스택 등록에서 VPC 리전 목록을 읽는다 */
  const fallback = 'AWS 리전 목록을 불러오지 못했습니다.' /* 스택 등록의 fallback을 정한다 */
  const { regions } = await request<{ regions: string[] }>(terraformOnly ? '/vpc-regions?terraform_only=true' : '/vpc-regions', signal, fallback) /* 비동기 작업을 마친 뒤 리전 목록을 받는다 */
  if (!Array.isArray(regions) || regions.some((region) => typeof region !== 'string' || !region)) throw new Error(fallback) /* 스택 등록 값의 자료형을 검사한다 */
  return regions /* 리전 목록을 호출부에 반환한다 */
} /* readVpcRegions의 처리 범위를 닫는다 */

export async function readVpcTemplates(signal: AbortSignal) { /* 스택 등록에서 vpc_templates을 읽는다 */
  const fallback = 'Terraform 구성 목록을 불러오지 못했습니다.' /* 스택 등록의 fallback을 정한다 */
  const { configurations } = await request<{ configurations: VpcTemplate[] }>('/templates', signal, fallback) /* 비동기 작업을 마친 뒤 configurations을 받는다 */
  if (!Array.isArray(configurations) || configurations.some((item) => !item || typeof item.id !== 'string' /* 스택 등록 값의 자료형을 검사한다 */
    || typeof item.label !== 'string' || !Array.isArray(item.vpc_modes))) throw new Error(fallback) /* 앞 조건이 거짓이면 이 조건도 검사한다 */
  return configurations /* configurations을 호출부에 반환한다 */
} /* readVpcTemplates의 처리 범위를 닫는다 */

export async function discoverVpcs(region: string, signal: AbortSignal) { /* 리전, 신호를 받아 스택 등록의 discoverVpcs 작업을 처리한다 */
  const fallback = '이 리전의 VPC를 조회하지 못했습니다.' /* 스택 등록의 fallback을 정한다 */
  const query = new URLSearchParams({ region }) /* 스택 등록의 조회를 정한다 */
  const { vpcs } = await request<{ vpcs: DiscoveredVpc[] }>('/vpcs?' + query, signal, fallback) /* 비동기 작업을 마친 뒤 VPC 목록을 받는다 */
  if (!Array.isArray(vpcs) || vpcs.some((vpc) => !vpc || typeof vpc.vpc_id !== 'string' /* 스택 등록 값의 자료형을 검사한다 */
    || typeof vpc.already_registered !== 'boolean')) throw new Error(fallback) /* 앞 조건이 거짓이면 이 조건도 검사한다 */
  return vpcs /* VPC 목록을 호출부에 반환한다 */
} /* discoverVpcs의 처리 범위를 닫는다 */

type StackSettings = { display_name?: string; configuration_id?: string } /* 스택 등록에서 사용할 StackSettings 타입을 정의한다 */

type RemovalReview = { stack_id: string; fingerprint: string; bucket: string | null }
type RemovalConfirmation = RemovalReview & { permanent: true; plan: string | null }
export type RemovalPlan = { stack_id: string; bucket: string; digest: string; actions: string[]; imported: boolean }

function jsonMutation(method: 'POST' | 'PATCH', body: StackRegistration | StackSettings | { hidden: boolean } | RemovalReview | RemovalConfirmation) { /* method, 본문을 받아 스택 등록의 jsonMutation 작업을 처리한다 */
  return { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } /* 스택 등록 처리 결과를 호출부에 반환한다 */
} /* jsonMutation의 처리 범위를 닫는다 */

export function registerStack(input: StackRegistration, signal: AbortSignal) { /* 스택 등록에서 스택을 등록한다 */
  return request<ManagedStack>('', signal, '스택을 등록하지 못했습니다.', jsonMutation('POST', input)) /* 스택 등록 처리 결과를 호출부에 반환한다 */
} /* registerStack의 처리 범위를 닫는다 */

export function updateStack(stackId: string, input: StackSettings, signal: AbortSignal) { /* 스택 등록에서 스택을 갱신한다 */
  return request<ManagedStack>('/' + encodeURIComponent(stackId), signal, '스택 설정을 저장하지 못했습니다.', jsonMutation('PATCH', input)) /* 스택 등록 처리 결과를 호출부에 반환한다 */
} /* updateStack의 처리 범위를 닫는다 */

export async function setStackHidden(stackId: string, hidden: boolean, signal: AbortSignal) { /* 스택 등록에서 stack_hidden을 설정한다 */
  const fallback = hidden ? '스택을 숨기지 못했습니다.' : '스택을 다시 표시하지 못했습니다.' /* 조건에 맞춰 fallback을 선택한다 */
  const saved = await request<{ hidden: boolean }>('/' + encodeURIComponent(stackId) + '/visibility', signal, fallback, /* 비동기 작업을 마친 뒤 저장된을 받는다 */
    jsonMutation('PATCH', { hidden })) /* 스택 등록에서 jsonMutation을 호출한다 */
  if (saved.hidden !== hidden) throw new Error(fallback) /* saved.hidden 값이 비교 기준과 일치하는지 확인한다 */
} /* setStackHidden의 처리 범위를 닫는다 */

// 삭제 대상과 버전 목록은 서버가 검증한다. 화면에는 파일 경로나 AWS 키를 받지 않는다.
export type RemovalPreview = {
  stack_id: string
  display_name: string
  region: string
  status: 'unused' | 'destroyed'
  fingerprint: string
  backup: { bucket: string; versions: number; markers: number; removed: boolean } | null
}

function removalPath(stackId: string) {
  return '/' + encodeURIComponent(stackId) + '/deletion'
}

export async function previewRemoval(stackId: string, signal: AbortSignal) {
  const message = '삭제할 스택과 백업을 확인하지 못했습니다.'
  const item = await request<RemovalPreview>(removalPath(stackId), signal, message, { cache: 'no-store' })
  const backup = item.backup
  if (item.stack_id !== stackId || !['unused', 'destroyed'].includes(item.status)
    || !/^[a-f0-9]{64}$/.test(item.fingerprint) || (backup !== null && (
      !backup?.bucket || typeof backup.removed !== 'boolean'
      || ![backup.versions, backup.markers].every(n => Number.isSafeInteger(n) && n >= 0)
    ))) throw new Error(message)
  return item
}

export async function planRemoval(item: RemovalPreview, signal: AbortSignal) {
  const message = '전용 백업의 삭제 계획을 확인하지 못했습니다.'
  if (!item.backup || item.backup.removed) throw new Error(message)
  const plan = await request<RemovalPlan>(removalPath(item.stack_id) + '/plan', signal, message,
    jsonMutation('POST', { stack_id: item.stack_id, fingerprint: item.fingerprint, bucket: item.backup.bucket }))
  if (plan.stack_id !== item.stack_id || plan.bucket !== item.backup.bucket || !/^[a-f0-9]{64}$/.test(plan.digest)
    || !Array.isArray(plan.actions) || !plan.actions.length || !plan.actions.every(a => typeof a === 'string')) {
    throw new Error(message)
  }
  return plan
}

export async function removeStack(item: RemovalPreview, typed: string, accepted: boolean, signal: AbortSignal, plan?: RemovalPlan) {
  const message = '삭제 결과를 확인하지 못했습니다. 스택 목록을 새로고침하세요.'
  if (typed !== item.stack_id || !accepted) throw new Error('스택 ID와 영구 삭제 동의를 확인하세요.')
  if (item.backup && !item.backup.removed && (!plan || plan.stack_id !== typed || plan.bucket !== item.backup.bucket)) {
    throw new Error('삭제 계획을 확인하세요.')
  }
  const saved = await request<{ stack_id: string; deleted: boolean }>(removalPath(item.stack_id), signal, message,
    jsonMutation('POST', { stack_id: typed, permanent: true, plan: plan?.digest ?? null, fingerprint: item.fingerprint, bucket: item.backup?.bucket ?? null }))
  if (saved.stack_id !== item.stack_id || saved.deleted !== true) throw new Error(message)
}
