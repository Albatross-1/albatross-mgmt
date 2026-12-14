import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { navigate } from '../../AppShell'
import { idleRefreshMs, startPolling } from '../../observations/polling'
import { useOperationToasts } from '../../shared/operationToasts'
import { getAuditRuns, pendingRun, scanRequest } from './auditApi'
import type { AuditRun, ScanScope } from './auditApi'
import { batchNotice, beginBatch, submitScans, updateBatch } from './auditBatch'
import type { AuditBatch } from './auditBatch'

type Jobs = {
  runs?: AuditRun[]
  error?: string
  reload: () => void
  followReport: (node: string, report: string) => void
  scan: (ids: string[], scope: ScanScope) => Promise<string | undefined>
  track: (runs: AuditRun[], total?: number) => void
}
const Runs = createContext<Jobs | null>(null)

export function useAuditRuns() {
  const jobs = useContext(Runs)
  if (!jobs) throw new Error('AuditRunsProvider is missing')
  return jobs
}

function showResults(batch: AuditBatch) {
  const failed = batch.jobs.find(({ run }) => run.state === 'failed')
  navigate('audit')
  requestAnimationFrame(() => {
    const row = failed && document.getElementById(`audit-run-${failed.run.id}`)
    const target = row || document.getElementById('live-job-title')
    target?.focus({ preventScroll: true })
    target?.scrollIntoView({ block: 'center' })
  })
}

// One scoped list serves CCE, reports and all in-flight user submissions.
// Navigation keeps active submissions alive. Changing the stack unmounts this provider.
export function AuditRunsProvider({ active, children }: { active: boolean; children: ReactNode }) {
  const notify = useOperationToasts()
  const batches = useRef(new Map<string, AuditBatch>())
  const mounted = useRef(false)
  const reportUpdates = useRef(new Map<string, { source: string; until: number }>())
  const [tracking, setTracking] = useState(false)
  const [state, setState] = useState<Pick<Jobs, 'runs' | 'error'>>({})
  const [refresh, setRefresh] = useState(0)
  const [followingReport, setFollowingReport] = useState(false)
  const enabled = active || tracking || followingReport
  const reload = useCallback(() => setRefresh((value) => value + 1), [])

  const followReport = useCallback((node: string, source: string) => {
    if (!mounted.current) return
    reportUpdates.current.set(node, { source, until: Date.now() + 20_000 })
    setFollowingReport(true)
    reload()
  }, [reload])

  useLayoutEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  const publish = useCallback((batch: AuditBatch, delayed = false) => {
    const notice = batchNotice(batch, delayed)
    if (notice.status === 'pending') batches.current.set(batch.id, batch)
    else batches.current.delete(batch.id)
    notify({ ...notice, onDetails: notice.status === 'error' ? () => showResults(batch) : undefined })
  }, [notify])

  useEffect(() => {
    if (!enabled) {
      setState({})
      return
    }
    return startPolling(async (signal) => {
      let runs: AuditRun[]
      const updates = reportUpdates.current
      for (const [node, { until }] of updates) if (until <= Date.now()) updates.delete(node)
      try {
        runs = await getAuditRuns(AbortSignal.any([signal, AbortSignal.timeout(15_000)]))
      } catch (error) {
        if (signal.aborted) return
        setState((previous) => ({ ...previous, error: error instanceof Error ? error.message : '점검 상태를 조회하지 못했습니다.' }))
        for (const batch of batches.current.values()) publish(batch, true)
        setFollowingReport(updates.size > 0)
        return batches.current.size || updates.size ? 5_000 : idleRefreshMs
      }
      if (signal.aborted) return
      setState({ runs })
      if (batches.current.size) {
        const byId = new Map(runs.map((run) => [run.id, run]))
        for (const batch of batches.current.values()) publish(updateBatch(batch, byId))
        setTracking(batches.current.size > 0)
      }
      for (const [node, { source }] of updates) {
        const latest = runs.find((run) => run.node_id === node)
        if (latest?.state === 'succeeded' && latest.id !== source) updates.delete(node)
      }
      setFollowingReport(updates.size > 0)
      return batches.current.size || updates.size || runs.some(pendingRun) ? 2_000 : idleRefreshMs
    }).stop
  }, [enabled, refresh, publish])

  function track(accepted: AuditRun[], total = accepted.length) {
    if (!mounted.current || !accepted.length) return
    publish(beginBatch(accepted, total))
    setTracking(batches.current.size > 0)
    const ids = new Set(accepted.map(({ id }) => id))
    setState(({ runs }) => ({ runs: [...accepted, ...(runs ?? []).filter(({ id }) => !ids.has(id))] }))
    reload()
  }

  async function scan(ids: string[], scope: ScanScope) {
    const result = await submitScans(ids, scanRequest(scope, () => mounted.current))
    track(result.accepted, result.total)
    return result.error
  }

  return <Runs.Provider value={{ ...state, reload, scan, track, followReport }}>{children}</Runs.Provider>
}
