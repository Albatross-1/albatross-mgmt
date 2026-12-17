import { ArrowLeft, ArrowRight, Database, FileText, ShieldCheck } from 'lucide-react'
import { useCallback, useState } from 'react'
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
import { cceUnavailable, incidentDate, incidentHref, incidentStages, incidentState } from './incidentData'
import type { IncidentDetail } from './incidentData'
import { exportIncidentHtml, exportIncidentXlsx } from './incidentExports'
import { DownloadButtons } from '../reports/ReportDownloadButtons'
import { LoadingRows } from '../../components/PanelLoading'
import { StatusMark } from '../../components/visuals'
import '../../incidents.css'
import { useIncidents } from './hooks/useIncidents'
import { IncidentEventLog, IncidentOverview, IncidentSelect, IncidentProgress, IncidentSummary } from './components/IncidentDetails'

function IncidentAuditSummary({ detail }: { detail: IncidentDetail }) {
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
          <IncidentSummary detail={detail} report={report} />
          {report ? <div className="incident-report-facts"><IncidentOverview incident={detail.incident} /><IncidentAuditSummary detail={detail} /></div> : <IncidentProgress detail={detail} />}
          <IncidentEventLog events={detail.events} report={report} />
        </> : !error && (!stack || report && (category === 'database' || list?.length !== 0)) && <div className="card panel panel-body incident-report-placeholder">
          {list?.length === 0 ? <p className="subtle" role="status">저장된 PostgreSQL 장애 기록이 없습니다.</p>
            : <LoadingRows label="사고 기록 조회 중" count={3} />}
        </div>}
      </>}
    </div>
  )
}
