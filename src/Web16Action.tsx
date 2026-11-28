import { FileSearch, Wrench } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import { applyWeb16Plan, getWeb16Plan, pendingRun, requestWeb16Plan } from './auditApi'
import type { AuditRun, Web16Change, Web16Plan } from './auditApi'

export function Web16Action({ nodeName, evidence, change, progress, error, busy, onPlan, onApply }: {
  nodeName: string
  evidence: string
  change?: Web16Change | null
  progress?: string
  error?: string | null
  busy?: boolean
  onPlan: () => void
  onApply: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  const actionable = change && change.before.status === 'fail' && change.edits > 0

  return (
    <section className="web16-action" aria-label="WEB-16 변경 계획과 조치">
      {change && <div className="web16-plan">
        <h4>변경 계획</h4>
        <dl>
          <div><dt>대상 파일</dt><dd><code>{change.file}</code></dd></div>
          {change.edits > 0 && <div><dt>변경 {change.edits}건</dt><dd><code>{change.directive}</code></dd></div>}
          {change.before.evidence !== evidence && <div><dt>현재 근거</dt><dd>{change.before.evidence}</dd></div>}
        </dl>
        {!actionable && <p className="subtle">{change.message} 현재 상태를 다시 점검하세요.</p>}
      </div>}
      {progress && <p className="subtle" role="status">{progress}</p>}
      {error && <p className="web16-error" role="alert">{error}</p>}
      <div className="button-group">
        <button className={`btn ${change ? 'btn-outline' : 'btn-solid'} ops-button`} type="button" disabled={busy || Boolean(progress)} onClick={onPlan}>
          <FileSearch size={16} aria-hidden="true" />{change ? '계획 다시 확인' : '변경 계획 확인'}
        </button>
        {actionable && <button className="btn btn-solid ops-button" type="button" disabled={busy || Boolean(progress)} onClick={() => dialog.current?.showModal()}>
          <Wrench size={16} aria-hidden="true" />적용 및 재점검
        </button>}
      </div>
      <dialog ref={dialog} aria-labelledby={titleId}>
        <h2 id={titleId}>WEB-16 적용 및 재점검</h2>
        <p><strong>{nodeName}</strong>의 Nginx 설정을 변경합니다. 구문 검사와 reload 후 WEB-16을 재점검합니다.</p>
        {change && <p><code>{change.file}</code><br /><code>{change.directive}</code></p>}
        <form method="dialog" className="button-group">
          <button className="btn btn-outline ops-button" autoFocus>취소</button>
          <button className="btn btn-solid ops-button" type="button" disabled={busy || !actionable || Boolean(progress)}
            onClick={() => { dialog.current?.close(); onApply() }}>변경 적용</button>
        </form>
      </dialog>
    </section>
  )
}

export function LiveWeb16Action({ reportId, nodeName, evidence, busy, latestAttempt, reloadRuns }: {
  reportId: string; nodeName: string; evidence: string; busy: boolean; latestAttempt?: AuditRun; reloadRuns: () => void
}) {
  const [plan, setPlan] = useState<Web16Plan | null>()
  const [action, setAction] = useState<'plan' | 'apply'>()
  const [error, setError] = useState<string>()
  const [acceptedId, setAcceptedId] = useState<string>()
  const [refresh, setRefresh] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    let timer: number | undefined
    async function poll() {
      try {
        const next = await getWeb16Plan(reportId, controller.signal)
        if (controller.signal.aborted) return
        setPlan(next)
        if (next?.state === 'queued' || next?.state === 'running') timer = window.setTimeout(poll, 1200)
      } catch (failure) {
        if (controller.signal.aborted) return
        setPlan(null)
        setError(failure instanceof Error ? failure.message : '변경 계획을 조회하지 못했습니다.')
      }
    }
    void poll()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [reportId, refresh])

  async function preview() {
    setAction('plan')
    setError(undefined)
    try {
      setPlan(await requestWeb16Plan(reportId))
      setRefresh((previous) => previous + 1)
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '변경 계획을 요청하지 못했습니다.')
    } finally {
      setAction(undefined)
    }
  }

  async function apply() {
    if (plan?.state !== 'ready') return
    setAction('apply')
    setError(undefined)
    try {
      const run = await applyWeb16Plan(reportId, plan.id)
      setPlan({ ...plan, state: 'used' })
      setAcceptedId(run.id)
      reloadRuns()
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'WEB-16 조치를 요청하지 못했습니다.')
    } finally {
      setAction(undefined)
    }
  }

  const pendingApply = (acceptedId && latestAttempt?.id !== acceptedId) || (latestAttempt?.web16_plan_id && pendingRun(latestAttempt))
  const pendingPlan = plan?.state === 'queued' || plan?.state === 'running' || action === 'plan'
  const progress = pendingApply || action === 'apply' ? 'WEB-16 적용 및 재점검 중' : pendingPlan ? 'Nginx 설정과 변경 계획 확인 중' : undefined
  return <Web16Action nodeName={nodeName} evidence={evidence} change={plan?.state === 'ready' ? plan.change : undefined} progress={progress}
    error={error ?? plan?.error} busy={busy || plan === undefined} onPlan={() => void preview()} onApply={() => void apply()} />
}
