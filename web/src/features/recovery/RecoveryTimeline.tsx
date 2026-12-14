import { Activity, Clock3, LoaderCircle, Server, TriangleAlert } from 'lucide-react'
import { recoveryRunLabel, recoveryRunMessage } from './manualRecovery'
import type { RecoveryRun } from './manualRecovery'
import type { ManagedStack } from '../stacks/stackScope'
import { formatTime } from '../../utils/time'
import { StatusMark } from '../../components/visuals'
import { DownloadButtons } from '../reports/ReportDownloadButtons'
import { downloadFile, downloadHtml } from '../reports/reportDownload'
import { recoveryHtml, recoveryWorkbook, timeNote } from './recoveryExports'
import { atKst, recoveryReport, recoveryRunsByServer, statusText, summaryFigures } from './recoveryReport'
import type { History } from './recoveryReport'
import './recovery.css'

type Props = {
  stack: ManagedStack
  history?: History
  error?: string
  report: boolean
  selected: string
  select: (runId: string) => void
}

const recoveryTones = { queued: 'muted', running: 'blue', succeeded: 'good', failed: 'bad', verification_required: 'muted' } as const

export function RecoveryTimeline({ stack, history, error, report, selected, select }: Props) {
  if (!history && !error) return null
  const servers = recoveryRunsByServer(history?.runs ?? [])
  const run = history?.runs.find((row) => row.run_id === selected) ?? servers[0]?.runs[0]
  const server = servers.find(({ id }) => id === run?.instance_id)
  const summary = history?.summary
  const figures = summary && summaryFigures(summary)
  return <section className="card panel sr-history" id="sr-detail" aria-labelledby="sr-title">
    <header className="panel-heading">
      <h2 id="sr-title"><Activity size={18} aria-hidden="true" />서비스 장애 복구</h2>
      {servers.length > 0 && <span className="subtle mono">최근 기록 · 서버 {servers.length}대</span>}
    </header>
    {error && <p className="panel-body subtle" role="status"><TriangleAlert size={16} aria-hidden="true" /> {error}</p>}
    {!error && !run && <div className="panel-body sr-empty">
      <span className="console-setup-icon"><Clock3 size={18} aria-hidden="true" /></span>
      <p>이 VPC에 저장된 서비스 복구 기록이 없습니다.</p>
    </div>}
    {summary && figures && run && <section className="sr-summary" aria-label="현재 VPC의 누적 복구 통계">
      <span>누적 작업 <strong>{summary.total}건</strong></span>
      <span>정상 확인 <strong>{summary.succeeded}건</strong></span>
      <span>실패 <strong>{summary.failed}건</strong></span>
      <span>확인 필요 <strong>{summary.unverified}건</strong></span>
      <span>대기·진행 <strong>{figures.pending}건</strong></span>
      <span>종료 작업 성공률 <strong>{figures.rate}</strong></span>
      <span>성공 평균 <strong>{figures.mean}</strong></span>
    </section>}
    {history && run && server && <div className="sr-history-layout">
      <div className="sr-browser">
        <h3>복구 대상 서버</h3>
        <ul className="sr-entry-list" aria-label="복구 기록이 있는 서버">
          {servers.map((item) => <li key={item.id}>
            <button type="button" className="sr-entry" aria-pressed={server.id === item.id}
              onClick={() => { if (server.id !== item.id) select(item.runs[0].run_id) }}>
              <Server size={16} aria-hidden="true" />
              <span><strong>{item.name}</strong>{item.name !== item.id && <small>{item.id}</small>}</span>
              <span className="sr-entry-meta"><small>{item.runs.length}건</small>{item.failed > 0 && <span className="badge tag bad">실패 {item.failed}건</span>}</span>
            </button>
          </li>)}
        </ul>
        <h3>{server.name} 복구 기록</h3>
        <ul className="sr-entry-list" aria-label="선택한 서버의 복구 기록">
          {server.runs.map((item) => <li key={item.run_id}>
            <button type="button" className="sr-entry" aria-pressed={run.run_id === item.run_id} onClick={() => select(item.run_id)}>
              <StatusMark tone={recoveryTones[item.status]} icon={item.status === 'running' ? LoaderCircle : undefined} />
              <span><strong>{recoveryRunLabel(item)}</strong><time dateTime={item.created_at}>{atKst(item.created_at)}</time></span>
              <small>{statusText[item.status]}</small>
            </button>
          </li>)}
        </ul>
      </div>
      <RunDetails key={run.run_id} stack={stack} report={report} run={run} history={history} />
    </div>}
  </section>
}

function RunDetails({ run, stack, report, history }: Pick<Props,'stack'|'report'> & { run: RecoveryRun; history: History }) {
  const result = recoveryReport(run, history.events[run.run_id], stack.display_name)
  const { evidence, rows, headers, timeline, duration, name, detected, elapsed, observedLabel } = result
  const state = statusText[run.status]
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
      <DownloadButtons onHtml={html} onXlsx={excel} />
    </header>
    <div className="sr-stats">
      <div><span>현재 상태</span><strong className={'sr-' + tone}><StatusMark tone={tone} icon={run.status === 'running' ? LoaderCircle : undefined} />{state}</strong><small>{recoveryRunMessage(run)}</small></div>
      <div><span>처리 시간</span><strong>{duration}</strong><small>접수 {atKst(run.created_at)} KST</small></div>
      <div><span>관측부터 정상 확인까지</span><strong>{elapsed}</strong><small>{observedLabel} 기준</small></div>
    </div>
    <div className="sr-evidence">
      <span>{observedLabel} · {detected}</span>
      {evidence.map(([key, value]) => <span key={key}>{key} · {value}</span>)}
    </div>
    {!report && <ol className="sr-steps" aria-label="복구 진행">{timeline.map((event, i) => {
      const last = i === timeline.length - 1
      return <li key={event.at + i}>
        <StatusMark tone={event.code === 'observed' ? 'blue' : last ? tone : 'good'} />
        <strong>{rows[i][0]}</strong>
        <time dateTime={event.at}>{formatTime(Date.parse(event.at))}</time>
      </li>
    })}</ol>}
    <details className="sr-log" open={report}>
      <summary>이벤트 기록 ({rows.length})</summary>
      <div className="incident-table-wrap" role="region" aria-label="선택한 복구의 이벤트 기록" tabIndex={0}><table className="incident-table">
        <thead><tr>{headers.map(h => <th key={h} scope="col">{h}</th>)}</tr></thead>
        <tbody>{rows.map((row, i) => <tr key={i}>{row.map((cell, j) => <td key={j}>{cell}</td>)}</tr>)}</tbody>
      </table></div>
      <p>{timeNote}</p>
    </details>
  </article>
}
