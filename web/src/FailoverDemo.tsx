import { ChevronDown, CircleCheck, CircleHelp, CircleX, Clock3 } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import { resultLabel, resultSteps } from './failoverPresentation'
import { canStartDemo, sameFailoverScope } from './failoverScope'
import type { DemoAction as Kind, FailoverScope, Workload } from './failoverScope'
import { formatTime } from './time'
import { operationPollInterval, startPolling } from './observations/polling'

export type { Workload } from './failoverScope'
type Phase = 'requested' | 'running' | 'restoring' | 'completed' | 'unverified' | 'failed'
export type DemoNode = { id: string; name: string; zone: string }
type Node = DemoNode
type Evidence = { node: Node; http_status: number; requested_at: string }
export type DemoWrite = { node: Node; via: Node; observed_at: string }
export type DemoRun = { run_id: string; stack_id: string; vpc_id: string; workload?: Workload; kind: Kind; phase: Phase; target: Node;
  standby?: Node | null; db_promoted_at?: string | null; db_write?: DemoWrite | null; db_replica_rejoined_at?: string | null;
  ec2_running_at?: string | null; monitor_start_at?: string | null; monitor_zone?: string | null;
  systemd_restart_at?: string | null; db_primary_returned_at?: string | null; autonomous?: boolean;
  accepted_at?: string | null; outage_at: string | null; other_response: Evidence | null; recovered_response: Evidence | null; message: string | null }
type Run = DemoRun
type WorkloadView = { target: Node | null; primary?: Node | null; standby?: Node | null; message: string | null; run: Run | null;
  service_enabled: boolean; ec2_enabled: boolean; ec2_message?: string | null; autonomous_recovery?: boolean }
type View = { stack_id: string; vpc_id: string | null; scope?: FailoverScope; message?: string | null;
  workloads?: Partial<Record<Workload, WorkloadView>>; active_run?: Run | null }
type Selection = { scope: FailoverScope; kind: Kind; target: Node; standby?: Node | null }

export const workloadNames = { web: 'Web', api: 'FastAPI', db: 'PostgreSQL' }
const services = { web: 'Nginx', api: 'FastAPI', db: 'PostgreSQL' }
const actionLabels: Record<Kind, string> = { service: '모의 서비스 중지', ec2: '모의 서버 중지' }
const isActive = (run?: Run | null) => run?.phase === 'requested' || run?.phase === 'running' || run?.phase === 'restoring'
const idlePollInterval = 5_000

class DemoRequestError extends Error {
  constructor(message: string, readonly status: number) { super(message) }
}

async function request<T>(path: string, signal: AbortSignal, body?: object, key?: string): Promise<T> {
  const response = await fetch(path, { cache: 'no-store', credentials: 'same-origin',
    signal: AbortSignal.any([signal, AbortSignal.timeout(30_000)]),
    ...(body && { method: 'POST', body: JSON.stringify(body), headers: {
      'Content-Type': 'application/json', ...(key ? { 'Idempotency-Key': key } : {}),
    } }),
  })
  const payload = await response.json().catch(() => null)
  if (!response.ok) throw new DemoRequestError(payload?.detail?.message ?? '모의 장애 요청을 확인하지 못했습니다.', response.status)
  return payload as T
}

function Result({ run }: { run: Run }) {
  const steps = resultSteps(run)
  const icon = run.phase === 'completed' ? <CircleCheck /> : run.phase === 'failed' ? <CircleX />
    : run.phase === 'unverified' ? <CircleHelp /> : <Clock3 />
  const status = <>
    <span className="demo-result-icon" aria-hidden="true">{icon}</span>
    <span className="demo-result-title" role="status">
      <span>{run.kind === 'service' ? '서비스 중지' : '서버 중지'}</span>
      <strong>{resultLabel(run)}</strong>
    </span>
  </>
  return <div className="availability-drill-result" data-phase={run.phase}>
    {run.workload === 'db' && run.db_promoted_at && run.standby && <p className="demo-promotion" role="status">
      리더 변경 · {run.target.name} → {run.standby.name}
    </p>}
    {steps.length || run.message ? <details>
      <summary>{status}<span className="demo-toggle">상세<ChevronDown size={15} aria-hidden="true" /></span></summary>
      <div className="demo-details">
        {run.message && <p>{run.message}</p>}
        {steps.length > 0 && <ol aria-label="시연 기록">
          {steps.map(({ at, label, note }) => <li key={label}>
            <time dateTime={at}>{formatTime(Date.parse(at))} KST</time>
            <span>{label}{note && <small>{note}</small>}</span>
          </li>)}
        </ol>}
      </div>
    </details> : <div className="demo-progress">{status}</div>}
  </div>
}

function Target({ node, role }: { node: Node; role?: string }) {
  return <p className="demo-confirm-target">
    {role && <span>{role}</span>}<strong>{node.name}</strong>
    <span>{node.zone}</span><code>{node.id}</code>
  </p>
}

export function FailoverDemo({ stackId, vpcId, nodeId, workload, busy, onObservation, onPrimary }: {
  stackId: string; vpcId: string; nodeId: string; workload: Workload; busy: boolean; onObservation: (run?: DemoRun) => void
  onPrimary: (current?: { vpc: string; selected: string; id: string }) => void
}) {
  const base = '/api/stacks/' + encodeURIComponent(stackId) + '/failover-demo'
  const scope: FailoverScope = { vpc_id: vpcId, node_id: nodeId, workload }
  const details = base + '?' + new URLSearchParams(scope)
  const [view, setView] = useState<View>()
  const [requested, setRequested] = useState<Kind>()
  const [loadError, setLoadError] = useState('')
  const [submitError, setSubmitError] = useState('')
  const [sending, setSending] = useState(false)
  const [selected, setSelected] = useState<Selection>()
  const version = useRef(0)
  const observedRun = useRef<Run | undefined>(undefined)
  const refreshStatus = useRef<() => void>(() => {})
  const mutation = useRef<AbortController | undefined>(undefined)
  const pending = useRef<{ key: string; selection: Selection } | undefined>(undefined)
  const dialog = useRef<HTMLDialogElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const trigger = useRef<HTMLButtonElement | null>(null)
  const dialogId = useId()

  const inScope = (run: Run) => run.stack_id === stackId && run.vpc_id === vpcId
    && run.target?.id === nodeId && (run.workload ?? 'web') === workload
  const scoped = view?.stack_id === stackId && view.vpc_id === vpcId && sameFailoverScope(view.scope, scope) ? view : undefined
  const candidate = scoped?.workloads?.[workload]
  const run = candidate?.run && inScope(candidate.run) ? candidate.run : undefined
  useEffect(() => {
    onObservation(!loadError && run?.autonomous ? run : undefined)
    return () => onObservation(undefined)
  }, [run, loadError, onObservation])
  const primaryId = !loadError && workload === 'db' ? candidate?.primary?.id : undefined
  useEffect(() => {
    if (!primaryId) return
    onPrimary({ vpc: vpcId, selected: nodeId, id: primaryId })
    return () => onPrimary(undefined)
  }, [onPrimary, primaryId, nodeId, vpcId])

  const activeRun = scoped?.active_run ?? (isActive(run) ? run : undefined)
  const disabled = busy || isActive(activeRun) || sending || Boolean(loadError) || !scoped

  useEffect(() => {
    let detailAvailable = true
    let nextFullRead = 0
    const poll = startPolling(async (signal) => {
      if (mutation.current) return idlePollInterval
      const observedVersion = version.current
      const obsolete = () => signal.aborted || observedVersion !== version.current
      const current = observedRun.current
      try {
        if (detailAvailable && current && isActive(current) && performance.now() < nextFullRead) {
          const progressPath = base + '/runs/' + encodeURIComponent(current.run_id) + '?' + new URLSearchParams({
            vpc_id: vpcId, node_id: nodeId, workload,
          })
          let progress: Run
          try {
            progress = await request<Run>(progressPath, signal)
          } catch (error) {
            if (obsolete()) return idlePollInterval
            if (error instanceof DemoRequestError && error.status === 404) {
              detailAvailable = false
              return 0
            }
            throw error
          }
          if (obsolete()) return idlePollInterval
          if (!inScope(progress) || progress.run_id !== current.run_id) throw new Error('선택한 서버의 시연 결과를 확인할 수 없습니다.')
          observedRun.current = progress
          setView((previous) => {
            const item = previous?.workloads?.[workload]
            if (!previous || !item) return previous
            const active = isActive(progress)
            return { ...previous, active_run: active ? progress : null, workloads: {
              ...previous.workloads, [workload]: { ...item, run: progress },
            } }
          })
          setLoadError('')
          if (isActive(progress) && ((progress.outage_at && !current.outage_at)
            || (progress.db_promoted_at && !current.db_promoted_at))) {
            nextFullRead = 0
            return 0
          }
          return isActive(progress) ? operationPollInterval : 0
        }
        const data = await request<View>(details, signal)
        if (obsolete()) return idlePollInterval
        if (data?.stack_id !== stackId || (data.vpc_id !== null && data.vpc_id !== vpcId)) {
          throw new Error('VPC와 대상을 다시 확인하세요.')
        }
        if (!data.scope) throw new Error('관리 API를 업데이트하세요.')
        if (!sameFailoverScope(data.scope, { vpc_id: vpcId, node_id: nodeId, workload })) {
          throw new Error('조회 대상이 다릅니다. 서버를 다시 선택하세요.')
        }
        setView(data)
        setLoadError('')
        nextFullRead = performance.now() + idlePollInterval
        const latest = data.workloads?.[workload]?.run
        observedRun.current = latest && inScope(latest) ? latest : undefined
        const submitted = pending.current
        if (submitted && latest?.run_id === submitted.key && inScope(latest)) {
          pending.current = undefined
          setSubmitError('')
        }
        return detailAvailable && isActive(observedRun.current) ? operationPollInterval : idlePollInterval
      } catch (error) {
        if (obsolete()) return idlePollInterval
        setLoadError(error instanceof DemoRequestError && error.status === 404
          ? '시연 정보 없음 · 스택과 API 버전을 확인하세요.'
          : error instanceof Error && error.name === 'TimeoutError'
            ? '상태 조회가 늦어 다시 확인 중입니다.'
            : error instanceof Error ? error.message : '모의 장애 상태를 읽지 못했습니다.')
        nextFullRead = 0
        return idlePollInterval
      }
    })
    refreshStatus.current = () => { nextFullRead = 0; poll.refresh() }
    return () => {
      poll.stop()
      refreshStatus.current = () => {}
      observedRun.current = undefined
      mutation.current?.abort()
    }
  }, [base, details, stackId, vpcId, nodeId, workload])

  function allowed(kind: Kind) {
    return !disabled && canStartDemo(scope, kind, candidate)
  }

  // Open immediately. Only a matching, permitted read can populate the target.
  // Once shown, keep that selection frozen even when the DB changes leaders.
  useEffect(() => {
    if (!requested || selected || disabled || !dialog.current?.open || !candidate?.target) return
    const checked = { vpc_id: vpcId, node_id: nodeId, workload }
    if (canStartDemo(checked, requested, candidate)) {
      setSelected({ scope: checked, kind: requested, target: candidate.target, standby: candidate.standby })
    }
  }, [requested, selected, disabled, candidate, vpcId, nodeId, workload])

  function confirm(kind: Kind, button: HTMLButtonElement) {
    if (dialog.current?.open || mutation.current || isActive(activeRun)) return
    setSubmitError('')
    setRequested(kind)
    trigger.current = button
    if (candidate?.target && allowed(kind)) {
      setSelected({ scope, kind, target: candidate.target, standby: candidate.standby })
    } else if (view || loadError) {
      refreshStatus.current()
    }
    dialog.current?.showModal()
  }

  async function submit(body: object, key: string) {
    if (mutation.current) return
    const controller = new AbortController()
    mutation.current = controller
    version.current++
    setSending(true)
    setSubmitError('')
    try {
      const result = await request<Run>(base, controller.signal, body, key)
      if (!inScope(result) || result.run_id !== key) throw new Error('선택한 서버의 시연 결과를 확인할 수 없습니다.')
      pending.current = undefined
      if (!controller.signal.aborted) observedRun.current = result
      if (!controller.signal.aborted) setView((previous) => {
        if (!previous) return previous
        const update = { run: result, service_enabled: false, ec2_enabled: false }
        const previousCandidate = previous.workloads?.[workload]
        return { ...previous, active_run: isActive(result) ? result : null,
          workloads: previousCandidate && previous.workloads ? { ...previous.workloads, [workload]: { ...previousCandidate, ...update } } : previous.workloads }
      })
    } catch (error) {
      if (error instanceof DemoRequestError && error.status < 500) pending.current = undefined
      if (!controller.signal.aborted) setSubmitError(error instanceof DemoRequestError
        ? error.message : '중지 요청의 접수 여부를 다시 확인합니다.')
    } finally {
      version.current++
      mutation.current = undefined
      if (!controller.signal.aborted) {
        setSending(false)
        refreshStatus.current()
      }
    }
  }

  function reviewed(selection: Selection) {
    return sameFailoverScope(selection.scope, scope) && selection.target.id === nodeId
      && candidate?.target?.id === nodeId && candidate.standby?.id === selection.standby?.id
  }

  function launch() {
    if (!selected || !reviewed(selected) || !allowed(selected.kind) || mutation.current) return
    const { kind, standby } = selected
    const previous = pending.current?.selection
    if (!previous || previous.kind !== kind || !reviewed(previous)) {
      pending.current = { key: crypto.randomUUID(), selection: selected }
    }
    dialog.current?.close()
    const payload = { ...selected.scope, kind, ...(standby && { standby_id: standby.id }) }
    const key = pending.current?.key
    if (key) void submit(payload, key)
  }

  const changed = selected && !reviewed(selected)
  const notice = isActive(activeRun) ? (isActive(run) ? '' : '이 VPC에서 다른 시연 진행 중')
    : busy ? '인프라·서비스 작업 후 시연할 수 있습니다.'
    : !scoped ? view?.message ?? (!loadError ? '상태 확인 중' : '')
    : candidate && candidate.autonomous_recovery !== true ? '자체 복구 확인을 위해 관리 API를 업데이트하세요.'
    : candidate?.target?.id !== nodeId ? candidate?.message || scoped.message || '시연 조건 미확인'
    : ''
  const reason = (kind: Kind) => {
    if (loadError || notice) return loadError || notice
    if (allowed(kind)) return ''
    return (kind === 'ec2' ? candidate?.ec2_message : candidate?.message)
      || candidate?.message || '대상과 복구 설정을 확인하세요.'
  }
  const serviceReason = reason('service')
  const serverReason = reason('ec2')
  const confirmationReady = Boolean(selected && !changed && allowed(selected.kind))
  const confirmationNotice = requested && !selected ? reason(requested)
    : changed ? '대상이 바뀌었습니다. 다시 선택하세요.'
    : selected && !allowed(selected.kind) ? reason(selected.kind) : ''
  return <section className="node-failover-demo" aria-labelledby={dialogId + '-heading'}>
    <div className="demo-heading">
      <h3 id={dialogId + '-heading'} ref={heading} tabIndex={-1}>모의 장애</h3>
      <button type="button" className="demo-refresh" disabled={sending}
        onClick={() => refreshStatus.current()}>다시 확인</button>
    </div>
    <div className="inventory-actions demo-actions">
      {(['service', 'ec2'] as const).map((kind) => <button key={kind} type="button" className="btn btn-outline ops-button"
        aria-haspopup="dialog" disabled={sending || isActive(activeRun)}
        data-ready={allowed(kind)} onClick={(event) => confirm(kind, event.currentTarget)}>
        {actionLabels[kind]}
      </button>)}
    </div>
    <p className="demo-block subtle" role="status" hidden={!notice || !!loadError}>{notice}</p>
    {!notice && !loadError && !sending && !isActive(activeRun) && (serviceReason && serviceReason === serverReason
      ? <p className="demo-block" role="status">{serviceReason}</p>
      : <>
        {serviceReason && <p className="demo-block" role="status"><strong>서비스 중지</strong> · {serviceReason}</p>}
        {serverReason && <p className="demo-block" role="status"><strong>서버 중지</strong> · {serverReason}</p>}
      </>)}
    <p role="alert" className="demo-block subtle" hidden={!submitError && !loadError}>{submitError || loadError}</p>
    {sending && <p className="demo-block subtle" role="status">중지 요청 전송 중</p>}
    {!sending && run && <Result key={run.run_id} run={run} />}
    <dialog ref={dialog} className="console-terraform-dialog demo-confirm" role="alertdialog"
      onKeyDown={(event) => { if (event.key === 'Escape') event.stopPropagation() }}
      aria-labelledby={dialogId} aria-describedby={dialogId + '-description'} onClose={() => {
        setRequested(undefined)
        setSelected(undefined)
        if (trigger.current?.disabled) heading.current?.focus()
        else trigger.current?.focus()
      }}>
      <h3 id={dialogId}>{requested ? actionLabels[requested] : '모의 장애'}</h3>
      <div className="demo-confirm-body" id={dialogId + '-description'}>{selected && <>
        <div>
          <Target node={selected.target} role={selected.standby ? 'Primary' : undefined} />
          {selected.standby && <Target node={selected.standby} role="Standby" />}
        </div>
        <p>{selected.kind === 'ec2'
          ? 'EC2를 중지하고 모니터링 시스템의 자동 복구를 확인합니다.'
          : selected.scope.workload === 'db'
            ? 'PostgreSQL을 강제 종료하고 Patroni의 복구를 확인합니다.'
            : `${services[selected.scope.workload]} 강제 종료 후 systemd의 재시작을 확인합니다.`}</p>
        {selected.scope.workload === 'db' && <p className="subtle">진행 중인 DB 연결과 트랜잭션이 끊길 수 있습니다.</p>}
      </>}</div>
      <p className="demo-confirm-block" data-ready={confirmationReady}
        data-checking={!view && !loadError && !busy} role="status">
        {confirmationReady ? <><CircleCheck size={16} aria-hidden="true" />자동 복구 준비 완료</> : confirmationNotice}
      </p>
      <div className="inventory-actions">
        <button type="button" className="btn btn-outline ops-button" autoFocus onClick={() => dialog.current?.close()}>취소</button>
        <button type="button" className="btn btn-danger ops-button"
          disabled={!confirmationReady} onClick={launch}>시연 시작</button>
      </div>
    </dialog>
  </section>
}
