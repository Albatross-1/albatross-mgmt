import { useEffect, useId, useRef, useState } from 'react'
import { Play, Square } from 'lucide-react'
import { formatTime } from './time'

import { DeploymentRuns, stageDetails } from './DeploymentRunDetails'
import type { Action, Deployment } from './DeploymentRunDetails'
import type { DeploymentObservation } from './monitoringStatus'

type Lifecycle = DeploymentObservation & {
  code: string
  can_start: boolean; can_stop: boolean
}
type DeploymentList = { source_revision: string; runs: Deployment[]; lifecycle: Lifecycle }
type SubmitRequest = { id: string; retry_of: string | null }

const lifecycleLabels: Record<string, string> = {
  absent: '가동 대상 없음', not_deployed: '가동 준비 완료', stopped: '중지 확인', running: '가동 중',
  partial: '일부 서비스만 가동', unknown: '배포 대상 확인 중', starting: '가동 실행 중', stopping: '중지 실행 중',
}
class ApiError extends Error {
  constructor(message: string, readonly status: number, readonly code?: string) { super(message) }
}

async function api<T>(path: string, signal: AbortSignal, body?: object, key?: string): Promise<T> {
  const response = await fetch(path, {
    signal, cache: 'no-store', credentials: 'same-origin',
    ...(body && {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Albatross-Ansible': '1', ...(key && { 'Idempotency-Key': key }) },
      body: JSON.stringify(body),
    }),
  })
  if (!response.ok) {
    const value = await response.json().catch(() => undefined)
    throw new ApiError(value?.detail?.message ?? `Ansible 요청에 실패했습니다. (HTTP ${response.status})`, response.status, value?.detail?.code)
  }
  return response.json() as Promise<T>
}

function message(error: unknown) {
  return error instanceof ApiError ? error.message : 'Ansible 실행기와 연결하지 못했습니다.'
}

export function AnsibleDeployment({ stackId, active, terraformBusy, onBusyChange, onObservation }: {
  stackId: string; active: boolean; terraformBusy: boolean; onBusyChange: (busy: boolean) => void
  onObservation: (value: DeploymentObservation | undefined) => void
}) {
  const base = '/api/stacks/' + encodeURIComponent(stackId) + '/ansible/deployments'
  const storage = 'albatross-ansible-release-deployment:' + stackId
  const title = useId()
  const submitRequest = useRef<AbortController | undefined>(undefined)
  const pending = useRef<Partial<Record<Action, SubmitRequest>>>({})
  const responseVersion = useRef(0)
  const [release, setRelease] = useState<string>()
  const [runs, setRuns] = useState<Deployment[]>([])
  const [lifecycle, setLifecycle] = useState<Lifecycle>()
  const [notice, setNotice] = useState('')
  const [loadError, setLoadError] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const run = runs[0]
  const working = run?.status === 'queued' || run?.status === 'running'
  const ownBusy = submitting || working
  const disabled = !active || loadError !== '' || !release || ownBusy || terraformBusy

  useEffect(() => {
    onBusyChange(active && ownBusy)
    return () => onBusyChange(false)
  }, [active, ownBusy, onBusyChange])

  useEffect(() => {
    onObservation(active && !loadError && !ownBusy ? lifecycle : undefined)
  }, [active, lifecycle, loadError, onObservation, ownBusy])

  useEffect(() => {
    if (!active) return
    const request = new AbortController()
    let refreshing = false
    async function refresh() {
      if (refreshing) return
      refreshing = true
      const version = responseVersion.current
      try {
        const deployments = await api<DeploymentList>(base, request.signal)
        if (request.signal.aborted || responseVersion.current !== version) return
        setRelease(deployments.source_revision)
        setRuns(deployments.runs)
        setLifecycle(deployments.lifecycle)
        setLoadError('')
      } catch (error) {
        if (!request.signal.aborted) setLoadError(message(error))
      } finally {
        refreshing = false
      }
    }
    void refresh()
    const timer = window.setInterval(refresh, 4000)
    return () => { request.abort(); window.clearInterval(timer); submitRequest.current?.abort() }
  }, [base, active])

  function clearPending(action: Action) {
    delete pending.current[action]
    try { sessionStorage.removeItem(storage + ':' + action) } catch { /* The server outcome is already known. */ }
  }

  async function deploy(action: Action) {
    if (disabled || submitRequest.current || !(action === 'start' ? lifecycle?.can_start : lifecycle?.can_stop)) return
    const controller = new AbortController()
    submitRequest.current = controller
    const actionStorage = storage + ':' + action
    if (!pending.current[action]) {
      try { pending.current[action] = JSON.parse(sessionStorage.getItem(actionStorage) ?? 'null') ?? undefined }
      catch { /* A new key can be generated if storage is unavailable. */ }
    }
    const latest = runs[0]
    const request = pending.current[action] ?? {
      id: crypto.randomUUID(),
      retry_of: latest?.status === 'failed' && latest.action === action
        && latest.vpc_id === lifecycle?.vpc_id ? latest.run_id : null,
    }
    pending.current[action] = request
    try { sessionStorage.setItem(actionStorage, JSON.stringify(request)) } catch { /* The current tab retains the key. */ }
    setSubmitting(true)
    setNotice('')
    try {
      const result = await api<Deployment>(base, controller.signal, { action, retry_of: request.retry_of }, request.id)
      clearPending(action)
      if (!controller.signal.aborted) {
        responseVersion.current++
        setRuns((previous) => [result, ...previous.filter((run) => run.run_id !== result.run_id)]
          .sort((a, b) => b.created_at.localeCompare(a.created_at)))
      }
    } catch (error) {
      if (error instanceof ApiError && error.status < 500) clearPending(action)
      if (!controller.signal.aborted) setNotice(message(error))
    } finally {
      submitRequest.current = undefined
      setSubmitting(false)
    }
  }

  const state = working ? (run.action === 'stop' ? 'stopping' : 'starting') : lifecycle?.state
  const reason = !working && lifecycle && stageDetails[lifecycle.code]
  return <section className="card panel ansible-deployment" aria-labelledby={title}>
    <header className="panel-heading">
      <h2 id={title}>예시 서비스</h2>
      <div className="inventory-actions">
        <button className="btn btn-primary ops-button" type="button"
          disabled={disabled || !lifecycle?.can_start} onClick={() => void deploy('start')}>
          <Play size={14} aria-hidden="true" />서비스 가동
        </button>
        <button className="btn btn-outline ops-button" type="button"
          disabled={disabled || !lifecycle?.can_stop} onClick={() => void deploy('stop')}>
          <Square size={14} aria-hidden="true" />서비스 중지
        </button>
      </div>
    </header>
    <div className="panel-body ansible-run" role="status">
      <strong>{lifecycleLabels[state ?? 'unknown']}</strong>
      {lifecycle?.vpc_id && <> · VPC <code>{lifecycle.vpc_id}</code></>}
      {lifecycle?.observed_at && <> · <time dateTime={lifecycle.observed_at}>{formatTime(Date.parse(lifecycle.observed_at))} KST</time></>}
      {reason && <p>{reason}</p>}
    </div>
    {notice && <p className="panel-body" role="alert">{notice}</p>}
    {loadError && <p className="panel-body" role="alert">{loadError}</p>}
    {release && <DeploymentRuns key={run?.run_id} runs={runs} registeredRevision={release} />}
  </section>
}
