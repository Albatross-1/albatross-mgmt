import { scopedApi } from './stackScope'
import { useEffect, useState } from 'react'

export type AlbEdge = {
  arn: string
  name: string
  subnet_ids?: string[]
  scheme?: string
  state?: string
  listeners: {
    arn?: string
    protocol: string
    port: number
    routes: { id: string; priority?: number | null; paths: string[]; hosts: string[]; other_conditions: string[]; default: boolean; forward: { group_arn: string; weight: number | null }[] }[]
  }[]
  groups: { arn: string; name: string; port: number; target_type: string }[]
}

export type AlbTarget = {
  id: string
  port: number | null
  node_id: string | null
  zone: string | null
  state: string
  reason?: string | null
}

export type TrafficSnapshot = {
  source: 'aws-elbv2'
  vpc_id: string | null
  collected_at: string
  edges: AlbEdge[]
  health: { group_arn: string; targets: AlbTarget[] }[]
  probes: {
    edge_arn: string
    path: string
    outcome: 'observed' | 'unidentified' | 'unreachable'
    started_at?: string | null
    status_code: number | null
    node_id: string | null
    database_state: 'connected' | 'unavailable' | 'unidentified' | null
    database_node_id: string | null
  }[]
  probe_error: string | null
  example_origin?: string | null
}

export type TrafficState = { snapshot?: TrafficSnapshot; error?: string }

export function useAlbTraffic(vpcId?: string, refresh = 0): TrafficState {
  const [state, setState] = useState<TrafficState>({})

  useEffect(() => {
    setState((previous) => previous.snapshot && previous.snapshot.vpc_id === vpcId ? previous : {})
    if (!vpcId) return
    const controller = new AbortController()
    let timer: number | undefined

    async function load() {
      try {
        const response = await fetch(scopedApi('/api/traffic/alb'), {
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]), cache: 'no-store',
        })
        const payload = await response.json().catch(() => null)
        if (!response.ok) throw new Error(payload?.detail?.message ?? 'ALB 상태를 조회하지 못했습니다.')
        if (payload?.source !== 'aws-elbv2' || !Array.isArray(payload.edges) || !Array.isArray(payload.health) || !Array.isArray(payload.probes)) {
          throw new Error('ALB 응답 형식을 확인하세요.')
        }
        if (!controller.signal.aborted) setState(payload.vpc_id === vpcId ? { snapshot: payload } : {})
      } catch (error) {
        if (!controller.signal.aborted) setState({ error: error instanceof Error ? error.message : 'ALB 상태를 조회하지 못했습니다.' })
      }
      if (!controller.signal.aborted) timer = window.setTimeout(load, 5_000)
    }
    void load()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [vpcId, refresh])

  if (state.snapshot && state.snapshot.vpc_id !== vpcId) return {}
  return state
}
