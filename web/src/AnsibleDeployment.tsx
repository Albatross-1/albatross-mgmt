import { useEffect, useId, useRef, useState } from 'react'
import { Play, Square } from 'lucide-react'
import { formatTime } from './time'
import { OperationFeedback } from './OperationFeedback'
import { operationGuidance } from './operationGuidance'
import type { OperationGuidance } from './operationGuidance'

import { DeploymentRuns, stageDetails } from './DeploymentRunDetails'
import type { Action, Deployment } from './DeploymentRunDetails'
import type { DeploymentObservation } from './monitoringStatus'

type Lifecycle = DeploymentObservation & {
  code: string
  can_start: boolean; can_stop: boolean
  start_block_code?: string | null; stop_block_code?: string | null
}
type DeploymentList = { source_revision: string; runs: Deployment[]; lifecycle: Lifecycle }
type SubmitRequest = { id: string; retry_of: string | null }

const lifecycleLabels: Record<string, string> = {
  absent: '가동 대상 없음', not_deployed: '가동 준비 완료', stopped: '중지 확인', running: '가동 중',
  partial: '일부 서비스만 가동', unknown: '배포 대상 확인 중', starting: '가동 실행 중', stopping: '중지 실행 중',
}
class ApiError extends Error {
  constructor(message: string, readonly status: number, readonly code?: string, readonly reasonCode?: string) { super(message) }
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
    throw new ApiError(value?.detail?.message ?? `Ansible 요청에 실패했습니다. (HTTP ${response.status})`,
      response.status, value?.detail?.code, value?.detail?.reason_code)
  }
  return response.json() as Promise<T>
}

const actionLabels = { start: '서비스 가동', stop: '서비스 중지' }

function serviceReasonCode(code: string | null | undefined, action?: Action) {
  return code === 'ec2_stopped' && action === 'stop' ? 'ec2_stopped_for_stop' : code
}

function serviceIssue(error: unknown, action?: Action): OperationGuidance {
  const fallback = { reason: 'Ansible 실행기와 연결하지 못했습니다.', next: '관리 VM의 Ansible 실행기와 연결을 확인하세요.' }
  return error instanceof ApiError
    ? operationGuidance(serviceReasonCode(error.reasonCode ?? error.code, action), error.message, error.status, fallback) : fallback
}

export function AnsibleDeployment({ stackId, active, prerequisite, observationOnly, terraformBusy, onBusyChange, onObservation }: {
  stackId?: string; active: boolean; prerequisite?: OperationGuidance; observationOnly: boolean
  terraformBusy: boolean; onBusyChange: (busy: boolean) => void
  onObservation: (value: DeploymentObservation | undefined) => void
}) {
  const base = stackId && '/api/stacks/' + encodeURIComponent(stackId) + '/ansible/deployments'
  const enabledScope = active && !prerequisite && Boolean(base)
  const storage = 'albatross-ansible-release-deployment:' + stackId
  const title = useId()
  const submitRequest = useRef<AbortController | undefined>(undefined)
  const pending = useRef<Partial<Record<Action, SubmitRequest>>>({})
  const responseVersion = useRef(0)
  const [release, setRelease] = useState<string>()
  const [runs, setRuns] = useState<Deployment[]>([])
  const [lifecycle, setLifecycle] = useState<Lifecycle>()
  const [feedbackAction, setFeedbackAction] = useState<Action>()
  const [requestError, setRequestError] = useState<OperationGuidance>()
  const [loadError, setLoadError] = useState<OperationGuidance>()
  const [submitting, setSubmitting] = useState(false)
  const run = runs[0]
  const working = run?.status === 'queued' || run?.status === 'running'
  const ownBusy = submitting || working
  const commonBlock = prerequisite ?? (!stackId ? operationGuidance('stack_unselected')
    : !active ? operationGuidance('loading')
    : submitting || submitRequest.current ? operationGuidance('submitting')
    : working ? operationGuidance('deployment_busy')
    : terraformBusy ? operationGuidance('state_busy')
    : loadError ?? (!lifecycle ? operationGuidance('loading') : undefined))
  const startBlock = commonBlock ?? (lifecycle?.can_start !== true || !release
    ? operationGuidance(lifecycle?.start_block_code ?? (observationOnly ? 'stack_observation_only' : lifecycle?.code),
      undefined, undefined, operationGuidance(release ? 'service_not_ready' : 'source_unavailable')) : undefined)
  const stopBlock = commonBlock ?? (lifecycle?.can_stop !== true
    ? operationGuidance(serviceReasonCode(lifecycle?.stop_block_code ?? (observationOnly ? 'stack_observation_only' : lifecycle?.code), 'stop'),
      undefined, undefined, operationGuidance('service_not_ready')) : undefined)

  useEffect(() => {
    onBusyChange(active && ownBusy)
    return () => onBusyChange(false)
  }, [active, ownBusy, onBusyChange])

  useEffect(() => {
    onObservation(enabledScope && !loadError && !ownBusy ? lifecycle : undefined)
  }, [enabledScope, lifecycle, loadError, onObservation, ownBusy])

  useEffect(() => {
    if (!enabledScope || !base) {
      setLifecycle(undefined)
      setLoadError(undefined)
      return
    }
    const endpoint = base
    const request = new AbortController()
    let refreshing = false
    async function refresh() {
      if (refreshing) return
      refreshing = true
      const version = responseVersion.current
      try {
        const deployments = await api<DeploymentList>(endpoint, AbortSignal.any([request.signal, AbortSignal.timeout(15_000)]))
        if (request.signal.aborted || responseVersion.current !== version) return
        setRelease(deployments.source_revision)
        setRuns(deployments.runs)
        setLifecycle(deployments.lifecycle)
        setLoadError(undefined)
      } catch (error) {
        if (!request.signal.aborted) setLoadError(serviceIssue(error))
      } finally {
        refreshing = false
      }
    }
    void refresh()
    const timer = window.setInterval(refresh, 4000)
    return () => { request.abort(); window.clearInterval(timer); submitRequest.current?.abort() }
  }, [base, enabledScope])

  function clearPending(action: Action) {
    delete pending.current[action]
    try { sessionStorage.removeItem(storage + ':' + action) } catch { /* The server outcome is already known. */ }
  }

  async function deploy(action: Action) {
    setRequestError(undefined)
    if (!base || (action === 'start' ? startBlock : stopBlock) || submitRequest.current) {
      setFeedbackAction(action)
      return
    }
    setFeedbackAction(undefined)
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
      if (!controller.signal.aborted) {
        setFeedbackAction(action)
        setRequestError(serviceIssue(error, action))
      }
    } finally {
      submitRequest.current = undefined
      setSubmitting(false)
    }
  }

  const state = working ? (run.action === 'stop' ? 'stopping' : 'starting') : lifecycle?.state
  const reason = !working && lifecycle && stageDetails[lifecycle.code]
  const stateLabel = prerequisite ? '실행 대상 미확인'
    : !working && lifecycle?.code === 'state_busy' ? '다른 작업 진행 중'
    : loadError || state === 'unknown' && reason ? '배포 대상 확인 불가'
    : lifecycleLabels[state ?? 'unknown']
  return <section className="card panel ansible-deployment" aria-labelledby={title}>
    <header className="panel-heading">
      <h2 id={title}>예시 서비스</h2>
      <div className="inventory-actions">
        <button className="btn btn-primary ops-button" type="button"
          onClick={() => void deploy('start')}>
          <Play size={14} aria-hidden="true" />서비스 가동
        </button>
        <button className="btn btn-outline ops-button" type="button"
          onClick={() => void deploy('stop')}>
          <Square size={14} aria-hidden="true" />서비스 중지
        </button>
      </div>
    </header>
    <div className="console-service-feedback">
      <OperationFeedback action={feedbackAction && actionLabels[feedbackAction]}
        guidance={requestError ?? (feedbackAction === 'start' ? startBlock : stopBlock)} />
    </div>
    <div className="panel-body ansible-run" role="status">
      <strong>{stateLabel}</strong>
      {lifecycle?.vpc_id && <> · VPC <code>{lifecycle.vpc_id}</code></>}
      {lifecycle?.observed_at && <> · <time dateTime={lifecycle.observed_at}>{formatTime(Date.parse(lifecycle.observed_at))} KST</time></>}
      {reason && !prerequisite && <p>{reason}</p>}
    </div>
    {release && <DeploymentRuns key={run?.run_id} runs={runs} registeredRevision={release} currentVpcId={lifecycle?.vpc_id} />}
  </section>
}
