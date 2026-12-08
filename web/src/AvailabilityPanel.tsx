import { Activity, ArrowRight, ArrowRightLeft, Check, TriangleAlert } from 'lucide-react'
import { useEffect, useState } from 'react'
import { FailoverDemo } from './FailoverDemo'
import { DemoObservation, useDemoHistory } from './FailoverHistory'
import { emptyServiceTimeline, latestAvailabilityEvents, observeServices } from './availabilityTimeline'
import type { AlbTimeline, AvailabilityEvent } from './availabilityTimeline'
import type { AwsInstance } from './awsInventory'
import type { NginxRecoveryEvent } from './nginxRecovery'
import type { ServiceObservation } from './serviceHealth'
import { formatDateTimeWithSeconds } from './time'

const eventStyles = {
  outage: { title: '장애 관측', tone: 'bad', Icon: TriangleAlert },
  recovery: { title: '정상 복귀', tone: 'good', Icon: Check },
  alternative: { title: '대체 응답 확인', tone: 'blue', Icon: ArrowRightLeft },
  'different-az': { title: '다른 AZ 응답 확인', tone: 'blue', Icon: ArrowRightLeft },
}

const collectorTitles: Partial<Record<AvailabilityEvent['kind'], string>> = { outage: '수집 중단', recovery: '수집 재개' }

function NginxRecoveryObservation({ event }: { event: NginxRecoveryEvent }) {
  const { status } = event
  const count = event.restarts_after - event.restarts_before
  const Icon = status === 'recovered' ? Check : status === 'failed' ? TriangleAlert : Activity
  const tone = status === 'recovered' ? 'good' : status === 'failed' ? 'bad' : 'blue'
  const title = status === 'failed' ? 'Nginx 자동 복구 미확인'
    : status === 'pending' ? 'Nginx 재시작 관측 중'
      : count > 0 ? 'Nginx 자동 재시작 · 응답 정상' : 'Nginx 프로세스 재시작 · 응답 정상'
  return <li className="availability-row">
    <span className={'alert-icon ' + tone}><Icon size={16} aria-hidden="true" /></span>
    <div className="availability-event">
      <div className="availability-event-title">
        <strong>{title}</strong>
        <span className="availability-event-target">{event.node_name}</span>
      </div>
      <small>
        같은 노드 · {count > 0 ? `자동 재시작 ${count}회` : event.restarted_at ? 'PID 변경' : '정상 기동 미확인'}
        {event.restarted_at && <> · 시작 {formatDateTimeWithSeconds(Date.parse(event.restarted_at))}</>}
        {event.response_at && <> · HTTP 200 확인 {formatDateTimeWithSeconds(Date.parse(event.response_at))}</>}
      </small>
    </div>
    <time className="mono" dateTime={event.observed_at}>{formatDateTimeWithSeconds(Date.parse(event.observed_at))}</time>
  </li>
}

function Observation({ event, names }: { event: AvailabilityEvent; names: ReadonlyMap<string, string> }) {
  const { title: defaultTitle, tone, Icon } = eventStyles[event.kind]
  const title = (event.signal === 'collector' ? collectorTitles[event.kind] : undefined) ?? defaultTitle
  const alternate = event.kind === 'alternative' || event.kind === 'different-az' ? event : undefined
  const source = event.signal === 'alb' ? 'ALB' : 'Prometheus'
  return (
    <li className="availability-row">
      <span className={'alert-icon ' + tone}><Icon size={16} aria-hidden="true" /></span>
      <div className="availability-event">
        <div className="availability-event-title">
          <strong>{title}</strong>
          <span className="availability-event-target">
            {names.get(event.nodeId) ?? event.nodeId}
            {alternate && <><ArrowRight size={13} role="img" aria-label="에서" />{names.get(alternate.responseNodeId) ?? alternate.responseNodeId}</>}
          </span>
        </div>
        <small>
          {source} · {event.name}
          {event.kind === 'outage' && event.reason && <> · <code>{event.reason}</code></>}
          {alternate && <> · <code>{alternate.path}</code> · HTTP {alternate.httpStatus}{alternate.responseZone && <> · {alternate.responseZone}</>}</>}
        </small>
      </div>
      <time className="mono" dateTime={new Date(event.at).toISOString()}>{formatDateTimeWithSeconds(event.at)}</time>
    </li>
  )
}

export function AvailabilityPanel({ stackId, vpcId, busy, servicesByNode, serviceCollectedAt, alb, nodes, nginxEvents, nginxError }: {
  stackId?: string
  vpcId: string
  busy: boolean
  servicesByNode: ReadonlyMap<string, ServiceObservation[]>
  serviceCollectedAt?: number
  alb: AlbTimeline
  nodes: ReadonlyArray<AwsInstance>
  nginxEvents: readonly NginxRecoveryEvent[]
  nginxError?: boolean
}) {
  const [serviceTimeline, setServiceTimeline] = useState(emptyServiceTimeline)

  useEffect(() => {
    if (serviceCollectedAt === undefined) return
    setServiceTimeline((previous) => observeServices(previous, serviceCollectedAt, servicesByNode))
  }, [servicesByNode, serviceCollectedAt])

  const { events: saved, error } = useDemoHistory(stackId, vpcId)
  const events = [
    ...saved.map((event) => ({ type: 'demo' as const, at: Date.parse(event.observed_at), event })),
    ...nginxEvents.map((event) => ({ type: 'nginx' as const, at: Date.parse(event.observed_at), event })),
    ...latestAvailabilityEvents(serviceTimeline, alb).map((event) => ({ type: 'live' as const, at: event.at, event })),
  ].sort((a, b) => b.at - a.at)
  const names = new Map(nodes.map((node) => [node.id, node.name ?? node.id]))

  return (
    <section className="card panel availability-panel" aria-labelledby="availability-title">
      <header className="panel-heading">
        <h2 id="availability-title"><Activity size={16} aria-hidden="true" />장애·복구 관측</h2>
        <span className="subtle mono">KST</span>
      </header>
      <div className="panel-body">
        {stackId && <FailoverDemo stackId={stackId} vpcId={vpcId} busy={busy} />}
        {error && <p className="subtle" role="status">저장된 시연 기록을 갱신하지 못했습니다.</p>}
        {nginxError && <p className="subtle" role="status">Nginx 복구 기록을 갱신하지 못했습니다.</p>}
        {events.length ? (
          <ol className="availability-list" aria-label="장애·복구 기록">
            {events.map((item) => item.type === 'demo'
              ? <DemoObservation key={item.event.run_id + ':' + item.event.kind} event={item.event} />
              : item.type === 'nginx' ? <NginxRecoveryObservation key={item.event.id} event={item.event} />
                : <Observation key={item.event.key} event={item.event} names={names} />)}
          </ol>
        ) : <p className="subtle">{Number.isFinite(Math.max(serviceTimeline.at, alb.at)) ? '관측된 상태 변화 없음' : '헬스체크 수집 대기'}</p>}
      </div>
    </section>
  )
}
