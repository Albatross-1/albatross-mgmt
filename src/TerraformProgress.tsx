import { CircleSlash, Clock3, Cloud, Command, Layers, Network, Route, Server, Unplug } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { ResourceMark } from './visuals'
import type { ResourceStatus } from './visuals'
import type { AwsInventory } from './awsInventory'
import { executionErrors } from './TerraformActions'
import { applyProgress, terraformOperation, topologyForRun } from './terraformProgressState'
import type { ExpectedTopology, PhaseState, TerraformRun } from './terraformProgressState'
import { formatTime } from './time'
import type { TrafficSnapshot } from './trafficData'

const stages = [
  { id: 'vpc', title: 'VPC와 네트워크', active: 'VPC 생성 중', Icon: Cloud },
  { id: 'subnet', title: '서브넷과 라우팅', active: '서브넷 연결 중', Icon: Layers },
  { id: 'nat', title: 'NAT 게이트웨이', active: 'NAT 생성 중', Icon: Route },
  { id: 'ec2', title: 'EC2 인스턴스', active: 'EC2 시작 중', Icon: Server },
  { id: 'alb', title: 'ALB와 대상 그룹', active: 'ALB 연결 중', Icon: Network },
] as const

export function useExpectedTopology(stackId: string | undefined, active: boolean, run?: TerraformRun) {
  const pendingApply = run?.status === 'succeeded' && terraformOperation(run) === 'apply' ? run : undefined
  const observation = pendingApply?.run_id
  const [record, setRecord] = useState<{ topology: ExpectedTopology; observation?: string }>()
  useEffect(() => {
    if (!active || !stackId) return
    const controller = new AbortController()
    let timer: number | undefined
    async function load() {
      try {
        const response = await fetch('/api/stacks/' + encodeURIComponent(stackId!) + '/expected-topology', {
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]), cache: 'no-store',
        })
        const value = response.ok ? await response.json() : null
        if (value?.stack_id === stackId && Array.isArray(value.resources) && (!pendingApply || topologyForRun(value, pendingApply))) {
          if (!controller.signal.aborted) setRecord({ topology: value, observation })
          return
        }
      } catch {
        // The AWS inventory remains available during a topology lookup failure.
      }
      if (observation && !controller.signal.aborted) timer = window.setTimeout(load, 5_000)
    }
    void load()
    return () => { controller.abort(); window.clearTimeout(timer) }
    // A refresh of the same run does not restart an in-flight request.
  }, [active, stackId, observation]) // eslint-disable-line react-hooks/exhaustive-deps
  return record?.topology.stack_id === stackId && record?.observation === observation ? record?.topology : undefined
}

export function useTerraformRun(stackId: string | undefined, active: boolean) {
  const [result, setResult] = useState<{ run?: TerraformRun; error?: boolean }>({})
  const [requestedRun, setRequestedRun] = useState<string>()
  const trackedRun = useRef<string | undefined>(undefined)
  useEffect(() => {
    if (!stackId || !active) return
    const controller = new AbortController()
    const root = '/api/stacks/' + encodeURIComponent(stackId) + '/terraform/runs'
    const preferredRun = requestedRun ?? new URLSearchParams(window.location.search).get('run_id')
    let timer: number | undefined
    async function load() {
      try {
        const path = await fetch(root, { signal: controller.signal, cache: 'no-store' })
        if (path.status === 404 || path.status === 405) {
          if (!controller.signal.aborted && trackedRun.current === requestedRun) setResult({})
          return
        }
        if (!path.ok) throw new Error('Terraform 실행 조회 실패')
        const payload = await path.json()
        if (!Array.isArray(payload?.runs)) throw new Error('Terraform 실행 응답 오류')
        const scoped = (payload.runs as TerraformRun[]).filter((item) => item.stack_id === stackId)
        const summary = scoped.find((item) => item.status === 'running' || item.status === 'queued')
          ?? scoped.find((item) => item.run_id === preferredRun) ?? scoped[0]
        let run = summary
        if (summary && !summary.events) {
          const detail = await fetch(root + '/' + encodeURIComponent(summary.run_id), { signal: controller.signal, cache: 'no-store' })
          if (!detail.ok) throw new Error('Terraform 단계 조회 실패')
          const body = await detail.json()
          const next = body?.run ?? body
          if (next?.run_id !== summary.run_id || next?.stack_id !== stackId || !Array.isArray(next?.events)) throw new Error('Terraform 단계 응답 오류')
          run = next
        }
        if (!controller.signal.aborted && trackedRun.current === requestedRun) setResult({ run })
      } catch {
        if (!controller.signal.aborted && trackedRun.current === requestedRun) setResult((previous) => ({ ...previous, error: true }))
      }
      if (!controller.signal.aborted) timer = window.setTimeout(load, 5000)
    }
    void load()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [active, requestedRun, stackId])
  return { ...result, track: (run: TerraformRun) => {
    if (run.stack_id !== stackId) return
    trackedRun.current = run.run_id
    setResult({ run })
    setRequestedRun(run.run_id)
  } }
}

export const demoStageCount = stages.length

const marks: Record<PhaseState, ResourceStatus> = {
  ready: { tone: 'good', label: '구성 확인' },
  checking: { tone: 'blue', label: '확인 중' },
  failed: { tone: 'bad', label: '실행 실패' },
  waiting: { tone: 'muted', label: '확인 대기' },
  skipped: { tone: 'muted', label: '구성 대상 아님', icon: CircleSlash },
}

const runMarks: Record<TerraformRun['status'], ResourceStatus> = {
  queued: { label: '실행 대기', tone: 'muted', icon: Clock3 },
  running: { label: '실행 중', tone: 'blue' },
  succeeded: { label: '완료', tone: 'good' },
  failed: { label: '실패', tone: 'bad' },
  canceled: { label: '취소', tone: 'muted', icon: CircleSlash },
  cancelled: { label: '취소', tone: 'muted', icon: CircleSlash },
}
export function TerraformProgress({ inventory, traffic, run, expected, disconnected, inventoryError, trafficError, requesting, demoStage, onDemoStart, controls, actions }: {
  inventory?: AwsInventory; traffic?: TrafficSnapshot; run?: TerraformRun; expected?: ExpectedTopology; disconnected?: boolean
  inventoryError?: boolean; trafficError?: boolean; requesting?: boolean
  demoStage?: number | null; onDemoStart?: () => void; controls?: ReactNode; actions?: ReactNode
}) {
  const progress = applyProgress({ inventory, traffic, run, expected, disconnected, inventoryError, trafficError, requesting })
  const [delayedRun, setDelayedRun] = useState<string>()
  const verifyingRun = progress.awaitingInventory ? run?.run_id : undefined
  useEffect(() => {
    if (!verifyingRun) return
    const timer = window.setTimeout(() => setDelayedRun(verifyingRun), 45_000)
    return () => window.clearTimeout(timer)
  }, [verifyingRun])
  const verificationDelayed = Boolean(verifyingRun && (delayedRun === verifyingRun || inventoryError || trafficError || disconnected))
  const phase = demoStage == null ? stages.map(({ id }) => progress.phases.get(id) ?? 'waiting')
    : stages.map((_, index): PhaseState => index < demoStage ? 'ready' : index === demoStage ? 'checking' : 'waiting')
  const finished = phase.filter((state) => state === 'ready').length
  const applicable = phase.filter((state) => state !== 'skipped').length
  const demo = demoStage !== undefined
  const progressing = demo ? demoStage !== null : Boolean(run || inventory?.vpc || requesting)
  const activeStep = demoStage != null ? stages[demoStage]?.active : undefined
  const operation = requesting ? 'apply' : progress.operation
  const operationLabel = operation === 'destroy' ? '인프라 삭제' : operation === 'apply' ? '인프라 구성' : 'Terraform 실행'
  const lastEvent = run?.events?.at(-1)
  const stepLabels: Record<string, string> = { preflight: '실행 대상 확인 중', plan: '구성 계획 확인 중',
    verify_plan: '삭제 계획 재검증 중', apply: 'Terraform 구성 중', destroy: 'Terraform 삭제 중' }
  const phaseLabel = stepLabels[lastEvent?.step ?? '']
  const runError = !requesting && run?.status === 'failed' && lastEvent?.evidence ? executionErrors[lastEvent.evidence] : undefined
  const summary: ResourceStatus | undefined = disconnected ? { label: '실행 기록 연결 끊김', tone: 'bad', icon: Unplug }
    : requesting ? { label: '인프라 구성 요청 중', tone: 'blue' }
    : verificationDelayed ? { label: 'AWS 리소스 확인 지연. 자동 재확인 대기', tone: 'muted', icon: Clock3 }
    : progress.awaitingInventory ? { label: 'AWS 리소스 확인 중', tone: 'blue' }
    : run ? { ...runMarks[run.status], label: run.status === 'running' && phaseLabel ? phaseLabel : operationLabel + ' ' + runMarks[run.status].label }
    : demoStage === demoStageCount ? { label: '모의 배포 완료', tone: 'good' }
    : activeStep ? { label: activeStep, tone: 'blue' } : undefined

  return <section className="card panel console-terraform" aria-labelledby="terraform-title">
    <header>
      <span className="console-setup-icon"><Cloud size={23} aria-hidden="true" /></span>
      <div><h2 id="terraform-title">{actions ? 'Terraform 인프라' : 'AWS 인프라 배포'}</h2>
        {inventory && <p>{inventory.project} · {inventory.region}</p>}</div>
      {demo && <span className="app-environment is-demo">모의 배포</span>}
      {summary && <div className="console-terraform-summary" data-tone={summary.tone}><ResourceMark status={summary} /></div>}
      {controls}
    </header>
    <div className="console-terraform-body">
      <span className="visually-hidden" role="status">{summary?.label}</span>
      {actions}
      {demo && <span className="console-command"><Command size={16} aria-hidden="true" /><code>terraform apply -auto-approve</code></span>}
      {runError && <p role="alert">{runError}
        {lastEvent?.evidence === 'backup_bucket_not_empty' && lastEvent.aws_id && <> <code>{lastEvent.aws_id}</code></>}
      </p>}
      {progressing && operation !== 'destroy' ? <>
        <div className="console-progress-line">
          <progress aria-label="인프라 배포 단계" aria-valuetext={`전체 ${applicable}단계 중 ${finished}단계 확인`} value={finished} max={applicable || stages.length} />
          <span aria-hidden="true">{finished}/{applicable}</span>
        </div>
        <ol className="console-terraform-steps">
          {stages.map(({ id, title, Icon }, index) => <li key={id} data-stage={marks[phase[index]].tone}>
            <Icon size={17} aria-hidden="true" /><strong>{title}</strong>
            {verificationDelayed && phase[index] === 'checking'
              ? <ResourceMark status={{ label: '재확인 대기', tone: 'muted', icon: Clock3 }} />
              : <ResourceMark status={marks[phase[index]]} />}
          </li>)}
        </ol>
      </> : null}
      {run && <details className="detail-disclosure console-run-events">
        <summary>실행 기록</summary>
        <p><code>{run.run_id}</code> · <time dateTime={run.updated_at}>{formatTime(Date.parse(run.updated_at))} KST</time></p>
        <ol>{[...run.events ?? []].sort((a, b) => b.seq - a.seq).slice(0, 12).map((event) =>
          <li key={event.seq}><code>{event.resource_address ?? event.step}</code>
            <span>{event.aws_id ?? event.evidence ?? ''}</span>
            {event.observed_at && <time dateTime={event.observed_at}>{formatTime(Date.parse(event.observed_at))}</time>}
          </li>)}</ol>
      </details>}
      {demo && demoStage === null && <button type="button" className="btn btn-solid ops-button" onClick={onDemoStart}>Terraform 배포 시작</button>}
    </div>
  </section>
}
