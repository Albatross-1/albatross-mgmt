import { ChevronDown } from 'lucide-react'
import { cceUnavailable, duration, eventDurations, incidentDate, incidentHref, incidentStages, objectiveStatus } from '../incidentData'
import type { Incident, IncidentDetail, IncidentEvent } from '../incidentData'
import { incidentEventHeaders } from '../incidentExports'
import { formatTime } from '../../../utils/time'
import { StatusMark } from '../../../components/visuals'

export function IncidentSelect({ items, id, report }: { items: Incident[]; id?: string; report: boolean }) {
  const selection = items.some((item) => item.id === id) ? id : ''
  return (
    <label className="report-select incident-select">
      <span>사고 기록</span>
      <span className="select-wrap">
        <select className="form-control" value={selection} onChange={(event) => { window.location.hash = incidentHref(report, event.target.value) }}>
          {!selection && <option value="" disabled>사고 선택</option>}
          {items.map((item) => <option value={item.id} key={item.id}>{item.primary_id} · {incidentDate(item.detected_at)}</option>)}
        </select>
        <ChevronDown size={16} aria-hidden="true" />
      </span>
    </label>
  )
}

function ObjectiveCard({ label, objective, measured, target, description }: {
  label: string; objective: 'RTO' | 'RPO'; measured: number | null; target: number | null; description: string
}) {
  const result = objectiveStatus(measured, target)
  return (
    <section className="incident-stat">
      <h2>{label}</h2>
      <strong className="incident-value">{duration(measured)}</strong>
      <div className="incident-objective"><span>목표 {objective} {target === null ? '미설정' : duration(target)}</span>
        {target !== null && <span className={`badge tag ${result.tone}`}>{result.label}</span>}
      </div>
      <p className="subtle">{description}</p>
    </section>
  )
}

export function IncidentSummary({ detail, report }: { detail: IncidentDetail; report: boolean }) {
  const { incident, cce } = detail
  const total = cce ? cce.passed + cce.failed + cce.unknown : 0
  const rate = cce && total ? `${(cce.passed * 100 / total).toFixed(1)}%` : '—'
  const backup = incident.backup_created_at ? `백업 ${formatTime(Date.parse(incident.backup_created_at))}` : '백업 시각 미확인'
  return (
    <div className={`card panel incident-stats${report ? ' has-cce' : ''}`}>
      <ObjectiveCard label="실측 복구 시간" objective="RTO" measured={incident.recovery_seconds} target={incident.target_rto_seconds}
        description={incident.outage_at ? '장애 발생 → 앱 정상화 확인' : 'EC2 중지·종료 감지 → 앱 정상화 확인'} />
      <ObjectiveCard label="백업 기준 손실 추정" objective="RPO" measured={incident.estimated_loss_seconds} target={incident.target_rpo_seconds}
        description={`${backup} → ${incident.outage_at ? '장애 발생' : 'EC2 중지·종료 감지'}`} />
      {report && <section className="incident-stat">
        <h2>최신 CCE 준수율</h2>
        <strong className="incident-value">{rate}</strong>
        <p className="subtle">{cce ? `양호 ${cce.passed} / 점검 대상 ${total} · 미확인 ${cce.unknown}` : cceUnavailable(detail)}</p>
      </section>}
    </div>
  )
}

const milestones = ['outage', 'detected', 'restore_started', 'restore_verified', 'dns_confirmed', 'app_verified'] as const

export function IncidentProgress({ detail }: { detail: IncidentDetail }) {
  const attemptStart = detail.events.reduce((latest, { kind }, index) => kind === 'restore_started' ? index : latest, 0)
  const attempt = detail.events.filter(({ kind }, index) => index >= attemptStart || kind === 'outage' || kind === 'detected')
  const latest = new Map(attempt.map((event) => [event.kind, event]))
  return (
    <section className="card panel" aria-labelledby="incident-progress-title">
      <header className="panel-heading"><h2 id="incident-progress-title">복구 진행</h2><span className="subtle">KST</span></header>
      <ol className="incident-steps panel-body">
        {milestones.filter((kind) => kind !== 'outage' || latest.has('outage')).map((kind) => {
          const event = latest.get(kind)
          const tone = !event ? 'muted' : kind === 'detected' || kind === 'outage' ? 'bad' : 'good'
          return (
            <li key={kind} className={tone}>
              <StatusMark tone={tone} />
              <strong>{incidentStages[kind].label}</strong>
              {event ? <time dateTime={event.occurred_at} title={`${incidentDate(event.occurred_at)} KST`}>{formatTime(Date.parse(event.occurred_at))}</time> : <span>대기</span>}
            </li>
          )
        })}
      </ol>
      <ElapsedStages events={detail.events} />
    </section>
  )
}

function ElapsedStages({ events }: { events: IncidentEvent[] }) {
  const segments = eventDurations(events).filter(({ seconds }) => seconds !== null && seconds > 0)
  return (
    <div className="panel-body incident-breakdown" role="group" aria-labelledby="incident-breakdown-title">
      <h3 id="incident-breakdown-title">단계별 소요 시간</h3>
      {segments.length ? <>
        <div className="incident-duration-bar" aria-hidden="true">
          {segments.map(({ event, seconds }) => <span key={event.id} data-stage={event.kind} style={{ flexGrow: seconds ?? 0 }} title={`${incidentStages[event.kind].interval} ${duration(seconds)}`} />)}
        </div>
        <ul className="incident-legend">{segments.map(({ event, seconds }) => <li key={event.id}>
          <i data-stage={event.kind} aria-hidden="true" />{incidentStages[event.kind].interval} <strong>{duration(seconds)}</strong>
        </li>)}</ul>
      </> : <p className="subtle">다음 단계가 기록되면 소요 시간이 표시됩니다.</p>}
    </div>
  )
}

export function IncidentEventLog({ events, report }: { events: IncidentEvent[]; report: boolean }) {
  const table = (
    <div className="incident-table-wrap" role="region" aria-label="복구 이벤트 표" tabIndex={0}>
      <table className="incident-table">
        <thead><tr>{incidentEventHeaders.map((name) => <th key={name} scope="col">{name}</th>)}</tr></thead>
        <tbody>{eventDurations(events).map(({ event, seconds }) => (
          <tr key={event.id}>
            <th scope="row">{incidentStages[event.kind].label}</th>
            <td><time dateTime={event.occurred_at}>{incidentDate(event.occurred_at)}</time></td>
            <td>{duration(seconds)}</td><td>{event.source}</td><td><code>{event.subject}</code></td><td>{event.evidence ?? '—'}</td>
          </tr>
        ))}</tbody>
      </table>
    </div>
  )
  return report ? (
    <section className="card panel" aria-labelledby="incident-events-title">
      <header className="panel-heading"><h2 id="incident-events-title">복구 과정</h2></header>
      {table}
    </section>
  ) : (
    <details className="card panel incident-event-log">
      <summary className="panel-heading"><strong>이벤트 기록</strong><span className="subtle">{events.length}건 <ChevronDown size={16} aria-hidden="true" /></span></summary>
      {table}
    </details>
  )
}

export function IncidentOverview({ incident }: { incident: Incident }) {
  return (
    <section className="card panel" aria-labelledby="incident-overview-title">
      <header className="panel-heading"><h2 id="incident-overview-title">장애 개요</h2><span className="subtle">{incident.project} · {incident.region}</span></header>
      <dl className="panel-body incident-facts">
        <div><dt>운영 DB ID</dt><dd><code>{incident.primary_id}</code></dd></div>
        <div><dt>복구 DB ID</dt><dd><code>{incident.target_id}</code></dd></div>
        <div><dt>백업 ID</dt><dd><code>{incident.backup_id ?? '—'}</code></dd></div>
        <div><dt>백업 생성 시각</dt><dd>{incident.backup_created_at && <time dateTime={incident.backup_created_at}>{incidentDate(incident.backup_created_at)} KST</time>}{!incident.backup_created_at && '—'}</dd></div>
      </dl>
    </section>
  )
}
