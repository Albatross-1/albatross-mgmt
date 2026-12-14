import { Clipboard, FileSearch, RotateCcw, Wrench } from 'lucide-react'
import { useEffect, useState } from 'react'
import { getFixJob, requestFixJob } from './auditApi'
import type { FixDescription, FixJob } from './auditApi'
import { FixConfirm } from './FixConfirm'
import { fixNeedsConsent, fixNodeNotice, fixOutcomeNotice } from './fixPresentation.ts'
import type { ReportRow } from '../reports/reportDocument'

function CopyCommand({ label, argv }: { label: string; argv: string[] }) {
  const [message, setMessage] = useState('')
  const command = argv.map((arg) => /^[a-zA-Z0-9_./:=-]+$/.test(arg) ? arg : `'${arg.replaceAll("'", "'\\''")}'`).join(' ')
  async function copy() {
    try {
      await navigator.clipboard.writeText(command)
      setMessage('복사했습니다.')
    } catch {
      setMessage('복사할 수 없습니다. 명령을 직접 선택하세요.')
    }
  }
  return <div className="report-command-row">
    <div><strong>{label}</strong><button type="button" className="btn btn-text ops-button" onClick={() => void copy()}>
      <Clipboard size={16} aria-hidden="true" />복사
    </button></div>
    <code>{command}</code>
    {message && <small role="status">{message}</small>}
  </div>
}

export function ManualFixAction({ fix, candidates }: { fix: FixDescription; candidates?: string[] }) {
  return <details className="web16-action unix-manual-fix">
    <summary>수동 조치 안내</summary>
    <div className="web16-plan">
      <h4>조치 내용</h4>
      <p>{fix.description}</p>
      <h4>영향</h4>
      <p>{fix.impact}</p>
      {fix.inputs.length > 0 && <table>
        <caption>입력값</caption>
        <thead><tr><th>이름 · 형식</th><th>설명</th><th>예시</th><th>필수</th></tr></thead>
        <tbody>{fix.inputs.map((field) => <tr key={field.name}>
          <td><code>{field.name}</code><br /><small>{field.format}</small></td>
          <td>{field.description}</td>
          <td><code>{typeof field.example === 'string' ? field.example : JSON.stringify(field.example)}</code></td>
          <td>{field.required ? '예' : '아니요'}</td>
        </tr>)}</tbody>
      </table>}
      {Boolean(candidates?.length) && <><h4>점검에서 찾은 후보</h4><ul>{candidates?.map((candidate) => <li key={candidate}>{candidate}</li>)}</ul></>}
      {fix.web_commands?.length ? <>
        <h4>참고 명령</h4>
        {fix.web_commands.map((command) => <pre key={command}>{command}</pre>)}
        <CopyCommand label="상세 안내" argv={fix.command_template} />
      </> : <>
        <p>명령의 꺾쇠 자리표시자를 확인한 값으로 바꾼 뒤 실행하세요.</p>
        <CopyCommand label="적용 명령" argv={fix.command_template} />
        <CopyCommand label="롤백 명령" argv={fix.rollback_command} />
        {fix.platform_commands?.map((commands) => <details key={commands.platform}>
          <summary>{commands.platform}</summary>
          <CopyCommand label="적용 명령" argv={commands.command_template} />
          <CopyCommand label="롤백 명령" argv={commands.rollback_command} />
        </details>)}
      </>}
    </div>
  </details>
}

const statusLabels = { pass: '양호', fail: '취약', unknown: '확인 필요' }
const progressLabels = { preview: '변경 계획 확인 중', apply: '조치 및 재점검 중', rollback: '롤백 및 재점검 중' }

export function LiveUnixFixAction({ row, fix, reportId, nodeName, busy, reloadRuns }: {
  row: ReportRow
  fix: FixDescription
  reportId: string
  nodeName: string
  busy: boolean
  reloadRuns: () => void
}) {
  const [job, setJob] = useState<FixJob | null>()
  const [error, setError] = useState<string>()
  const [action, setAction] = useState<FixJob['operation']>()
  const [refresh, setRefresh] = useState(0)
  const node = row.assetId
  const code = row.code

  useEffect(() => {
    const controller = new AbortController()
    let timer: number | undefined
    let wasPending = false
    async function poll() {
      try {
        const next = await getFixJob(node, code, controller.signal)
        if (controller.signal.aborted) return
        setJob(next)
        if (next?.state === 'queued' || next?.state === 'running') {
          wasPending = true
          timer = window.setTimeout(poll, 1200)
        } else if (wasPending && next?.operation !== 'preview') {
          reloadRuns()
        }
      } catch (failure) {
        if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : '조치 상태를 읽지 못했습니다.')
      }
    }
    void poll()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [node, code, refresh, reloadRuns])

  const needsConsent = fixNeedsConsent(code, fix, job?.preview)

  async function submit(operation: FixJob['operation'], consent = false) {
    if (operation !== 'preview' && !job) return
    if (operation === 'apply' && needsConsent && !consent) return
    setAction(operation)
    setError(undefined)
    try {
      setJob(await requestFixJob(node, code, operation, operation === 'preview' ? { source_id: reportId }
        : { job_id: job?.id, source_id: reportId, consent }))
      setRefresh((value) => value + 1)
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '조치 요청에 실패했습니다.')
    } finally {
      setAction(undefined)
    }
  }

  const pending = job?.state === 'queued' || job?.state === 'running'
  const progress = action ?? (pending ? job.operation : undefined)
  const disabled = busy || Boolean(progress)
  const preview = job?.source_id === reportId && job.state === 'ready' ? job.preview : null
  const actionable = Boolean(preview?.plan.length && preview.before?.status === 'fail')
  const result = job?.result
  const nodeNotice = fixNodeNotice(code)
  const messageClass = code.startsWith('D-') ? 'fix-message-lines' : undefined
  const previewNotice = fixOutcomeNotice(code, preview)
  const resultNotice = job?.operation === 'apply' && !pending ? fixOutcomeNotice(code, result) : undefined
  if (row.status !== 'fail' && !job) return null
  return <section className="web16-action" aria-label={`${code} 조치 실행`}>
    {nodeNotice && <p className="subtle">{nodeNotice}</p>}
    {preview && <div className="web16-plan">
      <h4>변경 계획{previewNotice && ` · ${previewNotice.label}`}</h4>
      {previewNotice && <p>{previewNotice.message}</p>}
      {preview.plan.length ? <ul>{preview.plan.map((line, i) => <li key={i}>{line}</li>)}</ul> : <p>예정된 변경이 없습니다.</p>}
      {preview.message && <p className={messageClass}>{preview.message}</p>}
    </div>}
    {result && <div className="web16-plan" role="status">
      <h4>{job?.operation === 'rollback' && !pending ? '롤백 결과' : '적용 결과'}{resultNotice && ` · ${resultNotice.label}`}</h4>
      {resultNotice && <p>{resultNotice.message}</p>}
      {result.after && <p>재점검 {statusLabels[result.after.status]} · {result.after.evidence}</p>}
      {result.message && <p className={messageClass}>{result.message}</p>}
      {job?.backup_id && <p>백업 ID <code>{job.backup_id}</code></p>}
    </div>}
    {progress && <p className="subtle" role="status">{progressLabels[progress]}</p>}
    {(error || job?.error) && <p className="web16-error" role="alert">{error ?? job?.error}</p>}
    <div className="button-group">
      {row.status === 'fail' && !job?.backup_id && <button type="button" className="btn btn-outline ops-button" disabled={disabled}
        onClick={() => void submit('preview')}><FileSearch size={16} aria-hidden="true" />{preview ? '계획 다시 확인' : '조치 실행'}</button>}
      {actionable && <FixConfirm title={`${code} 적용 및 재점검`} consent={needsConsent} disabled={disabled}
        trigger={<><Wrench size={16} aria-hidden="true" />적용 및 재점검</>} onConfirm={(accepted) => void submit('apply', accepted)}>
        <p><strong>{nodeName}</strong> · {fix.description}</p>
        <p>{fix.impact}</p>
        {nodeNotice && <p>{nodeNotice}</p>}
      </FixConfirm>}
      {job?.backup_id && <FixConfirm title={`${code} 롤백`} disabled={disabled}
        trigger={<><RotateCcw size={16} aria-hidden="true" />롤백</>} onConfirm={() => void submit('rollback')}>
        <p><strong>{nodeName}</strong>의 백업 <code>{job.backup_id}</code>를 복원하고 다시 점검합니다.</p>
      </FixConfirm>}
    </div>
  </section>
}
