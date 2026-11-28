import { ArrowRight, Network } from 'lucide-react'
import { useState } from 'react'
import type { ReactNode } from 'react'
import { ResourceMark } from './ArchitectureMap'
import type { ResourceStatus } from './ArchitectureMap'
import { AlbTopology, albStatus } from './AlbTopology'
import { albAppResponse, albHealthState, albRouteObservation } from './availabilityTimeline'
import type { AlbService, AlbTimeline } from './availabilityTimeline'
import type { AwsInstance } from './awsInventory'
import { formatTime } from './time'
import type { AlbEdge, AlbTarget, TrafficSnapshot, TrafficState } from './trafficData'

const services = [
  { id: 'web', name: 'Web 기본 경로', path: '/', group: 'Web 대상 그룹', node: 'web' },
  { id: 'api', name: 'API 경로', path: '/api', group: 'API 대상 그룹', node: 'api' },
] as const

function Zone({ name, children, state }: { name: string; children: ReactNode; state?: 'active' | 'failed' | 'waiting' }) {
  return <div className="alb-flow-zone" data-state={state}>
    <strong>{name}</strong>
    {children}
  </div>
}

function RouteDiagram({ ingress, children }: { ingress?: ReactNode; children: ReactNode }) {
  return <div className="alb-flow-diagram">
    <div className="alb-flow-balancer"><Network size={13} aria-hidden="true" />ALB</div>
    {ingress}
    <div className="alb-flow-path">{children}</div>
  </div>
}

function TargetList({ targets, names, onSelect }: {
  targets: AlbTarget[]; names: ReadonlyMap<string, string>; onSelect: (id: string) => void
}) {
  if (!targets.length) return <span className="subtle">등록된 대상 없음</span>
  return <ul className="alb-flow-targets">
    {targets.map((target) => {
      const nodeId = target.node_id
      return <li key={JSON.stringify([target.id, target.port])}>
        {nodeId ? <button type="button" className="edge-node-link" onClick={() => onSelect(nodeId)}>{names.get(nodeId) ?? target.id}</button> : <span>{target.id}</span>}
        <ResourceMark status={albStatus(target)} />
      </li>
    })}
  </ul>
}

function ObservedRoute({ edge, snapshot, timeline, service, names, instances, onSelect }: {
  edge: AlbEdge; snapshot: TrafficSnapshot; timeline: AlbTimeline; service: typeof services[number]
  names: ReadonlyMap<string, string>; instances: readonly AwsInstance[]; onSelect: (id: string) => void
}) {
  const route = albRouteObservation(edge, snapshot, timeline, service.id, instances)
  const response = route?.confirmation ?? route?.response ?? albAppResponse(edge, snapshot, service.id, instances)
  const responseZone = response?.responseZone?.slice(-1).toUpperCase()
  const aDown = route?.a.some((target) => albHealthState(target) === 'unhealthy')
  const cDown = route?.c.some((target) => albHealthState(target) === 'unhealthy')
  const proxyGroups = new Set(edge.groups.filter(({ name }) => name.endsWith(`-${service.id}-proxy`)).map(({ arn }) => arn))
  const conditionalGroups = !route ? new Set(edge.listeners.flatMap(({ routes }) => routes
    .filter(({ other_conditions, hosts }) => other_conditions.length || hosts.length)
    .flatMap(({ forward }) => forward.filter(({ group_arn }) => proxyGroups.has(group_arn)).map(({ group_arn }) => group_arn)))) : undefined
  const conditionalTargets = conditionalGroups?.size ? snapshot.health.filter(({ group_arn }) => conditionalGroups.has(group_arn))
    .flatMap(({ targets }) => targets) : undefined
  const status: ResourceStatus = route?.confirmation ? { label: 'A 장애 뒤 AZ C 응답 확인', tone: 'good' }
    : response ? { label: responseZone ? 'AZ ' + responseZone + ' 응답 관측' : '응답 관측', tone: 'good' }
    : route?.unavailable ? { label: '서비스 불가', tone: 'bad' }
    : route?.activeZone === 'C' ? { label: 'AZ C로 라우팅 전환 · 응답 확인 대기', tone: 'blue' }
    : aDown ? { label: 'AZ A 장애 감지', tone: 'bad' }
    : { label: route ? '실제 응답 확인 대기' : '리스너 규칙 확인 대기', tone: 'muted' }
  return <article className="alb-flow-card">
    <header><div><h3>{service.name}</h3><code>{service.path}</code>
      {route && <span className="subtle">{route.groups.map((arn) => edge.groups.find((group) => group.arn === arn)?.name ?? arn).join(' · ')}</span>}
      {conditionalTargets && <span className="subtle">HAProxy 조건부 규칙 · 경유 미확인</span>}
    </div><span className="alb-flow-status" data-tone={status.tone}><ResourceMark status={status} />{status.label}</span></header>
    {route && <RouteDiagram ingress={route.proxies && <div className="alb-flow-proxy" aria-label="ALB에서 HAProxy로 전달">
      <strong>HAProxy 직접 대상</strong><TargetList targets={route.proxies} names={names} onSelect={onSelect} />
    </div>}>
      <Zone name="AZ A" state={responseZone === 'A' ? 'active' : aDown ? 'failed' : route.activeZone === 'C' ? 'waiting' : undefined}>
        {route.proxies && <span>앱 헬스체크 대상</span>}
        {route.activeZone && <span>{route.activeZone === 'A' ? 'ALB 전달 활성' : 'ALB 전달 중지'}</span>}
        <TargetList targets={route.a} names={names} onSelect={onSelect} />
      </Zone>
      <Zone name="AZ C" state={responseZone === 'C' ? 'active' : cDown ? 'failed' : route.activeZone === 'A' ? 'waiting' : undefined}>
        {route.proxies && <span>앱 헬스체크 대상</span>}
        {route.activeZone && <span>{route.activeZone === 'C' ? 'ALB 전달 활성' : '대기'}</span>}
        <TargetList targets={route.c} names={names} onSelect={onSelect} />
      </Zone>
    </RouteDiagram>}
    {conditionalTargets && <div className="alb-flow-proxy" aria-label="HAProxy 검증 대상">
      <strong>HAProxy 검증 대상</strong><TargetList targets={conditionalTargets} names={names} onSelect={onSelect} />
    </div>}
    {response && <p className="alb-flow-proof">
      {route?.confirmation && <>{names.get(route.confirmation.nodeId) ?? route.confirmation.nodeId}<ArrowRight size={13} aria-label="에서" /></>}
      <strong>{names.get(response.responseNodeId) ?? response.responseNodeId}</strong>
      <code>{response.path}</code><span>HTTP {response.httpStatus}</span>
      <time dateTime={new Date(response.requestAt).toISOString()}>{formatTime(response.requestAt)} KST 요청</time>
    </p>}
  </article>
}

const steps = [
  { title: 'AZ A 경로 활성', a: '응답 중', c: '대기', aState: 'active', cState: 'waiting', action: 'A 서버 장애 시연' },
  { title: 'AZ A 장애 감지', a: '장애', c: '응답 대기', aState: 'failed', cState: 'waiting', action: 'C 응답 확인 시연' },
  { title: 'AZ C 응답 확인', a: '장애', c: '응답 확인', aState: 'failed', cState: 'active', action: '두 대상 장애 시연' },
  { title: '서비스 불가', a: '장애', c: '장애', aState: 'failed', cState: 'failed', action: '처음으로' },
] as const

function FailoverScenario() {
  const [service, setService] = useState<AlbService>('web')
  const [stage, setStage] = useState(0)
  const route = services.find(({ id }) => id === service)!
  const state = steps[stage]
  return <div className="alb-flow-scenario">
    <p className="subtle">AZ A 우선 경로를 가정한 화면 시연입니다.</p>
    <div className="alb-flow-switch" role="group" aria-label="시연 경로">
      {services.map(({ id, name }) => <button type="button" className="btn btn-outline ops-button" key={id} aria-pressed={service === id}
        onClick={() => { setService(id); setStage(0) }}>{name}</button>)}
    </div>
    <article className="alb-flow-card">
      <header><div><h3>{route.group}</h3><code>{route.path}</code></div>
        <strong role="status" className="alb-flow-status" data-tone={stage === 1 || stage === 3 ? 'bad' : 'good'}>{state.title}</strong>
      </header>
      <RouteDiagram>
        <Zone name="AZ A" state={state.aState}><span>{route.node}-a · {state.a}</span></Zone>
        <Zone name="AZ C" state={state.cState}><span>{route.node}-c · {state.c}</span></Zone>
      </RouteDiagram>
    </article>
    <div className="alb-flow-switch">
      <button type="button" className="btn btn-solid ops-button" onClick={() => setStage((stage + 1) % steps.length)}>{state.action}</button>
      {stage === 1 || stage === 2 ? <button type="button" className="btn btn-text ops-button" onClick={() => setStage(0)}>처음으로</button> : null}
    </div>
  </div>
}

export function AlbTrafficPanel({ traffic, timeline, instances, vpcId, onSelect }: {
  traffic: TrafficState; timeline: AlbTimeline; instances: AwsInstance[]; vpcId?: string; onSelect: (id: string) => void
}) {
  const [scenario, setScenario] = useState(false)
  const snapshot = vpcId && traffic.snapshot?.vpc_id === vpcId ? traffic.snapshot : undefined
  const names = new Map(instances.map((node) => [node.id, node.name ?? node.id]))
  return <section className="card panel alb-flow-panel" aria-labelledby="alb-flow-title">
    <header className="panel-heading">
      <h2 id="alb-flow-title"><Network size={17} aria-hidden="true" />ALB 트래픽</h2>
      <div className="alb-flow-switch" role="group" aria-label="ALB 보기">
        <button type="button" className="btn btn-outline ops-button" aria-pressed={!scenario} onClick={() => setScenario(false)}>운영 관측</button>
        <button type="button" className="btn btn-outline ops-button" aria-pressed={scenario} onClick={() => setScenario(true)}>전환 시연</button>
      </div>
    </header>
    {scenario ? <FailoverScenario /> : <div className="alb-flow-scenario">
      <p className="subtle">ALB 전달 규칙과 HTTPS 응답 · 5초 단위 조회</p>
      {snapshot?.edges.length ? <>
        {snapshot.edges.map((edge) => <section className="alb-flow-edge" key={edge.arn} aria-label={edge.name}>
          <strong>{edge.name}</strong>
          <div className="alb-flow-routes">
            {services.map((service) => <ObservedRoute key={service.id} service={service} edge={edge} snapshot={snapshot}
              timeline={timeline} instances={instances} names={names} onSelect={onSelect} />)}
          </div>
        </section>)}
        <details className="alb-flow-details"><summary>리스너·대상과 응답 상세</summary>
          <AlbTopology traffic={traffic} instances={instances} onSelect={onSelect} />
        </details>
      </> : traffic.error ? <p role="status" className="live-empty">{traffic.error}</p>
        : <div className="live-empty" role="status"><ResourceMark status={vpcId && !snapshot
          ? { label: 'ALB 조회 중', tone: 'blue' } : { label: '관측된 ALB 없음', tone: 'muted' }} /></div>}
    </div>}
  </section>
}
