import { Activity, ArrowRight, ArrowRightLeft, Check, TriangleAlert } from 'lucide-react'
import { useEffect, useState } from 'react'
import {
  emptyAlbTimeline, emptyServiceTimeline, observeAlb, observeServices,
} from './availabilityTimeline'
import type { AvailabilityEvent } from './availabilityTimeline'
import type { AwsInstance } from './awsInventory'
import type { ServiceObservation } from './serviceHealth'
import { formatDateTime, formatTime } from './time'
import type { TrafficSnapshot } from './trafficData'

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
    <li>
      <span className={`alert-icon ${tone}`}><Icon size={16} aria-hidden="true" /></span>
      <div className="availability-event">
        <strong>{title}</strong>
        <p>
          {names.get(event.nodeId) ?? event.nodeId}
          {alternate && <><ArrowRight size={13} aria-label="에서" />{names.get(alternate.responseNodeId) ?? alternate.responseNodeId}</>}
        </p>
        <small>
          {source} · {event.name}
          {event.kind === 'outage' && event.reason && <> · <code>{event.reason}</code></>}
          {alternate && <> · <code>{alternate.path}</code> · HTTP {alternate.httpStatus}{alternate.responseZone && <> · {alternate.responseZone}</>}</>}
        </small>
      </div>
      <time className="mono" dateTime={new Date(event.at).toISOString()} title={`${formatDateTime(event.at)} KST`}>{formatTime(event.at)}</time>
    </li>
  )
}

export function AvailabilityPanel({ servicesByNode, serviceCollectedAt, traffic, vpcId, nodes }: {
  servicesByNode: ReadonlyMap<string, ServiceObservation[]>
  serviceCollectedAt?: number
  traffic?: TrafficSnapshot
  vpcId?: string
  nodes: ReadonlyArray<AwsInstance>
}) {
  const [serviceTimeline, setServiceTimeline] = useState(emptyServiceTimeline)
  const [albTimeline, setAlbTimeline] = useState(emptyAlbTimeline)

  useEffect(() => {
    if (serviceCollectedAt === undefined) return
    setServiceTimeline((previous) => observeServices(previous, serviceCollectedAt, servicesByNode))
  }, [servicesByNode, serviceCollectedAt])

  useEffect(() => {
    if (!traffic || traffic.vpc_id !== vpcId) return
    setAlbTimeline((previous) => observeAlb(previous, traffic))
  }, [traffic, vpcId])

  const alb = vpcId && albTimeline.vpcId === vpcId ? albTimeline : emptyAlbTimeline
  const events = [...serviceTimeline.events, ...alb.events].sort((a, b) => a.at - b.at).slice(-12)
  const names = new Map(nodes.map((node) => [node.id, node.name ?? node.id]))

  return (
    <section className="card panel alerts-panel" aria-labelledby="availability-title">
      <header className="panel-heading"><h2 id="availability-title"><Activity size={16} aria-hidden="true" />장애·복구 관측</h2><span className="subtle mono">KST</span></header>
      <div role="log" aria-label="장애·복구 기록">
        {events.length ? (
          <ol className="alert-list availability-list">
            {events.map((event) => <Observation key={event.key} event={event} names={names} />)}
          </ol>
        ) : <p className="empty-inline">{Number.isFinite(Math.max(serviceTimeline.at, alb.at)) ? '관측된 상태 변화 없음' : '헬스체크 수집 대기'}</p>}
      </div>
    </section>
  )
}
