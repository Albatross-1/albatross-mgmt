import { useEffect, useId, useRef, useState } from 'react'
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
  outage_at: string | null; other_response: Evidence | null; recovered_response: Evidence | null; message: string | null }
type Run = DemoRun
type WorkloadView = { target: Node | null; standby?: Node | null; message: string | null; run: Run | null;
  service_enabled: boolean; ec2_enabled: boolean; ec2_message?: string | null; autonomous_recovery?: boolean }
type View = { stack_id: string; vpc_id: string | null; scope?: FailoverScope; message?: string | null;
  workloads?: Partial<Record<Workload, WorkloadView>>; active_run?: Run | null }
type Selection = { scope: FailoverScope; kind: Kind; target: Node; standby?: Node | null }

export const workloadNames = { web: 'Web', api: 'FastAPI', db: 'PostgreSQL' }
const services = { web: 'Nginx', api: 'FastAPI', db: 'PostgreSQL' }
const actionLabels: Record<Kind, string> = { service: '모의 서비스 중지', ec2: '모의 서버 중지' }
const isActive = (run?: Run | null) => run?.phase === 'requested' || run?.phase === 'running' || run?.phase === 'restoring'
const idlePollInterval = 5_000
const phases: Record<Phase, string> = {
  requested: 'AWS 요청 확인 중', running: '시연 중', restoring: '복구 확인 중',
  completed: '장애 전환 및 복구 확인', unverified: '관측 결과 확인 필요', failed: '시연 실패',
}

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
  if (!response.ok) throw new DemoRequestError(payload?.detail?.message ?? '장애 시연 요청을 확인하지 못했습니다.', response.status)
  return payload as T
}

function Observation({ label, evidence }: { label: string; evidence: Evidence }) {
  return <p>{label} · {evidence.node.name} ({evidence.node.zone}) · HTTP {evidence.http_status} ·{' '}
    <time dateTime={evidence.requested_at}>{formatTime(Date.parse(evidence.requested_at))} KST</time>
  </p>
}

function EvidenceTime({ at }: { at: string }) {
  return <time dateTime={at}>{formatTime(Date.parse(at))} KST</time>
}

function Result({ run }: { run: Run }) {
  const workload = run.workload ?? 'web'
  return <div className="availability-drill-result" aria-label={`${workloadNames[workload]} 시연 관측 결과`}>
    <p role="status"><strong>{actionLabels[run.kind]} · {phases[run.phase]}</strong></p>
    {run.message && <p>{run.message}</p>}
    {run.outage_at && <p>중지 관측 · {run.target.name} · <EvidenceTime at={run.outage_at} /></p>}
    {run.other_response && <Observation label="다른 AZ 응답" evidence={run.other_response} />}
    {run.db_promoted_at && run.standby && <p>새 Primary 승격 · {run.standby.name} · <EvidenceTime at={run.db_promoted_at} /></p>}
    {run.db_write && <p>Writer 쓰기 확인 · {run.db_write.node.name} · {run.db_write.via.name} 경유 · <EvidenceTime at={run.db_write.observed_at} /></p>}
    {run.systemd_restart_at && <p>systemd 재시작 확인 · <EvidenceTime at={run.systemd_restart_at} /></p>}
    {run.monitor_start_at && <p>모니터링 서버가 EC2 시작 요청 · {run.monitor_zone} · <EvidenceTime at={run.monitor_start_at} /></p>}
    {run.db_primary_returned_at && <p>기존 Primary 쓰기·복제 확인 · <EvidenceTime at={run.db_primary_returned_at} /></p>}
    {run.ec2_running_at && <p>EC2 재기동 · {run.target.name} · <EvidenceTime at={run.ec2_running_at} /></p>}
    {run.db_replica_rejoined_at && <p>기존 DB 복제 재합류 · {run.target.name} · <EvidenceTime at={run.db_replica_rejoined_at} /></p>}
    {run.recovered_response && <Observation label={`원래 ${workloadNames[workload]} 응답 복귀`} evidence={run.recovered_response} />}
  </div>
}

export function FailoverDemo({ stackId, vpcId, nodeId, workload, busy, onObservation }: {
  stackId: string; vpcId: string; nodeId: string; workload: Workload; busy: boolean; onObservation: (run?: DemoRun) => void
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
          if (progress.outage_at && !current.outage_at && isActive(progress)) {
            nextFullRead = 0
            return 0
          }
          return isActive(progress) ? operationPollInterval : 0
        }
        const data = await request<View>(details, signal)
        if (obsolete()) return idlePollInterval
        if (data?.stack_id !== stackId || (data.vpc_id !== null && data.vpc_id !== vpcId)) {
          throw new Error('현재 VPC의 시연 대상을 다시 확인하세요.')
        }
        if (!data.scope) throw new Error('선택한 서버의 시연 상태를 확인하려면 관리 API를 업데이트하세요.')
        if (!sameFailoverScope(data.scope, { vpc_id: vpcId, node_id: nodeId, workload })) {
          throw new Error('선택한 서버와 시연 조회 결과가 다릅니다. 서버를 다시 선택하세요.')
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
          ? '선택한 서버의 시연 정보를 찾지 못했습니다. 스택과 관리 API 버전을 확인하세요.'
          : error instanceof Error && error.name === 'TimeoutError'
            ? '시연 준비 상태 조회가 지연되고 있습니다. AWS 연결을 확인하세요.'
            : error instanceof Error ? error.message : '장애 시연 상태를 읽지 못했습니다.')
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

  function confirm(kind: Kind, button: HTMLButtonElement) {
    setSubmitError('')
    if (!candidate?.target || !allowed(kind)) {
      setRequested(kind)
      refreshStatus.current()
      return
    }
    setRequested(undefined)
    trigger.current = button
    setSelected({ scope, kind, target: candidate.target, standby: candidate.standby })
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
      if (!controller.signal.aborted) setSubmitError(error instanceof Error ? error.message : '장애 시연을 요청하지 못했습니다.')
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
  const notice = isActive(activeRun) ? (isActive(run) ? '' : '이 VPC에서 다른 시연이 진행 중입니다.')
    : busy ? '인프라 또는 예시 서비스 작업이 끝난 뒤 시연할 수 있습니다.'
    : !scoped ? view?.message ?? (!loadError ? '선택한 서버의 시연 가능 여부를 확인 중입니다.' : '')
    : candidate && candidate.autonomous_recovery !== true ? '관리 API를 자체 복구 관측을 지원하는 버전으로 업데이트하세요.'
    : candidate?.target?.id !== nodeId ? candidate?.message || scoped.message || '선택한 EC2의 시연 조건을 확인하지 못했습니다.'
    : ''
  const reason = (kind: Kind) => {
    if (loadError || notice) return loadError || notice
    if (allowed(kind)) return ''
    return (kind === 'ec2' ? candidate?.ec2_message : candidate?.message)
      || candidate?.message || '대상 서버와 자동 복구 설정을 확인하세요.'
  }
  const confirmationNotice = changed ? '시연 대상이 변경됐습니다. 창을 닫고 새 대상을 확인하세요.'
    : selected && !allowed(selected.kind) ? reason(selected.kind) : ''
  return <section className="node-failover-demo" aria-labelledby={dialogId + '-heading'}>
    <div className="demo-heading">
      <h3 id={dialogId + '-heading'} ref={heading} tabIndex={-1}>장애 시연</h3>
      <button type="button" className="demo-refresh" disabled={sending}
        onClick={() => refreshStatus.current()}>다시 확인</button>
    </div>
    <p className="demo-target">{services[workload]} · <code>{nodeId}</code></p>
    <div className="inventory-actions">
      {(['service', 'ec2'] as const).map((kind) => <button key={kind} type="button" className="btn btn-outline ops-button"
        aria-haspopup="dialog" disabled={sending || isActive(activeRun)}
        data-ready={allowed(kind)} onClick={(event) => confirm(kind, event.currentTarget)}>
        {actionLabels[kind]}
      </button>)}
    </div>
    <p className="subtle" role="status" hidden={!notice}>{notice}</p>
    {!notice && !loadError && !sending && !isActive(activeRun) && (['service', 'ec2'] as const).map((kind) =>
      !allowed(kind) && <p key={kind} className="demo-block" role="status">
        <strong>{kind === 'service' ? '서비스' : '서버'} 중지</strong> · {reason(kind)}
      </p>)}
    {requested && !sending && !isActive(activeRun) && <p className="subtle" role="status">
      {allowed(requested) ? `${actionLabels[requested]} 준비가 끝났습니다. 버튼을 다시 눌러 대상을 확인하세요.`
        : `${actionLabels[requested]} 준비 상태를 다시 조회했습니다. 중지 요청은 보내지 않았습니다.`}
    </p>}
    <p role="alert" className="subtle" hidden={!submitError && !loadError}>{submitError || loadError}</p>
    {sending && <p className="subtle" role="status">{phases.requested}</p>}
    {run && <Result run={run} />}
    <dialog ref={dialog} className="console-terraform-dialog" role="alertdialog"
      onKeyDown={(event) => { if (event.key === 'Escape') event.stopPropagation() }}
      aria-labelledby={dialogId} aria-describedby={dialogId + '-description'} onClose={() => {
        setSelected(undefined)
        if (trigger.current?.disabled) heading.current?.focus()
        else trigger.current?.focus()
      }}>
      <h3 id={dialogId}>{selected ? actionLabels[selected.kind] : '장애 시연'}</h3>
      <div id={dialogId + '-description'}>{selected && <>
        <p><strong>{selected.target.name}</strong> · {selected.target.zone} · <code>{selected.target.id}</code></p>
        {selected.standby && <p>전환 대상 Standby · {selected.standby.name} · {selected.standby.zone} · <code>{selected.standby.id}</code></p>}
        <p>{selected.kind === 'ec2'
          ? '선택한 EC2 한 대를 중지합니다. 모니터링 서버가 중지를 감지해 같은 EC2를 다시 켜는지 확인합니다.'
          : selected.scope.workload === 'db'
            ? '현재 Primary의 PostgreSQL을 비정상 종료합니다. 연결과 진행 중인 트랜잭션이 끊길 수 있습니다. Patroni의 역할 결정과 쓰기·복제 복구를 확인합니다.'
            : `선택한 EC2의 ${services[selected.scope.workload]} 프로세스를 비정상 종료합니다. systemd 재시작과 실제 응답 복귀를 확인합니다.`}</p>
        <p>콘솔은 복구를 예약하거나 실행하지 않습니다. 자체 복구에 실패하면 중지가 계속될 수 있습니다.</p>
      </>}</div>
      <p role="status">{confirmationNotice}</p>
      <div className="inventory-actions">
        <button type="button" className="btn btn-outline ops-button" autoFocus onClick={() => dialog.current?.close()}>취소</button>
        <button type="button" className="btn btn-danger ops-button"
          disabled={!selected || changed || !allowed(selected.kind)} onClick={launch}>시연 시작</button>
      </div>
    </dialog>
  </section>
}
