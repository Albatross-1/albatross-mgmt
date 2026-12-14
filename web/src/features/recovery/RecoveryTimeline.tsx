import { recoveryRunLabel, recoveryRunMessage } from './manualRecovery'
import type { RecoveryRun } from './manualRecovery'
import type { ManagedStack } from '../stacks/stackScope'
import { formatTime } from '../../utils/time'
import { StatusMark } from '../../components/visuals'
import { DownloadButtons } from '../reports/ReportDownloadButtons'
import { downloadFile, downloadHtml } from '../reports/reportDownload'
import { recoveryHtml, recoveryWorkbook, timeNote } from './recoveryExports'
import { atKst, recoveryReport, statusText, summaryFigures } from './recoveryReport'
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

export function RecoveryTimeline({ stack, history, error, report, selected, select }: Props) {
  if (error) return <p className="subtle" role="status">서비스 복구 이력 · {error}</p>
  if (!history) return null
  const run = history.runs.find(row => row.run_id === selected) ?? history.runs[0]
  if (!run) return <section className="card panel panel-body">
    <h2>서비스 장애 복구</h2>
    <p className="subtle">아직 복구 작업이 없습니다. 운영 현황에서 Web 또는 API 서버를 선택하면 자동 재시작과 점검 모드를 설정할 수 있습니다.</p>
  </section>
  return <RunDetails key={run.run_id} {...{ run, stack, report, select, history }} />
}

function RunDetails({ run, stack, report, select, history }: Pick<Props,'stack'|'report'|'select'> & {
  run: RecoveryRun; history: History
}) {
  const result = recoveryReport(run, history.events[run.run_id], stack.display_name)
  const { evidence, rows, headers, timeline, duration, name, detected, elapsed, observedLabel } = result
  const state = statusText[run.status]
  const tone = run.status === 'succeeded' ? 'good' : run.status === 'failed' ? 'bad' : 'blue'
  const title = recoveryRunLabel(run)
  const summary = history.summary
  const figures = summary && summaryFigures(summary)
  function html() {
    downloadHtml('recovery-' + run.run_id + '.html', recoveryHtml(result))
  }
  async function excel() {
    downloadFile('recovery-' + run.run_id + '.xlsx', await recoveryWorkbook(result))
  }
  return <section className="card panel sr-history" id="sr-detail" aria-label="서비스 장애 복구">
    <header className="panel-heading">
      <h2>{report ? '장애 복구 보고서' : '서비스 장애 복구'}</h2>
      <label>최근 작업
        <select value={run.run_id} onChange={e => select(e.target.value)}>
          {history.runs.map(row => <option value={row.run_id} key={row.run_id}>
            {atKst(row.created_at)} · {recoveryRunLabel(row)} · {row.evidence?.server_name || row.instance_id}
          </option>)}
        </select>
      </label>
      <DownloadButtons onHtml={html} onXlsx={excel} />
    </header>
    {summary && figures && <section className="sr-summary" aria-label="현재 VPC의 전체 복구 통계">
      <h3>현재 VPC · 누적 복구 작업 {summary.total}건</h3>
      <p>정상 확인 {summary.succeeded} · 실패 {summary.failed} · 확인 필요 {summary.unverified} · 대기 및 진행 {figures.pending}</p>
      <p>종료 작업 성공률 <b>{figures.rate}</b> · 성공 작업 평균 처리 시간 <b>{figures.mean}</b></p>
      <small>EC2 시작과 서비스 복구를 포함합니다. 성공률은 확인 필요를 포함한 종료 작업 기준입니다.</small>
    </section>}
    <div className="sr-stats">
      <div><span>현재 상태</span><strong className={'sr-' + tone}>{state}</strong><small>{recoveryRunMessage(run)}</small></div>
      <div><span>처리 시간</span><strong>{duration}</strong><small>접수 {atKst(run.created_at)} KST</small></div>
      <div><span>관측부터 정상 확인까지</span><strong>{elapsed}</strong><small>{observedLabel} 기준</small></div>
      <div><span>{title}</span><strong>{name}</strong><small>{run.instance_id}</small></div>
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
      <div className="incident-table-wrap"><table className="incident-table">
        <thead><tr>{headers.map(h => <th key={h}>{h}</th>)}</tr></thead>
        <tbody>{rows.map((row, i) => <tr key={i}>{row.map((cell, j) => <td key={j}>{cell}</td>)}</tr>)}</tbody>
      </table></div>
      <p>{timeNote}</p>
    </details>
  </section>
}
