import { ArrowLeft, ArrowRight, Database, FileText, ShieldCheck } from 'lucide-react' /* 장애 타임라인에 쓸 아이콘을 선택한다 */
import { useCallback, useState } from 'react' /* 장애 타임라인에 필요한 React 기능을 불러온다 */
import type { ReactNode } from 'react' /* react에서 타입 정보만 가져온다 */
import { ReportSections } from '../../AppShell' /* 장애 타임라인에 필요한 AppShell 모듈을 불러온다 */
import { MaintenanceHistory } from '../recovery/DrillPanel' /* 장애 타임라인에 필요한 DrillPanel 모듈을 불러온다 */
import { recoveryHistoryRuns, type DrillHistory } from '../recovery/drills' /* 장애 타임라인에 필요한 drills 모듈을 불러온다 */
import { RecoveryTimeline } from '../recovery/RecoveryTimeline' /* 장애 타임라인에 필요한 RecoveryTimeline 모듈을 불러온다 */
import { useRecoveryQuery } from '../recovery/ManualRecoveryControl' /* 장애 타임라인에 필요한 ManualRecoveryControl 모듈을 불러온다 */
import { recoveryPath, type RecoveryRun } from '../recovery/manualRecovery' /* 장애 타임라인에 필요한 manualRecovery 모듈을 불러온다 */
import type { History } from '../recovery/recoveryReport' /* recoveryReport에서 타입 정보만 가져온다 */
import { useObservedIncidents } from './ObservedIncidents' /* 장애 타임라인에 필요한 ObservedIncidents 모듈을 불러온다 */
import { observedNames, type ObservedCategory } from './observedIncident' /* 장애 타임라인에 필요한 observedIncident 모듈을 불러온다 */
import { IncidentActivity } from './IncidentActivity' /* 장애 타임라인에 필요한 IncidentActivity 모듈을 불러온다 */
import { useDemoHistory } from './FailoverHistory' /* 장애 타임라인에 필요한 FailoverHistory 모듈을 불러온다 */
import { useNginxRecovery } from './nginxRecovery' /* 장애 타임라인에 필요한 nginxRecovery 모듈을 불러온다 */
import { categoryCounts, categoryNames, combineRecords, groupDemos, recordCategory, type Category } from './demoRecords' /* 장애 타임라인에 필요한 demoRecords 모듈을 불러온다 */
import type { ManagedStack } from '../stacks/stackScope' /* stackScope에서 타입 정보만 가져온다 */
import { cceUnavailable, incidentDate, incidentHref, incidentStages, incidentState } from './incidentData' /* 장애 타임라인에 필요한 incidentData 모듈을 불러온다 */
import type { IncidentDetail } from './incidentData' /* incidentData에서 타입 정보만 가져온다 */
import { exportIncidentHtml, exportIncidentXlsx } from './incidentExports' /* 장애 타임라인에 필요한 incidentExports 모듈을 불러온다 */
import { DownloadButtons } from '../reports/ReportDownloadButtons' /* 장애 타임라인에 필요한 ReportDownloadButtons 모듈을 불러온다 */
import { LoadingRows } from '../../components/PanelLoading' /* 장애 타임라인에 필요한 PanelLoading 모듈을 불러온다 */
import { StatusMark } from '../../components/visuals' /* 장애 타임라인에 필요한 visuals 모듈을 불러온다 */
import '../../incidents.css' /* 장애 타임라인 화면에 incidents.css 스타일을 적용한다 */
import { useIncidents } from './hooks/useIncidents' /* 장애 타임라인에 필요한 useIncidents 모듈을 불러온다 */
import { IncidentEventLog, IncidentOverview, IncidentSelect, IncidentProgress, IncidentSummary } from './components/IncidentDetails' /* 장애 타임라인에 필요한 IncidentDetails 모듈을 불러온다 */

function IncidentAuditSummary({ detail }: { detail: IncidentDetail }) { /* 장애 타임라인의 IncidentAuditSummary를 화면에 구성한다 */
  const { cce, incident } = detail /* 장애 타임라인의 CCE를 정한다 */
  return ( /* 장애 타임라인 처리 결과를 호출부에 반환한다 */
    <section className="card panel" aria-labelledby="incident-cce-title">{/* 장애 타임라인 구역을 배치한다 */}
      <header className="panel-heading"><h2 id="incident-cce-title"><ShieldCheck size={16} aria-hidden="true" />복구 서버 최신 CCE 결과</h2><code>{incident.target_id}</code></header>{/* ‘복구 서버 최신 CCE 결과’ 머리글을 표시한다 */}
      {cce ? <div className="panel-body incident-cce">{/* 표시 조건에 맞는 장애 타임라인 내용만 렌더링한다 */}
        <div className="tag-list"><span className="badge tag good">양호 {cce.passed}건</span><span className="badge tag bad">취약 {cce.failed}건</span><span className="badge tag muted">미확인 {cce.unknown}건</span></div>{/* 장애 타임라인 영역을 배치한다 */}
        <time className="subtle" dateTime={cce.checked_at}>점검 시각 {incidentDate(cce.checked_at)} KST</time>{/* 장애 타임라인 시각을 배치한다 */}
      </div> : <p className="panel-body subtle">{cceUnavailable(detail)}</p>}{/* 장애 타임라인 영역을 닫는다 */}
    </section> /* 장애 타임라인 구역을 닫는다 */
  ) /* IncidentAuditSummary의 인수 구성을 마친다 */
} /* IncidentAuditSummary의 처리 범위를 닫는다 */

export function Incidents({ id, report, stackSelector, stack }: { id?: string; report: boolean; stackSelector?: ReactNode; stack?: ManagedStack }) { /* 장애 타임라인의 Incidents을 화면에 구성한다 */
  const scope = JSON.stringify([stack?.stack_id, stack?.vpc_id]) /* stringify 호출 결과를 범위 값으로 사용한다 */
  const { list, detail, error } = useIncidents(id, scope, stack?.vpc_id ?? undefined) /* 장애 타임라인에서 목록을 관리할 훅을 호출한다 */
  const [selectedRun, setSelectedRun] = useState<{ scope: string; id: string }>() /* 선택한 실행을 화면 상태로 두고 갱신 함수를 받는다 */
  const selected = selectedRun?.scope === scope ? selectedRun.id : '' /* 선택한 값을 결정할 조건을 비교한다 */
  const managed = stack && (stack.vpc_id || stack.configuration_id || stack.vpc_mode === 'new') /* 관리 대상 값을 결정할 조건을 비교한다 */
  const vpcId = stack?.vpc_id /* 장애 타임라인의 VPC ID를 정한다 */
  const acceptsRecovery = useCallback((data: History) => Array.isArray(data?.runs) && (!vpcId || vpcId === data.vpc), [vpcId]) /* acceptsRecovery 함수의 참조를 의존 값이 바뀔 때까지 유지한다 */
  const recovery = useRecoveryQuery<History>(managed ? recoveryPath(stack.stack_id) + '/runs' : undefined, scope, acceptsRecovery) /* 장애 타임라인에서 복구를 관리할 훅을 호출한다 */
  const acceptsDrills = useCallback((data: DrillHistory) => Array.isArray(data?.items) && (!vpcId || vpcId === data.vpc), [vpcId]) /* acceptsDrills 함수의 참조를 의존 값이 바뀔 때까지 유지한다 */
  const drills = useRecoveryQuery<DrillHistory>(managed ? recoveryPath(stack.stack_id) + '/drills' : undefined, scope, acceptsDrills) /* 장애 타임라인에서 훈련 목록을 관리할 훅을 호출한다 */
  const history = recovery.data /* 장애 타임라인의 이력을 정한다 */
  const currentVpc = vpcId || history?.vpc /* 현재 VPC 값을 결정할 조건을 비교한다 */
  const resolvedStack = stack && currentVpc ? { ...stack, vpc_id: currentVpc } : stack /* resolvedStack 값을 결정할 조건을 비교한다 */
  const currentDrills = drills.data && drills.data.vpc === currentVpc ? drills.data : undefined /* 현재 훈련 목록 값을 결정할 조건을 비교한다 */
  const recoveryError = recovery.error /* 장애 타임라인의 복구 오류를 정한다 */
  const recoveryPending = Boolean(managed && !history && !recoveryError) /* 복구 대기 중인 값을 결정할 조건을 비교한다 */
  const protectedHistory = history && { /* protectedHistory 값을 결정할 조건을 비교한다 */
    ...history, runs: recoveryHistoryRuns(history.runs, currentDrills?.items ?? [], history.vpc), /* 장애 타임라인에서 앞 단계의 결과에 history, 처리를 이어 간다 */
  } /* Incidents의 처리 범위를 닫는다 */
  const [revision, setRevision] = useState(0) /* 리비전을 화면 상태로 두고 갱신 함수를 받는다 */
  const [allVpcs, setAllVpcs] = useState('') /* allVpcs을 화면 상태로 두고 갱신 함수를 받는다 */
  const includeHistory = scope === allVpcs /* includeHistory 값을 결정할 조건을 비교한다 */
  const observed = useObservedIncidents(stack?.stack_id, includeHistory ? null : currentVpc ?? null, revision) /* 장애 타임라인에서 관측을 관리할 훅을 호출한다 */
  const demos = useDemoHistory(stack?.stack_id, vpcId ?? undefined, revision) /* 장애 타임라인에서 demos을 관리할 훅을 호출한다 */
  const nginx = useNginxRecovery(stack?.stack_id, vpcId ?? undefined) /* 장애 타임라인에서 Nginx을 관리할 훅을 호출한다 */
  const [choice, setChoice] = useState<{ scope: string; category: Category | ObservedCategory | 'all' }>() /* choice를 화면 상태로 두고 갱신 함수를 받는다 */
  const category = report && choice?.scope === scope ? choice.category : 'all' /* category 값을 결정할 조건을 비교한다 */
  const [historyScope, setHistoryScope] = useState<string>() /* 이력 범위를 화면 상태로 두고 갱신 함수를 받는다 */
  const grouped = groupDemos(demos.events) /* groupDemos 호출 결과를 grouped 값으로 사용한다 */
  const includePrevious = historyScope === scope || !currentVpc /* includePrevious 값을 결정할 조건을 비교한다 */
  const previous = grouped.filter(run => run.vpc !== currentVpc) /* 이전 조건에 맞는 항목만 남긴다 */
  const records = combineRecords(protectedHistory?.runs ?? [], grouped.filter(run => includePrevious || run.vpc === currentVpc)) /* 기록 목록 조건에 맞는 항목만 남긴다 */
  function select(runId: string) { /* 실행 ID를 받아 장애 타임라인의 select 작업을 처리한다 */
    if (previous.some(run => run.run_id === runId)) setHistoryScope(scope) /* previous.some 값이 비교 기준과 일치하는지 확인한다 */
    setSelectedRun({ scope, id: runId }) /* 선택한 실행을 새 상태로 갱신한다 */
  } /* select의 처리 범위를 닫는다 */
  const counts = categoryCounts(records, nginx.events.length, list?.length ?? 0) /* categoryCounts 호출 결과를 집계 값으로 사용한다 */
  const visibleRecords = category === 'all' ? records : records.filter(record => recordCategory(record) === category) /* 표시 여부 기록 목록 조건에 맞는 항목만 남긴다 */
  const showDatabase = category === 'database' || category === 'all' /* showDatabase 값을 결정할 조건을 비교한다 */
  const showNginx = report && (category === 'nginx' || (category === 'all' && (nginx.events.length > 0 || nginx.error))) /* showNginx 값을 결정할 조건을 비교한다 */
  const isObservation = Object.hasOwn(observedNames, category) /* hasOwn 호출 결과를 isObservation 값으로 사용한다 */
  const showObserved = report && (isObservation || (category === 'all' /* showObserved 값을 결정할 조건을 비교한다 */
    && (observed.records.length > 0 || observed.loading || observed.error))) /* observed.records.length 조건도 함께 만족해야 한다 */
  const showRecovery = !isObservation && category !== 'database' && category !== 'nginx' /* showRecovery 값을 결정할 조건을 비교한다 */
  const includeDemos = category === 'all' || category === 'demoService' || category === 'demoServer' /* includeDemos 값을 결정할 조건을 비교한다 */
  const waiting = (showRecovery && recoveryPending) || (includeDemos && Boolean(demos.loading)) /* waiting 값을 결정할 조건을 비교한다 */
  const historyError = [ /* 장애 타임라인의 이력 오류를 정한다 */
    showRecovery && recoveryError, /* showRecovery를 Incidents 처리에 사용한다 */
    includeDemos && demos.error && '모의 사고 기록을 갱신하지 못했습니다.', /* ‘모의 사고 기록을 갱신하지 못했습니다’ 문구를 장애 타임라인에 포함한다 */
    (category === 'all' || category === 'demoService') && drills.error && '서비스 시연 기록을 갱신하지 못했습니다.', /* 장애 타임라인 값과 기대값을 비교한다 */
  ].filter(Boolean).join(' ') /* 필터를 Incidents 처리에 사용한다 */
  const hasOtherRecords = observed.records.length > 0 || records.length > 0 || previous.length > 0 || nginx.events.length > 0 /* hasOtherRecords 값을 결정할 조건을 비교한다 */
  const historyVisible = !report || category !== 'all' || records.length > 0 || waiting || Boolean(historyError) /* 이력 표시 여부 값을 결정할 조건을 비교한다 */
    || (!observed.records.length && !nginx.events.length && !list?.length) /* 앞 조건이 거짓이면 이 조건도 검사한다 */
  const previousOption = currentVpc && previous.length > 0 && includeDemos && <label className="incident-previous">{/* previousOption 값을 결정할 조건을 비교한다 */}
    <input type="checkbox" checked={includePrevious} onChange={event => setHistoryScope(event.target.checked ? scope : undefined)} />{/* 장애 타임라인 입력란을 배치한다 */}
    이전 VPC 모의 사고 포함
  </label> /* 1행 장애 타임라인에 원문을 유지해 문자열을 연결한다 · 장애 타임라인 입력 안내를 닫는다 */
  function refreshRecovery() { /* 장애 타임라인에서 복구를 새로 고친다 */
    if (managed) { recovery.refresh(); drills.refresh() } /* 관리 대상 조건에 따라 장애 타임라인 처리를 나눈다 */
    setRevision(value => value + 1) /* 리비전을 새 상태로 갱신한다 */
  } /* refreshRecovery의 처리 범위를 닫는다 */
  const incident = detail?.incident /* 장애 타임라인의 사고를 정한다 */
  const state = incident && incidentState(incident) /* 상태 값을 결정할 조건을 비교한다 */
  return ( /* 장애 타임라인 처리 결과를 호출부에 반환한다 */
    <div className="page incidents-page">{/* 장애 타임라인 영역을 배치한다 */}
      <header className="page-heading incidents-heading">{/* 장애 타임라인 머리글을 배치한다 */}
        <h1 tabIndex={-1}>{report ? '통합 사고 보고서' : '장애 타임라인'}</h1>{/* 장애 타임라인 화면 제목을 배치한다 */}
        {!report && (detail || hasOtherRecords) && <a className="btn btn-solid ops-button" href={incidentHref(true, detail?.incident.id)}>{/* 표시 조건에 맞는 장애 타임라인 내용만 렌더링한다 */}
          <FileText size={16} aria-hidden="true" />사고 보고서 보기</a>}{/* ‘사고 보고서 보기’ FileText을 표시한다 */}
        {report && <a className="btn btn-text ops-button" href={incidentHref(false, detail?.incident.id)}>{/* 표시 조건에 맞는 장애 타임라인 내용만 렌더링한다 */}
          <ArrowLeft size={16} aria-hidden="true" />타임라인</a>}{/* ‘타임라인’ ArrowLeft을 표시한다 */}
      </header>{/* 장애 타임라인 머리글을 닫는다 */}
      {stackSelector}{/* 스택 선택자를 화면에 표시한다 */}
      {report && <ReportSections incident />}{/* 표시 조건에 맞는 장애 타임라인 내용만 렌더링한다 */}
      {stack && report && <div className="incident-categories" role="group" aria-label="사고 유형">{/* 표시 조건에 맞는 장애 타임라인 내용만 렌더링한다 */}
        <button type="button" aria-pressed={category === 'all'} onClick={() => setChoice({ scope, category: 'all' })}>전체</button>{/* ‘전체’ 버튼을 표시한다 */}
        {(Object.keys(observedNames) as ObservedCategory[]).map(key => /* 장애 타임라인에서 사용할 콜백의 입력과 동작을 지정한다 */
          <button type="button" key={key} aria-pressed={category === key} onClick={() => setChoice({ scope, category: key })}>{/* 장애 타임라인 작업 버튼을 화면에 배치한다 */}
            {observedNames[key]} <span>{observed.error ? '!' : observed.loading ? '…' : observed.records.filter(row => row.category === key).length}</span>{/* 표시 조건에 맞는 장애 타임라인 내용만 렌더링한다 */}
          </button>)}{/* 장애 타임라인 버튼을 닫는다 */}
        {(Object.keys(categoryNames) as Category[]).map(key => { /* 장애 타임라인에서 사용할 콜백의 입력과 동작을 지정한다 */
          const loading = key === 'database' ? !list : key === 'nginx' ? nginx.loading /* 로딩 여부 값을 결정할 조건을 비교한다 */
            : key === 'demoService' || key === 'demoServer' ? demos.loading || recoveryPending : recoveryPending /* 장애 타임라인 조건이 거짓일 때 사용할 값을 정한다 */
          const failed = key === 'database' ? error : key === 'nginx' ? nginx.error /* 실패 값을 결정할 조건을 비교한다 */
            : key === 'demoService' || key === 'demoServer' ? demos.error || recoveryError : recoveryError /* 장애 타임라인 조건이 거짓일 때 사용할 값을 정한다 */
          return <button type="button" key={key} aria-pressed={category === key} onClick={() => setChoice({ scope, category: key })}>{/* 장애 타임라인 작업 버튼을 화면에 배치한다 */}
            {categoryNames[key]} <span>{failed ? '!' : loading ? '…' : counts[key]}</span>{/* 표시 조건에 맞는 장애 타임라인 내용만 렌더링한다 */}
          </button> /* 장애 타임라인 버튼을 닫는다 */
        })}{/* Incidents의 처리 범위를 닫는다 */}
      </div>}{/* 장애 타임라인 영역을 닫는다 */}
      {stack && currentVpc && (!report || category === 'all' || isObservation) && <label className="incident-previous">{/* 표시 조건에 맞는 장애 타임라인 내용만 렌더링한다 */}
        <input type="checkbox" checked={includeHistory} onChange={event => setAllVpcs(event.target.checked ? scope : '')} />{/* 장애 타임라인 입력란을 배치한다 */}
        이전 VPC 관측 기록 포함
      </label>}{/* 1행 장애 타임라인에 원문을 유지해 문자열을 연결한다 · 장애 타임라인 입력 안내를 닫는다 */}
      {resolvedStack && showObserved && <IncidentActivity key={scope + category + includeHistory} stack={resolvedStack} /* 표시 조건에 맞는 장애 타임라인 내용만 렌더링한다 */
        observedOnly observed={{ ...observed, records: observed.records.filter(row => category === 'all' || row.category === category) }} /* 장애 타임라인 값과 기대값을 비교한다 */
        incidents={[]} runs={[]} select={select} recoveryPending={false} demos={demos} nginx={{ events: [] }} />}{/* 사고 목록을 하위 컴포넌트에 전달한다 */}
      {report && previousOption}{/* 표시 조건에 맞는 장애 타임라인 내용만 렌더링한다 */}
      {resolvedStack && showRecovery && historyVisible && /* 표시 조건에 맞는 장애 타임라인 내용만 렌더링한다 */
        <RecoveryTimeline key={scope + category} stack={resolvedStack} report={report} records={visibleRecords} /* 장애 타임라인에서 RecoveryTimeline를 렌더링한다 */
          selected={selected} select={select} history={protectedHistory} showSummary={category === 'all' && Boolean(protectedHistory?.runs.length)} /* 선택한을 하위 컴포넌트에 전달한다 */
          previousOption={!report && previousOption} error={historyError} emptyCategory={category === 'all' ? undefined : { ...categoryNames, ...observedNames }[category]} /* previousOption을 하위 컴포넌트에 전달한다 */
          pending={waiting} refreshing={Boolean(managed && recovery.refreshing)} refresh={refreshRecovery} />}{/* 대기 중인을 하위 컴포넌트에 전달한다 */}
      {stack && currentDrills && category === 'all' && <MaintenanceHistory items={currentDrills.items} /* 표시 조건에 맞는 장애 타임라인 내용만 렌더링한다 */
        stack={stack.display_name} count={currentDrills.count}/>}{/* 스택을 하위 컴포넌트에 전달한다 */}
      {resolvedStack && (!report || showNginx) && <IncidentActivity key={scope + (report ? 'nginx' : 'timeline') + includeHistory} stack={resolvedStack} /* 표시 조건에 맞는 장애 타임라인 내용만 렌더링한다 */
        observed={report ? undefined : observed} /* 관측을 하위 컴포넌트에 전달한다 */
        incidents={report ? [] : list ?? (error ? [] : undefined)} runs={report ? [] : records.filter((r): r is RecoveryRun => !('events' in r))} /* 사고 목록을 하위 컴포넌트에 전달한다 */
        select={select} recoveryPending={recoveryPending} demos={demos} nginx={nginx} nginxOnly={report} />}{/* select을 하위 컴포넌트에 전달한다 */}
      {showDatabase && <>{/* 표시 조건에 맞는 장애 타임라인 내용만 렌더링한다 */}
        {(incident || Boolean(list?.length)) && <div className="incident-toolbar">{/* 표시 조건에 맞는 장애 타임라인 내용만 렌더링한다 */}
          {report && <h2>PostgreSQL 장애</h2>}{/* 표시 조건에 맞는 장애 타임라인 내용만 렌더링한다 */}
          {list && <IncidentSelect items={list} id={id || incident?.id} report={report} />}{/* 표시 조건에 맞는 장애 타임라인 내용만 렌더링한다 */}
          {incident && state && <div className="incident-route">{/* 표시 조건에 맞는 장애 타임라인 내용만 렌더링한다 */}
            <span className={`badge tag ${state.tone}`} role="status" title={incidentStages[incident.phase].label}><StatusMark tone={state.tone} />{state.label}</span>{/* state.label을 문구에 표시한다 */}
          </div>}{/* 장애 타임라인 영역을 닫는다 */}
          {report && detail && <div className="button-group">{/* 표시 조건에 맞는 장애 타임라인 내용만 렌더링한다 */}
            <DownloadButtons key={detail.incident.id} onHtml={() => exportIncidentHtml(detail)} onXlsx={() => exportIncidentXlsx(detail)} primaryExcel />{/* 장애 타임라인에서 DownloadButtons을 렌더링한다 */}
          </div>}{/* 장애 타임라인 영역을 닫는다 */}
        </div>}{/* 장애 타임라인 영역을 닫는다 */}
        {error && <p className="card panel panel-body subtle" role="alert">{error}</p>}{/* 표시 조건에 맞는 장애 타임라인 내용만 렌더링한다 */}
        {detail ? <>{/* 표시 조건에 맞는 장애 타임라인 내용만 렌더링한다 */}
          <section className="card panel console-incident-route" aria-label="운영 DB에서 복구 DB로 전환">{/* 장애 타임라인 구역을 배치한다 */}
            <div><span className="console-setup-icon"><Database size={19} aria-hidden="true" /></span><p><strong>운영 DB</strong><code>{detail.incident.primary_id}</code></p></div>{/* ‘운영 DB’ 영역을 표시한다 */}
            <ArrowRight size={20} aria-hidden="true" />{/* 장애 타임라인의 장식 요소를 화면 읽기 순서에서 뺀다 */}
            <div><span className="console-setup-icon"><Database size={19} aria-hidden="true" /></span><p><strong>복구 DB</strong><code>{detail.incident.target_id}</code></p></div>{/* ‘복구 DB’ 영역을 표시한다 */}
          </section>{/* 장애 타임라인 구역을 닫는다 */}
          <IncidentSummary detail={detail} report={report} />{/* 장애 타임라인에서 IncidentSummary를 렌더링한다 */}
          {report ? <div className="incident-report-facts"><IncidentOverview incident={detail.incident} /><IncidentAuditSummary detail={detail} /></div> : <IncidentProgress detail={detail} />}{/* 표시 조건에 맞는 장애 타임라인 내용만 렌더링한다 */}
          <IncidentEventLog events={detail.events} report={report} />{/* 장애 타임라인에서 IncidentEventLog을 렌더링한다 */}
        </> : !error && (!stack || report && (category === 'database' || list?.length !== 0)) && <div className="card panel panel-body incident-report-placeholder">{/* 장애 타임라인에서 여러 요소를 추가 태그 없이 묶는다 */}
          {list?.length === 0 ? <p className="subtle" role="status">저장된 PostgreSQL 장애 기록이 없습니다.</p> /* 표시 조건에 맞는 장애 타임라인 내용만 렌더링한다 */
            : <LoadingRows label="사고 기록 조회 중" count={3} />}{/* 장애 타임라인 조건이 거짓일 때 사용할 값을 정한다 */}
        </div>}{/* 장애 타임라인 영역을 닫는다 */}
      </>}{/* 장애 타임라인에서 여러 요소를 추가 태그 없이 묶는다 */}
    </div> /* 장애 타임라인 영역을 닫는다 */
  ) /* Incidents의 인수 구성을 마친다 */
} /* Incidents의 처리 범위를 닫는다 */
