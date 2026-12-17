import { useState, type ReactNode } from 'react'
import { LoadingRows } from '../../components/PanelLoading'
import { RecordPager } from '../../components/RecordPager'
import { paginate } from '../../components/pagination.ts'
import { Activity, Clock3, LoaderCircle, RefreshCw, Server, TriangleAlert } from 'lucide-react'
import { recoveryRunLabel, recoveryRunMessage } from './manualRecovery'
import type { RecoveryRun } from './manualRecovery'
import type { ManagedStack } from '../stacks/stackScope'
import { formatTime } from '../../utils/time'
import { StatusMark } from '../../components/visuals'
import { DownloadButtons } from '../reports/ReportDownloadButtons'
import { downloadFile, downloadHtml } from '../reports/reportDownload'
import { recoveryHtml, recoveryWorkbook, timeNote } from './recoveryExports'
import { atKst, recoveryReport, recoveryRunsByServer, statusText, summaryFigures } from './recoveryReport'
import { categoryNames, demoReport, type DemoRecovery, type RecoveryRecord } from '../incidents/demoRecords'
import type { History } from './recoveryReport'
import './recovery.css'

type Props = {
  stack: ManagedStack
  history?: History
  records: RecoveryRecord[]
  showSummary?: boolean
  previousOption?: ReactNode
  emptyCategory?: string
  error?: string
  report: boolean
  selected: string
  select: (runId: string) => void
  pending: boolean
  refreshing: boolean
  refresh: () => void
}

const recoveryTones = { queued: 'muted', running: 'blue', succeeded: 'good', failed: 'bad', verification_required: 'muted' } as const

const runsPerPage = 5

export function RecoveryTimeline({ stack, history, records, showSummary, previousOption, emptyCategory, error, report, selected, select, pending, refreshing, refresh }: Props) {
  const [runPage, setRunPage] = useState<{ server: string; vpc: string; selected: string; page: number }>()
  const servers = recoveryRunsByServer(records)
  const run = records.find(row => row.run_id === selected || ('events' in row
    ? row.linkedRecovery === selected
    : row.evidence?.origin === 'simulation' && row.evidence.drill_id === selected)) ?? servers[0]?.runs[0]
  const server = servers.find(({ id, vpc }) => id === run?.instance_id && vpc === run.vpc)
  const pageOverride = runPage && runPage.server === server?.id && runPage.vpc === server.vpc && runPage.selected === selected ? runPage.page : undefined
  const selectedIndex = server?.runs.findIndex((item) => item.run_id === run?.run_id) ?? 0
  const page = paginate(server?.runs ?? [], pageOverride ?? Math.floor(selectedIndex / runsPerPage), runsPerPage)
  const summary = history?.summary
  const figures = summary && summaryFigures(summary)
  return <section className={`card panel sr-history${pending || run ? ' sr-history-reserved' : ''}`} id="sr-detail" aria-labelledby="sr-title" aria-busy={pending}>
    <header className="panel-heading">
      <h2 id="sr-title"><Activity size={18} aria-hidden="true" />서비스·서버 장애 복구</h2>
      <div className="sr-header-actions">
        {previousOption}
        {servers.length > 0 && <span className="subtle mono">서버 {servers.length}대</span>}
        <button type="button" className="btn btn-text ops-button" onClick={refresh} disabled={pending || refreshing} aria-busy={refreshing}>
          <RefreshCw size={15} aria-hidden="true" />새로고침
        </button>
      </div>
    </header>
    {pending && !run && <div className="sr-history-layout sr-pending-layout">
      <div className="sr-browser"><LoadingRows label="복구 대상 서버 조회 중" count={4} /></div>
      <div className="panel-body"><LoadingRows label="서비스 복구 기록 조회 중" count={4} /></div>
    </div>}
    {error && <p className="panel-body subtle" role="status"><TriangleAlert size={16} aria-hidden="true" /> {error}
      {history && ' · 마지막으로 확인한 복구 기록을 표시합니다.'}</p>}
    {!pending && !error && !run && <div className="panel-body sr-empty">
      <span className="console-setup-icon"><Clock3 size={18} aria-hidden="true" /></span>
      <p>{emptyCategory ? emptyCategory + ' 기록이 없습니다.' : '이 VPC에 저장된 서비스 복구 기록이 없습니다.'}</p>
    </div>}
    {showSummary && summary && figures && run && <section className="sr-summary" aria-label="현재 VPC의 누적 복구 통계">
      <span>복구 작업 누적 <strong>{summary.total}건</strong></span>
      <span>정상 확인 <strong>{summary.succeeded}건</strong></span>
      <span>실패 <strong>{summary.failed}건</strong></span>
      <span>확인 필요 <strong>{summary.unverified}건</strong></span>
      <span>대기·진행 <strong>{figures.pending}건</strong></span>
      {records.some(item => !('events' in item) && item.code === 'service_down') &&
        <span>접수 전 복구 대기 <strong>{records.filter(item => !('events' in item) && item.code === 'service_down').length}건</strong></span>}
      <span>종료 작업 성공률 <strong>{figures.rate}</strong></span>
      <span>성공 평균 <strong>{figures.mean}</strong></span>
    </section>}
    {run && server && <div className="sr-history-layout">
      <div className="sr-browser">
        <h3>복구 대상 서버</h3>
        <ul className="sr-entry-list" aria-label="복구 기록이 있는 서버">
          {servers.map((item) => <li key={item.vpc + ':' + item.id}>
            <button type="button" className="sr-entry" aria-pressed={server === item}
              onClick={() => { if (server !== item) select(item.runs[0].run_id) }}>
              <Server size={16} aria-hidden="true" />
              <span><strong>{item.name}</strong>{item.name !== item.id && <small>{item.id}</small>}{stack.vpc_id && item.vpc !== stack.vpc_id && <small>{item.vpc ? '이전 VPC · ' + item.vpc : 'VPC 미확인'}</small>}</span>
              <span className="sr-entry-meta"><small>{item.runs.length}건</small>{item.failed > 0 && <span className="badge tag bad">실패 {item.failed}건</span>}</span>
            </button>
          </li>)}
        </ul>
        <h3>{server.name} 복구 기록</h3>
        <ul className={`sr-entry-list sr-run-list${page.pages > 1 ? ' sr-run-list-paged' : ''}`} aria-label="선택한 서버의 복구 기록">
          {page.items.map((item) => <li key={item.run_id}>
            <button type="button" className="sr-entry" aria-pressed={run.run_id === item.run_id} onClick={() => select(item.run_id)}>
              <StatusMark tone={recoveryTones[item.status]} icon={item.status === 'running' ? LoaderCircle : undefined} />
              <span><strong>{'events' in item ? categoryNames[item.category] + (item.manual ? ' · 수동 복구' : item.linkedRecovery ? ' · 자동 복구' : '') : recoveryRunLabel(item)}</strong><time dateTime={item.created_at}>{atKst(item.created_at)}</time></span>
              <small>{'code' in item && item.code === 'service_down' ? '복구 대기' : statusText[item.status]}</small>
            </button>
          </li>)}
        </ul>
        <RecordPager label="서비스 복구 실행" page={page.page} pages={page.pages}
          onPage={(next) => setRunPage({ server: server.id, vpc: server.vpc, selected, page: next })} />
      </div>
      {'events' in run ? <DemoDetails key={run.run_id} run={run} stack={stack} /> :
        history && <RunDetails key={run.run_id} stack={stack} report={report} run={run} history={history} />}
    </div>}
  </section>
}

function ServiceCause({ cause, evidence }: { cause?: string; evidence?: string }) {
  if (!cause) return null
  return <div className="sr-cause">
    <strong>중단 원인</strong>
    <div>{cause}{evidence && <small>{evidence}</small>}</div>
  </div>
}

function DemoDetails({ run, stack }: { run: DemoRecovery; stack: ManagedStack }) {
  const result = demoReport(run, stack.display_name)
  const { restored, peer, headers, rows, filename } = result
  const record = (event?: DemoRecovery['events'][number]) => event && [
    event.response?.node.name ?? event.db_write?.node.name ?? event.target.name,
    event.response && 'HTTP ' + event.response.http_status, atKst(event.observed_at) + ' KST',
  ].filter(Boolean).join(' · ')
  return <article className="sr-record" aria-label="선택한 모의 장애">
    <header className="panel-heading">
      <div>
        <h3>{result.task}</h3>
        <p><strong>{result.name}</strong> · <code>{run.instance_id}</code>{stack.vpc_id && run.vpc !== stack.vpc_id &&
          (run.vpc ? ' · 이전 VPC ' + run.vpc : ' · VPC 미확인')}</p>
      </div>
      <div className="button-group">
        <DownloadButtons onHtml={() => downloadHtml(filename + '.html', recoveryHtml(result))}
          onXlsx={async () => downloadFile(filename + '.xlsx', await recoveryWorkbook(result))} />
      </div>
    </header>
    <ServiceCause cause={result.cause} evidence={result.recovery} />
    <div className="sr-stats">
      <div><span>{run.manual ? '서버 수동 복구 · 시연 결과' : run.linkedRecovery ? '서버 자동 복구 · 시연 결과' : '모의 사고'}</span><strong><StatusMark tone={recoveryTones[run.status]} />{statusText[run.status]}</strong>
        <small>{result.detail}</small></div>
      <div><span>{result.restoredLabel}</span><strong><StatusMark tone={restored ? 'good' : 'muted'} />{restored ? '복구 확인' : '미확인'}</strong>
        <small>{record(restored)}</small></div>
      <div><span>{result.peerLabel}</span><strong><StatusMark tone={peer ? 'good' : 'muted'} />{peer ? '확인' : '미확인'}</strong>
        <small>{record(peer)}</small></div>
    </div>
    <div className="sr-evidence"><span>요청부터 결과까지 · {result.duration}</span><span>중지 관측부터 복구까지 · {result.elapsed}</span></div>
    <div className="incident-table-wrap sr-demo-table" role="region" aria-label="모의 장애 관측 단계" tabIndex={0}>
      <table className="incident-table"><thead><tr>{headers.map(h => <th key={h} scope="col">{h}</th>)}</tr></thead>
        <tbody>{rows.map((row, i) => <tr key={run.events[i].kind}>
          {row.map((cell, j) => <td key={j}>{cell}</td>)}
        </tr>)}</tbody>
      </table>
    </div>
  </article>
}

function RunDetails({ run, stack, report, history }: Pick<Props,'stack'|'report'> & { run: RecoveryRun; history: History }) {
  const events = history.events?.[run.run_id]
  const result = recoveryReport(run, events, stack.display_name)
  const { evidence, rows, headers, timeline, duration, name, detected, elapsed, observedLabel } = result
  const waiting = run.code === 'service_down'
  const external = run.code === 'external_recovery'
  const state = waiting ? '복구 대기' : statusText[run.status]
  const tone = recoveryTones[run.status]
  function html() {
    downloadHtml('recovery-' + run.run_id + '.html', recoveryHtml(result))
  }
  async function excel() {
    downloadFile('recovery-' + run.run_id + '.xlsx', await recoveryWorkbook(result))
  }
  return <article className="sr-record" aria-label="선택한 복구 기록">
    <header className="panel-heading">
      <div><h3>{recoveryRunLabel(run)}</h3><p className="subtle"><strong>{name}</strong> · <code>{run.instance_id}</code></p></div>
      <div className="button-group"><DownloadButtons onHtml={html} onXlsx={excel} /></div>
    </header>
    <ServiceCause cause={result.cause} evidence={result.stop} />
    <div className="sr-stats">
      <div><span>현재 상태</span><strong className={'sr-' + tone}><StatusMark tone={tone} icon={run.status === 'running' ? LoaderCircle : undefined} />{state}</strong><small>{recoveryRunMessage(run)}</small></div>
      {external ? <div><span>정상 확인 시각</span><strong>{atKst(run.updated_at)} KST</strong></div>
        : <div><span>처리 시간</span><strong>{duration}</strong><small>{waiting ? '중지 확인' : '접수'} {atKst(run.created_at)} KST</small></div>}
      <div><span>{run.evidence?.incident_at ? '장애 확인부터 정상까지' : '관측부터 정상 확인까지'}</span><strong>{elapsed}</strong><small>{observedLabel} 기준</small></div>
    </div>
    <div className="sr-evidence">
      <span>{observedLabel} · {detected}</span>
      {evidence.map(([key, value]) => <span key={key}>{key} · {value}</span>)}
    </div>
    {!report && <ol className={run.action === 'start_ec2' ? 'sr-steps' : 'sr-steps sr-service-steps'} aria-label="복구 진행" tabIndex={0}>{timeline.map((event, i) => {
      const last = i === timeline.length - 1
      return <li key={event.at + i}>
        <StatusMark tone={['observed', 'detected', 'confirmed', 'service_down', 'drill_requested'].includes(event.code) ? 'blue' : last ? tone : 'good'} />
        <strong>{rows[i][0]}</strong>
        <time dateTime={event.at}>{formatTime(Date.parse(event.at))}</time>
      </li>
    })}</ol>}
    <details className="sr-log" open={report}>
      <summary>이벤트 기록 ({rows.length})</summary>
      {!waiting && !external && !events?.length && <p className="sr-event-availability subtle" role="status">
        {run.status === 'queued' || run.status === 'running' ? '이벤트가 기록되면 자동으로 표시됩니다.' : '세부 실행 기록이 없어 확인된 상태만 표시합니다.'}
      </p>}
      <div className="incident-table-wrap" role="region" aria-label="선택한 복구의 이벤트 기록" tabIndex={0}><table className="incident-table">
        <thead><tr>{headers.map(h => <th key={h} scope="col">{h}</th>)}</tr></thead>
        <tbody>{rows.map((row, i) => <tr key={i}>{row.map((cell, j) => <td key={j}>{cell}</td>)}</tr>)}</tbody>
      </table></div>
      <p>{timeNote}</p>
    </details>
  </article>
}
