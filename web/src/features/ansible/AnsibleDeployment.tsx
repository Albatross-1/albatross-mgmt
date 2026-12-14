import { ApiError, jsonPost, requestJson } from '../../api/client.ts'
import { useEffect, useEffectEvent, useId, useRef, useState } from 'react'
import { Play, Square } from 'lucide-react'
import { formatTime } from '../../utils/time'
import { ResourceMark } from '../../components/visuals'
import type { Tone } from '../../components/visuals'
import { LoadingRows } from '../../components/PanelLoading'
import { OperationFeedback } from '../../components/OperationFeedback'
import { idleRefreshMs, startPolling } from '../../observations/polling'
import { operationGuidance } from '../../operationGuidance'
import type { OperationGuidance } from '../../operationGuidance'
import { serviceOutcome } from '../../shared/operationJobNotices'
import { useOperationToasts } from '../../shared/operationToasts'

import { AppDeliveryPanel, DeliveryPlaceholder } from './AppDeliveryPanel'
import type { Delivery } from './appDelivery'
import { DeploymentRuns, stageDetails } from './DeploymentRunDetails'
import type { Action, Deployment } from './DeploymentRunDetails'
import type { DeploymentObservation } from '../monitoring/monitoringStatus'

type Lifecycle = DeploymentObservation & {
  code: string
  can_start: boolean; can_stop: boolean
  start_block_code?: string | null; stop_block_code?: string | null
}
type DeploymentList = { delivery?: Delivery; stack_id: string; previous_count?: number; source_revision: string; runs: Deployment[]; lifecycle: Lifecycle }
type SubmitRequest = { id: string; retry_of: string | null }

const lifecycleLabels: Record<string, string> = {
  updating: '앱 배포 중', absent: '가동 대상 없음', not_deployed: '가동 준비 완료', stopped: '중지 확인', running: '가동 중',
  partial: '일부 서비스만 가동', unknown: '배포 대상 확인 중', starting: '가동 실행 중', stopping: '중지 실행 중',
}
async function api<T>(path: string, signal: AbortSignal, body?: object, key?: string): Promise<T> {
  return requestJson<T>(path, 'Ansible 요청에 실패했습니다.', {
    signal, ...(body && jsonPost(body, key, { 'X-Albatross-Ansible': '1' })),
  })
}

const actionLabels = { start: '서비스 가동', stop: '서비스 중지' }
const activePollMs = 1_000

function isWorking(run?: Deployment) {
  return run?.status === 'queued' || run?.status === 'running'
}

function serviceReasonCode(code: string | null | undefined, action?: Action) {
  return code === 'ec2_stopped' && action === 'stop' ? 'ec2_stopped_for_stop' : code
}

function serviceIssue(error: unknown, action?: Action): OperationGuidance {
  const fallback = { reason: 'Ansible 실행기와 연결하지 못했습니다.', next: '관리 VM의 Ansible 실행기와 연결을 확인하세요.' }
  return error instanceof ApiError
    ? operationGuidance(serviceReasonCode(error.reasonCode ?? error.code, action), error.message, error.status, fallback) : fallback
}

export function AnsibleDeployment({ stackId, vpcId, subtitle, refresh, active, prerequisite, observationOnly, terraformBusy, onBusyChange, onObservation, onViewRun }: {
  stackId?: string; vpcId?: string; subtitle?: string; refresh: number; active: boolean; prerequisite?: OperationGuidance; observationOnly: boolean
  terraformBusy: boolean; onBusyChange: (busy: boolean) => void
  onObservation: (value: DeploymentObservation | undefined) => void; onViewRun: (runId: string) => void
}) {
  const base = stackId && '/api/stacks/' + encodeURIComponent(stackId) + '/ansible/deployments'
  const enabledScope = active && !prerequisite && Boolean(base)
  const storage = 'albatross-ansible-release-deployment:' + stackId
  const title = useId()
  const notify = useOperationToasts()
  const [ownedRun, setOwnedRun] = useState<string>()
  const pollEnabled = (active || Boolean(ownedRun)) && !prerequisite && Boolean(base)
  const submitRequest = useRef<AbortController | undefined>(undefined)
  const pending = useRef<Partial<Record<Action, SubmitRequest>>>({})
  const responseVersion = useRef(0)
  const activeRun = useRef<string | undefined>(undefined)
  const refreshStatus = useRef<() => void>(() => {})
  const [delivery, setDelivery] = useState<Delivery>()
  const [release, setRelease] = useState<string>()
  const [runs, setRuns] = useState<Deployment[]>([])
  const [previousCount, setPreviousCount] = useState(0)
  const [lifecycle, setLifecycle] = useState<Lifecycle>()
  const [feedbackAction, setFeedbackAction] = useState<Action>()
  const [requestError, setRequestError] = useState<OperationGuidance>()
  const [loadError, setLoadError] = useState<OperationGuidance>()
  const [submitting, setSubmitting] = useState(false)
  const finishOwned = useEffectEvent((ready: Deployment) => {
    if (ready.run_id !== ownedRun || ready.stack_id !== stackId || (ready.vpc_id && ready.vpc_id !== vpcId)) return
    const outcome = serviceOutcome(ready)
    if (!outcome) return
    notify({ ...outcome, id: 'service:' + ready.run_id, subtitle,
      onDetails: outcome.status === 'error' ? () => onViewRun(ready.run_id) : undefined })
    if (!active) setRuns((previous) => previous.map((item) => item.run_id === ready.run_id ? ready : item))
    setOwnedRun(undefined)
  })
  const run = runs[0]
  useEffect(() => () => submitRequest.current?.abort(), [])
  useEffect(() => {
    if (run) finishOwned(run)
  }, [ownedRun, run])
  const working = isWorking(run)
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

  const stoppingVpc = working && run?.action === 'stop' ? run.vpc_id : undefined
  useEffect(() => {
    if (!enabledScope) {
      onObservation(undefined)
    } else if (stoppingVpc) {
      onObservation({ state: 'stopping', vpc_id: stoppingVpc, observed_at: null })
    } else {
      onObservation(!loadError && (!ownBusy || lifecycle?.state === 'stopped') ? lifecycle : undefined)
    }
  }, [enabledScope, lifecycle, loadError, onObservation, ownBusy, stoppingVpc])

  useEffect(() => {
    if (!pollEnabled || !base) {
      setDelivery(undefined)
      setLifecycle(undefined)
      setLoadError(undefined)
      return
    }
    const endpoint = base
    let detailsAvailable = true
    const poll = startPolling(async (signal) => {
      if (submitRequest.current) return idleRefreshMs
      const version = responseVersion.current
      const requestSignal = AbortSignal.any([signal, AbortSignal.timeout(15_000)])
      const current = detailsAvailable ? activeRun.current : undefined
      const obsolete = () => signal.aborted || responseVersion.current !== version
      try {
        if (current) {
          const deployment = await api<Deployment>(endpoint + '/' + encodeURIComponent(current), requestSignal)
          if (obsolete()) return idleRefreshMs
          if (deployment.stack_id !== stackId || deployment.run_id !== current) throw new Error('Deployment scope changed')
          if (isWorking(deployment)) {
            setRuns((previous) => previous.map((run) => run.run_id === current ? deployment : run))
            setLoadError(undefined)
            return activePollMs
          }
          finishOwned(deployment)
          // The history and the verified lifecycle need to advance together.
          activeRun.current = undefined
          return 0
        }
        const deployments = await api<DeploymentList>(endpoint + '?latest_only=true', requestSignal)
        if (obsolete()) return idleRefreshMs
        if (deployments.stack_id !== stackId || deployments.runs.some((item) => item.stack_id !== stackId)) {
          throw new Error('Deployment scope changed')
        }
        setPreviousCount(deployments.previous_count ?? Math.max(0, deployments.runs.length - 1))
        const latest = deployments.runs[0]
        activeRun.current = isWorking(latest) ? latest.run_id : undefined
        setRelease(deployments.source_revision)
        setDelivery(deployments.delivery)
        setRuns(deployments.runs)
        setLifecycle(deployments.lifecycle)
        setLoadError(undefined)
        return activeRun.current ? activePollMs : idleRefreshMs
      } catch (error) {
        if (obsolete()) return idleRefreshMs
        if (current && error instanceof ApiError && error.status === 404) {
          detailsAvailable = false
          return 0
        }
        setLoadError(serviceIssue(error))
        return activeRun.current ? 4_000 : idleRefreshMs
      }
    })
    refreshStatus.current = poll.refresh
    return () => {
      poll.stop()
      refreshStatus.current = () => {}
      activeRun.current = undefined
    }
  }, [base, pollEnabled, stackId])

  const lastRefresh = useRef({ refresh, terraformBusy, enabledScope })
  useEffect(() => {
    const previous = lastRefresh.current
    lastRefresh.current = { refresh, terraformBusy, enabledScope }
    if (enabledScope && previous.enabledScope && !terraformBusy && (previous.terraformBusy || refresh !== previous.refresh)) {
      refreshStatus.current()
    }
  }, [refresh, terraformBusy, enabledScope])

  function clearPending(action: Action) {
    delete pending.current[action]
    try { sessionStorage.removeItem(storage + ':' + action) } catch { /* The server outcome is already known. */ }
  }

  async function deploy(action: Action) {
    setRequestError(undefined)
    if (!base || (action === 'start' ? startBlock : stopBlock) || submitRequest.current) {
      setFeedbackAction(action)
      if (enabledScope && !ownBusy && !terraformBusy) refreshStatus.current()
      return
    }
    setFeedbackAction(undefined)
    const controller = new AbortController()
    submitRequest.current = controller
    responseVersion.current++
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
      if (!result.run_id || result.stack_id !== stackId || result.action !== action
        || (result.vpc_id && result.vpc_id !== vpcId)) throw new Error('Deployment scope changed')
      clearPending(action)
      if (!controller.signal.aborted) {
        activeRun.current = isWorking(result) ? result.run_id : undefined
        if (latest && latest.run_id !== result.run_id) setPreviousCount((count) => Math.min(19, count + 1))
        setOwnedRun(result.run_id)
        setRuns([result])
        notify({ id: 'service:' + result.run_id, title: actionLabels[action] + ' 접수', subtitle, status: 'pending' })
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
      if (!controller.signal.aborted) refreshStatus.current()
    }
  }

  const currentLifecycle = lifecycle?.vpc_id && vpcId && lifecycle.vpc_id !== vpcId ? undefined : lifecycle
  const state = working ? (run?.action === 'stop' ? 'stopping' : 'starting') : currentLifecycle?.state
  const reason = !working && currentLifecycle && stageDetails[currentLifecycle.code]
  const anotherWork = !working && currentLifecycle?.code === 'state_busy'
  const unknown = Boolean(loadError || state === 'unknown' && reason)
  const pendingStatus = enabledScope && !currentLifecycle && !unknown
  const stateLabel = prerequisite ? '실행 대상 미확인' : anotherWork ? '다른 작업 진행 중'
    : unknown ? '배포 대상 확인 불가' : lifecycleLabels[state ?? 'unknown']
  const tone: Tone = prerequisite ? 'muted' : anotherWork || pendingStatus ? 'blue' : unknown || state === 'partial' ? 'bad'
    : state === 'starting' || state === 'stopping' || state === 'updating' ? 'blue' : state === 'running' ? 'good' : 'muted'
  const shownVpc = vpcId ?? currentLifecycle?.vpc_id
  const seenAt = currentLifecycle?.observed_at
  const canShowDelivery = enabledScope && stackId && vpcId && delivery?.vpc_id === vpcId
  const deliveryPending = Boolean(enabledScope && !lifecycle && !loadError)
  const deliveryMessage = loadError ? loadError.reason : observationOnly ? '관측 전용 VPC의 배포 설정은 변경할 수 없습니다.'
    : prerequisite ? prerequisite.reason : !vpcId ? 'VPC가 준비되면 배포 설정을 확인할 수 있습니다.' : '이 VPC의 배포 설정을 확인할 수 없습니다.'
  return <section className="card panel ansible-deployment" aria-labelledby={title}>
    <header className="panel-heading ansible-service-heading">
      <div className="ansible-service-headline">
        <div className="ansible-service-title">
          <h2 id={title}>예시 서비스</h2>
          <span className={`ansible-service-state ${tone}`} role="status">
            <span aria-hidden="true"><ResourceMark status={{ tone, label: stateLabel }} /></span>{stateLabel}
          </span>
        </div>
        {(shownVpc || seenAt) && <p className="ansible-service-meta">
          {shownVpc && <span>VPC <code>{shownVpc}</code></span>}
          {seenAt && <time dateTime={seenAt}>확인 {formatTime(Date.parse(seenAt))} KST</time>}
        </p>}
      </div>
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
    {(stackId || reason || loadError) && <div className="deployment-summary">
      {!prerequisite && (reason || loadError) && <p className="ansible-state-reason" role="status">{loadError?.reason ?? reason}</p>}
      {canShowDelivery ? <AppDeliveryPanel key={stackId + ':' + vpcId} stackId={stackId} view={delivery} subtitle={subtitle}
        busy={Boolean(ownBusy || terraformBusy || loadError)}
        onChange={next => {
          responseVersion.current++
          setDelivery(next)
          refreshStatus.current()
        }} /> : stackId && <DeliveryPlaceholder pending={deliveryPending} message={deliveryMessage} />}
      {enabledScope && base && release ? <DeploymentRuns key={run?.run_id} runs={runs} registeredRevision={release}
        endpoint={base} previousCount={previousCount} currentVpcId={shownVpc} />
        : deliveryPending && <section className="deployment-latest deployment-execution-card" aria-busy="true">
          <div className="deployment-run-line"><strong>최근 가동·중지</strong></div>
          <LoadingRows label="최근 서비스 실행 조회 중" count={1} />
        </section>}
    </div>}
  </section>
}
