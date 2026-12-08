import { useEffect, useId, useRef, useState } from 'react'
import { formatTime } from './time'

type Kind = 'service' | 'ec2'
export type Workload = 'web' | 'api' | 'db'
type Phase = 'requested' | 'running' | 'restoring' | 'completed' | 'unverified' | 'failed'
export type DemoNode = { id: string; name: string; zone: string }
type Node = DemoNode
type Evidence = { node: Node; http_status: number; requested_at: string }
export type DemoWrite = { node: Node; via: Node; observed_at: string }
type Run = { run_id: string; stack_id: string; vpc_id: string; workload?: Workload; kind: Kind; phase: Phase; target: Node;
  standby?: Node | null; db_promoted_at?: string | null; db_write?: DemoWrite | null; db_replica_rejoined_at?: string | null;
  ec2_running_at?: string | null;
  outage_at: string | null; other_response: Evidence | null; recovered_response: Evidence | null; message: string | null }
type WorkloadView = { target: Node | null; standby?: Node | null; message: string | null; run: Run | null;
  service_enabled: boolean; ec2_enabled: boolean; ec2_message?: string | null; restore_allowed: boolean }
type View = WorkloadView & { stack_id: string; vpc_id: string | null; workloads?: Record<Workload, WorkloadView>; active_run?: Run | null }
type Selection = { workload: Workload; kind: Kind; target: Node; standby?: Node | null }

const workloads: Workload[] = ['web', 'api', 'db']
export const workloadNames = { web: 'Web', api: 'FastAPI', db: 'PostgreSQL' }
const services = { web: 'Nginx', api: 'FastAPI', db: 'Patroni' }
const label = (workload: Workload, kind: Kind) => kind === 'service'
  ? `${workloadNames[workload]} 서비스 중지 시연` : `${workloadNames[workload]} EC2 중지 시연`
const isActive = (run?: Run | null) => run?.phase === 'requested' || run?.phase === 'running' || run?.phase === 'restoring'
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
    <p role="status"><strong>{label(workload, run.kind)} · {phases[run.phase]}</strong></p>
    {run.message && <p>{run.message}</p>}
    {run.outage_at && <p>중지 관측 · {run.target.name} · <EvidenceTime at={run.outage_at} /></p>}
    {run.other_response && <Observation label="다른 AZ 응답" evidence={run.other_response} />}
    {run.db_promoted_at && run.standby && <p>새 Primary 승격 · {run.standby.name} · <EvidenceTime at={run.db_promoted_at} /></p>}
    {run.db_write && <p>Writer 쓰기 확인 · {run.db_write.node.name} · {run.db_write.via.name} 경유 · <EvidenceTime at={run.db_write.observed_at} /></p>}
    {run.ec2_running_at && <p>EC2 재기동 · {run.target.name} · <EvidenceTime at={run.ec2_running_at} /></p>}
    {run.db_replica_rejoined_at && <p>기존 DB 복제 재합류 · {run.target.name} · <EvidenceTime at={run.db_replica_rejoined_at} /></p>}
    {run.recovered_response && <Observation label={`원래 ${workloadNames[workload]} 응답 복귀`} evidence={run.recovered_response} />}
  </div>
}

export function FailoverDemo({ stackId, vpcId, busy }: { stackId: string; vpcId: string; busy: boolean }) {
  const base = '/api/stacks/' + encodeURIComponent(stackId) + '/failover-demo'
  const [view, setView] = useState<View>()
  const [unsupported, setUnsupported] = useState(false)
  const [loadError, setLoadError] = useState('')
  const [submitError, setSubmitError] = useState('')
  const [sending, setSending] = useState(false)
  const [selected, setSelected] = useState<Selection>()
  const version = useRef(0)
  const mutation = useRef<AbortController | undefined>(undefined)
  const pending = useRef<{ key: string; selection: Selection } | undefined>(undefined)
  const dialog = useRef<HTMLDialogElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const trigger = useRef<HTMLButtonElement | null>(null)
  const dialogId = useId()

  const inScope = (run: Run) => run.stack_id === stackId && run.vpc_id === vpcId
  const scoped = view?.vpc_id === vpcId ? view : undefined
  const activeRun = scoped?.active_run ?? (isActive(scoped?.run) ? scoped?.run : undefined)
  const disabled = busy || isActive(activeRun) || sending || Boolean(loadError) || !scoped
  const targets = scoped?.workloads ?? (scoped ? { web: scoped, api: undefined, db: undefined } : undefined)

  useEffect(() => {
    const controller = new AbortController()
    let timer: number | undefined
    let available = true
    async function refresh() {
      const observedVersion = version.current
      try {
        const data = await request<View>(base, controller.signal)
        if (controller.signal.aborted || observedVersion !== version.current) return
        if (data?.stack_id !== stackId || (data.vpc_id !== null && data.vpc_id !== vpcId)) {
          throw new Error('현재 VPC의 시연 대상을 다시 확인하세요.')
        }
        setView(data)
        setLoadError('')
        const submitted = pending.current
        const saved = submitted && (data.workloads?.[submitted.selection.workload]?.run ?? data.run)
        if (submitted && saved?.run_id === submitted.key && inScope(saved)) {
          pending.current = undefined
          setSubmitError('')
        }
      } catch (error) {
        if (controller.signal.aborted || observedVersion !== version.current) return
        if (error instanceof DemoRequestError && error.status === 404) {
          available = false
          setUnsupported(true)
          return
        }
        setLoadError(error instanceof Error ? error.message : '장애 시연 상태를 읽지 못했습니다.')
      } finally {
        if (!controller.signal.aborted && available) timer = window.setTimeout(refresh, 5_000)
      }
    }
    void refresh()
    return () => { controller.abort(); window.clearTimeout(timer); mutation.current?.abort() }
  }, [base, stackId, vpcId])

  function allowed(workload: Workload, kind: Kind) {
    const candidate = targets?.[workload]
    return !disabled && (kind === 'service' ? candidate?.service_enabled === true : candidate?.ec2_enabled === true)
  }

  function confirm(workload: Workload, kind: Kind, button: HTMLButtonElement) {
    const candidate = targets?.[workload]
    if (candidate?.target && allowed(workload, kind)) {
      trigger.current = button
      setSelected({ workload, kind, target: candidate.target, standby: candidate.standby })
      dialog.current?.showModal()
    }
  }

  async function submit(path: string, body: object, workload: Workload, key?: string) {
    if (mutation.current) return
    const controller = new AbortController()
    mutation.current = controller
    version.current++
    setSending(true)
    setSubmitError('')
    try {
      const result = await request<Run>(path, controller.signal, body, key)
      if (!inScope(result) || (result.workload ?? 'web') !== workload) throw new Error('현재 VPC의 시연 결과를 확인할 수 없습니다.')
      pending.current = undefined
      if (!controller.signal.aborted) setView((previous) => {
        if (!previous) return previous
        const update = { run: result, service_enabled: false, ec2_enabled: false, restore_allowed: false }
        const candidate = previous.workloads?.[workload]
        return { ...previous, ...(workload === 'web' && update), active_run: isActive(result) ? result : null,
          workloads: candidate && previous.workloads ? { ...previous.workloads, [workload]: { ...candidate, ...update } } : previous.workloads }
      })
    } catch (error) {
      if (error instanceof DemoRequestError && error.status < 500) pending.current = undefined
      if (!controller.signal.aborted) setSubmitError(error instanceof Error ? error.message : '장애 시연을 요청하지 못했습니다.')
    } finally {
      version.current++
      mutation.current = undefined
      if (!controller.signal.aborted) setSending(false)
    }
  }

  function reviewed(selection: Selection) {
    const current = targets?.[selection.workload]
    return current?.target?.id === selection.target.id && current.standby?.id === selection.standby?.id
  }

  function launch() {
    if (!selected || !reviewed(selected) || !allowed(selected.workload, selected.kind) || mutation.current) return
    const { workload, kind, target, standby } = selected
    const previous = pending.current?.selection
    if (!previous || previous.workload !== workload || previous.kind !== kind || !reviewed(previous)) {
      pending.current = { key: crypto.randomUUID(), selection: selected }
    }
    dialog.current?.close()
    const payload = view?.workloads ? { workload, kind, node_id: target.id, vpc_id: vpcId, ...(standby && { standby_id: standby.id }) }
      : { kind, node_id: target.id, vpc_id: vpcId }
    void submit(base, payload, workload, pending.current?.key)
  }

  const changed = selected && !reviewed(selected)
  const notice = unsupported ? '이 관리 API에서 장애 시연을 지원하지 않습니다.'
    : !targets ? view?.message ?? '실습 시연 대상 확인 중'
      : busy ? '인프라 또는 예시 서비스 작업이 끝나면 시연할 수 있습니다.' : ''
  return <section className="availability-drills" aria-labelledby={`${dialogId}-heading`}>
    <h3 id={`${dialogId}-heading`} ref={heading} tabIndex={-1}>장애·복구 시연</h3>
    {notice && <p className="subtle" role="status">{notice}</p>}
    <p role="alert" className="subtle" hidden={!submitError && !loadError}>{submitError || loadError}</p>
    <div className="availability-drill-grid">
      {workloads.map((workload) => {
          const candidate = targets?.[workload]
          const run = candidate?.run && inScope(candidate.run) && (candidate.run.workload ?? 'web') === workload ? candidate.run : undefined
          return <section key={workload} className="availability-drill" aria-labelledby={`${dialogId}-${workload}`}>
            <h4 id={`${dialogId}-${workload}`}>{workloadNames[workload]}</h4>
            {candidate?.target && <p className="subtle">{workload === 'db' && '시연 대상 · '}{candidate.target.name} · {candidate.target.zone}</p>}
            {candidate?.standby && <p className="subtle">Standby · {candidate.standby.name} · {candidate.standby.zone}</p>}
            <div className="inventory-actions">
              {(['service', 'ec2'] as const).map((kind) => <button key={kind} type="button" className="btn btn-outline ops-button"
                aria-haspopup="dialog" disabled={!allowed(workload, kind)} onClick={(event) => confirm(workload, kind, event.currentTarget)}>
                {label(workload, kind)}</button>)}
              {run && isActive(run) && <button type="button" className="btn btn-outline ops-button"
                disabled={sending || Boolean(loadError) || !candidate?.restore_allowed}
                onClick={() => void submit(`${base}/${run.run_id}/restore`, {}, workload)}>지금 복구</button>}
            </div>
            {candidate?.message && <p className="subtle">{candidate.message}</p>}
            {candidate?.ec2_message && <p className="subtle">{candidate.ec2_message}</p>}
            {run && <Result run={run} />}
          </section>
        })}
    </div>
    <dialog ref={dialog} className="console-terraform-dialog" role="alertdialog"
      aria-labelledby={dialogId} aria-describedby={dialogId + '-description'} onClose={() => {
        setSelected(undefined)
        if (trigger.current?.disabled) heading.current?.focus()
        else trigger.current?.focus()
      }}>
      <h3 id={dialogId}>{selected ? label(selected.workload, selected.kind) : '장애 시연'}</h3>
      <div id={dialogId + '-description'}>{selected && <>
        <p><strong>{selected.target.name}</strong> · {selected.target.zone} · <code>{selected.target.id}</code></p>
        {selected.standby && <p>전환 대상 Standby · {selected.standby.name} · {selected.standby.zone} · <code>{selected.standby.id}</code></p>}
        <p>{selected.kind === 'service' ? `이 EC2의 ${services[selected.workload]} 서비스를 중지합니다. 중지 전에 ${selected.workload === 'db' ? 2 : 1}분 뒤 자동 시작을 예약합니다.`
          : '이 EC2 한 대를 중지합니다. AWS FIS가 중지 후 1~2분 뒤 재기동을 시도합니다.'}</p>
      </>}</div>
      <p role="status" hidden={!changed}>시연 대상이 변경됐습니다. 창을 닫고 새 대상을 확인하세요.</p>
      <div className="inventory-actions">
        <button type="button" className="btn btn-outline ops-button" autoFocus onClick={() => dialog.current?.close()}>취소</button>
        <button type="button" className="btn btn-danger ops-button"
          disabled={!selected || changed || !allowed(selected.workload, selected.kind)} onClick={launch}>시연 시작</button>
      </div>
    </dialog>
  </section>
}
