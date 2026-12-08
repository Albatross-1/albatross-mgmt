import type { ManagedStack } from './stackScope'

export type VpcMode = 'new' | 'existing'
export type VpcTemplate = { id: string; label: string; vpc_modes: VpcMode[] }
export type DiscoveredVpc = { vpc_id: string; name: string | null; cidr_block: string | null; already_registered: boolean }

export type StackRegistration = {
  display_name: string
  region: string
  vpc_mode: VpcMode
  configuration_id?: string
  vpc_id?: string
}

const root = '/api/stacks'

async function request<T>(path: string, signal: AbortSignal, fallback: string, options?: RequestInit): Promise<T> {
  const response = await fetch(root + path, { cache: 'no-store', ...options, signal }).catch(() => {
    throw new Error(fallback)
  })
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = data?.detail
    const message = typeof detail === 'string' ? detail : detail?.message
    throw new Error(typeof message === 'string' && message ? message : fallback)
  }
  if (!data) throw new Error(fallback)
  return data as T
}

export async function readVpcRegions(signal: AbortSignal) {
  const fallback = 'AWS 리전 목록을 불러오지 못했습니다.'
  const { regions } = await request<{ regions: string[] }>('/vpc-regions', signal, fallback)
  if (!Array.isArray(regions) || regions.some((region) => typeof region !== 'string' || !region)) throw new Error(fallback)
  return regions
}

export async function readVpcTemplates(signal: AbortSignal) {
  const fallback = 'Terraform 구성 목록을 불러오지 못했습니다.'
  const { configurations } = await request<{ configurations: VpcTemplate[] }>('/templates', signal, fallback)
  if (!Array.isArray(configurations) || configurations.some((item) => !item || typeof item.id !== 'string'
    || typeof item.label !== 'string' || !Array.isArray(item.vpc_modes))) throw new Error(fallback)
  return configurations
}

export async function discoverVpcs(region: string, signal: AbortSignal) {
  const fallback = '이 리전의 VPC를 조회하지 못했습니다.'
  const query = new URLSearchParams({ region })
  const { vpcs } = await request<{ vpcs: DiscoveredVpc[] }>('/vpcs?' + query, signal, fallback)
  if (!Array.isArray(vpcs) || vpcs.some((vpc) => !vpc || typeof vpc.vpc_id !== 'string'
    || typeof vpc.already_registered !== 'boolean')) throw new Error(fallback)
  return vpcs
}

type StackSettings = { display_name?: string; configuration_id?: string }

function jsonMutation(method: 'POST' | 'PATCH', body: StackRegistration | StackSettings | { hidden: boolean }) {
  return { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
}

export function registerStack(input: StackRegistration, signal: AbortSignal) {
  return request<ManagedStack>('', signal, 'VPC를 등록하지 못했습니다.', jsonMutation('POST', input))
}

export function updateStack(stackId: string, input: StackSettings, signal: AbortSignal) {
  return request<ManagedStack>('/' + encodeURIComponent(stackId), signal, 'VPC 설정을 저장하지 못했습니다.', jsonMutation('PATCH', input))
}

export async function setStackHidden(stackId: string, hidden: boolean, signal: AbortSignal) {
  const fallback = hidden ? 'VPC를 숨기지 못했습니다.' : 'VPC를 다시 표시하지 못했습니다.'
  const saved = await request<{ hidden: boolean }>('/' + encodeURIComponent(stackId) + '/visibility', signal, fallback,
    jsonMutation('PATCH', { hidden }))
  if (saved.hidden !== hidden) throw new Error(fallback)
}
