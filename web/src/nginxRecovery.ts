import { useEffect, useState } from 'react'
import { scopedApi } from './stackScope'

export type NginxNode = { restarts: number; last_restart_at: string | null; observed_at: string }
export type NginxRecoveryEvent = {
  id: string
  node_id: string
  node_name: string
  observed_at: string
  restarted_at: string | null
  response_at: string | null
  restarts_before: number
  restarts_after: number
  status: 'pending' | 'recovered' | 'failed'
}

type History = { nodes: Record<string, NginxNode>; events: NginxRecoveryEvent[]; error?: boolean }
const empty: History = { nodes: {}, events: [] }

export function useNginxRecovery(stackId?: string, vpcId?: string): History {
  const [result, setResult] = useState<History & { scope: string }>()
  const scope = stackId && vpcId ? `${stackId}:${vpcId}` : undefined
  useEffect(() => {
    if (!stackId || !vpcId || !scope) return
    const requestScope = scope
    const path = scopedApi('/api/metrics/nginx-recovery?' + new URLSearchParams({ vpc_id: vpcId }), stackId)
    const controller = new AbortController()
    let timer: number | undefined
    async function poll() {
      try {
        const response = await fetch(path, { cache: 'no-store',
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(8_000)]) })
        if (response.status === 404) {
          if (!controller.signal.aborted) setResult({ ...empty, scope: requestScope })
          return
        }
        if (!response.ok) throw new Error('Nginx recovery history unavailable')
        const data: History = await response.json()
        if (!Array.isArray(data.events) || !data.nodes || typeof data.nodes !== 'object'
          || data.events.some((event) => !Number.isFinite(Date.parse(event.observed_at)))) {
          throw new Error('Invalid Nginx recovery history')
        }
        if (!controller.signal.aborted) setResult({ ...data, scope: requestScope })
      } catch {
        if (!controller.signal.aborted) setResult((previous) =>
          ({ ...(previous?.scope === requestScope ? previous : empty), scope: requestScope, error: true }))
      }
      if (!controller.signal.aborted) timer = window.setTimeout(poll, 5_000)
    }
    void poll()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [scope, stackId, vpcId])
  return result && result.scope === scope ? result : empty
}
