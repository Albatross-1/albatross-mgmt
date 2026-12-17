import { ObservedRow } from './ObservedIncidents'
import type { ObservedHistory } from './observedIncident'
import { useState } from 'react'
import { LoadingRows } from '../../components/PanelLoading'
import { RecordPager } from '../../components/RecordPager'
import { paginate } from '../../components/pagination.ts'
import { Activity, Check, TriangleAlert } from 'lucide-react'
import { DemoObservation, type DemoHistory } from './FailoverHistory'
import { incidentHref, incidentState } from './incidentData'
import type { Incident } from './incidentData'
import { recoveryRunLabel, type RecoveryRun } from '../recovery/manualRecovery'
import { serviceCause, statusText } from '../recovery/recoveryReport'
import { demoKey } from './demoRecords'
import type { NginxRecoveryEvent } from './nginxRecovery'
import type { ManagedStack } from '../stacks/stackScope'
import { formatDateTimeWithSeconds } from '../../utils/time'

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

function DatabaseIncident({ incident }: { incident: Incident }) {
  const at = incident.outage_at ?? incident.detected_at
  const state = incidentState(incident)
  const Icon = state.tone === 'good' ? Check : state.tone === 'bad' ? TriangleAlert : Activity
  return <li className="availability-row">
    <span className={'alert-icon ' + state.tone}><Icon size={16} aria-hidden="true" /></span>
    <div className="availability-event">
      <div className="availability-event-title">
        <a href={incidentHref(false, incident.id)} aria-label={'PostgreSQL 장애 · ' + incident.primary_id + ' · ' + formatDateTimeWithSeconds(Date.parse(at))}>PostgreSQL 장애</a>
        <span className="availability-event-target">{incident.primary_id}</span>
      </div>
      <small>{state.label} · {incident.vpc_id}</small>
    </div>
    <time className="mono" dateTime={at}>{formatDateTimeWithSeconds(Date.parse(at))}</time>
  </li>
}

function ServiceActivity({ run, select }: { run: RecoveryRun; select: (id: string) => void }) {
  const Icon = run.status === 'succeeded' ? Check : run.status === 'failed' ? TriangleAlert : Activity
  return <li className="availability-row">
    <span className={'alert-icon ' + (run.status === 'succeeded' ? 'good' : run.status === 'failed' ? 'bad' : 'blue')}><Icon size={19} /></span>
    <div className="availability-event">
      <div className="availability-event-title">
        <button type="button" className="sr-link" onClick={() => {
          select(run.run_id)
          document.getElementById('sr-detail')?.scrollIntoView({ block: 'start' })
        }}>{recoveryRunLabel(run)}</button>
        <span className="availability-event-target">{run.evidence?.server_name || run.instance_id}</span>
      </div>
      <small>{run.code === 'service_down' ? '중지 확인' : statusText[run.status]} · {serviceCause(run) ?? 'Albatross'} · {run.instance_id}</small>
    </div>
    <time className="mono" dateTime={run.created_at}>{formatDateTimeWithSeconds(Date.parse(run.created_at))}</time>
  </li>
}

const activitiesPerPage = 8

export function IncidentActivity({ stack, incidents, runs, select, recoveryPending, demos, nginx, nginxOnly, observed, observedOnly }: {
  observed?: ObservedHistory; observedOnly?: boolean
  demos: DemoHistory; nginx: { events: NginxRecoveryEvent[]; error?: boolean; loading?: boolean }; nginxOnly?: boolean
  stack: ManagedStack; incidents?: Incident[]; runs: RecoveryRun[]; select: (id: string) => void; recoveryPending: boolean
}) {
  const [requestedPage, setPage] = useState(0)
  const title = observedOnly ? '장애 관측 기록' : nginxOnly ? 'Nginx 자동 복구' : '최근 장애·복구 기록'
  const rows = [
    ...(observed?.records ?? []).map(event => ({ type: 'observed' as const, at: Date.parse(event.updated_at), event })),
    ...runs.map(event => ({ type: 'service' as const, at: Date.parse(event.created_at), event })),
    ...(nginxOnly || observedOnly ? [] : demos.events).map((event) => ({ type: 'demo' as const, at: Date.parse(event.observed_at), event })),
    ...nginx.events.map((event) => ({ type: 'nginx' as const, at: Date.parse(event.observed_at), event })),
    ...(incidents ?? []).map((event) => ({ type: 'incident' as const, at: Date.parse(event.outage_at ?? event.detected_at), event })),
  ].sort((a, b) => b.at - a.at)
  const page = paginate(rows, requestedPage, activitiesPerPage)
  const loading = observed?.loading || (!observedOnly && (nginx.loading || (!nginxOnly && (recoveryPending || demos.loading || !incidents))))
  const heading = observedOnly ? 'observed-title' : 'incident-activity-title'
  return <section className="card panel incident-activity" aria-labelledby={heading}>
    <header className="panel-heading"><h2 id={heading}>{title}</h2><span className="subtle mono">KST</span></header>
    <div className="panel-body">
      {observed?.error && <p className="subtle" role="status">장애 관측 기록을 갱신하지 못했습니다.</p>}
      {observed?.limited && <p className="subtle">최근 관측 기록 200건을 표시합니다.</p>}
      {observed?.last_poll && Date.now() - Date.parse(observed.last_poll) > 120_000 && <p className="subtle" role="status">최근 2분간 새 EC2 관측이 없습니다. 마지막 기록을 표시합니다.</p>}
      {!observedOnly && !nginxOnly && demos.error && <p className="subtle" role="status">모의 사고 기록을 갱신하지 못했습니다.</p>}
      {nginx.error && <p className="subtle" role="status">Nginx 복구 기록을 갱신하지 못했습니다.</p>}
      {rows.length ? <ol className={`availability-list${page.pages > 1 ? ' availability-list-paged' : ''}`} start={page.first + 1} aria-label="장애·복구 기록">
        {page.items.map(({ type, event }) => type === 'observed'
          ? <ObservedRow key={'observed:' + event.id} item={event} report={Boolean(observedOnly)} />
          : type === 'demo'
          ? <DemoObservation key={demoKey(event) + event.kind} event={event} currentVpcId={stack.vpc_id}
            onSelect={() => { select(demoKey(event)); document.getElementById('sr-detail')?.scrollIntoView({ block: 'start' }) }} />
          : type === 'service' ? <ServiceActivity key={'service:' + event.run_id} run={event} select={select} />
          : type === 'nginx' ? <NginxRecoveryObservation key={'nginx:' + event.id} event={event} />
            : <DatabaseIncident key={'incident:' + event.id} incident={event} />)}
      </ol> : loading ? <LoadingRows label="장애 기록 조회 중" count={4} />
        : !observed?.error && (observedOnly || nginxOnly || !demos.error) && !nginx.error && <p className="subtle" role="status">{nginxOnly ? 'Nginx 자동 복구 기록이 없습니다.' : '저장된 장애 기록이 없습니다.'}</p>}
      <RecordPager label={title} page={page.page} pages={page.pages} onPage={setPage} />
    </div>
  </section>
}
