import { requestJson } from '../api/client.ts'
import { scopedApi } from '../features/stacks/stackScope'
import { startPolling } from './polling'
import { useEffect, useState } from 'react'
import { parseMonitoring, parseNodeMonitoring } from '../features/monitoring/monitoringStatus'
import type { MonitoringObservation, NodeMonitoring } from '../features/monitoring/monitoringStatus'

export type ServiceObservation = {
  node_id: string
  name: string
  state: 'healthy' | 'unhealthy' | 'unknown'
  kind: 'service' | 'collector'
}

type HealthState = {
  vpcId?: string
  servicesByNode: Map<string, ServiceObservation[]>
  collectedAt?: number
  error?: string
  byZone: Map<string, MonitoringObservation>
  byNode: Map<string, NodeMonitoring>
}

export const healthPollInterval = 5_000
const emptyHealth: HealthState = { servicesByNode: new Map(), byZone: new Map(), byNode: new Map() }

function observations<T>(value: unknown, parse: (entry: unknown) => T | undefined) {
  const result = new Map<string, T>()
  if (value && typeof value === 'object') {
    for (const [key, entry] of Object.entries(value)) {
      const observation = parse(entry)
      if (observation) result.set(key, observation)
    }
  }
  return result
}

async function fetchServiceHealth(signal: AbortSignal, stackId?: string): Promise<HealthState> {
  const payload = await requestJson<{
    services: ServiceObservation[]; source: string; collected_at: string; stack_id?: string; vpc_id?: string
    az_status?: unknown; node_status?: unknown
  }>(scopedApi('/api/metrics/service-health', stackId), '서비스 상태를 조회하지 못했습니다.', { signal })
  if (payload?.source !== 'prometheus' || !Array.isArray(payload.services) || (stackId && payload.stack_id !== stackId)) {
    throw new Error('관리 API의 헬스체크 응답 형식을 확인하세요.')
  }

  const servicesByNode = new Map<string, ServiceObservation[]>()
  for (const entry of payload.services) {
    const kind = entry?.kind ?? (stackId ? undefined : 'service')
    if (typeof entry?.node_id !== 'string' || typeof entry.name !== 'string'
      || !['healthy', 'unhealthy', 'unknown'].includes(entry.state) || (kind !== 'service' && kind !== 'collector')) {
      throw new Error('관리 API의 헬스체크 응답 형식을 확인하세요.')
    }
    const services = servicesByNode.get(entry.node_id) ?? []
    services.push({ ...entry, kind })
    servicesByNode.set(entry.node_id, services)
  }
  const collectedAt = Date.parse(payload.collected_at)
  return { servicesByNode, vpcId: typeof payload.vpc_id === 'string' ? payload.vpc_id : undefined, collectedAt: Number.isFinite(collectedAt) ? collectedAt : undefined,
    byZone: observations(payload.az_status, parseMonitoring), byNode: observations(payload.node_status, parseNodeMonitoring) }
}

export function useServiceHealth(active: boolean, stackId?: string, version = 0): HealthState {
  const scope = JSON.stringify([stackId, version])
  const [state, setState] = useState<{ scope: string; value: HealthState }>()

  useEffect(() => {
    if (!active) {
      setState(undefined)
      return
    }
    return startPolling(async (signal) => {
      try {
        const next = await fetchServiceHealth(AbortSignal.any([signal, AbortSignal.timeout(15_000)]), stackId)
        if (!signal.aborted) setState({ scope, value: next })
      } catch (error) {
        if (!signal.aborted) {
          const message = error instanceof Error ? error.message : '서비스 상태를 조회하지 못했습니다.'
          setState({ scope, value: { ...emptyHealth, error: message } })
        }
      }
      return healthPollInterval
    }).stop
  }, [active, scope, stackId])

  return active && state?.scope === scope ? state.value : emptyHealth
}

export function healthForVpc(health: HealthState, vpcId?: string): HealthState {
  return health.vpcId && health.vpcId !== vpcId ? emptyHealth : health
}
