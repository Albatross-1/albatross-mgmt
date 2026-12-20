import { Clipboard, RefreshCw, RotateCcw, Wrench } from 'lucide-react' /* 조치 요청에 쓸 아이콘을 선택한다 */
import { useEffect, useRef, useState } from 'react' /* 조치 요청에 필요한 React 기능을 불러온다 */
import { getFixJob, requestFixJob } from './auditApi' /* 조치 요청에 필요한 auditApi 모듈을 불러온다 */
import type { FixDescription, FixJob } from './auditApi' /* auditApi에서 타입 정보만 가져온다 */
import { FixConsent, FixOperationDialog, FixStatus } from './FixOperationDialog' /* 조치 요청에 필요한 FixOperationDialog 모듈을 불러온다 */
import type { Tone } from '../../components/visuals' /* visuals에서 타입 정보만 가져온다 */
import { startPolling } from '../../observations/polling' /* 조치 요청에 필요한 polling 모듈을 불러온다 */
import { fixPending as isPending, fixProgress, fixNeedsConsent, fixNodeNotice, fixOutcomeNotice } from './fixPresentation.ts' /* 조치 요청에 필요한 fixPresentation.ts 모듈을 불러온다 */
import type { ReportRow } from '../reports/reportDocument' /* reportDocument에서 타입 정보만 가져온다 */

const commandLabels = { apply: '적용 명령', rollback: '롤백 명령', reference: '참고 명령', describe: '상세 안내' } /* 조치 요청의 명령 라벨 목록을 정한다 */

function CopyCommand({ kind, text, platform }: FixDescription['commands'][number]) { /* 조치 요청의 CopyCommand를 화면에 구성한다 */
  const [message, setMessage] = useState('') /* 메시지를 화면 상태로 두고 갱신 함수를 받는다 */
  const label = platform ? `${platform} · ${commandLabels[kind]}` : commandLabels[kind] /* 조건에 맞춰 라벨을 선택한다 */
  async function copy() { /* 조치 요청에서 copy 작업을 처리한다 */
    try { /* 조치 요청 작업 중 발생할 예외를 이 범위에서 처리한다 */
      await navigator.clipboard.writeText(text) /* 조치 요청에서 writeText을 호출한다 */
      setMessage('복사했습니다.') /* 메시지를 새 상태로 갱신한다 */
    } catch { /* 조치 요청에서 처리 중 발생한 오류를 받아 처리한다 */
      setMessage('복사할 수 없습니다. 명령을 직접 선택하세요.') /* 메시지를 새 상태로 갱신한다 */
    } /* copy의 처리 범위를 닫는다 */
  } /* copy의 처리 범위를 닫는다 */
  return <div className="report-command-row">{/* 조치 요청 영역을 배치한다 */}
    <div><strong>{label}</strong><button type="button" className="btn btn-text ops-button" aria-label={`${label} 복사`} onClick={() => void copy()}>{/* 조치 요청 영역을 배치한다 */}
      <Clipboard size={16} aria-hidden="true" />복사
    </button></div>{/* 1행 조치 요청의 장식 요소를 화면 읽기 순서에서 뺀다 · 조치 요청 버튼을 닫는다 */}
    <code>{text}</code>{/* 문자열을 코드 표시에 표시한다 */}
    {message && <small role="status">{message}</small>}{/* 표시 조건에 맞는 조치 요청 내용만 렌더링한다 */}
  </div> /* 조치 요청 영역을 닫는다 */
} /* CopyCommand의 처리 범위를 닫는다 */

function FixGuide({ fix, candidates }: { fix: FixDescription; candidates?: string[] }) { /* 조치 요청의 FixGuide를 화면에 구성한다 */
  return <>{/* 조치 요청에 표시할 요소를 반환한다 */}
    <section><h3>조치 내용</h3><p className="fix-message-lines">{fix.description}</p></section>{/* ‘조치 내용’ 구역을 표시한다 */}
    <section><h3>영향</h3><p className="fix-message-lines">{fix.impact}</p></section>{/* ‘영향’ 구역을 표시한다 */}
    {fix.inputs.length > 0 && <table className="fix-inputs">{/* 표시 조건에 맞는 조치 요청 내용만 렌더링한다 */}
      <caption>입력값</caption>{/* ‘입력값’ caption을 표시한다 */}
      <thead><tr><th>이름 · 형식</th><th>설명</th><th>예시</th><th>필수</th></tr></thead>{/* ‘이름 · 형식’ 표 머리글을 표시한다 */}
      <tbody>{fix.inputs.map((field) => <tr key={field.name}>{/* 조치 요청 표 본문을 배치한다 */}
        <td><code>{field.name}</code><br /><small>{field.format}</small></td>{/* field.name를 셀에 표시한다 */}
        <td>{field.description}</td>{/* field.description을 셀에 표시한다 */}
        <td><code>{typeof field.example === 'string' ? field.example : JSON.stringify(field.example)}</code></td>{/* typeof을 셀에 표시한다 */}
        <td>{field.required ? '예' : '아니요'}</td>{/* field.required를 셀에 표시한다 */}
      </tr>)}</tbody>{/* 조치 요청 행을 닫는다 */}
    </table>}{/* 조치 요청 표를 닫는다 */}
    {candidates && candidates.length > 0 && <section>{/* 표시 조건에 맞는 조치 요청 내용만 렌더링한다 */}
      <h3>점검에서 찾은 후보</h3>{/* ‘점검에서 찾은 후보’ 항목 제목을 표시한다 */}
      <ul>{candidates.map((candidate) => <li key={candidate}>{candidate}</li>)}</ul>{/* 조치 요청 목록을 배치한다 */}
    </section>}{/* 조치 요청 구역을 닫는다 */}
    <section>{/* 조치 요청 구역을 배치한다 */}
      <h3>명령</h3>{/* ‘명령’ 항목 제목을 표시한다 */}
      <p>꺾쇠 안의 자리표시자를 확인한 값으로 바꾼 뒤 실행하세요.</p>{/* 조치 요청 문단을 배치한다 */}
      {fix.commands.map((command, i) => <CopyCommand key={i} {...command} />)}{/* fix.commands을 순서대로 화면에 표시한다 */}
    </section>{/* 조치 요청 구역을 닫는다 */}
  </> /* 조치 요청에서 여러 요소를 추가 태그 없이 묶는다 */
} /* FixGuide의 처리 범위를 닫는다 */

const statusLabels = { pass: '양호', fail: '취약', unknown: '확인 필요' } /* 조치 요청의 상태 라벨 목록을 정한다 */
export function FixAction({ row, fix, reportId, nodeName, busy, executable, onRecheck, onReportRefresh }: { /* 조치 요청의 FixAction을 화면에 구성한다 */
  row: ReportRow /* 행 항목에 대응하는 값을 지정한다 */
  fix: FixDescription /* 조치 항목에 대응하는 값을 지정한다 */
  reportId: string /* 보고서 ID 항목에 대응하는 값을 지정한다 */
  nodeName: string /* 노드 이름 항목에 대응하는 값을 지정한다 */
  busy: boolean /* 작업 진행 여부 항목에 대응하는 값을 지정한다 */
  executable: boolean /* executable 항목에 대응하는 값을 지정한다 */
  onRecheck?: () => void /* onRecheck 호출에 필요한 인수를 정한다 */
  onReportRefresh: (node: string, report: string) => void /* onReportRefresh 호출에 필요한 인수를 정한다 */
}) { /* FixAction의 처리 단계를 마친다 */
  const [job, setJob] = useState<FixJob | null>() /* 작업을 화면 상태로 두고 갱신 함수를 받는다 */
  const [readError, setReadError] = useState<string>() /* readError을 화면 상태로 두고 갱신 함수를 받는다 */
  const [submitError, setSubmitError] = useState<string>() /* submitError을 화면 상태로 두고 갱신 함수를 받는다 */
  const [action, setAction] = useState<FixJob['operation']>() /* 작업을 화면 상태로 두고 갱신 함수를 받는다 */
  const [rollbackReview, setRollbackReview] = useState(false) /* rollbackReview를 화면 상태로 두고 갱신 함수를 받는다 */
  const [accepted, setAccepted] = useState(false) /* 접수를 화면 상태로 두고 갱신 함수를 받는다 */
  const dialog = useRef<HTMLDialogElement>(null) /* 렌더링 사이에 대화상자를 보관할 참조를 만든다 */
  const submitting = useRef(false) /* 렌더링 사이에 submitting을 보관할 참조를 만든다 */
  const previousJob = useRef<FixJob | null>(null) /* 렌더링 사이에 이전 작업을 보관할 참조를 만든다 */
  const node = row.assetId /* 조치 요청의 노드를 정한다 */
  const code = row.code /* 조치 요청의 코드를 정한다 */
  const manual = fix.mode === 'manual' || row.status === 'unknown' /* 수동 값을 결정할 조건을 비교한다 */

  useEffect(() => { /* 조치 요청 상태와 외부 동작을 동기화한다 */
    if (manual || !executable || action) return /* 수동 조건에 따라 조치 요청 처리를 나눈다 */
    return startPolling(async (signal) => { /* startPolling 호출 결과를 반환한다 */
      try { /* 조치 요청 작업 중 발생할 예외를 이 범위에서 처리한다 */
        const next = await getFixJob(node, code, AbortSignal.any([signal, AbortSignal.timeout(15_000)])) /* 비동기 작업을 마친 뒤 다음을 받는다 */
        if (signal.aborted || submitting.current) return /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
        const previous = previousJob.current /* 조치 요청의 이전을 정한다 */
        previousJob.current = next /* 조치 요청의 previousJob.current을 정한다 */
        setJob(next) /* 작업을 새 상태로 갱신한다 */
        setReadError(undefined) /* ReadError을 새 상태로 갱신한다 */
        if (isPending(next)) return 1_200 /* isPending 조건에 해당하면 여기서 결과를 반환한다 */
        if (next?.state === 'succeeded' && next.recheck_state !== 'failed' && next.operation !== 'preview' && isPending(previous) && /* 다음 값이 비교 기준과 일치하는지 확인한다 */
            next.id === previous?.id && next.operation === previous.operation) onReportRefresh(node, reportId) /* 조치 요청 값과 기대값을 비교한다 */
      } catch (failure) { /* 조치 요청에서 처리 중 발생한 오류를 받아 처리한다 */
        if (signal.aborted || submitting.current) return /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
        setReadError(failure instanceof Error ? failure.message : '조치 상태를 읽지 못했습니다.') /* ReadError을 새 상태로 갱신한다 */
        return isPending(previousJob.current) ? 3_000 : 15_000 /* isPending 호출 결과를 반환한다 */
      } /* FixAction의 처리 범위를 닫는다 */
    }).stop /* FixAction의 처리 단계를 마친다 */
  }, [node, code, manual, executable, action, onReportRefresh, reportId]) /* 조치 요청에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  const pending = isPending(job) /* isPending 호출 결과를 대기 중인 값으로 사용한다 */
  const progress = action ?? (pending ? job?.operation : undefined) /* 조건에 맞춰 진행률을 선택한다 */
  const preview = job?.source_id === reportId && job.state === 'ready' ? job.preview : null /* 미리보기 값을 결정할 조건을 비교한다 */
  const actionable = Boolean(preview?.plan.length && preview.before?.status === 'fail') /* actionable 값을 결정할 조건을 비교한다 */
  const needsConsent = fixNeedsConsent(code, fix, preview) /* fixNeedsConsent 호출 결과를 needsConsent 값으로 사용한다 */
  const result = job?.state === 'succeeded' || job?.state === 'failed' ? job.result : null /* 결과 값을 결정할 조건을 비교한다 */
  const nodeNotice = fixNodeNotice(code) /* fixNodeNotice 호출 결과를 노드 안내 값으로 사용한다 */
  const mode = manual ? '수동' : needsConsent ? '동의 필요' : '자동' /* 조건에 맞춰 실행 모드를 선택한다 */
  const previewNotice = fixOutcomeNotice(code, preview) /* fixOutcomeNotice 호출 결과를 미리보기 안내 값으로 사용한다 */
  const resultNotice = job?.operation === 'apply' ? fixOutcomeNotice(code, result) : undefined /* 결과 안내 값을 결정할 조건을 비교한다 */
  const recheckFailed = job?.recheck_state === 'failed'
  const failure = submitError ?? job?.error ?? (recheckFailed
    ? '재점검에 실패해 이전 보고서를 유지했습니다. 같은 범위를 다시 점검하세요.' : undefined) /* 조치 요청의 실패를 정한다 */
  const complete = !progress && !submitError && job?.state === 'succeeded' /* complete 값을 결정할 조건을 비교한다 */
  const disabled = busy || Boolean(progress) /* 비활성 상태 값을 결정할 조건을 비교한다 */

  async function submit(operation: FixJob['operation']) { /* operation을 받아 조치 요청의 submit 작업을 처리한다 */
    if (manual || !executable || submitting.current || disabled) return /* 수동 조건에 따라 조치 요청 처리를 나눈다 */
    if (operation === 'apply' && (!actionable || (needsConsent && !accepted))) return /* operation 값이 비교 기준과 일치하는지 확인한다 */
    if (operation === 'rollback' && !job?.backup_id) return /* operation 값이 비교 기준과 일치하는지 확인한다 */
    submitting.current = true /* submitting.current을 참으로 설정한다 */
    setAction(operation) /* 작업을 새 상태로 갱신한다 */
    setSubmitError(undefined) /* SubmitError을 새 상태로 갱신한다 */
    setReadError(undefined) /* ReadError을 새 상태로 갱신한다 */
    setRollbackReview(false) /* RollbackReview를 새 상태로 갱신한다 */
    try { /* 조치 요청 작업 중 발생할 예외를 이 범위에서 처리한다 */
      const next = await requestFixJob(node, code, operation, operation === 'preview' ? { source_id: reportId } /* 비동기 작업을 마친 뒤 다음을 받는다 */
        : { job_id: job?.id, source_id: reportId, consent: operation === 'apply' && accepted }) /* 조치 요청 조건이 거짓일 때 사용할 값을 정한다 */
      previousJob.current = next /* 조치 요청의 previousJob.current을 정한다 */
      setJob(next) /* 작업을 새 상태로 갱신한다 */
      if (next.state === 'succeeded' && !isPending(next) && next.recheck_state !== 'failed' && next.operation !== 'preview') onReportRefresh(node, reportId) /* next.state 값이 비교 기준과 일치하는지 확인한다 */
    } catch (failure) { /* 조치 요청에서 처리 중 발생한 오류를 받아 처리한다 */
      setSubmitError(failure instanceof Error ? failure.message : '조치 요청에 실패했습니다.') /* SubmitError을 새 상태로 갱신한다 */
    } finally { /* 조치 요청 성공 여부와 관계없이 마무리한다 */
      submitting.current = false /* submitting.current을 거짓으로 설정한다 */
      setAction(undefined) /* 작업을 새 상태로 갱신한다 */
    } /* submit의 처리 범위를 닫는다 */
  } /* submit의 처리 범위를 닫는다 */

  function open() { /* 조치 요청에서 open 작업을 처리한다 */
    setAccepted(false) /* 접수를 새 상태로 갱신한다 */
    setRollbackReview(false) /* RollbackReview를 새 상태로 갱신한다 */
    setSubmitError(undefined) /* SubmitError을 새 상태로 갱신한다 */
    dialog.current?.showModal() /* 대화상자를 open 처리에 사용한다 */
    if (executable && !manual && row.status === 'fail' && job === null && !busy) void submit('preview') /* executable 값이 있는지 확인한다 */
  } /* open의 처리 범위를 닫는다 */

  if (row.status === 'pass' && !job) return null /* row.status 조건에 해당하면 여기서 결과를 반환한다 */
  const canPlan = row.status === 'fail' && !job?.backup_id /* canPlan 값을 결정할 조건을 비교한다 */
  const review = !progress && (rollbackReview || Boolean(preview)) /* 검토 값을 결정할 조건을 비교한다 */
  const doneLabel = job?.operation === 'rollback' ? '롤백 완료' /* doneLabel 값을 결정할 조건을 비교한다 */
    : resultNotice?.label ?? (result?.outcome === 'no_change' ? '변경 없음' : result?.outcome === 'planned' ? '추가 조치 필요' : '조치 완료') /* 조치 요청 조건이 거짓일 때 사용할 값을 정한다 */
  const pendingLabel = readError ? '조치 상태 다시 확인 중' : action ? '요청 전송 중' : fixProgress(job)
  const status: { label: string; tone: Tone; spinning?: boolean } | undefined = pendingLabel ? { label: pendingLabel, tone: 'blue', spinning: !readError } /* 조건에 맞춰 상태를 선택한다 */
    : failure ? { label: recheckFailed ? doneLabel + ' · 재점검 실패' : '조치 실패', tone: 'bad' } /* 조치 요청 조건이 거짓일 때 사용할 값을 정한다 */
      : complete ? { label: doneLabel, tone: resultNotice || result?.outcome === 'planned' ? 'muted' : 'good' } /* 조치 요청 조건이 거짓일 때 사용할 값을 정한다 */
        : undefined /* 조치 요청 조건이 거짓일 때 사용할 값을 정한다 */
  return <section className="web16-action" aria-label={`${code} 조치`}>{/* 조치 요청 구역을 배치한다 */}
    {status && <FixStatus label={status.label} tone={status.tone} spinning={status.spinning} />}{/* 표시 조건에 맞는 조치 요청 내용만 렌더링한다 */}
    {readError && <p className="web16-error" role="status">{readError}</p>}{/* 표시 조건에 맞는 조치 요청 내용만 렌더링한다 */}
    <div className="button-group">{/* 조치 요청 영역을 배치한다 */}
      <button type="button" className="btn btn-outline ops-button" disabled={executable && !manual && ((job === undefined && !readError) || (busy && !job))} /* 조치 요청 작업 버튼을 화면에 배치한다 */
        onClick={open}><Wrench size={16} aria-hidden="true" />조치</button>{/* 조치 요청에서 클릭할 때 처리할 작업을 연결한다 */}
      <span className="fix-mode">{mode}</span>{/* 실행 모드를 문구에 표시한다 */}
    </div>{/* 조치 요청 영역을 닫는다 */}
    <FixOperationDialog dialog={dialog} title={`${code} ${manual ? '수동 조치' : rollbackReview || progress === 'rollback' ? '롤백 확인' : '조치 확인'}`} nodeName={nodeName} /* 조치 요청에서 FixOperationDialog을 렌더링한다 */
      awaitingDecision={!manual && executable && review} footer={manual || !executable ? ( /* awaitingDecision을 하위 컴포넌트에 전달한다 */
        <button type="button" className="btn btn-solid ops-button" disabled={busy || !onRecheck} /* 조치 요청 작업 버튼을 화면에 배치한다 */
          onClick={() => { dialog.current?.close(); onRecheck?.() }}>{/* 조치 요청에서 클릭할 때 처리할 작업을 연결한다 */}
          <RefreshCw size={16} aria-hidden="true" />같은 범위 재점검
        </button> /* 1행 조치 요청의 장식 요소를 화면 읽기 순서에서 뺀다 · 조치 요청 버튼을 닫는다 */
      ) : !progress && (rollbackReview ? ( /* 진행률을 FixAction 처리에 사용한다 */
        <button type="button" className="btn btn-solid ops-button" disabled={disabled} onClick={() => void submit('rollback')}>롤백 및 재점검</button> /* ‘롤백 및 재점검’ 버튼을 표시한다 */
      ) : job?.backup_id ? ( /* 작업을 FixAction 처리에 사용한다 */
        <button type="button" className="btn btn-outline ops-button" disabled={disabled} onClick={() => setRollbackReview(true)}>{/* 조치 요청 작업 버튼을 화면에 배치한다 */}
          <RotateCcw size={16} aria-hidden="true" />롤백
        </button> /* 1행 조치 요청의 장식 요소를 화면 읽기 순서에서 뺀다 · 조치 요청 버튼을 닫는다 */
      ) : actionable ? ( /* actionable를 FixAction 처리에 사용한다 */
        <button type="button" className="btn btn-solid ops-button" disabled={disabled || (needsConsent && !accepted)} onClick={() => void submit('apply')}>{/* 조치 요청 작업 버튼을 화면에 배치한다 */}
          <Wrench size={16} aria-hidden="true" />적용 및 재점검
        </button> /* 1행 조치 요청의 장식 요소를 화면 읽기 순서에서 뺀다 · 조치 요청 버튼을 닫는다 */
      ) : job !== undefined && canPlan ? ( /* 작업을 FixAction 처리에 사용한다 */
        <button type="button" className="btn btn-solid ops-button" disabled={disabled} onClick={() => void submit('preview')}>{job ? '계획 다시 확인' : '변경 계획 확인'}</button> /* 조치 요청 작업 버튼을 화면에 배치한다 */
      ) : null)}>{/* null을 FixAction 처리에 사용한다 */}
      {manual ? <FixGuide fix={fix} candidates={row.fix_candidates} /> : !executable ? <>{/* 표시 조건에 맞는 조치 요청 내용만 렌더링한다 */}
        <p>{fix.description}</p>{/* fix.description을 문단에 표시한다 */}
        <p>{fix.impact}</p>{/* fix.impact을 문단에 표시한다 */}
        <p role="status">현재 보고서에서 자동 조치를 실행할 수 없습니다. 대상 서버의 조치 권한과 점검 버전을 확인하세요.</p>{/* 조치 요청 문단을 배치한다 */}
      </> : rollbackReview ? <p>백업 <code>{job?.backup_id}</code>을 복원한 뒤 같은 항목을 다시 점검합니다.</p> : <>{/* 조치 요청에서 여러 요소를 추가 태그 없이 묶는다 */}
        {status && <FixStatus label={status.label} tone={status.tone} spinning={status.spinning} />}{/* 표시 조건에 맞는 조치 요청 내용만 렌더링한다 */}
        {readError && <p role="status">상태를 확인하지 못했습니다.{progress && ' 다시 조회하고 있습니다.'} {readError}</p>}{/* 표시 조건에 맞는 조치 요청 내용만 렌더링한다 */}
        {failure && !progress && <p className="web16-error" role="alert">{failure}</p>}{/* 표시 조건에 맞는 조치 요청 내용만 렌더링한다 */}
        {review && preview && <>{/* 표시 조건에 맞는 조치 요청 내용만 렌더링한다 */}
          <div className="fix-impact"><p>{fix.description}</p><p>{fix.impact}</p>{nodeNotice && <p>{nodeNotice}</p>}</div>{/* 조치 요청 영역을 배치한다 */}
          <div className="web16-plan">{/* 조치 요청 영역을 배치한다 */}
            <h3>변경 계획{previewNotice && ` · ${previewNotice.label}`}</h3>{/* 조치 요청 항목 제목을 배치한다 */}
            {previewNotice && <p>{previewNotice.message}</p>}{/* 표시 조건에 맞는 조치 요청 내용만 렌더링한다 */}
            {preview.plan.length ? <ul>{preview.plan.map((line, i) => <li key={i}>{line}</li>)}</ul> : <p>예정된 변경이 없습니다.</p>}{/* 표시 조건에 맞는 조치 요청 내용만 렌더링한다 */}
            {preview.message && <p className="fix-message-lines">{preview.message}</p>}{/* 표시 조건에 맞는 조치 요청 내용만 렌더링한다 */}
          </div>{/* 조치 요청 영역을 닫는다 */}
          {actionable && needsConsent && <FixConsent accepted={accepted} onChange={setAccepted} />}{/* 표시 조건에 맞는 조치 요청 내용만 렌더링한다 */}
        </>}{/* 조치 요청에서 여러 요소를 추가 태그 없이 묶는다 */}
        {result && !progress && <div className="web16-plan">{/* 표시 조건에 맞는 조치 요청 내용만 렌더링한다 */}
          <h3>{job?.operation === 'rollback' ? '롤백 결과' : '조치 결과'}</h3>{/* ‘재점검 결과’ 항목 제목을 표시한다 */}
          {resultNotice && <p>{resultNotice.message}</p>}{/* 표시 조건에 맞는 조치 요청 내용만 렌더링한다 */}
          {result.after && <p><strong>{statusLabels[result.after.status]}</strong> · {result.after.evidence}</p>}{/* 표시 조건에 맞는 조치 요청 내용만 렌더링한다 */}
          {result.message && <p className="fix-message-lines">{result.message}</p>}{/* 표시 조건에 맞는 조치 요청 내용만 렌더링한다 */}
          {job?.backup_id && <p>백업 ID <code>{job.backup_id}</code></p>}{/* 표시 조건에 맞는 조치 요청 내용만 렌더링한다 */}
        </div>}{/* 조치 요청 영역을 닫는다 */}
      </>}{/* 조치 요청에서 여러 요소를 추가 태그 없이 묶는다 */}
    </FixOperationDialog>{/* 조치 요청 FixOperationDialog을 닫는다 */}
  </section> /* 조치 요청 구역을 닫는다 */
} /* FixAction의 처리 범위를 닫는다 */
