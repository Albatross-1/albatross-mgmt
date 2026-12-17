import { useState, type ReactNode } from 'react' /* 복구 타임라인에 필요한 React 기능을 불러온다 */
import { LoadingRows } from '../../components/PanelLoading' /* 복구 타임라인에 필요한 PanelLoading 모듈을 불러온다 */
import { RecordPager } from '../../components/RecordPager' /* 복구 타임라인에 필요한 RecordPager 모듈을 불러온다 */
import { paginate } from '../../components/pagination.ts' /* 복구 타임라인에 필요한 pagination.ts 모듈을 불러온다 */
import { Activity, Clock3, LoaderCircle, RefreshCw, Server, TriangleAlert } from 'lucide-react' /* 복구 타임라인에 쓸 아이콘을 선택한다 */
import { recoveryRunLabel, recoveryRunMessage } from './manualRecovery' /* 복구 타임라인에 필요한 manualRecovery 모듈을 불러온다 */
import type { RecoveryRun } from './manualRecovery' /* manualRecovery에서 타입 정보만 가져온다 */
import type { ManagedStack } from '../stacks/stackScope' /* stackScope에서 타입 정보만 가져온다 */
import { formatTime } from '../../utils/time' /* 복구 타임라인에 필요한 time 모듈을 불러온다 */
import { StatusMark } from '../../components/visuals' /* 복구 타임라인에 필요한 visuals 모듈을 불러온다 */
import { DownloadButtons } from '../reports/ReportDownloadButtons' /* 복구 타임라인에 필요한 ReportDownloadButtons 모듈을 불러온다 */
import { downloadFile, downloadHtml } from '../reports/reportDownload' /* 복구 타임라인에 필요한 reportDownload 모듈을 불러온다 */
import { recoveryHtml, recoveryWorkbook, timeNote } from './recoveryExports' /* 복구 타임라인에 필요한 recoveryExports 모듈을 불러온다 */
import { atKst, recoveryReport, recoveryRunsByServer, statusText, summaryFigures } from './recoveryReport' /* 복구 타임라인에 필요한 recoveryReport 모듈을 불러온다 */
import { categoryNames, demoReport, type DemoRecovery, type RecoveryRecord } from '../incidents/demoRecords' /* 복구 타임라인에 필요한 demoRecords 모듈을 불러온다 */
import type { History } from './recoveryReport' /* recoveryReport에서 타입 정보만 가져온다 */
import './recovery.css' /* 복구 타임라인 화면에 recovery.css 스타일을 적용한다 */

type Props = { /* 복구 타임라인에서 사용할 Props 타입을 정의한다 */
  stack: ManagedStack /* 스택 항목에 대응하는 값을 지정한다 */
  history?: History /* 이력 항목에 대응하는 값을 지정한다 */
  records: RecoveryRecord[] /* 기록 목록 항목에 대응하는 값을 지정한다 */
  showSummary?: boolean /* showSummary 항목에 대응하는 값을 지정한다 */
  previousOption?: ReactNode /* previousOption 항목에 대응하는 값을 지정한다 */
  emptyCategory?: string /* emptyCategory 항목에 대응하는 값을 지정한다 */
  error?: string /* 오류 항목에 대응하는 값을 지정한다 */
  report: boolean /* 보고서 항목에 대응하는 값을 지정한다 */
  selected: string /* 선택한 항목에 대응하는 값을 지정한다 */
  select: (runId: string) => void /* select 호출에 필요한 인수를 정한다 */
  pending: boolean /* 대기 중인 항목에 대응하는 값을 지정한다 */
  refreshing: boolean /* refreshing 항목에 대응하는 값을 지정한다 */
  refresh: () => void /* refresh 호출에 필요한 인수를 정한다 */
} /* Props의 처리 범위를 닫는다 */

const recoveryTones = { queued: 'muted', running: 'blue', succeeded: 'good', failed: 'bad', verification_required: 'muted' } as const /* 복구 타임라인의 recoveryTones을 정한다 */

const runsPerPage = 5 /* 복구 타임라인의 runsPerPage를 정한다 */

export function RecoveryTimeline({ stack, history, records, showSummary, previousOption, emptyCategory, error, report, selected, select, pending, refreshing, refresh }: Props) { /* 복구 타임라인의 RecoveryTimeline를 화면에 구성한다 */
  const [runPage, setRunPage] = useState<{ server: string; vpc: string; selected: string; page: number }>() /* 실행 페이지를 화면 상태로 두고 갱신 함수를 받는다 */
  const servers = recoveryRunsByServer(records) /* recoveryRunsByServer 호출 결과를 서버 목록 값으로 사용한다 */
  const run = records.find(row => row.run_id === selected || ('events' in row /* 실행 조건을 만족하는 항목을 찾는다 */
    ? row.linkedRecovery === selected /* 복구 타임라인 조건이 참일 때 사용할 값을 정한다 */
    : row.evidence?.origin === 'simulation' && row.evidence.drill_id === selected)) ?? servers[0]?.runs[0] /* 복구 타임라인 조건이 거짓일 때 사용할 값을 정한다 */
  const server = servers.find(({ id, vpc }) => id === run?.instance_id && vpc === run.vpc) /* 서버 조건을 만족하는 항목을 찾는다 */
  const pageOverride = runPage && runPage.server === server?.id && runPage.vpc === server.vpc && runPage.selected === selected ? runPage.page : undefined /* pageOverride 값을 결정할 조건을 비교한다 */
  const selectedIndex = server?.runs.findIndex((item) => item.run_id === run?.run_id) ?? 0 /* 선택한 순번 값을 결정할 조건을 비교한다 */
  const page = paginate(server?.runs ?? [], pageOverride ?? Math.floor(selectedIndex / runsPerPage), runsPerPage) /* paginate 호출 결과를 페이지 값으로 사용한다 */
  const summary = history?.summary /* 복구 타임라인의 요약을 정한다 */
  const figures = summary && summaryFigures(summary) /* figures 값을 결정할 조건을 비교한다 */
  return <section className={`card panel sr-history${pending || run ? ' sr-history-reserved' : ''}`} id="sr-detail" aria-labelledby="sr-title" aria-busy={pending}>{/* 복구 타임라인 구역을 배치한다 */}
    <header className="panel-heading">{/* 복구 타임라인 머리글을 배치한다 */}
      <h2 id="sr-title"><Activity size={18} aria-hidden="true" />서비스·서버 장애 복구</h2>{/* ‘서비스·서버 장애 복구’ 구역 제목을 표시한다 */}
      <div className="sr-header-actions">{/* 복구 타임라인 영역을 배치한다 */}
        {previousOption}{/* previousOption을 화면에 표시한다 */}
        {servers.length > 0 && <span className="subtle mono">서버 {servers.length}대</span>}{/* 표시 조건에 맞는 복구 타임라인 내용만 렌더링한다 */}
        <button type="button" className="btn btn-text ops-button" onClick={refresh} disabled={pending || refreshing} aria-busy={refreshing}>{/* 복구 타임라인 작업 버튼을 화면에 배치한다 */}
          <RefreshCw size={15} aria-hidden="true" />새로고침
        </button>{/* 1행 복구 타임라인의 장식 요소를 화면 읽기 순서에서 뺀다 · 복구 타임라인 버튼을 닫는다 */}
      </div>{/* 복구 타임라인 영역을 닫는다 */}
    </header>{/* 복구 타임라인 머리글을 닫는다 */}
    {pending && !run && <div className="sr-history-layout sr-pending-layout">{/* 표시 조건에 맞는 복구 타임라인 내용만 렌더링한다 */}
      <div className="sr-browser"><LoadingRows label="복구 대상 서버 조회 중" count={4} /></div>{/* 복구 타임라인 영역을 배치한다 */}
      <div className="panel-body"><LoadingRows label="서비스 복구 기록 조회 중" count={4} /></div>{/* 복구 타임라인 영역을 배치한다 */}
    </div>}{/* 복구 타임라인 영역을 닫는다 */}
    {error && <p className="panel-body subtle" role="status"><TriangleAlert size={16} aria-hidden="true" /> {error}{/* 표시 조건에 맞는 복구 타임라인 내용만 렌더링한다 */}
      {history && ' · 마지막으로 확인한 복구 기록을 표시합니다.'}</p>}{/* 표시 조건에 맞는 복구 타임라인 내용만 렌더링한다 */}
    {!pending && !error && !run && <div className="panel-body sr-empty">{/* 표시 조건에 맞는 복구 타임라인 내용만 렌더링한다 */}
      <span className="console-setup-icon"><Clock3 size={18} aria-hidden="true" /></span>{/* 복구 타임라인의 장식 요소를 화면 읽기 순서에서 뺀다 */}
      <p>{emptyCategory ? emptyCategory + ' 기록이 없습니다.' : '이 VPC에 저장된 서비스 복구 기록이 없습니다.'}</p>{/* emptyCategory를 문단에 표시한다 */}
    </div>}{/* 복구 타임라인 영역을 닫는다 */}
    {showSummary && summary && figures && run && <section className="sr-summary" aria-label="현재 VPC의 누적 복구 통계">{/* 표시 조건에 맞는 복구 타임라인 내용만 렌더링한다 */}
      <span>복구 작업 누적 <strong>{summary.total}건</strong></span>{/* ‘복구 작업 누적’ 문구를 표시한다 */}
      <span>정상 확인 <strong>{summary.succeeded}건</strong></span>{/* ‘정상 확인’ 문구를 표시한다 */}
      <span>실패 <strong>{summary.failed}건</strong></span>{/* ‘실패’ 문구를 표시한다 */}
      <span>확인 필요 <strong>{summary.unverified}건</strong></span>{/* ‘확인 필요’ 문구를 표시한다 */}
      <span>대기·진행 <strong>{figures.pending}건</strong></span>{/* ‘대기·진행’ 문구를 표시한다 */}
      {records.some(item => !('events' in item) && item.code === 'service_down') && /* 표시 조건에 맞는 복구 타임라인 내용만 렌더링한다 */
        <span>접수 전 복구 대기 <strong>{records.filter(item => !('events' in item) && item.code === 'service_down').length}건</strong></span>}{/* ‘접수 전 복구 대기’ 문구를 표시한다 */}
      <span>종료 작업 성공률 <strong>{figures.rate}</strong></span>{/* ‘종료 작업 성공률’ 문구를 표시한다 */}
      <span>성공 평균 <strong>{figures.mean}</strong></span>{/* ‘성공 평균’ 문구를 표시한다 */}
    </section>}{/* 복구 타임라인 구역을 닫는다 */}
    {run && server && <div className="sr-history-layout">{/* 표시 조건에 맞는 복구 타임라인 내용만 렌더링한다 */}
      <div className="sr-browser">{/* 복구 타임라인 영역을 배치한다 */}
        <h3>복구 대상 서버</h3>{/* ‘복구 대상 서버’ 항목 제목을 표시한다 */}
        <ul className="sr-entry-list" aria-label="복구 기록이 있는 서버">{/* 복구 타임라인 목록을 배치한다 */}
          {servers.map((item) => <li key={item.vpc + ':' + item.id}>{/* 서버 목록을 순서대로 화면에 표시한다 */}
            <button type="button" className="sr-entry" aria-pressed={server === item} /* 복구 타임라인 작업 버튼을 화면에 배치한다 */
              onClick={() => { if (server !== item) select(item.runs[0].run_id) }}>{/* 복구 타임라인에서 클릭할 때 처리할 작업을 연결한다 */}
              <Server size={16} aria-hidden="true" />{/* 복구 타임라인의 장식 요소를 화면 읽기 순서에서 뺀다 */}
              <span><strong>{item.name}</strong>{item.name !== item.id && <small>{item.id}</small>}{stack.vpc_id && item.vpc !== stack.vpc_id && <small>{item.vpc ? '이전 VPC · ' + item.vpc : 'VPC 미확인'}</small>}</span>{/* item.name를 문구에 표시한다 */}
              <span className="sr-entry-meta"><small>{item.runs.length}건</small>{item.failed > 0 && <span className="badge tag bad">실패 {item.failed}건</span>}</span>{/* item.runs.length을 문구에 표시한다 */}
            </button>{/* 복구 타임라인 버튼을 닫는다 */}
          </li>)}{/* 복구 타임라인 목록 항목을 닫는다 */}
        </ul>{/* 복구 타임라인 목록을 닫는다 */}
        <h3>{server.name} 복구 기록</h3>{/* 복구 타임라인 항목 제목을 배치한다 */}
        <ul className={`sr-entry-list sr-run-list${page.pages > 1 ? ' sr-run-list-paged' : ''}`} aria-label="선택한 서버의 복구 기록">{/* 복구 타임라인 목록을 배치한다 */}
          {page.items.map((item) => <li key={item.run_id}>{/* page.items을 순서대로 화면에 표시한다 */}
            <button type="button" className="sr-entry" aria-pressed={run.run_id === item.run_id} onClick={() => select(item.run_id)}>{/* 복구 타임라인 작업 버튼을 화면에 배치한다 */}
              <StatusMark tone={recoveryTones[item.status]} icon={item.status === 'running' ? LoaderCircle : undefined} />{/* 복구 타임라인에서 StatusMark을 렌더링한다 */}
              <span><strong>{'events' in item ? categoryNames[item.category] + (item.manual ? ' · 수동 복구' : item.linkedRecovery ? ' · 자동 복구' : '') : recoveryRunLabel(item)}</strong><time dateTime={item.created_at}>{atKst(item.created_at)}</time></span>{/* 복구 타임라인 문구를 배치한다 */}
              <small>{'code' in item && item.code === 'service_down' ? '복구 대기' : statusText[item.status]}</small>{/* 복구 타임라인 보조 설명을 배치한다 */}
            </button>{/* 복구 타임라인 버튼을 닫는다 */}
          </li>)}{/* 복구 타임라인 목록 항목을 닫는다 */}
        </ul>{/* 복구 타임라인 목록을 닫는다 */}
        <RecordPager label="서비스 복구 실행" page={page.page} pages={page.pages} /* 복구 타임라인에서 RecordPager을 렌더링한다 */
          onPage={(next) => setRunPage({ server: server.id, vpc: server.vpc, selected, page: next })} />{/* onPage를 하위 컴포넌트에 전달한다 */}
      </div>{/* 복구 타임라인 영역을 닫는다 */}
      {'events' in run ? <DemoDetails key={run.run_id} run={run} stack={stack} /> : /* 표시 조건에 맞는 복구 타임라인 내용만 렌더링한다 */
        history && <RunDetails key={run.run_id} stack={stack} report={report} run={run} history={history} />}{/* 이력을 RecoveryTimeline 처리에 사용한다 */}
    </div>}{/* 복구 타임라인 영역을 닫는다 */}
  </section> /* 복구 타임라인 구역을 닫는다 */
} /* RecoveryTimeline의 처리 범위를 닫는다 */

function ServiceCause({ cause, evidence }: { cause?: string; evidence?: string }) { /* 복구 타임라인의 ServiceCause를 화면에 구성한다 */
  if (!cause) return null /* cause 조건에 해당하면 여기서 결과를 반환한다 */
  return <div className="sr-cause">{/* 복구 타임라인 영역을 배치한다 */}
    <strong>중단 원인</strong>{/* ‘중단 원인’ 강조 문구를 표시한다 */}
    <div>{cause}{evidence && <small>{evidence}</small>}</div>{/* 복구 타임라인 영역을 배치한다 */}
  </div> /* 복구 타임라인 영역을 닫는다 */
} /* ServiceCause의 처리 범위를 닫는다 */

function DemoDetails({ run, stack }: { run: DemoRecovery; stack: ManagedStack }) { /* 복구 타임라인의 DemoDetails을 화면에 구성한다 */
  const result = demoReport(run, stack.display_name) /* demoReport 호출 결과를 결과 값으로 사용한다 */
  const { restored, peer, headers, rows, filename } = result /* 복구 타임라인의 복구를 정한다 */
  const record = (event?: DemoRecovery['events'][number]) => event && [ /* 복구 타임라인에서 사용할 기록 함수를 정의한다 */
    event.response?.node.name ?? event.db_write?.node.name ?? event.target.name, /* 이벤트를 record 처리에 사용한다 */
    event.response && 'HTTP ' + event.response.http_status, atKst(event.observed_at) + ' KST', /* 이벤트를 record 처리에 사용한다 */
  ].filter(Boolean).join(' · ') /* 필터를 record 처리에 사용한다 */
  return <article className="sr-record" aria-label="선택한 모의 장애">{/* 복구 타임라인 항목을 배치한다 */}
    <header className="panel-heading">{/* 복구 타임라인 머리글을 배치한다 */}
      <div>{/* 복구 타임라인 영역을 배치한다 */}
        <h3>{result.task}</h3>{/* 복구 타임라인 항목 제목을 배치한다 */}
        <p><strong>{result.name}</strong> · <code>{run.instance_id}</code>{stack.vpc_id && run.vpc !== stack.vpc_id && /* result.name를 문단에 표시한다 */
          (run.vpc ? ' · 이전 VPC ' + run.vpc : ' · VPC 미확인')}</p>{/* ‘이전’ 문구를 복구 타임라인에 포함한다 */}
      </div>{/* 복구 타임라인 영역을 닫는다 */}
      <div className="button-group">{/* 복구 타임라인 영역을 배치한다 */}
        <DownloadButtons onHtml={() => downloadHtml(filename + '.html', recoveryHtml(result))} /* 복구 타임라인에서 DownloadButtons을 렌더링한다 */
          onXlsx={async () => downloadFile(filename + '.xlsx', await recoveryWorkbook(result))} />{/* onXlsx을 하위 컴포넌트에 전달한다 */}
      </div>{/* 복구 타임라인 영역을 닫는다 */}
    </header>{/* 복구 타임라인 머리글을 닫는다 */}
    <ServiceCause cause={result.cause} evidence={result.recovery} />{/* 복구 타임라인에서 ServiceCause를 렌더링한다 */}
    <div className="sr-stats">{/* 복구 타임라인 영역을 배치한다 */}
      <div><span>{run.manual ? '서버 수동 복구 · 시연 결과' : run.linkedRecovery ? '서버 자동 복구 · 시연 결과' : '모의 사고'}</span><strong><StatusMark tone={recoveryTones[run.status]} />{statusText[run.status]}</strong>{/* 복구 타임라인 영역을 배치한다 */}
        <small>{result.detail}</small></div>{/* result.detail을 보조 설명에 표시한다 */}
      <div><span>{result.restoredLabel}</span><strong><StatusMark tone={restored ? 'good' : 'muted'} />{restored ? '복구 확인' : '미확인'}</strong>{/* 복구 타임라인 영역을 배치한다 */}
        <small>{record(restored)}</small></div>{/* 복구 타임라인 보조 설명을 배치한다 */}
      <div><span>{result.peerLabel}</span><strong><StatusMark tone={peer ? 'good' : 'muted'} />{peer ? '확인' : '미확인'}</strong>{/* 복구 타임라인 영역을 배치한다 */}
        <small>{record(peer)}</small></div>{/* 복구 타임라인 보조 설명을 배치한다 */}
    </div>{/* 복구 타임라인 영역을 닫는다 */}
    <div className="sr-evidence"><span>요청부터 결과까지 · {result.duration}</span><span>중지 관측부터 복구까지 · {result.elapsed}</span></div>{/* 복구 타임라인 영역을 배치한다 */}
    <div className="incident-table-wrap sr-demo-table" role="region" aria-label="모의 장애 관측 단계" tabIndex={0}>{/* 복구 타임라인 영역을 배치한다 */}
      <table className="incident-table"><thead><tr>{headers.map(h => <th key={h} scope="col">{h}</th>)}</tr></thead>{/* 복구 타임라인 표를 배치한다 */}
        <tbody>{rows.map((row, i) => <tr key={run.events[i].kind}>{/* 복구 타임라인 표 본문을 배치한다 */}
          {row.map((cell, j) => <td key={j}>{cell}</td>)}{/* 행을 순서대로 화면에 표시한다 */}
        </tr>)}</tbody>{/* 복구 타임라인 행을 닫는다 */}
      </table>{/* 복구 타임라인 표를 닫는다 */}
    </div>{/* 복구 타임라인 영역을 닫는다 */}
  </article> /* 복구 타임라인 항목을 닫는다 */
} /* DemoDetails의 처리 범위를 닫는다 */

function RunDetails({ run, stack, report, history }: Pick<Props,'stack'|'report'> & { run: RecoveryRun; history: History }) { /* 복구 타임라인에서 상세 내역을 실행한다 */
  const events = history.events?.[run.run_id] /* 복구 타임라인의 이벤트 목록을 정한다 */
  const result = recoveryReport(run, events, stack.display_name) /* recoveryReport 호출 결과를 결과 값으로 사용한다 */
  const { evidence, rows, headers, timeline, duration, name, detected, elapsed, observedLabel } = result /* 복구 타임라인의 판정 근거를 정한다 */
  const waiting = run.code === 'service_down' /* waiting 값을 결정할 조건을 비교한다 */
  const external = run.code === 'external_recovery' /* external 값을 결정할 조건을 비교한다 */
  const state = waiting ? '복구 대기' : statusText[run.status] /* 조건에 맞춰 상태를 선택한다 */
  const tone = recoveryTones[run.status] /* 지정한 위치에서 상태 색상을 읽는다 */
  function html() { /* 복구 타임라인에서 html 작업을 처리한다 */
    downloadHtml('recovery-' + run.run_id + '.html', recoveryHtml(result)) /* 복구 타임라인에서 downloadHtml을 호출한다 */
  } /* html의 처리 범위를 닫는다 */
  async function excel() { /* 복구 타임라인에서 excel 작업을 처리한다 */
    downloadFile('recovery-' + run.run_id + '.xlsx', await recoveryWorkbook(result)) /* 복구 타임라인에서 downloadFile를 호출한다 */
  } /* excel의 처리 범위를 닫는다 */
  return <article className="sr-record" aria-label="선택한 복구 기록">{/* 복구 타임라인 항목을 배치한다 */}
    <header className="panel-heading">{/* 복구 타임라인 머리글을 배치한다 */}
      <div><h3>{recoveryRunLabel(run)}</h3><p className="subtle"><strong>{name}</strong> · <code>{run.instance_id}</code></p></div>{/* 복구 타임라인 영역을 배치한다 */}
      <div className="button-group"><DownloadButtons onHtml={html} onXlsx={excel} /></div>{/* 복구 타임라인 영역을 배치한다 */}
    </header>{/* 복구 타임라인 머리글을 닫는다 */}
    <ServiceCause cause={result.cause} evidence={result.stop} />{/* 복구 타임라인에서 ServiceCause를 렌더링한다 */}
    <div className="sr-stats">{/* 복구 타임라인 영역을 배치한다 */}
      <div><span>현재 상태</span><strong className={'sr-' + tone}><StatusMark tone={tone} icon={run.status === 'running' ? LoaderCircle : undefined} />{state}</strong><small>{recoveryRunMessage(run)}</small></div>{/* ‘현재 상태’ 영역을 표시한다 */}
      {external ? <div><span>정상 확인 시각</span><strong>{atKst(run.updated_at)} KST</strong></div> /* 표시 조건에 맞는 복구 타임라인 내용만 렌더링한다 */
        : <div><span>처리 시간</span><strong>{duration}</strong><small>{waiting ? '중지 확인' : '접수'} {atKst(run.created_at)} KST</small></div>}{/* 복구 타임라인 조건이 거짓일 때 사용할 값을 정한다 */}
      <div><span>{run.evidence?.incident_at ? '장애 확인부터 정상까지' : '관측부터 정상 확인까지'}</span><strong>{elapsed}</strong><small>{observedLabel} 기준</small></div>{/* 복구 타임라인 영역을 배치한다 */}
    </div>{/* 복구 타임라인 영역을 닫는다 */}
    <div className="sr-evidence">{/* 복구 타임라인 영역을 배치한다 */}
      <span>{observedLabel} · {detected}</span>{/* 관측 라벨을 문구에 표시한다 */}
      {evidence.map(([key, value]) => <span key={key}>{key} · {value}</span>)}{/* 판정 근거를 순서대로 화면에 표시한다 */}
    </div>{/* 복구 타임라인 영역을 닫는다 */}
    {!report && <ol className={run.action === 'start_ec2' ? 'sr-steps' : 'sr-steps sr-service-steps'} aria-label="복구 진행" tabIndex={0}>{timeline.map((event, i) => { /* 표시 조건에 맞는 복구 타임라인 내용만 렌더링한다 */
      const last = i === timeline.length - 1 /* 마지막 값을 결정할 조건을 비교한다 */
      return <li key={event.at + i}>{/* 복구 타임라인 목록 항목을 배치한다 */}
        <StatusMark tone={['observed', 'detected', 'confirmed', 'service_down', 'drill_requested'].includes(event.code) ? 'blue' : last ? tone : 'good'} />{/* 복구 타임라인에서 StatusMark을 렌더링한다 */}
        <strong>{rows[i][0]}</strong>{/* 복구 타임라인 강조 문구를 배치한다 */}
        <time dateTime={event.at}>{formatTime(Date.parse(event.at))}</time>{/* 복구 타임라인 시각을 배치한다 */}
      </li> /* 복구 타임라인 목록 항목을 닫는다 */
    })}</ol>}{/* RunDetails의 처리 단계를 마친다 */}
    <details className="sr-log" open={report}>{/* 복구 타임라인 상세 영역을 배치한다 */}
      <summary>이벤트 기록 ({rows.length})</summary>{/* 복구 타임라인 펼침 제목을 배치한다 */}
      {!waiting && !external && !events?.length && <p className="sr-event-availability subtle" role="status">{/* 표시 조건에 맞는 복구 타임라인 내용만 렌더링한다 */}
        {run.status === 'queued' || run.status === 'running' ? '이벤트가 기록되면 자동으로 표시됩니다.' : '세부 실행 기록이 없어 확인된 상태만 표시합니다.'}{/* 표시 조건에 맞는 복구 타임라인 내용만 렌더링한다 */}
      </p>}{/* 복구 타임라인 문단을 닫는다 */}
      <div className="incident-table-wrap" role="region" aria-label="선택한 복구의 이벤트 기록" tabIndex={0}><table className="incident-table">{/* 복구 타임라인 영역을 배치한다 */}
        <thead><tr>{headers.map(h => <th key={h} scope="col">{h}</th>)}</tr></thead>{/* 복구 타임라인 표 머리글을 배치한다 */}
        <tbody>{rows.map((row, i) => <tr key={i}>{row.map((cell, j) => <td key={j}>{cell}</td>)}</tr>)}</tbody>{/* 복구 타임라인 표 본문을 배치한다 */}
      </table></div>{/* 복구 타임라인 표를 닫는다 */}
      <p>{timeNote}</p>{/* timeNote를 문단에 표시한다 */}
    </details>{/* 복구 타임라인 상세 영역을 닫는다 */}
  </article> /* 복구 타임라인 항목을 닫는다 */
} /* RunDetails의 처리 범위를 닫는다 */
