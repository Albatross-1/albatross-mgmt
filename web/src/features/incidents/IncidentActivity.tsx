import { ObservedRow } from './ObservedIncidents' /* 최근 장애 기록에 필요한 ObservedIncidents 모듈을 불러온다 */
import type { ObservedHistory } from './observedIncident' /* observedIncident에서 타입 정보만 가져온다 */
import { useState } from 'react' /* 최근 장애 기록에 필요한 React 기능을 불러온다 */
import { LoadingRows } from '../../components/PanelLoading' /* 최근 장애 기록에 필요한 PanelLoading 모듈을 불러온다 */
import { RecordPager } from '../../components/RecordPager' /* 최근 장애 기록에 필요한 RecordPager 모듈을 불러온다 */
import { paginate } from '../../components/pagination.ts' /* 최근 장애 기록에 필요한 pagination.ts 모듈을 불러온다 */
import { Activity, Check, TriangleAlert } from 'lucide-react' /* 최근 장애 기록에 쓸 아이콘을 선택한다 */
import { DemoObservation, type DemoHistory } from './FailoverHistory' /* 최근 장애 기록에 필요한 FailoverHistory 모듈을 불러온다 */
import { incidentHref, incidentState } from './incidentData' /* 최근 장애 기록에 필요한 incidentData 모듈을 불러온다 */
import type { Incident } from './incidentData' /* incidentData에서 타입 정보만 가져온다 */
import { recoveryRunLabel, type RecoveryRun } from '../recovery/manualRecovery' /* 최근 장애 기록에 필요한 manualRecovery 모듈을 불러온다 */
import { serviceCause, statusText } from '../recovery/recoveryReport' /* 최근 장애 기록에 필요한 recoveryReport 모듈을 불러온다 */
import { demoKey } from './demoRecords' /* 최근 장애 기록에 필요한 demoRecords 모듈을 불러온다 */
import type { NginxRecoveryEvent } from './nginxRecovery' /* nginxRecovery에서 타입 정보만 가져온다 */
import type { ManagedStack } from '../stacks/stackScope' /* stackScope에서 타입 정보만 가져온다 */
import { formatDateTimeWithSeconds } from '../../utils/time' /* 최근 장애 기록에 필요한 time 모듈을 불러온다 */

function NginxRecoveryObservation({ event }: { event: NginxRecoveryEvent }) { /* 최근 장애 기록의 NginxRecoveryObservation을 화면에 구성한다 */
  const { status } = event /* 최근 장애 기록의 상태를 정한다 */
  const count = event.restarts_after - event.restarts_before /* 최근 장애 기록의 개수를 정한다 */
  const Icon = status === 'recovered' ? Check : status === 'failed' ? TriangleAlert : Activity /* 아이콘 값을 결정할 조건을 비교한다 */
  const tone = status === 'recovered' ? 'good' : status === 'failed' ? 'bad' : 'blue' /* 상태 색상 값을 결정할 조건을 비교한다 */
  const title = status === 'failed' ? 'Nginx 자동 복구 미확인' /* 제목 값을 결정할 조건을 비교한다 */
    : status === 'pending' ? 'Nginx 재시작 관측 중' /* 최근 장애 기록 조건이 거짓일 때 사용할 값을 정한다 */
      : count > 0 ? 'Nginx 자동 재시작 · 응답 정상' : 'Nginx 프로세스 재시작 · 응답 정상' /* 최근 장애 기록 조건이 거짓일 때 사용할 값을 정한다 */
  return <li className="availability-row">{/* 최근 장애 기록 목록 항목을 배치한다 */}
    <span className={'alert-icon ' + tone}><Icon size={16} aria-hidden="true" /></span>{/* 최근 장애 기록의 장식 요소를 화면 읽기 순서에서 뺀다 */}
    <div className="availability-event">{/* 최근 장애 기록 영역을 배치한다 */}
      <div className="availability-event-title">{/* 최근 장애 기록 영역을 배치한다 */}
        <strong>{title}</strong>{/* 제목을 강조 문구에 표시한다 */}
        <span className="availability-event-target">{event.node_name}</span>{/* event.node_name를 문구에 표시한다 */}
      </div>{/* 최근 장애 기록 영역을 닫는다 */}
      <small>{/* 최근 장애 기록 보조 설명을 배치한다 */}
        같은 노드 · {count > 0 ? `자동 재시작 ${count}회` : event.restarted_at ? 'PID 변경' : '정상 기동 미확인'}{/* ‘같은 노드 ·’ 문구를 최근 장애 기록에 포함한다 */}
        {event.restarted_at && <> · 시작 {formatDateTimeWithSeconds(Date.parse(event.restarted_at))}</>}{/* 표시 조건에 맞는 최근 장애 기록 내용만 렌더링한다 */}
        {event.response_at && <> · HTTP 200 확인 {formatDateTimeWithSeconds(Date.parse(event.response_at))}</>}{/* 표시 조건에 맞는 최근 장애 기록 내용만 렌더링한다 */}
      </small>{/* 최근 장애 기록 보조 설명을 닫는다 */}
    </div>{/* 최근 장애 기록 영역을 닫는다 */}
    <time className="mono" dateTime={event.observed_at}>{formatDateTimeWithSeconds(Date.parse(event.observed_at))}</time>{/* 최근 장애 기록 시각을 배치한다 */}
  </li> /* 최근 장애 기록 목록 항목을 닫는다 */
} /* NginxRecoveryObservation의 처리 범위를 닫는다 */

function DatabaseIncident({ incident }: { incident: Incident }) { /* 최근 장애 기록의 DatabaseIncident을 화면에 구성한다 */
  const at = incident.outage_at ?? incident.detected_at /* 최근 장애 기록의 시각을 정한다 */
  const state = incidentState(incident) /* incidentState 호출 결과를 상태 값으로 사용한다 */
  const Icon = state.tone === 'good' ? Check : state.tone === 'bad' ? TriangleAlert : Activity /* 아이콘 값을 결정할 조건을 비교한다 */
  return <li className="availability-row">{/* 최근 장애 기록 목록 항목을 배치한다 */}
    <span className={'alert-icon ' + state.tone}><Icon size={16} aria-hidden="true" /></span>{/* 최근 장애 기록의 장식 요소를 화면 읽기 순서에서 뺀다 */}
    <div className="availability-event">{/* 최근 장애 기록 영역을 배치한다 */}
      <div className="availability-event-title">{/* 최근 장애 기록 영역을 배치한다 */}
        <a href={incidentHref(false, incident.id)} aria-label={'PostgreSQL 장애 · ' + incident.primary_id + ' · ' + formatDateTimeWithSeconds(Date.parse(at))}>PostgreSQL 장애</a>{/* 최근 장애 기록 링크를 배치한다 */}
        <span className="availability-event-target">{incident.primary_id}</span>{/* incident.primary_id를 문구에 표시한다 */}
      </div>{/* 최근 장애 기록 영역을 닫는다 */}
      <small>{state.label} · {incident.vpc_id}</small>{/* state.label을 보조 설명에 표시한다 */}
    </div>{/* 최근 장애 기록 영역을 닫는다 */}
    <time className="mono" dateTime={at}>{formatDateTimeWithSeconds(Date.parse(at))}</time>{/* 최근 장애 기록 시각을 배치한다 */}
  </li> /* 최근 장애 기록 목록 항목을 닫는다 */
} /* DatabaseIncident의 처리 범위를 닫는다 */

function ServiceActivity({ run, select }: { run: RecoveryRun; select: (id: string) => void }) { /* 최근 장애 기록의 ServiceActivity를 화면에 구성한다 */
  const Icon = run.status === 'succeeded' ? Check : run.status === 'failed' ? TriangleAlert : Activity /* 아이콘 값을 결정할 조건을 비교한다 */
  return <li className="availability-row">{/* 최근 장애 기록 목록 항목을 배치한다 */}
    <span className={'alert-icon ' + (run.status === 'succeeded' ? 'good' : run.status === 'failed' ? 'bad' : 'blue')}><Icon size={19} /></span>{/* 최근 장애 기록 문구를 배치한다 */}
    <div className="availability-event">{/* 최근 장애 기록 영역을 배치한다 */}
      <div className="availability-event-title">{/* 최근 장애 기록 영역을 배치한다 */}
        <button type="button" className="sr-link" onClick={() => { /* 최근 장애 기록 작업 버튼을 화면에 배치한다 */
          select(run.run_id) /* 최근 장애 기록에서 select을 호출한다 */
          document.getElementById('sr-detail')?.scrollIntoView({ block: 'start' }) /* 최근 장애 기록에서 getElementById를 호출한다 */
        }}>{recoveryRunLabel(run)}</button>{/* ServiceActivity의 처리 단계를 마친다 */}
        <span className="availability-event-target">{run.evidence?.server_name || run.instance_id}</span>{/* run.evidence를 문구에 표시한다 */}
      </div>{/* 최근 장애 기록 영역을 닫는다 */}
      <small>{run.code === 'service_down' ? '중지 확인' : statusText[run.status]} · {serviceCause(run) ?? 'Albatross'} · {run.instance_id}</small>{/* run.code를 보조 설명에 표시한다 */}
    </div>{/* 최근 장애 기록 영역을 닫는다 */}
    <time className="mono" dateTime={run.created_at}>{formatDateTimeWithSeconds(Date.parse(run.created_at))}</time>{/* 최근 장애 기록 시각을 배치한다 */}
  </li> /* 최근 장애 기록 목록 항목을 닫는다 */
} /* ServiceActivity의 처리 범위를 닫는다 */

const activitiesPerPage = 8 /* 최근 장애 기록의 activitiesPerPage를 정한다 */

export function IncidentActivity({ stack, incidents, runs, select, recoveryPending, demos, nginx, nginxOnly, observed, observedOnly }: { /* 최근 장애 기록의 IncidentActivity를 화면에 구성한다 */
  observed?: ObservedHistory; observedOnly?: boolean /* 관측 항목에 대응하는 값을 지정한다 */
  demos: DemoHistory; nginx: { events: NginxRecoveryEvent[]; error?: boolean; loading?: boolean }; nginxOnly?: boolean /* demos 항목에 대응하는 값을 지정한다 */
  stack: ManagedStack; incidents?: Incident[]; runs: RecoveryRun[]; select: (id: string) => void; recoveryPending: boolean /* 스택 항목에 대응하는 값을 지정한다 */
}) { /* IncidentActivity의 처리 단계를 마친다 */
  const [requestedPage, setPage] = useState(0) /* 요청 페이지를 화면 상태로 두고 갱신 함수를 받는다 */
  const title = observedOnly ? '장애 관측 기록' : nginxOnly ? 'Nginx 자동 복구' : '최근 장애·복구 기록' /* 조건에 맞춰 제목을 선택한다 */
  const rows = [ /* 최근 장애 기록의 조회한 행을 정한다 */
    ...(observed?.records ?? []).map(event => ({ type: 'observed' as const, at: Date.parse(event.updated_at), event })), /* 최근 장애 기록에서 를 호출한다 */
    ...runs.map(event => ({ type: 'service' as const, at: Date.parse(event.created_at), event })), /* 최근 장애 기록에서 map을 호출한다 */
    ...(nginxOnly || observedOnly ? [] : demos.events).map((event) => ({ type: 'demo' as const, at: Date.parse(event.observed_at), event })), /* 최근 장애 기록에서 를 호출한다 */
    ...nginx.events.map((event) => ({ type: 'nginx' as const, at: Date.parse(event.observed_at), event })), /* 최근 장애 기록에서 map을 호출한다 */
    ...(incidents ?? []).map((event) => ({ type: 'incident' as const, at: Date.parse(event.outage_at ?? event.detected_at), event })), /* 최근 장애 기록에서 를 호출한다 */
  ].sort((a, b) => b.at - a.at) /* 최근 장애 기록에서 사용할 콜백의 입력과 동작을 지정한다 */
  const page = paginate(rows, requestedPage, activitiesPerPage) /* paginate 호출 결과를 페이지 값으로 사용한다 */
  const loading = observed?.loading || (!observedOnly && (nginx.loading || (!nginxOnly && (recoveryPending || demos.loading || !incidents)))) /* 로딩 여부 값을 결정할 조건을 비교한다 */
  const heading = observedOnly ? 'observed-title' : 'incident-activity-title' /* 조건에 맞춰 heading을 선택한다 */
  return <section className="card panel incident-activity" aria-labelledby={heading}>{/* 최근 장애 기록 구역을 배치한다 */}
    <header className="panel-heading"><h2 id={heading}>{title}</h2><span className="subtle mono">KST</span></header>{/* 최근 장애 기록 머리글을 배치한다 */}
    <div className="panel-body">{/* 최근 장애 기록 영역을 배치한다 */}
      {observed?.error && <p className="subtle" role="status">장애 관측 기록을 갱신하지 못했습니다.</p>}{/* 표시 조건에 맞는 최근 장애 기록 내용만 렌더링한다 */}
      {observed?.limited && <p className="subtle">최근 관측 기록 200건을 표시합니다.</p>}{/* 표시 조건에 맞는 최근 장애 기록 내용만 렌더링한다 */}
      {observed?.last_poll && Date.now() - Date.parse(observed.last_poll) > 120_000 && <p className="subtle" role="status">최근 2분간 새 EC2 관측이 없습니다. 마지막 기록을 표시합니다.</p>}{/* 표시 조건에 맞는 최근 장애 기록 내용만 렌더링한다 */}
      {!observedOnly && !nginxOnly && demos.error && <p className="subtle" role="status">모의 사고 기록을 갱신하지 못했습니다.</p>}{/* 표시 조건에 맞는 최근 장애 기록 내용만 렌더링한다 */}
      {nginx.error && <p className="subtle" role="status">Nginx 복구 기록을 갱신하지 못했습니다.</p>}{/* 표시 조건에 맞는 최근 장애 기록 내용만 렌더링한다 */}
      {rows.length ? <ol className={`availability-list${page.pages > 1 ? ' availability-list-paged' : ''}`} start={page.first + 1} aria-label="장애·복구 기록">{/* 표시 조건에 맞는 최근 장애 기록 내용만 렌더링한다 */}
        {page.items.map(({ type, event }) => type === 'observed' /* page.items을 순서대로 화면에 표시한다 */
          ? <ObservedRow key={'observed:' + event.id} item={event} report={Boolean(observedOnly)} /> /* 최근 장애 기록 조건이 참일 때 사용할 값을 정한다 */
          : type === 'demo' /* 최근 장애 기록 조건이 거짓일 때 사용할 값을 정한다 */
          ? <DemoObservation key={demoKey(event) + event.kind} event={event} currentVpcId={stack.vpc_id} /* 최근 장애 기록 조건이 참일 때 사용할 값을 정한다 */
            onSelect={() => { select(demoKey(event)); document.getElementById('sr-detail')?.scrollIntoView({ block: 'start' }) }} /> /* onSelect을 하위 컴포넌트에 전달한다 */
          : type === 'service' ? <ServiceActivity key={'service:' + event.run_id} run={event} select={select} /> /* 최근 장애 기록 조건이 거짓일 때 사용할 값을 정한다 */
          : type === 'nginx' ? <NginxRecoveryObservation key={'nginx:' + event.id} event={event} /> /* 최근 장애 기록 조건이 거짓일 때 사용할 값을 정한다 */
            : <DatabaseIncident key={'incident:' + event.id} incident={event} />)}{/* 최근 장애 기록 조건이 거짓일 때 사용할 값을 정한다 */}
      </ol> : loading ? <LoadingRows label="장애 기록 조회 중" count={4} /> /* 최근 장애 기록 순서 목록을 닫는다 */
        : !observed?.error && (observedOnly || nginxOnly || !demos.error) && !nginx.error && <p className="subtle" role="status">{nginxOnly ? 'Nginx 자동 복구 기록이 없습니다.' : '저장된 장애 기록이 없습니다.'}</p>}{/* 최근 장애 기록 조건이 거짓일 때 사용할 값을 정한다 */}
      <RecordPager label={title} page={page.page} pages={page.pages} onPage={setPage} />{/* 최근 장애 기록에서 RecordPager을 렌더링한다 */}
    </div>{/* 최근 장애 기록 영역을 닫는다 */}
  </section> /* 최근 장애 기록 구역을 닫는다 */
} /* IncidentActivity의 처리 범위를 닫는다 */
