import { Cloud, Command, Layers, Network, Route, Server } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { ResourceMark } from './ArchitectureMap'
import type { AwsInventory } from './awsInventory'
import { executionErrors } from './TerraformActions'
import { formatTime } from './time'
import type { TrafficSnapshot } from './trafficData'
import type { Tone } from './visuals'

const stages = [
  { id: 'vpc', title: 'VPC와 네트워크', active: 'VPC 생성 중', Icon: Cloud },
  { id: 'subnet', title: '서브넷과 라우팅', active: '서브넷 연결 중', Icon: Layers },
  { id: 'nat', title: 'NAT 게이트웨이', active: 'NAT 생성 중', Icon: Route },
  { id: 'ec2', title: 'EC2 인스턴스', active: 'EC2 시작 중', Icon: Server },
  { id: 'alb', title: 'ALB와 대상 그룹', active: 'ALB 연결 중', Icon: Network },
] as const

export type TerraformEvent = {
  seq: number
  status: string
  step?: string
  resource_address?: string | null
  observed_at?: string
  aws_id?: string | null
  evidence?: string | null
}
export type TerraformRun = {
  run_id: string
  stack_id: string
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'canceled' | 'cancelled'
  updated_at: string
  revision?: string
  source?: string
  events?: TerraformEvent[]
}

type ExpectedTopology = { stack_id: string; revision: string; resources: { kind: string; enabled: boolean; aws_id?: string | null }[] }

export function useExpectedTopology(stackId: string | undefined, active: boolean) {
  const [record, setRecord] = useState<ExpectedTopology>()
  useEffect(() => {
    if (!active || !stackId) return
    const controller = new AbortController()
    void fetch('/api/stacks/' + encodeURIComponent(stackId) + '/expected-topology', { signal: controller.signal, cache: 'no-store' })
      .then((response) => response.ok ? response.json() : null)
      .then((value) => {
        if (!controller.signal.aborted && value?.stack_id === stackId && Array.isArray(value.resources)) setRecord(value)
      })
      .catch(() => { /* Expected configuration is optional. The live inventory remains available. */ })
    return () => controller.abort()
  }, [active, stackId])
  return record?.stack_id === stackId ? record : undefined
}

export function useTerraformRun(stackId: string | undefined, active: boolean) {
  const [result, setResult] = useState<{ run?: TerraformRun; error?: boolean }>({})
  const [requestedRun, setRequestedRun] = useState<string>()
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
          if (!controller.signal.aborted) setResult({})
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
        if (!controller.signal.aborted) setResult({ run })
      } catch {
        if (!controller.signal.aborted) setResult((previous) => ({ ...previous, error: true }))
      }
      if (!controller.signal.aborted) timer = window.setTimeout(load, 5000)
    }
    void load()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [active, requestedRun, stackId])
  return { ...result, track: (run: TerraformRun) => {
    if (run.stack_id !== stackId) return
    setResult({ run })
    setRequestedRun(run.run_id)
  } }
}

function resourceStep(event: TerraformEvent) {
  if (stages.some(({ id }) => id === event.step)) return event.step
  const address = event.resource_address ?? ''
  if (address.includes('aws_nat_gateway')) return 'nat'
  if (/aws_lb[._]/.test(address)) return 'alb'
  if (address.includes('aws_instance')) return 'ec2'
  if (/aws_subnet|aws_route_table/.test(address)) return 'subnet'
  if (/aws_vpc[.]|aws_internet_gateway/.test(address)) return 'vpc'
}

function observedPhases(inventory: AwsInventory | undefined, traffic: TrafficSnapshot | undefined, run: TerraformRun | undefined, expected?: ExpectedTopology) {
  const latest = new Map<string, TerraformEvent>()
  for (const event of run?.events ?? []) {
    const key = event.resource_address ?? event.step
    if (key && (!latest.has(key) || latest.get(key)!.seq < event.seq)) latest.set(key, event)
  }
  const checks = [
    inventory?.vpc ? [inventory.vpc.state === 'available'] : [],
    inventory?.subnets.map(({ state }) => state === 'available') ?? [],
    inventory?.nat_gateways?.map(({ state }) => state === 'available') ?? [],
    inventory?.instances.map(({ state }) => state === 'running') ?? [],
    traffic?.edges.map(({ state }) => state === 'active') ?? [],
  ]
  const observedIds = new Set([
    ...(inventory?.vpc?.state === 'available' ? [inventory.vpc.id] : []),
    ...(inventory?.subnets.filter(({ state }) => state === 'available').map(({ id }) => id) ?? []),
    ...(inventory?.nat_gateways?.filter(({ state }) => state === 'available').map(({ id }) => id) ?? []),
    ...(inventory?.instances.filter(({ state }) => state === 'running').map(({ id }) => id) ?? []),
    ...(traffic?.edges.filter(({ state }) => state === 'active').map(({ arn }) => arn) ?? []),
  ])
  const kinds: Record<typeof stages[number]['id'], string[]> = {
    vpc: ['vpc', 'aws_vpc'], subnet: ['subnet', 'aws_subnet'], nat: ['nat', 'nat_gateway', 'aws_nat_gateway'],
    ec2: ['ec2', 'instance', 'aws_instance'], alb: ['alb', 'load_balancer', 'aws_lb'],
  }
  return stages.map(({ id }, index): Tone => {
    const events = [...latest.values()].filter((event) => resourceStep(event) === id)
    if (events.some(({ status }) => status === 'failed')) return 'bad'
    const resources = expected?.resources.filter(({ kind, enabled }) => enabled && kinds[id].includes(kind)) ?? []
    if (resources.length && resources.every(({ aws_id }) => Boolean(aws_id && observedIds.has(aws_id)))) return 'good'
    if (events.length && events.every(({ status }) => status === 'skipped')) return 'muted'
    if (checks[index].length && checks[index].every(Boolean) &&
      (id === 'vpc' || events.length > 0 && events.every(({ status }) => status === 'succeeded' || status === 'skipped'))) return 'good'
    return checks[index].length || events.some(({ status }) => status === 'running' || status === 'succeeded') ? 'blue' : 'muted'
  })
}

export const demoStageCount = stages.length

export function TerraformProgress({ inventory, traffic, run, expected, disconnected, demoStage, onDemoStart, controls, actions }: {
  inventory?: AwsInventory; traffic?: TrafficSnapshot; run?: TerraformRun; expected?: ExpectedTopology; disconnected?: boolean
  demoStage?: number | null; onDemoStart?: () => void; controls?: ReactNode; actions?: ReactNode
}) {
  const phase = demoStage == null ? observedPhases(inventory, traffic, run, expected && (!run?.revision || run.revision === expected.revision) ? expected : undefined)
    : stages.map((_, index): Tone => index < demoStage ? 'good' : index === demoStage ? 'blue' : 'muted')
  const finished = phase.filter((tone) => tone === 'good').length
  const demo = demoStage !== undefined
  const progressing = demo ? demoStage !== null && demoStage !== undefined : Boolean(run || inventory?.vpc)
  const activeStep = demoStage != null ? stages[demoStage]?.active : undefined
  const operation = run?.source === 'dashboard' ? run.events?.[0]?.step : undefined
  const operationLabel = operation === 'destroy' ? '인프라 삭제' : '인프라 구성'
  const lastEvent = run?.events?.at(-1)
  const runStatus = run && { queued: '대기 중', running: '진행 중', succeeded: '완료', failed: '실패', canceled: '취소', cancelled: '취소' }[run.status]
  const stepLabels: Record<string, string> = { preflight: '실행 대상 확인 중', plan: '구성 계획 확인 중',
    verify_plan: '삭제 계획 재검증 중', apply: 'Terraform 구성 중', destroy: 'Terraform 삭제 중' }
  const phaseLabel = stepLabels[lastEvent?.step ?? '']

  return <section className="card panel console-terraform" aria-labelledby="terraform-title">
    <header>
      <span className="console-setup-icon"><Cloud size={23} aria-hidden="true" /></span>
      <div><h2 id="terraform-title">{actions ? 'Terraform 인프라' : demoStage === demoStageCount ? 'AWS 인프라 배포 완료' : progressing ? 'AWS 인프라 배포' : '아직 AWS 인프라가 없습니다.'}</h2>
        {inventory && <p>{inventory.project} · {inventory.region}</p>}</div>
      {demo && <span className="app-environment is-demo">모의 배포</span>}
      {controls}
    </header>
    <div className="console-terraform-body">
      {actions}
      {demo && <span className="console-command"><Command size={16} aria-hidden="true" /><code>terraform apply -auto-approve</code></span>}
      {run && <p role="status"><strong>{operation ? operationLabel : 'Terraform 실행'} {runStatus}</strong>
        {run.status === 'running' && phaseLabel && <> · {phaseLabel}</>}
        {run.status === 'failed' && lastEvent?.evidence && executionErrors[lastEvent.evidence] && <> · {executionErrors[lastEvent.evidence]}</>}
      </p>}
      {progressing && operation !== 'destroy' ? <>
        <div className="console-progress-line" role="status"><strong>{activeStep ?? (run?.status === 'failed' ? 'Terraform 실행 실패' : 'AWS 리소스 확인')}</strong><span>{finished} / {stages.length}단계 확인</span></div>
        <progress aria-label="인프라 배포 단계" value={finished} max={stages.length} />
        <ol className="console-terraform-steps">
          {stages.map(({ id, title, Icon }, index) => <li key={id} data-stage={phase[index]}>
            <Icon size={17} aria-hidden="true" /><strong>{title}</strong>
            <ResourceMark status={{ tone: phase[index], label: phase[index] === 'good' ? '구성 확인' : phase[index] === 'blue' ? '확인 중' : phase[index] === 'bad' ? '실행 실패' : '확인 대기' }} />
          </li>)}
        </ol>
      </> : !inventory?.vpc && !run && <p>Terraform에서 생성한 리소스를 AWS가 확인하면 구성도에 표시합니다.</p>}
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
      {disconnected && <p role="status">Terraform 실행 기록 업데이트 끊김</p>}
    </div>
  </section>
}
