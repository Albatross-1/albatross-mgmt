import { managementFetch } from '../api/client.ts'
import { useEffect, useRef, useState } from 'react'
import { startPolling } from './polling'
import { newlyObservedRequests, parseRequestActivity } from './requestActivity'
import type { RequestActivitySnapshot } from './requestActivity'

const interval = 10_000
type Activity = { snapshot?: RequestActivitySnapshot; recentNodes?: ReadonlySet<string>; failed?: boolean }

export function useRequestActivity(active: boolean, stackId?: string, vpcId?: string, version = 0, refreshRequest = 0) {
  const scope = JSON.stringify([stackId, vpcId, version])
  const lastObservation = useRef<{ scope: string; snapshot: RequestActivitySnapshot } | undefined>(undefined)
  const [state, setState] = useState<{ scope: string; activity: Activity }>()
  useEffect(() => {
    if (!active || !stackId || !vpcId) return
    let latest = lastObservation.current?.scope === scope ? lastObservation.current.snapshot : undefined
    const url = '/api/stacks/' + encodeURIComponent(stackId) + '/request-activity'
    return startPolling(async (signal) => {
      const started = performance.now()
      try {
        const response = await managementFetch(url, { signal: AbortSignal.any([signal, AbortSignal.timeout(15_000)]) })
        if (signal.aborted) return
        if (response.status === 404) {
          lastObservation.current = undefined
          setState(undefined)
          return
        }
        if (!response.ok) throw new Error('Request activity unavailable')
        const snapshot = parseRequestActivity(await response.json(), stackId, vpcId)
        if (signal.aborted) return
        if (!snapshot) throw new Error('Unexpected request activity scope or response')
        if (!latest || snapshot.collectedAt >= latest.collectedAt) {
          setState({ scope, activity: { snapshot, recentNodes: newlyObservedRequests(snapshot, latest) } })
          lastObservation.current = { scope, snapshot }
          latest = snapshot
        }
      } catch {
        if (!signal.aborted) setState({ scope, activity: { failed: true } })
      }
      return Math.max(1_000, interval - (performance.now() - started))
    }).stop
  }, [active, scope, stackId, vpcId, refreshRequest])

  return active && state?.scope === scope ? state.activity : undefined
}
