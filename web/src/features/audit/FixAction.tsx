import { Clipboard, RefreshCw, RotateCcw, Wrench } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { getFixJob, requestFixJob } from './auditApi'
import type { FixDescription, FixJob } from './auditApi'
import { FixConsent, FixOperationDialog, FixStatus } from './FixOperationDialog'
import type { Tone } from '../../components/visuals'
import { startPolling } from '../../observations/polling'
import { fixNeedsConsent, fixNodeNotice, fixOutcomeNotice } from './fixPresentation.ts'
import type { ReportRow } from '../reports/reportDocument'

const commandLabels = { apply: '적용 명령', rollback: '롤백 명령', reference: '참고 명령', describe: '상세 안내' }

function CopyCommand({ kind, text, platform }: FixDescription['commands'][number]) {
  const [message, setMessage] = useState('')
  const label = platform ? `${platform} · ${commandLabels[kind]}` : commandLabels[kind]
  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      setMessage('복사했습니다.')
    } catch {
      setMessage('복사할 수 없습니다. 명령을 직접 선택하세요.')
    }
  }
  return <div className="report-command-row">
    <div><strong>{label}</strong><button type="button" className="btn btn-text ops-button" aria-label={`${label} 복사`} onClick={() => void copy()}>
      <Clipboard size={16} aria-hidden="true" />복사
    </button></div>
    <code>{text}</code>
    {message && <small role="status">{message}</small>}
  </div>
}

function FixGuide({ fix, candidates }: { fix: FixDescription; candidates?: string[] }) {
  return <>
    <section><h3>조치 내용</h3><p className="fix-message-lines">{fix.description}</p></section>
    <section><h3>영향</h3><p className="fix-message-lines">{fix.impact}</p></section>
    {fix.inputs.length > 0 && <table className="fix-inputs">
      <caption>입력값</caption>
      <thead><tr><th>이름 · 형식</th><th>설명</th><th>예시</th><th>필수</th></tr></thead>
      <tbody>{fix.inputs.map((field) => <tr key={field.name}>
        <td><code>{field.name}</code><br /><small>{field.format}</small></td>
        <td>{field.description}</td>
        <td><code>{typeof field.example === 'string' ? field.example : JSON.stringify(field.example)}</code></td>
        <td>{field.required ? '예' : '아니요'}</td>
      </tr>)}</tbody>
    </table>}
    {candidates && candidates.length > 0 && <section>
      <h3>점검에서 찾은 후보</h3>
      <ul>{candidates.map((candidate) => <li key={candidate}>{candidate}</li>)}</ul>
    </section>}
    <section>
      <h3>명령</h3>
      <p>꺾쇠 안의 자리표시자를 확인한 값으로 바꾼 뒤 실행하세요.</p>
      {fix.commands.map((command, i) => <CopyCommand key={i} {...command} />)}
    </section>
  </>
}

const statusLabels = { pass: '양호', fail: '취약', unknown: '확인 필요' }
const progressLabels = { preview: '변경 계획 확인 중', apply: '조치 및 재점검 진행 중', rollback: '롤백 및 재점검 진행 중' }
const isPending = (job?: FixJob | null) => job?.state === 'queued' || job?.state === 'running'

export function FixAction({ row, fix, reportId, nodeName, busy, executable, onRecheck, onReportRefresh, onDialogVisibility }: {
  row: ReportRow
  fix: FixDescription
  reportId: string
  nodeName: string
  busy: boolean
  executable: boolean
  onRecheck?: () => void
  onReportRefresh: (node: string, report: string) => void
  onDialogVisibility: (open: boolean) => void
}) {
  const [job, setJob] = useState<FixJob | null>()
  const [readError, setReadError] = useState<string>()
  const [submitError, setSubmitError] = useState<string>()
  const [action, setAction] = useState<FixJob['operation']>()
  const [rollbackReview, setRollbackReview] = useState(false)
  const [accepted, setAccepted] = useState(false)
  const dialog = useRef<HTMLDialogElement>(null)
  const submitting = useRef(false)
  const previousJob = useRef<FixJob | null>(null)
  const node = row.assetId
  const code = row.code
  const manual = fix.mode === 'manual' || row.status === 'unknown'

  useEffect(() => {
    if (manual || !executable || action) return
    return startPolling(async (signal) => {
      try {
        const next = await getFixJob(node, code, AbortSignal.any([signal, AbortSignal.timeout(15_000)]))
        if (signal.aborted || submitting.current) return
        const previous = previousJob.current
        previousJob.current = next
        setJob(next)
        setReadError(undefined)
        if (isPending(next)) return 1_200
        if (next?.state === 'succeeded' && next.operation !== 'preview' && isPending(previous) &&
            next.id === previous?.id && next.operation === previous.operation) onReportRefresh(node, reportId)
      } catch (failure) {
        if (signal.aborted || submitting.current) return
        setReadError(failure instanceof Error ? failure.message : '조치 상태를 읽지 못했습니다.')
        return isPending(previousJob.current) ? 3_000 : 15_000
      }
    }).stop
  }, [node, code, manual, executable, action, onReportRefresh, reportId])

  const pending = isPending(job)
  const progress = action ?? (pending ? job?.operation : undefined)
  const preview = job?.source_id === reportId && job.state === 'ready' ? job.preview : null
  const actionable = Boolean(preview?.plan.length && preview.before?.status === 'fail')
  const needsConsent = fixNeedsConsent(code, fix, preview)
  const result = job?.state === 'succeeded' || job?.state === 'failed' ? job.result : null
  const nodeNotice = fixNodeNotice(code)
  const mode = manual ? '수동' : needsConsent ? '동의 필요' : '자동'
  const previewNotice = fixOutcomeNotice(code, preview)
  const resultNotice = job?.operation === 'apply' ? fixOutcomeNotice(code, result) : undefined
  const failure = submitError ?? job?.error
  const complete = !progress && !submitError && job?.state === 'succeeded'
  const disabled = busy || Boolean(progress)

  async function submit(operation: FixJob['operation']) {
    if (manual || !executable || submitting.current || disabled) return
    if (operation === 'apply' && (!actionable || (needsConsent && !accepted))) return
    if (operation === 'rollback' && !job?.backup_id) return
    submitting.current = true
    setAction(operation)
    setSubmitError(undefined)
    setReadError(undefined)
    setRollbackReview(false)
    try {
      const next = await requestFixJob(node, code, operation, operation === 'preview' ? { source_id: reportId }
        : { job_id: job?.id, source_id: reportId, consent: operation === 'apply' && accepted })
      previousJob.current = next
      setJob(next)
      if (next.state === 'succeeded' && next.operation !== 'preview') onReportRefresh(node, reportId)
    } catch (failure) {
      setSubmitError(failure instanceof Error ? failure.message : '조치 요청에 실패했습니다.')
    } finally {
      submitting.current = false
      setAction(undefined)
    }
  }

  function open() {
    setAccepted(false)
    setRollbackReview(false)
    setSubmitError(undefined)
    dialog.current?.showModal()
    onDialogVisibility(true)
    if (executable && !manual && row.status === 'fail' && job === null && !busy) void submit('preview')
  }

  if (row.status === 'pass' && !job) return null
  const canPlan = row.status === 'fail' && !job?.backup_id
  const review = !progress && (rollbackReview || Boolean(preview))
  const doneLabel = job?.operation === 'rollback' ? '롤백 완료'
    : resultNotice?.label ?? (result?.outcome === 'no_change' ? '변경 없음' : result?.outcome === 'planned' ? '추가 조치 필요' : '조치 완료')
  const pendingLabel = readError ? '조치 상태 다시 확인 중' : job?.state === 'queued' && !action ? '요청 접수 · 실행 대기' : progress && progressLabels[progress]
  const status: { label: string; tone: Tone; spinning?: boolean } | undefined = pendingLabel ? { label: pendingLabel, tone: 'blue', spinning: !readError }
    : failure ? { label: '조치 실패', tone: 'bad' }
      : complete ? { label: doneLabel, tone: resultNotice || result?.outcome === 'planned' ? 'muted' : 'good' }
        : undefined
  return <section className="web16-action" aria-label={`${code} 조치`}>
    {status && <FixStatus label={status.label} tone={status.tone} spinning={status.spinning} />}
    {readError && <p className="web16-error" role="status">{readError}</p>}
    <div className="button-group">
      <button type="button" className="btn btn-outline ops-button" disabled={executable && !manual && ((job === undefined && !readError) || (busy && !job))}
        onClick={open}><Wrench size={16} aria-hidden="true" />조치</button>
      <span className="fix-mode">{mode}</span>
    </div>
    <FixOperationDialog dialog={dialog} title={`${code} ${manual ? '수동 조치' : rollbackReview || progress === 'rollback' ? '롤백 확인' : '조치 확인'}`} nodeName={nodeName}
      onClose={() => onDialogVisibility(false)} awaitingDecision={!manual && executable && review} footer={manual || !executable ? (
        <button type="button" className="btn btn-solid ops-button" disabled={busy || !onRecheck}
          onClick={() => { dialog.current?.close(); onRecheck?.() }}>
          <RefreshCw size={16} aria-hidden="true" />같은 범위 재점검
        </button>
      ) : !progress && (rollbackReview ? (
        <button type="button" className="btn btn-solid ops-button" disabled={disabled} onClick={() => void submit('rollback')}>롤백 및 재점검</button>
      ) : job?.backup_id ? (
        <button type="button" className="btn btn-outline ops-button" disabled={disabled} onClick={() => setRollbackReview(true)}>
          <RotateCcw size={16} aria-hidden="true" />롤백
        </button>
      ) : actionable ? (
        <button type="button" className="btn btn-solid ops-button" disabled={disabled || (needsConsent && !accepted)} onClick={() => void submit('apply')}>
          <Wrench size={16} aria-hidden="true" />적용 및 재점검
        </button>
      ) : job !== undefined && canPlan ? (
        <button type="button" className="btn btn-solid ops-button" disabled={disabled} onClick={() => void submit('preview')}>{job ? '계획 다시 확인' : '변경 계획 확인'}</button>
      ) : null)}>
      {manual ? <FixGuide fix={fix} candidates={row.fix_candidates} /> : !executable ? <>
        <p>{fix.description}</p>
        <p>{fix.impact}</p>
        <p role="status">현재 보고서에서 자동 조치를 실행할 수 없습니다. 대상 서버의 조치 권한과 점검 버전을 확인하세요.</p>
      </> : rollbackReview ? <p>백업 <code>{job?.backup_id}</code>을 복원한 뒤 같은 항목을 다시 점검합니다.</p> : <>
        {status && <FixStatus label={status.label} tone={status.tone} spinning={status.spinning} />}
        {readError && <p role="status">상태를 확인하지 못했습니다.{progress && ' 다시 조회하고 있습니다.'} {readError}</p>}
        {failure && !progress && <p className="web16-error" role="alert">{failure}</p>}
        {review && preview && <>
          <div className="fix-impact"><p>{fix.description}</p><p>{fix.impact}</p>{nodeNotice && <p>{nodeNotice}</p>}</div>
          <div className="web16-plan">
            <h3>변경 계획{previewNotice && ` · ${previewNotice.label}`}</h3>
            {previewNotice && <p>{previewNotice.message}</p>}
            {preview.plan.length ? <ul>{preview.plan.map((line, i) => <li key={i}>{line}</li>)}</ul> : <p>예정된 변경이 없습니다.</p>}
            {preview.message && <p className="fix-message-lines">{preview.message}</p>}
          </div>
          {actionable && needsConsent && <FixConsent accepted={accepted} onChange={setAccepted} />}
        </>}
        {result && !progress && <div className="web16-plan">
          <h3>재점검 결과</h3>
          {resultNotice && <p>{resultNotice.message}</p>}
          {result.after && <p><strong>{statusLabels[result.after.status]}</strong> · {result.after.evidence}</p>}
          {result.message && <p className="fix-message-lines">{result.message}</p>}
          {job?.backup_id && <p>백업 ID <code>{job.backup_id}</code></p>}
        </div>}
      </>}
    </FixOperationDialog>
  </section>
}
