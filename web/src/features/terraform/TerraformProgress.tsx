import { usePageVisible } from '../../observations/visibility'
import { managementFetch } from '../../api/client.ts'
import { CircleSlash, Clock3, Cloud, Command, Layers, Network, Route, Server, Unplug } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { ResourceMark } from '../../components/visuals'
import type { ResourceStatus } from '../../components/visuals'
import type { AwsInventory } from '../../observations/awsInventory'
import { executionErrors } from './TerraformActions'
import { applyProgress, sameCompletedRun, terraformFinishedAt, terraformOperation, terraformRunActive, terraformVerificationWindow, topologyForRun } from './terraformProgressState'
import { destroyBackup } from './destroyBackup'
import type { ExpectedTopology, PhaseState, TerraformProgressState, TerraformRun } from './terraformProgressState'
import { formatDateTimeWithSeconds, formatTime } from '../../utils/time'

const stages = [
  { id: 'vpc', title: 'VPC와 네트워크', active: 'VPC 생성 중', Icon: Cloud },
  { id: 'subnet', title: '서브넷과 라우팅', active: '서브넷 연결 중', Icon: Layers },
  { id: 'nat', title: 'NAT 게이트웨이', active: 'NAT 생성 중', Icon: Route },
  { id: 'ec2', title: 'EC2 인스턴스', active: 'EC2 시작 중', Icon: Server },
  { id: 'alb', title: 'ALB와 대상 그룹', active: 'ALB 연결 중', Icon: Network },
] as const

export function useTerraformVerificationDeadline(run?: TerraformRun) {
  const deadline = run?.status === 'succeeded' ? terraformFinishedAt(run) + terraformVerificationWindow : NaN
  const [, markElapsed] = useState<number>()
  useEffect(() => {
    const remaining = deadline - Date.now()
    if (!Number.isFinite(remaining) || remaining <= 0) return
    const timer = window.setTimeout(() => markElapsed(deadline), remaining)
    return () => window.clearTimeout(timer)
  }, [deadline])
}

export function useExpectedTopology(stackId: string | undefined, active: boolean, run?: TerraformRun, refresh = 0, vpcId?: string) {
  const pendingApply = run?.status === 'succeeded' && terraformOperation(run) === 'apply' ? run : undefined
  const observation = pendingApply?.run_id
  const appliedRevision = pendingApply?.result_revision ?? pendingApply?.revision
  const visible = usePageVisible()
  const retryOnMissing = Boolean(observation || (!run && vpcId))
  const [record, setRecord] = useState<{ stackId: string; vpcId?: string; topology?: ExpectedTopology; observation?: string; error?: boolean }>()
  useEffect(() => {
    if (!active || !visible || !stackId) return
    const scope = { stackId, vpcId, observation }
    const controller = new AbortController()
    let timer: number | undefined
    async function load() {
      try {
        const response = await managementFetch('/api/stacks/' + encodeURIComponent(scope.stackId) + '/expected-topology', {
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]),
        })
        if (!response.ok) throw new Error('Terraform 기대 구성 조회 실패')
        const value = await response.json()
        if (value?.stack_id === stackId && Array.isArray(value.resources) && (!pendingApply || topologyForRun(value, pendingApply))) {
          if (!controller.signal.aborted) setRecord({ ...scope, topology: value })
          return
        }
        if (!controller.signal.aborted) setRecord(scope)
      } catch {
        if (!controller.signal.aborted) setRecord({ ...scope, error: true })
      }
      if (retryOnMissing && !controller.signal.aborted) timer = window.setTimeout(load, 5_000)
    }
    void load()
    return () => { controller.abort(); window.clearTimeout(timer) }
    // A refresh of the same run does not restart an in-flight request.
  }, [active, visible, stackId, vpcId, observation, appliedRevision, retryOnMissing, refresh]) // eslint-disable-line react-hooks/exhaustive-deps
  return record?.stackId === stackId && record?.vpcId === vpcId && record?.observation === observation
    ? { topology: record?.topology, error: record?.error } : {}
}

export function useTerraformRun(stackId: string | undefined, active: boolean, refresh = 0, followRunId?: string) {
  const visible = usePageVisible()
  const [loadedStack, setLoadedStack] = useState<string>()
  const [result, setResult] = useState<{ run?: TerraformRun; error?: boolean }>({})
  const [requestedRun, setRequestedRun] = useState<string>()
  const trackedRun = useRef<string | undefined>(undefined)
  useEffect(() => {
    if (!stackId || !active || !visible) return
    let completed: TerraformRun | undefined
    const controller = new AbortController()
    const root = '/api/stacks/' + encodeURIComponent(stackId) + '/terraform/runs'
    const preferredRun = requestedRun ?? new URLSearchParams(window.location.search).get('run_id')
    let timer: number | undefined
    async function load() {
      let summary: TerraformRun | undefined
      try {
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)])
        if (followRunId) {
          const detail = await managementFetch(root + '/' + encodeURIComponent(followRunId), { signal })
          if (detail.ok) {
            const body = await detail.json()
            const run: TerraformRun = body?.run ?? body
            if (run?.run_id !== followRunId || run?.stack_id !== stackId || !Array.isArray(run.events)) throw new Error('Terraform 단계 응답 오류')
            if (!controller.signal.aborted && trackedRun.current === requestedRun) setResult({ run })
            if (terraformRunActive(run) && !controller.signal.aborted) timer = window.setTimeout(load, 5000)
            return
          }
          if (detail.status !== 404 && detail.status !== 405) throw new Error('Terraform 단계 조회 실패')
        }
        // The API puts queued/running work first. Keep full lookup for explicit run links.
        const path = await managementFetch(preferredRun ? root : root + '?limit=1', { signal })
        if (path.status === 404 || path.status === 405) {
          if (followRunId) throw new Error('Terraform 실행 조회 실패')
          if (!controller.signal.aborted && trackedRun.current === requestedRun) setResult({})
          return
        }
        if (!path.ok) throw new Error('Terraform 실행 조회 실패')
        const payload = await path.json()
        if (!Array.isArray(payload?.runs)) throw new Error('Terraform 실행 응답 오류')
        const scoped = (payload.runs as TerraformRun[]).filter((item) => item.stack_id === stackId)
        const preferred = scoped.find((item) => item.run_id === preferredRun)
        const latest = scoped[0]
        summary = followRunId ? scoped.find((item) => item.run_id === followRunId)
          : scoped.find(terraformRunActive)
            ?? (preferred && latest && Date.parse(preferred.updated_at) >= Date.parse(latest.updated_at) ? preferred : latest)
        if (followRunId && !summary) throw new Error('Terraform 실행을 아직 확인하지 못했습니다.')
        let run = summary
        if (completed && summary && !summary.events && sameCompletedRun(summary, completed)) {
          run = completed
        } else if (summary && !summary.events) {
          const detail = await managementFetch(root + '/' + encodeURIComponent(summary.run_id), { signal })
          if (!detail.ok) throw new Error('Terraform 단계 조회 실패')
          const body = await detail.json()
          const next = body?.run ?? body
          if (next?.run_id !== summary.run_id || next?.stack_id !== stackId || !Array.isArray(next?.events)) throw new Error('Terraform 단계 응답 오류')
          run = next
        }
        completed = run && !terraformRunActive(run) ? run : undefined
        if (!controller.signal.aborted && trackedRun.current === requestedRun) setResult({ run })
      } catch {
        if (!controller.signal.aborted && trackedRun.current === requestedRun) {
          setResult((previous) => ({ run: summary ?? previous.run, error: true }))
        }
      } finally {
        if (!controller.signal.aborted && trackedRun.current === requestedRun) setLoadedStack(stackId)
      }
      if (!controller.signal.aborted) timer = window.setTimeout(load, 5000)
    }
    void load()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [active, visible, requestedRun, stackId, refresh, followRunId])
  return { ...result, loaded: loadedStack === stackId, track: (run: TerraformRun) => {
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
const stepLabels: Record<string, string> = { preflight: '실행 대상 확인 중', plan: 'Terraform 계획 확인 중',
  verify_plan: '저장된 계획 재검증 중', apply: 'Terraform 구성 실행 중', destroy: 'Terraform 삭제 실행 중',
  backup_database: 'DB 백업 중' }

export function terraformProgressStatus(progress: TerraformProgressState, run: TerraformRun | undefined, { planning, requesting, disconnected }: {
  planning: boolean; requesting: boolean; disconnected?: boolean
}): ResourceStatus | undefined {
  if (requesting) return { label: '인프라 구성 요청 중', tone: 'blue' }
  if (planning) return { label: 'Terraform 계획 확인 중', tone: 'blue' }
  if (disconnected) return { label: '실행 기록 연결 끊김', tone: 'bad', icon: Unplug }
  if (progress.verification === 'confirmed') return { label: '인프라 구성 완료', tone: 'good' }
  if (progress.verification === 'waiting') return { label: 'AWS 리소스 확인 중', tone: 'blue' }
  if (progress.verification === 'delayed') return { label: 'AWS 리소스 확인 지연', tone: 'muted', icon: Clock3 }
  if (progress.verification === 'unavailable') return { label: 'AWS 리소스 확인 불가', tone: 'muted', icon: Unplug }
  if (!run) return undefined
  if (run.status === 'succeeded' && progress.operation === 'destroy') return { label: 'Terraform 삭제 실행 완료', tone: 'good' }
  const label = progress.operation === 'destroy' ? '인프라 삭제' : progress.operation === 'apply' ? '인프라 구성' : 'Terraform 실행'
  const step = run.status === 'running' && stepLabels[run.events?.at(-1)?.step ?? '']
  return { ...runMarks[run.status], label: step || label + ' ' + runMarks[run.status].label }
}

export function TerraformProgress({ inventory, run, progress = applyProgress({ inventory }), status, working, albObservationError, showStages = true, demoStage, onDemoStart, controls, actions }: {
  inventory?: AwsInventory; run?: TerraformRun; progress?: TerraformProgressState; status?: ResourceStatus; working?: boolean
  albObservationError?: boolean; showStages?: boolean; demoStage?: number | null; onDemoStart?: () => void; controls?: ReactNode; actions?: ReactNode
}) {
  const phase = demoStage == null ? stages.map(({ id }) => progress.phases.get(id) ?? 'waiting')
    : stages.map((_, index): PhaseState => index < demoStage ? 'ready' : index === demoStage ? 'checking' : 'waiting')
  const finished = phase.filter((state) => state === 'ready').length
  const applicable = phase.filter((state) => state !== 'skipped').length
  const demo = demoStage !== undefined
  const progressing = demo ? demoStage !== null : Boolean(run || inventory?.vpc || working)
  const activeStep = demoStage != null ? stages[demoStage]?.active : undefined
  const lastEvent = run?.events?.at(-1)
  const runError = !working && run?.status === 'failed' && lastEvent?.evidence ? executionErrors[lastEvent.evidence] : undefined
  const backupRetained = run?.status === 'succeeded' && progress.operation === 'destroy' && run.events?.some((event) =>
    event.step === 'retain_backup' && event.status === 'succeeded' && event.evidence === 'backup_bucket_retained' && event.aws_id)
  const backup = destroyBackup(run)
  const summary: ResourceStatus | undefined = status ?? (demoStage === demoStageCount ? { label: '모의 배포 완료', tone: 'good' }
    : activeStep ? { label: activeStep, tone: 'blue' } : undefined)

  return <section className="card panel console-terraform" aria-labelledby="terraform-title">
    <header>
      <span className="console-setup-icon"><Cloud size={23} aria-hidden="true" /></span>
      <div><h2 id="terraform-title">{actions ? 'Terraform 인프라' : 'AWS 인프라 배포'}</h2>
        {inventory && <p>{inventory.project} · {inventory.region}</p>}</div>
      {demo && <span className="app-environment is-demo">모의 배포</span>}
      {(actions || summary) && <div className="console-terraform-summary">{summary && <ResourceMark status={summary} />}</div>}
      {controls}
    </header>
    <div className="console-terraform-body">
      <span className="visually-hidden" role="status">{summary?.label}</span>
      {actions}
      {demo && <span className="console-command"><Command size={16} aria-hidden="true" /><code>terraform apply -auto-approve</code></span>}
      {backup && <p className="subtle">삭제 전 DB 백업 · {backup.status === 'running' ? '진행 중'
        : backup.status === 'failed' ? '실패 · 삭제하지 않음'
        : backup.status === 'skipped' ? '건너뜀 · ' + backup.reason
        : <>{backup.atStop ? '중지 시점 백업 사용' : backup.previous ? '직전 삭제의 백업 사용' : '완료'} · <code>{backup.backupId}</code>
          {backup.checkedAt && <> · {formatDateTimeWithSeconds(new Date(backup.checkedAt))} 확인</>}</>}</p>}
      {backupRetained && <p className="subtle">DB 백업 보존</p>}
      {runError && <p role="alert">{runError}
        {lastEvent?.evidence === 'backup_bucket_not_empty' && lastEvent.aws_id && <> <code>{lastEvent.aws_id}</code></>}
      </p>}
      {showStages && progressing && progress.operation !== 'destroy' ? <>
        <div className="console-progress-line">
          <progress aria-label="인프라 배포 단계" aria-valuetext={`전체 ${applicable}단계 중 ${finished}단계 확인`} value={finished} max={applicable || stages.length} />
          <span aria-hidden="true">{finished}/{applicable}</span>
        </div>
        <ol className="console-terraform-steps">
          {stages.map(({ id, title, Icon }, index) => {
            const state = phase[index]
            let mark = marks[state]
            if (!demo && id === 'alb' && albObservationError && (state === 'checking' || state === 'waiting')) {
              mark = { label: 'ALB 구성 조회 불가', tone: 'muted', icon: Unplug }
            } else if (!demo && !working && state === 'checking') {
              mark = { label: '재확인 대기', tone: 'muted', icon: Clock3 }
            }
            return <li key={id} data-stage={mark.tone}>
              <Icon size={17} aria-hidden="true" /><strong>{title}</strong><ResourceMark status={mark} />
            </li>
          })}
        </ol>
      </> : null}
      {run && <details className="detail-disclosure console-run-events" data-terraform-run-id={run.run_id}>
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
