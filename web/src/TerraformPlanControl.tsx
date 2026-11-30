import { Clock3, LoaderCircle } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { ManagedStack } from './stackScope'
import { postTerraform, readTerraform, TerraformRequestError } from './terraformActionApi'
import type { TerraformPlan, TerraformVariables } from './terraformPlanState'
import { canApprovePlan, hasPlanChanges, planDeadline, planInput, terraformChangeLabels } from './terraformPlanState'
import type { TerraformRun } from './terraformProgressState'
import { formatTime } from './time'

function requestMessage(error: unknown) {
  if (error instanceof TerraformRequestError) {
    if (error.status === 410) return '계획이 만료됐습니다. 계획을 다시 확인하세요.'
    if (error.code === 'state_busy') return '다른 Terraform 작업이 진행 중입니다. 끝난 뒤 다시 확인하세요.'
    if (error.status === 409) return '설정 또는 계획이 바뀌었습니다. 변수를 다시 불러오세요.'
    return error.message
  }
  return 'Terraform 응답을 불러오지 못했습니다. 다시 시도하세요.'
}

export function TerraformPlanControl({ root, stack, active, enabled, onRun, onApplyPending }: {
  root: string; stack: ManagedStack; active: boolean; enabled: boolean
  onRun: (run: TerraformRun) => void; onApplyPending: (pending: boolean) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const request = useRef<AbortController | null>(null)
  const planVersion = useRef(0)
  const [open, setOpen] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [configuration, setConfiguration] = useState<TerraformVariables>()
  const [draft, setDraft] = useState<Record<string, string>>({})
  const [plan, setPlan] = useState<TerraformPlan>()
  const [expired, setExpired] = useState(false)
  const [running, setRunning] = useState<'plan' | 'confirm'>()
  const [loadError, setLoadError] = useState('')
  const [planError, setPlanError] = useState('')
  const pendingPlan = plan?.status === 'planning' ? plan.plan_id : undefined
  const deadline = planDeadline(plan)

  useEffect(() => {
    if (!active && dialog.current?.open) dialog.current.close()
  }, [active])

  useEffect(() => () => request.current?.abort(), [])

  useEffect(() => {
    if (!open || !active) return
    const controller = new AbortController()
    void readTerraform<TerraformVariables>(root + '/variables', { signal: controller.signal }).then((result) => {
      if (controller.signal.aborted) return
      if (!result.revision || !Array.isArray(result.variables)) throw new Error('Invalid variables response')
      setConfiguration(result)
      setDraft(Object.fromEntries(result.variables.map(({ name, value }) => [name, String(value)])))
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) setLoadError(requestMessage(error))
    })
    return () => controller.abort()
  }, [active, attempt, open, root])

  useEffect(() => {
    if (!open || !active || !pendingPlan) return
    const controller = new AbortController()
    const requestedId = pendingPlan
    const version = planVersion.current
    let timer: number | undefined
    let pollAgain = true
    async function poll() {
      try {
        const result = await readTerraform<TerraformPlan>(root + '/plans/' + encodeURIComponent(requestedId), { signal: controller.signal })
        if (controller.signal.aborted || version !== planVersion.current) return
        if (result.plan_id !== requestedId) throw new Error('Mismatched plan response')
        setPlan(result)
        setPlanError('')
        pollAgain = result.status === 'planning'
      } catch (error) {
        if (controller.signal.aborted || version !== planVersion.current) return
        setPlanError(requestMessage(error))
        if (error instanceof TerraformRequestError && [401, 403, 404, 409, 410].includes(error.status)) {
          setPlan(undefined)
          pollAgain = false
        }
      } finally {
        if (!controller.signal.aborted && version === planVersion.current && pollAgain) timer = window.setTimeout(poll, 1000)
      }
    }
    timer = window.setTimeout(poll, 500)
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [active, open, pendingPlan, root])

  useEffect(() => {
    if (!Number.isFinite(deadline)) return
    const timer = window.setTimeout(() => setExpired(true), Math.max(0, deadline - Date.now()))
    return () => window.clearTimeout(timer)
  }, [deadline])

  function discard() {
    planVersion.current++
    request.current?.abort()
    request.current = null
    setRunning(undefined)
    setPlan(undefined)
    setPlanError('')
    setExpired(false)
  }

  function resetConfiguration() {
    discard()
    setConfiguration(undefined)
    setDraft({})
    setLoadError('')
    setAttempt((previous) => previous + 1)
  }

  async function execute(stage: 'plan' | 'confirm', action: (signal: AbortSignal) => Promise<void>) {
    if (!active || !open || request.current) return
    const controller = new AbortController()
    request.current = controller
    setRunning(stage)
    setPlanError('')
    if (stage === 'confirm') onApplyPending(true)
    try {
      await action(controller.signal)
    } catch (error) {
      if (!controller.signal.aborted) {
        if (error instanceof TerraformRequestError && [401, 403, 404, 409, 410].includes(error.status)) setPlan(undefined)
        setPlanError(requestMessage(error))
      }
    } finally {
      if (stage === 'confirm') onApplyPending(false)
      if (request.current === controller) {
        request.current = null
        setRunning(undefined)
      }
    }
  }

  const values = configuration && planInput(configuration.variables, draft)

  function preparePlan() {
    if (!configuration?.variables.length || !values || request.current) return
    const version = ++planVersion.current
    setPlan(undefined)
    setExpired(false)
    void execute('plan', async (signal) => {
      const result = await postTerraform<TerraformPlan>(root + '/plans', { revision: configuration.revision, values }, signal)
      if (!signal.aborted && planVersion.current === version) setPlan(result)
    })
  }

  function approve() {
    if (!plan || expired || !canApprovePlan(plan, Date.now())) return
    void execute('confirm', async (signal) => {
      const run = await postTerraform<TerraformRun>(root + '/plans/' + encodeURIComponent(plan.plan_id) + '/confirm', {}, signal)
      if (signal.aborted) return
      if (!run.run_id || run.stack_id !== stack.stack_id) throw new Error('Mismatched apply response')
      onRun(run)
      dialog.current?.close()
    })
  }

  const canApprove = !expired && canApprovePlan(plan, Date.now())
  const waiting = !configuration && !loadError || running === 'plan' || Boolean(pendingPlan)

  return <>
    <button type="button" className="btn btn-solid ops-button" disabled={!enabled} onClick={() => {
      resetConfiguration()
      setOpen(true)
      dialog.current?.showModal()
    }}>인프라 구성</button>
    <dialog ref={dialog} className="console-terraform-dialog" aria-labelledby="terraform-plan-title"
      onCancel={(event) => { if (running === 'confirm') event.preventDefault() }}
      onClose={() => { setOpen(false); discard() }}>
      <h3 id="terraform-plan-title">인프라 구성 계획</h3>
      <p><strong>{stack.display_name}</strong> · {stack.project} · {stack.region}</p>
      {configuration && <div className="console-plan-variables">
        {configuration.variables.length ? configuration.variables.map((variable, index) => {
          const field = `terraform-variable-${index}`
          return <div key={variable.name}>
            <label htmlFor={field}>{variable.label}</label>
            <input id={field} type="number" inputMode="numeric" step="1" min={variable.minimum} max={variable.maximum}
              disabled={running === 'confirm'} value={draft[variable.name] ?? ''} aria-describedby={`${field}-bounds`}
              onChange={(event) => {
                const value = event.currentTarget.value
                discard()
                setDraft((previous) => ({ ...previous, [variable.name]: value }))
              }} />
            <small id={`${field}-bounds`}>{variable.minimum}~{variable.maximum} · 현재 {variable.value}</small>
          </div>
        }) : <p>변경할 수 있는 변수가 없습니다.</p>}
        {configuration.variables.length > 0 && !values && <p role="status">허용 범위 안에서 정수를 입력하세요.</p>}
      </div>}
      {waiting && <div className="console-destroy-loader" role="status" aria-label={configuration ? '계획을 만드는 중' : '변수를 불러오는 중'}>
        <LoaderCircle size={30} aria-hidden="true" />
      </div>}
      {loadError && <p className="console-destroy-state is-error" role="alert">{loadError}</p>}
      {planError && <p className="console-destroy-state is-error" role="alert">{planError}</p>}
      {plan?.status === 'failed' && <p className="console-destroy-state is-error" role="alert">계획을 만들지 못했습니다. 실행 콘솔을 확인하세요.</p>}
      {plan?.status === 'ready' && <div className="console-destroy-result">
        {hasPlanChanges(plan) ? <ul className="console-plan-changes" aria-label="예정된 리소스 변경" tabIndex={0}>
          {plan.changes.map(({ address, actions }) => <li key={address}>
            <code>{address}</code><span>{actions.map((action) => terraformChangeLabels[action] ?? action).join(' · ')}</span>
          </li>)}
        </ul> : <p role="status">변경할 AWS 리소스가 없습니다. 승인한 변수 값은 적용이 성공한 뒤 저장됩니다.</p>}
        {expired ? <p className="console-destroy-state is-error" role="alert">계획이 만료됐습니다. 계획을 다시 확인하세요.</p>
          : Number.isFinite(deadline) ? <p className="console-destroy-state"><Clock3 size={16} aria-hidden="true" />
            <span>계획 만료 <time dateTime={plan.expires_at ?? undefined}>{formatTime(deadline)} KST</time></span></p>
            : <p className="console-destroy-state is-error" role="alert">계획의 만료 시각을 확인할 수 없습니다.</p>}
      </div>}
      <div className="inventory-actions">
        <button type="button" className="btn btn-outline ops-button" autoFocus disabled={running === 'confirm'} onClick={() => dialog.current?.close()}>닫기</button>
        {(configuration || loadError) && <button type="button" className="btn btn-outline ops-button" disabled={running === 'confirm'}
          onClick={resetConfiguration}>변수 다시 불러오기</button>}
        {configuration?.variables.length ? <button type="button" className="btn btn-outline ops-button" disabled={!values || Boolean(running) || Boolean(pendingPlan)}
          onClick={preparePlan}>계획 확인</button> : null}
        {canApprove && <button type="button" className="btn btn-solid ops-button" disabled={Boolean(running)} onClick={approve}>
          {running === 'confirm' ? '승인 중' : '승인하고 적용'}
        </button>}
      </div>
    </dialog>
  </>
}
