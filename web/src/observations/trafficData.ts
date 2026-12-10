import { scopedApi } from '../stackScope'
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
  stack_id?: string | null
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

export function useAlbTraffic(vpcId?: string, refresh = 0, {
  stackId, includeProbes = true,
}: { stackId?: string; includeProbes?: boolean } = {}): TrafficState {
  const scope = JSON.stringify([stackId, vpcId, includeProbes])
  const [state, setState] = useState<{ scope: string; result: TrafficState }>()

  useEffect(() => {
    if (!vpcId) return
    const controller = new AbortController()
    let timer: number | undefined
    const endpoint = scopedApi(includeProbes ? '/api/traffic/alb' : '/api/traffic/alb?include_probes=false', stackId)

    async function load() {
      try {
        const response = await fetch(endpoint, {
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]), cache: 'no-store',
        })
        const payload = await response.json().catch(() => null)
        if (!response.ok) throw new Error(payload?.detail?.message ?? 'ALB 상태를 조회하지 못했습니다.')
        if (payload?.source !== 'aws-elbv2' || !Array.isArray(payload.edges) || !Array.isArray(payload.health)
          || (includeProbes && !Array.isArray(payload.probes))) {
          throw new Error('ALB 응답 형식을 확인하세요.')
        }
        if (payload.vpc_id !== vpcId || (stackId && payload.stack_id && payload.stack_id !== stackId)) {
          throw new Error('ALB 응답이 선택한 VPC 또는 스택과 일치하지 않습니다.')
        }
        const snapshot: TrafficSnapshot = includeProbes ? payload : { ...payload, probes: [], probe_error: null }
        if (!controller.signal.aborted) setState({ scope, result: { snapshot } })
      } catch (error) {
        if (!controller.signal.aborted) {
          const message = error instanceof Error ? error.message : 'ALB 상태를 조회하지 못했습니다.'
          setState((previous) => ({
            scope, result: { error: message, snapshot: !includeProbes && previous?.scope === scope ? previous.result.snapshot : undefined },
          }))
        }
      }
      if (!controller.signal.aborted) timer = window.setTimeout(load, 5_000)
    }
    void load()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [vpcId, refresh, scope, stackId, includeProbes])

  return vpcId && state?.scope === scope ? state.result : {}
}
