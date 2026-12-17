import { usePageVisible } from '../../observations/visibility'
import { ArrowLeft, ArrowRight, ChevronDown, Database, FileText, ShieldCheck } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { ReportSections } from '../../AppShell'
import { MaintenanceHistory } from '../recovery/DrillPanel'
import { recoveryHistoryRuns, type DrillHistory } from '../recovery/drills'
import { RecoveryTimeline } from '../recovery/RecoveryTimeline'
import { useRecoveryQuery } from '../recovery/ManualRecoveryControl'
import { recoveryPath, type RecoveryRun } from '../recovery/manualRecovery'
import type { History } from '../recovery/recoveryReport'
import { useObservedIncidents } from './ObservedIncidents'
import { observedNames, type ObservedCategory } from './observedIncident'
import { IncidentActivity } from './IncidentActivity'
import { useDemoHistory } from './FailoverHistory'
import { useNginxRecovery } from './nginxRecovery'
import { categoryCounts, categoryNames, combineRecords, groupDemos, recordCategory, type Category } from './demoRecords'
import type { ManagedStack } from '../stacks/stackScope'
import { cceUnavailable, duration, eventDurations, getIncident, incidentDate, incidentHref, incidentStages, incidentState, listIncidents, objectiveStatus } from './incidentData'
import type { Incident, IncidentDetail, IncidentEvent } from './incidentData'
import { exportIncidentHtml, exportIncidentXlsx, incidentEventHeaders } from './incidentExports'
import { DownloadButtons } from '../reports/ReportDownloadButtons'
import { formatTime } from '../../utils/time'
import { LoadingRows } from '../../components/PanelLoading'
import { StatusMark } from '../../components/visuals'
import '../../incidents.css'

type IncidentData = { scope?: string; requestedId?: string; list?: Incident[]; detail?: IncidentDetail; error?: string }

function useIncidents(requestedId: string | undefined, scope: string, vpcId?: string) {
  const [data, setData] = useState<IncidentData>({})
  const visible = usePageVisible()
  useEffect(() => {
    if (!visible) return
    const controller = new AbortController()
    let timer: number | undefined

    async function refresh() {
      let list: Incident[] | undefined
      try {
        const signal = () => AbortSignal.any([controller.signal, AbortSignal.timeout(8_000)])
        list = (await listIncidents(signal(), vpcId)).filter((row) => !vpcId || row.vpc_id === vpcId)
        const id = requestedId || list[0]?.id
        if (!controller.signal.aborted) setData((previous) => ({ scope, requestedId, list,
          detail: previous.scope === scope && previous.detail?.incident.id === id ? previous.detail : undefined }))
        const detail = id ? await getIncident(id, signal(), vpcId) : undefined
        if (vpcId && detail && detail.incident.vpc_id !== vpcId) throw new Error('선택한 VPC의 사고 기록을 확인할 수 없습니다.')
        if (!controller.signal.aborted) setData({ scope, requestedId, list, detail })
      } catch (error) {
        if (!controller.signal.aborted) setData((previous) => ({
          scope, requestedId, list: list ?? (previous.scope === scope ? previous.list : undefined),
          detail: previous.scope === scope && previous.requestedId === requestedId ? previous.detail : undefined,
          error: error instanceof Error ? error.message : '사고 기록을 조회하지 못했습니다.',
        }))
      }
      if (!controller.signal.aborted) timer = window.setTimeout(refresh, 5_000)
    }

    void refresh()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [visible, requestedId, scope, vpcId])
  if (data.scope !== scope) return {}
  return data.requestedId === requestedId ? data : { list: data.list }
}

function IncidentSelect({ items, id, report }: { items: Incident[]; id?: string; report: boolean }) {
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

function Summary({ detail, report }: { detail: IncidentDetail; report: boolean }) {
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

function Progress({ detail }: { detail: IncidentDetail }) {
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

function EventLog({ events, report }: { events: IncidentEvent[]; report: boolean }) {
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

function IncidentOverview({ incident }: { incident: Incident }) {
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

function CurrentCce({ detail }: { detail: IncidentDetail }) {
  const { cce, incident } = detail
  return (
    <section className="card panel" aria-labelledby="incident-cce-title">
      <header className="panel-heading"><h2 id="incident-cce-title"><ShieldCheck size={16} aria-hidden="true" />복구 서버 최신 CCE 결과</h2><code>{incident.target_id}</code></header>
      {cce ? <div className="panel-body incident-cce">
        <div className="tag-list"><span className="badge tag good">양호 {cce.passed}건</span><span className="badge tag bad">취약 {cce.failed}건</span><span className="badge tag muted">미확인 {cce.unknown}건</span></div>
        <time className="subtle" dateTime={cce.checked_at}>점검 시각 {incidentDate(cce.checked_at)} KST</time>
      </div> : <p className="panel-body subtle">{cceUnavailable(detail)}</p>}
    </section>
  )
}

export function Incidents({ id, report, stackSelector, stack }: { id?: string; report: boolean; stackSelector?: ReactNode; stack?: ManagedStack }) {
  const scope = JSON.stringify([stack?.stack_id, stack?.vpc_id])
  const { list, detail, error } = useIncidents(id, scope, stack?.vpc_id ?? undefined)
  const [selectedRun, setSelectedRun] = useState<{ scope: string; id: string }>()
  const selected = selectedRun?.scope === scope ? selectedRun.id : ''
  const managed = stack && (stack.vpc_id || stack.configuration_id || stack.vpc_mode === 'new')
  const vpcId = stack?.vpc_id
  const acceptsRecovery = useCallback((data: History) => Array.isArray(data?.runs) && (!vpcId || vpcId === data.vpc), [vpcId])
  const recovery = useRecoveryQuery<History>(managed ? recoveryPath(stack.stack_id) + '/runs' : undefined, scope, acceptsRecovery)
  const acceptsDrills = useCallback((data: DrillHistory) => Array.isArray(data?.items) && (!vpcId || vpcId === data.vpc), [vpcId])
  const drills = useRecoveryQuery<DrillHistory>(managed ? recoveryPath(stack.stack_id) + '/drills' : undefined, scope, acceptsDrills)
  const history = recovery.data
  const currentVpc = vpcId || history?.vpc
  const resolvedStack = stack && currentVpc ? { ...stack, vpc_id: currentVpc } : stack
  const currentDrills = drills.data && drills.data.vpc === currentVpc ? drills.data : undefined
  const recoveryError = recovery.error
  const recoveryPending = Boolean(managed && !history && !recoveryError)
  const protectedHistory = history && {
    ...history, runs: recoveryHistoryRuns(history.runs, currentDrills?.items ?? [], history.vpc),
  }
  const [revision, setRevision] = useState(0)
  const [allVpcs, setAllVpcs] = useState('')
  const includeHistory = scope === allVpcs
  const observed = useObservedIncidents(stack?.stack_id, includeHistory ? null : currentVpc ?? null, revision)
  const demos = useDemoHistory(stack?.stack_id, vpcId ?? undefined, revision)
  const nginx = useNginxRecovery(stack?.stack_id, vpcId ?? undefined)
  const [choice, setChoice] = useState<{ scope: string; category: Category | ObservedCategory | 'all' }>()
  const category = report && choice?.scope === scope ? choice.category : 'all'
  const [historyScope, setHistoryScope] = useState<string>()
  const grouped = groupDemos(demos.events)
  const includePrevious = historyScope === scope || !currentVpc
  const previous = grouped.filter(run => run.vpc !== currentVpc)
  const records = combineRecords(protectedHistory?.runs ?? [], grouped.filter(run => includePrevious || run.vpc === currentVpc))
  function select(runId: string) {
    if (previous.some(run => run.run_id === runId)) setHistoryScope(scope)
    setSelectedRun({ scope, id: runId })
  }
  const counts = categoryCounts(records, nginx.events.length, list?.length ?? 0)
  const visibleRecords = category === 'all' ? records : records.filter(record => recordCategory(record) === category)
  const showDatabase = category === 'database' || category === 'all'
  const showNginx = report && (category === 'nginx' || (category === 'all' && (nginx.events.length > 0 || nginx.error)))
  const isObservation = Object.hasOwn(observedNames, category)
  const showObserved = report && (isObservation || (category === 'all'
    && (observed.records.length > 0 || observed.loading || observed.error)))
  const showRecovery = !isObservation && category !== 'database' && category !== 'nginx'
  const includeDemos = category === 'all' || category === 'demoService' || category === 'demoServer'
  const waiting = (showRecovery && recoveryPending) || (includeDemos && Boolean(demos.loading))
  const historyError = [
    showRecovery && recoveryError,
    includeDemos && demos.error && '모의 사고 기록을 갱신하지 못했습니다.',
    (category === 'all' || category === 'demoService') && drills.error && '서비스 시연 기록을 갱신하지 못했습니다.',
  ].filter(Boolean).join(' ')
  const hasOtherRecords = observed.records.length > 0 || records.length > 0 || previous.length > 0 || nginx.events.length > 0
  const historyVisible = !report || category !== 'all' || records.length > 0 || waiting || Boolean(historyError)
    || (!observed.records.length && !nginx.events.length && !list?.length)
  const previousOption = currentVpc && previous.length > 0 && includeDemos && <label className="incident-previous">
    <input type="checkbox" checked={includePrevious} onChange={event => setHistoryScope(event.target.checked ? scope : undefined)} />
    이전 VPC 모의 사고 포함
  </label>
  function refreshRecovery() {
    if (managed) { recovery.refresh(); drills.refresh() }
    setRevision(value => value + 1)
  }
  const incident = detail?.incident
  const state = incident && incidentState(incident)
  return (
    <div className="page incidents-page">
      <header className="page-heading incidents-heading">
        <h1 tabIndex={-1}>{report ? '통합 사고 보고서' : '장애 타임라인'}</h1>
        {!report && (detail || hasOtherRecords) && <a className="btn btn-solid ops-button" href={incidentHref(true, detail?.incident.id)}>
          <FileText size={16} aria-hidden="true" />사고 보고서 보기</a>}
        {report && <a className="btn btn-text ops-button" href={incidentHref(false, detail?.incident.id)}>
          <ArrowLeft size={16} aria-hidden="true" />타임라인</a>}
      </header>
      {stackSelector}
      {report && <ReportSections incident />}
      {stack && report && <div className="incident-categories" role="group" aria-label="사고 유형">
        <button type="button" aria-pressed={category === 'all'} onClick={() => setChoice({ scope, category: 'all' })}>전체</button>
        {(Object.keys(observedNames) as ObservedCategory[]).map(key =>
          <button type="button" key={key} aria-pressed={category === key} onClick={() => setChoice({ scope, category: key })}>
            {observedNames[key]} <span>{observed.error ? '!' : observed.loading ? '…' : observed.records.filter(row => row.category === key).length}</span>
          </button>)}
        {(Object.keys(categoryNames) as Category[]).map(key => {
          const loading = key === 'database' ? !list : key === 'nginx' ? nginx.loading
            : key === 'demoService' || key === 'demoServer' ? demos.loading || recoveryPending : recoveryPending
          const failed = key === 'database' ? error : key === 'nginx' ? nginx.error
            : key === 'demoService' || key === 'demoServer' ? demos.error || recoveryError : recoveryError
          return <button type="button" key={key} aria-pressed={category === key} onClick={() => setChoice({ scope, category: key })}>
            {categoryNames[key]} <span>{failed ? '!' : loading ? '…' : counts[key]}</span>
          </button>
        })}
      </div>}
      {stack && currentVpc && (!report || category === 'all' || isObservation) && <label className="incident-previous">
        <input type="checkbox" checked={includeHistory} onChange={event => setAllVpcs(event.target.checked ? scope : '')} />
        이전 VPC 관측 기록 포함
      </label>}
      {resolvedStack && showObserved && <IncidentActivity key={scope + category + includeHistory} stack={resolvedStack}
        observedOnly observed={{ ...observed, records: observed.records.filter(row => category === 'all' || row.category === category) }}
        incidents={[]} runs={[]} select={select} recoveryPending={false} demos={demos} nginx={{ events: [] }} />}
      {report && previousOption}
      {resolvedStack && showRecovery && historyVisible &&
        <RecoveryTimeline key={scope + category} stack={resolvedStack} report={report} records={visibleRecords}
          selected={selected} select={select} history={protectedHistory} showSummary={category === 'all' && Boolean(protectedHistory?.runs.length)}
          previousOption={!report && previousOption} error={historyError} emptyCategory={category === 'all' ? undefined : { ...categoryNames, ...observedNames }[category]}
          pending={waiting} refreshing={Boolean(managed && recovery.refreshing)} refresh={refreshRecovery} />}
      {stack && currentDrills && category === 'all' && <MaintenanceHistory items={currentDrills.items}
        stack={stack.display_name} count={currentDrills.count}/>}
      {resolvedStack && (!report || showNginx) && <IncidentActivity key={scope + (report ? 'nginx' : 'timeline') + includeHistory} stack={resolvedStack}
        observed={report ? undefined : observed}
        incidents={report ? [] : list ?? (error ? [] : undefined)} runs={report ? [] : records.filter((r): r is RecoveryRun => !('events' in r))}
        select={select} recoveryPending={recoveryPending} demos={demos} nginx={nginx} nginxOnly={report} />}
      {showDatabase && <>
        {(incident || Boolean(list?.length)) && <div className="incident-toolbar">
          {report && <h2>PostgreSQL 장애</h2>}
          {list && <IncidentSelect items={list} id={id || incident?.id} report={report} />}
          {incident && state && <div className="incident-route">
            <span className={`badge tag ${state.tone}`} role="status" title={incidentStages[incident.phase].label}><StatusMark tone={state.tone} />{state.label}</span>
          </div>}
          {report && detail && <div className="button-group">
            <DownloadButtons key={detail.incident.id} onHtml={() => exportIncidentHtml(detail)} onXlsx={() => exportIncidentXlsx(detail)} primaryExcel />
          </div>}
        </div>}
        {error && <p className="card panel panel-body subtle" role="alert">{error}</p>}
        {detail ? <>
          <section className="card panel console-incident-route" aria-label="운영 DB에서 복구 DB로 전환">
            <div><span className="console-setup-icon"><Database size={19} aria-hidden="true" /></span><p><strong>운영 DB</strong><code>{detail.incident.primary_id}</code></p></div>
            <ArrowRight size={20} aria-hidden="true" />
            <div><span className="console-setup-icon"><Database size={19} aria-hidden="true" /></span><p><strong>복구 DB</strong><code>{detail.incident.target_id}</code></p></div>
          </section>
          <Summary detail={detail} report={report} />
          {report ? <div className="incident-report-facts"><IncidentOverview incident={detail.incident} /><CurrentCce detail={detail} /></div> : <Progress detail={detail} />}
          <EventLog events={detail.events} report={report} />
        </> : !error && (!stack || report && (category === 'database' || list?.length !== 0)) && <div className="card panel panel-body incident-report-placeholder">
          {list?.length === 0 ? <p className="subtle" role="status">저장된 PostgreSQL 장애 기록이 없습니다.</p>
            : <LoadingRows label="사고 기록 조회 중" count={3} />}
        </div>}
      </>}
    </div>
  )
}
