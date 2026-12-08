import { Activity, ArrowRight, ArrowRightLeft, Check, TriangleAlert } from 'lucide-react'
import { useEffect, useState } from 'react'
import { emptyServiceTimeline, latestAvailabilityEvents, observeServices } from './availabilityTimeline'
import type { AlbTimeline, AvailabilityEvent } from './availabilityTimeline'
import type { AwsInstance } from './awsInventory'
import type { ServiceObservation } from './serviceHealth'
import { formatDateTimeWithSeconds } from './time'

const eventStyles = {
  outage: { title: '장애 관측', tone: 'bad', Icon: TriangleAlert },
  recovery: { title: '정상 복귀', tone: 'good', Icon: Check },
  alternative: { title: '대체 응답 확인', tone: 'blue', Icon: ArrowRightLeft },
  'different-az': { title: '다른 AZ 응답 확인', tone: 'blue', Icon: ArrowRightLeft },
}

const collectorTitles: Partial<Record<AvailabilityEvent['kind'], string>> = { outage: '수집 중단', recovery: '수집 재개' }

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

export function AvailabilityPanel({ servicesByNode, serviceCollectedAt, alb, nodes }: {
  servicesByNode: ReadonlyMap<string, ServiceObservation[]>
  serviceCollectedAt?: number
  alb: AlbTimeline
  nodes: ReadonlyArray<AwsInstance>
}) {
  const [serviceTimeline, setServiceTimeline] = useState(emptyServiceTimeline)

  useEffect(() => {
    if (serviceCollectedAt === undefined) return
    setServiceTimeline((previous) => observeServices(previous, serviceCollectedAt, servicesByNode))
  }, [servicesByNode, serviceCollectedAt])

  const events = latestAvailabilityEvents(serviceTimeline, alb)
  const names = new Map(nodes.map((node) => [node.id, node.name ?? node.id]))

  return (
    <section className="card panel availability-panel" aria-labelledby="availability-title">
      <header className="panel-heading">
        <h2 id="availability-title"><Activity size={16} aria-hidden="true" />장애·복구 관측</h2>
        <span className="subtle mono">KST</span>
      </header>
      <div className="panel-body">
        {events.length ? (
          <ol className="availability-list" aria-label="장애·복구 기록">
            {events.map((event) => <Observation key={event.key} event={event} names={names} />)}
          </ol>
        ) : <p className="subtle">{Number.isFinite(Math.max(serviceTimeline.at, alb.at)) ? '관측된 상태 변화 없음' : '헬스체크 수집 대기'}</p>}
      </div>
    </section>
  )
}
