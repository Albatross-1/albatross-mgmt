import { scopedApi } from './stackScope'
import { useEffect, useState } from 'react'
import { parseMonitoring, parseNodeMonitoring } from './monitoringStatus'
import type { MonitoringObservation, NodeMonitoring } from './monitoringStatus'

export type ServiceObservation = {
  node_id: string
  name: string
  state: 'healthy' | 'unhealthy' | 'unknown'
  kind: 'service' | 'collector'
}

type HealthState = {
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
  const response = await fetch(scopedApi('/api/metrics/service-health', stackId), { signal, cache: 'no-store' })
  const payload = await response.json().catch(() => null)
  if (!response.ok) {
    const message = payload?.detail?.message
    throw new Error(typeof message === 'string' ? message : '서비스 상태를 조회하지 못했습니다.')
  }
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
  return { servicesByNode, collectedAt: Number.isFinite(collectedAt) ? collectedAt : undefined,
    byZone: observations(payload.az_status, parseMonitoring), byNode: observations(payload.node_status, parseNodeMonitoring) }
}

export function useServiceHealth(active: boolean, stackId?: string): HealthState {
  const [state, setState] = useState<HealthState>(emptyHealth)

  useEffect(() => {
    if (!active) {
      setState(emptyHealth)
      return
    }

    const controller = new AbortController()
    let timer: number | undefined
    async function load() {
      try {
        const next = await fetchServiceHealth(controller.signal, stackId)
        if (!controller.signal.aborted) setState(next)
      } catch (error) {
        if (!controller.signal.aborted) {
          const message = error instanceof Error ? error.message : '서비스 상태를 조회하지 못했습니다.'
          setState({ ...emptyHealth, error: message })
        }
      }
      if (!controller.signal.aborted) timer = window.setTimeout(load, healthPollInterval)
    }
    void load()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [active, stackId])

  return state
}
