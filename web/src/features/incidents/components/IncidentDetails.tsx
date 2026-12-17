import { ChevronDown } from 'lucide-react' /* 사고 상세에 쓸 아이콘을 선택한다 */
import { cceUnavailable, duration, eventDurations, incidentDate, incidentHref, incidentStages, objectiveStatus } from '../incidentData' /* 사고 상세에 필요한 incidentData 모듈을 불러온다 */
import type { Incident, IncidentDetail, IncidentEvent } from '../incidentData' /* incidentData에서 타입 정보만 가져온다 */
import { incidentEventHeaders } from '../incidentExports' /* 사고 상세에 필요한 incidentExports 모듈을 불러온다 */
import { formatTime } from '../../../utils/time' /* 사고 상세에 필요한 time 모듈을 불러온다 */
import { StatusMark } from '../../../components/visuals' /* 사고 상세에 필요한 visuals 모듈을 불러온다 */

export function IncidentSelect({ items, id, report }: { items: Incident[]; id?: string; report: boolean }) { /* 사고 상세의 IncidentSelect을 화면에 구성한다 */
  const selection = items.some((item) => item.id === id) ? id : '' /* 선택 정보 조건을 만족하는 항목을 찾는다 */
  return ( /* 사고 상세 처리 결과를 호출부에 반환한다 */
    <label className="report-select incident-select">{/* 사고 상세 입력 안내를 배치한다 */}
      <span>사고 기록</span>{/* ‘사고 기록’ 문구를 표시한다 */}
      <span className="select-wrap">{/* 사고 상세 문구를 배치한다 */}
        <select className="form-control" value={selection} onChange={(event) => { window.location.hash = incidentHref(report, event.target.value) }}>{/* 사고 상세 선택 목록을 배치한다 */}
          {!selection && <option value="" disabled>사고 선택</option>}{/* 표시 조건에 맞는 사고 상세 내용만 렌더링한다 */}
          {items.map((item) => <option value={item.id} key={item.id}>{item.primary_id} · {incidentDate(item.detected_at)}</option>)}{/* 항목 목록을 순서대로 화면에 표시한다 */}
        </select>{/* 사고 상세 선택 목록을 닫는다 */}
        <ChevronDown size={16} aria-hidden="true" />{/* 사고 상세의 장식 요소를 화면 읽기 순서에서 뺀다 */}
      </span>{/* 사고 상세 문구를 닫는다 */}
    </label> /* 사고 상세 입력 안내를 닫는다 */
  ) /* IncidentSelect의 인수 구성을 마친다 */
} /* IncidentSelect의 처리 범위를 닫는다 */

function ObjectiveCard({ label, objective, measured, target, description }: { /* 사고 상세의 ObjectiveCard를 화면에 구성한다 */
  label: string; objective: 'RTO' | 'RPO'; measured: number | null; target: number | null; description: string /* 라벨 항목에 대응하는 값을 지정한다 */
}) { /* ObjectiveCard의 처리 단계를 마친다 */
  const result = objectiveStatus(measured, target) /* objectiveStatus 호출 결과를 결과 값으로 사용한다 */
  return ( /* 사고 상세 처리 결과를 호출부에 반환한다 */
    <section className="incident-stat">{/* 사고 상세 구역을 배치한다 */}
      <h2>{label}</h2>{/* 사고 상세 구역 제목을 배치한다 */}
      <strong className="incident-value">{duration(measured)}</strong>{/* 사고 상세 강조 문구를 배치한다 */}
      <div className="incident-objective"><span>목표 {objective} {target === null ? '미설정' : duration(target)}</span>{/* 사고 상세 영역을 배치한다 */}
        {target !== null && <span className={`badge tag ${result.tone}`}>{result.label}</span>}{/* 표시 조건에 맞는 사고 상세 내용만 렌더링한다 */}
      </div>{/* 사고 상세 영역을 닫는다 */}
      <p className="subtle">{description}</p>{/* 설명을 문단에 표시한다 */}
    </section> /* 사고 상세 구역을 닫는다 */
  ) /* ObjectiveCard의 인수 구성을 마친다 */
} /* ObjectiveCard의 처리 범위를 닫는다 */

export function IncidentSummary({ detail, report }: { detail: IncidentDetail; report: boolean }) { /* 선택한 사고의 복구 목표와 측정값을 비교해 표시한다 */
  const { incident, cce } = detail /* 사고 상세의 사고를 정한다 */
  const total = cce ? cce.passed + cce.failed + cce.unknown : 0 /* 조건에 맞춰 합계를 선택한다 */
  const rate = cce && total ? `${(cce.passed * 100 / total).toFixed(1)}%` : '—' /* rate 값을 결정할 조건을 비교한다 */
  const backup = incident.backup_created_at ? `백업 ${formatTime(Date.parse(incident.backup_created_at))}` : '백업 시각 미확인' /* 조건에 맞춰 백업을 선택한다 */
  return ( /* 사고 상세 처리 결과를 호출부에 반환한다 */
    <div className={`card panel incident-stats${report ? ' has-cce' : ''}`}>{/* 사고 상세 영역을 배치한다 */}
      <ObjectiveCard label="실측 복구 시간" objective="RTO" measured={incident.recovery_seconds} target={incident.target_rto_seconds} /* 사고 상세에서 ObjectiveCard를 렌더링한다 */
        description={incident.outage_at ? '장애 발생 → 앱 정상화 확인' : 'EC2 중지·종료 감지 → 앱 정상화 확인'} />{/* 설명을 하위 컴포넌트에 전달한다 */}
      <ObjectiveCard label="백업 기준 손실 추정" objective="RPO" measured={incident.estimated_loss_seconds} target={incident.target_rpo_seconds} /* 사고 상세에서 ObjectiveCard를 렌더링한다 */
        description={`${backup} → ${incident.outage_at ? '장애 발생' : 'EC2 중지·종료 감지'}`} />{/* 설명을 하위 컴포넌트에 전달한다 */}
      {report && <section className="incident-stat">{/* 표시 조건에 맞는 사고 상세 내용만 렌더링한다 */}
        <h2>최신 CCE 준수율</h2>{/* ‘최신 CCE 준수율’ 구역 제목을 표시한다 */}
        <strong className="incident-value">{rate}</strong>{/* rate를 강조 문구에 표시한다 */}
        <p className="subtle">{cce ? `양호 ${cce.passed} / 점검 대상 ${total} · 미확인 ${cce.unknown}` : cceUnavailable(detail)}</p>{/* CCE를 문단에 표시한다 */}
      </section>}{/* 사고 상세 구역을 닫는다 */}
    </div> /* 사고 상세 영역을 닫는다 */
  ) /* IncidentSummary의 인수 구성을 마친다 */
} /* IncidentSummary의 처리 범위를 닫는다 */

const milestones = ['outage', 'detected', 'restore_started', 'restore_verified', 'dns_confirmed', 'app_verified'] as const /* 사고 상세의 milestones을 정한다 */

export function IncidentProgress({ detail }: { detail: IncidentDetail }) { /* 기록된 이벤트로 사고 대응의 현재 단계를 표시한다 */
  const attemptStart = detail.events.reduce((latest, { kind }, index) => kind === 'restore_started' ? index : latest, 0) /* attemptStart 값을 결정할 조건을 비교한다 */
  const attempt = detail.events.filter(({ kind }, index) => index >= attemptStart || kind === 'outage' || kind === 'detected') /* attempt 조건에 맞는 항목만 남긴다 */
  const latest = new Map(attempt.map((event) => [event.kind, event])) /* 최근 항목을 키별로 관리한다 */
  return ( /* 사고 상세 처리 결과를 호출부에 반환한다 */
    <section className="card panel" aria-labelledby="incident-progress-title">{/* 사고 상세 구역을 배치한다 */}
      <header className="panel-heading"><h2 id="incident-progress-title">복구 진행</h2><span className="subtle">KST</span></header>{/* ‘복구 진행’ 머리글을 표시한다 */}
      <ol className="incident-steps panel-body">{/* 사고 상세 순서 목록을 배치한다 */}
        {milestones.filter((kind) => kind !== 'outage' || latest.has('outage')).map((kind) => { /* 사고 상세에서 사용할 콜백의 입력과 동작을 지정한다 */
          const event = latest.get(kind) /* get 호출 결과를 이벤트 값으로 사용한다 */
          const tone = !event ? 'muted' : kind === 'detected' || kind === 'outage' ? 'bad' : 'good' /* 상태 색상 값을 결정할 조건을 비교한다 */
          return ( /* 사고 상세 처리 결과를 호출부에 반환한다 */
            <li key={kind} className={tone}>{/* 사고 상세 목록 항목을 배치한다 */}
              <StatusMark tone={tone} />{/* 사고 상세에서 StatusMark을 렌더링한다 */}
              <strong>{incidentStages[kind].label}</strong>{/* 사고 상세 강조 문구를 배치한다 */}
              {event ? <time dateTime={event.occurred_at} title={`${incidentDate(event.occurred_at)} KST`}>{formatTime(Date.parse(event.occurred_at))}</time> : <span>대기</span>}{/* 표시 조건에 맞는 사고 상세 내용만 렌더링한다 */}
            </li> /* 사고 상세 목록 항목을 닫는다 */
          ) /* IncidentProgress의 인수 구성을 마친다 */
        })}{/* IncidentProgress의 처리 범위를 닫는다 */}
      </ol>{/* 사고 상세 순서 목록을 닫는다 */}
      <ElapsedStages events={detail.events} />{/* 사고 상세에서 ElapsedStages을 렌더링한다 */}
    </section> /* 사고 상세 구역을 닫는다 */
  ) /* IncidentProgress의 인수 구성을 마친다 */
} /* IncidentProgress의 처리 범위를 닫는다 */

function ElapsedStages({ events }: { events: IncidentEvent[] }) { /* 사고 상세의 ElapsedStages을 화면에 구성한다 */
  const segments = eventDurations(events).filter(({ seconds }) => seconds !== null && seconds > 0) /* segments 조건에 맞는 항목만 남긴다 */
  return ( /* 사고 상세 처리 결과를 호출부에 반환한다 */
    <div className="panel-body incident-breakdown" role="group" aria-labelledby="incident-breakdown-title">{/* 사고 상세 영역을 배치한다 */}
      <h3 id="incident-breakdown-title">단계별 소요 시간</h3>{/* ‘단계별 소요 시간’ 항목 제목을 표시한다 */}
      {segments.length ? <>{/* 표시 조건에 맞는 사고 상세 내용만 렌더링한다 */}
        <div className="incident-duration-bar" aria-hidden="true">{/* 사고 상세의 장식 요소를 화면 읽기 순서에서 뺀다 */}
          {segments.map(({ event, seconds }) => <span key={event.id} data-stage={event.kind} style={{ flexGrow: seconds ?? 0 }} title={`${incidentStages[event.kind].interval} ${duration(seconds)}`} />)}{/* segments을 순서대로 화면에 표시한다 */}
        </div>{/* 사고 상세 영역을 닫는다 */}
        <ul className="incident-legend">{segments.map(({ event, seconds }) => <li key={event.id}>{/* 사고 상세 목록을 배치한다 */}
          <i data-stage={event.kind} aria-hidden="true" />{incidentStages[event.kind].interval} <strong>{duration(seconds)}</strong>{/* 사고 상세의 장식 요소를 화면 읽기 순서에서 뺀다 */}
        </li>)}</ul>{/* 사고 상세 목록 항목을 닫는다 */}
      </> : <p className="subtle">다음 단계가 기록되면 소요 시간이 표시됩니다.</p>}{/* 사고 상세에서 여러 요소를 추가 태그 없이 묶는다 */}
    </div> /* 사고 상세 영역을 닫는다 */
  ) /* ElapsedStages의 인수 구성을 마친다 */
} /* ElapsedStages의 처리 범위를 닫는다 */

export function IncidentEventLog({ events, report }: { events: IncidentEvent[]; report: boolean }) { /* 사고 이벤트와 관측 시각을 한 곳에서 보여 준다 */
  const table = ( /* 사고 상세의 표를 정한다 */
    <div className="incident-table-wrap" role="region" aria-label="복구 이벤트 표" tabIndex={0}>{/* 사고 상세 영역을 배치한다 */}
      <table className="incident-table">{/* 사고 상세 표를 배치한다 */}
        <thead><tr>{incidentEventHeaders.map((name) => <th key={name} scope="col">{name}</th>)}</tr></thead>{/* 사고 상세 표 머리글을 배치한다 */}
        <tbody>{eventDurations(events).map(({ event, seconds }) => ( /* 사고 상세 표 본문을 배치한다 */
          <tr key={event.id}>{/* 사고 상세 행을 배치한다 */}
            <th scope="row">{incidentStages[event.kind].label}</th>{/* 사고 상세 제목 셀을 배치한다 */}
            <td><time dateTime={event.occurred_at}>{incidentDate(event.occurred_at)}</time></td>{/* 사고 상세 셀을 배치한다 */}
            <td>{duration(seconds)}</td><td>{event.source}</td><td><code>{event.subject}</code></td><td>{event.evidence ?? '—'}</td>{/* event.source를 셀에 표시한다 */}
          </tr> /* 사고 상세 행을 닫는다 */
        ))}</tbody>{/* tbody를 IncidentEventLog 처리에 사용한다 */}
      </table>{/* 사고 상세 표를 닫는다 */}
    </div> /* 사고 상세 영역을 닫는다 */
  ) /* IncidentEventLog의 인수 구성을 마친다 */
  return report ? ( /* 사고 상세 처리 결과를 호출부에 반환한다 */
    <section className="card panel" aria-labelledby="incident-events-title">{/* 사고 상세 구역을 배치한다 */}
      <header className="panel-heading"><h2 id="incident-events-title">복구 과정</h2></header>{/* ‘복구 과정’ 머리글을 표시한다 */}
      {table}{/* 표를 화면에 표시한다 */}
    </section> /* 사고 상세 구역을 닫는다 */
  ) : ( /* IncidentEventLog의 인수 구성을 마친다 */
    <details className="card panel incident-event-log">{/* 사고 상세 상세 영역을 배치한다 */}
      <summary className="panel-heading"><strong>이벤트 기록</strong><span className="subtle">{events.length}건 <ChevronDown size={16} aria-hidden="true" /></span></summary>{/* ‘이벤트 기록’ 펼침 제목을 표시한다 */}
      {table}{/* 표를 화면에 표시한다 */}
    </details> /* 사고 상세 상세 영역을 닫는다 */
  ) /* IncidentEventLog의 인수 구성을 마친다 */
} /* IncidentEventLog의 처리 범위를 닫는다 */

export function IncidentOverview({ incident }: { incident: Incident }) { /* 사고 상세의 IncidentOverview를 화면에 구성한다 */
  return ( /* 사고 상세 처리 결과를 호출부에 반환한다 */
    <section className="card panel" aria-labelledby="incident-overview-title">{/* 사고 상세 구역을 배치한다 */}
      <header className="panel-heading"><h2 id="incident-overview-title">장애 개요</h2><span className="subtle">{incident.project} · {incident.region}</span></header>{/* ‘장애 개요’ 머리글을 표시한다 */}
      <dl className="panel-body incident-facts">{/* 사고 상세 설명 목록을 배치한다 */}
        <div><dt>운영 DB ID</dt><dd><code>{incident.primary_id}</code></dd></div>{/* ‘운영 DB ID’ 영역을 표시한다 */}
        <div><dt>복구 DB ID</dt><dd><code>{incident.target_id}</code></dd></div>{/* ‘복구 DB ID’ 영역을 표시한다 */}
        <div><dt>백업 ID</dt><dd><code>{incident.backup_id ?? '—'}</code></dd></div>{/* ‘백업 ID’ 영역을 표시한다 */}
        <div><dt>백업 생성 시각</dt><dd>{incident.backup_created_at && <time dateTime={incident.backup_created_at}>{incidentDate(incident.backup_created_at)} KST</time>}{!incident.backup_created_at && '—'}</dd></div>{/* ‘백업 생성 시각’ 영역을 표시한다 */}
      </dl>{/* 사고 상세 설명 목록을 닫는다 */}
    </section> /* 사고 상세 구역을 닫는다 */
  ) /* IncidentOverview의 인수 구성을 마친다 */
} /* IncidentOverview의 처리 범위를 닫는다 */
