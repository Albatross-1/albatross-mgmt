import { usePageVisible } from '../../observations/visibility'
import { Dialog } from '../../components/Dialog'
import { Clock3, LoaderCircle } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { ManagedStack } from '../stacks/stackScope'
import {
  canRetryTerraformPlanRead, postTerraform, readTerraform, TerraformRequestError,
  terraformExecutionBlocked, terraformPlanInvalidated,
} from './terraformActionApi'
import type { TerraformConfigurationPlan, TerraformConfigurations, TerraformPlan, TerraformVariables } from './terraformPlanState'
import { activeConfiguration, canApprovePlan, configurationChangeCounts, hasPlanChanges, matchesConfigurationPlan,
  planDeadline, planInput, terraformChangeLabels } from './terraformPlanState'
import type { TerraformRun } from './terraformProgressState'
import { formatTime } from '../../utils/time'
import { TerraformConfigurationSelect } from './TerraformConfigurationSelect'
import { OperationFeedback } from '../../components/OperationFeedback'
import { operationGuidance } from '../../operationGuidance'
import type { OperationGuidance } from '../../operationGuidance'
import { useOperationToasts } from '../../shared/operationToasts'

type Mode = 'configuration' | 'variables'
type ReviewedPlan = TerraformPlan | TerraformConfigurationPlan

function requestMessage(error: unknown) {
  if (error instanceof TerraformRequestError) {
    if (error.status === 410) return '계획이 만료됐습니다. 계획을 다시 확인하세요.'
    return error.message
  }
  return 'Terraform 응답을 불러오지 못했습니다. 다시 시도하세요.'
}

export function TerraformPlanControl({ root, stack, active, block, variableEditing, onRun, onApplyPending, onPlanningChange, onBusyChange, onViewConsole, onExecutionBlocked, onTrigger, onReviewChange }: {
  root: string; stack: ManagedStack; active: boolean; block?: OperationGuidance; variableEditing: boolean
  onRun: (run: TerraformRun) => void; onApplyPending: (pending: boolean) => void; onPlanningChange: (pending: boolean) => void
  onBusyChange: (busy: boolean) => void; onViewConsole: () => void; onExecutionBlocked: () => void
  onTrigger: (open: () => void) => void; onReviewChange: (open: boolean) => void
}) {
  const visible = usePageVisible()
  const notify = useOperationToasts()
  const enabled = !block
  const dialog = useRef<HTMLDialogElement>(null)
  const request = useRef<AbortController | null>(null)
  const planVersion = useRef(0)
  const boundFolder = stack.vpc_mode === 'terraform' ? stack.configuration_id ?? null : undefined
  const planOnOpen = useRef(false)
  const [open, setOpen] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [mode, setMode] = useState<Mode>('configuration')
  const [legacyOnly, setLegacyOnly] = useState(false)
  const [catalog, setCatalog] = useState<TerraformConfigurations>()
  const [selected, setSelected] = useState('')
  const [configuration, setConfiguration] = useState<TerraformVariables>()
  const [draft, setDraft] = useState<Record<string, string>>({})
  const [plan, setPlan] = useState<ReviewedPlan>()
  const [expired, setExpired] = useState(false)
  const [running, setRunning] = useState<'plan' | 'confirm'>()
  const [loadError, setLoadError] = useState('')
  const [planError, setPlanError] = useState('')
  const pendingPlan = plan?.status === 'planning' ? plan.plan_id : undefined
  const deadline = planDeadline(plan)
  const unchangedPlanId = plan?.status === 'no_changes' ? plan.plan_id : undefined
  useEffect(() => {
    if (unchangedPlanId) notify({ id: 'terraform-plan:' + unchangedPlanId, title: '인프라 변경 없음',
      subtitle: stack.display_name, status: 'success' })
  }, [notify, stack.display_name, unchangedPlanId])
  const useCatalog = mode === 'configuration'
  const planRoute = root + (useCatalog ? '/configuration-plans' : '/plans')
  const busy = Boolean(running || pendingPlan)
  const planning = running === 'plan' || Boolean(pendingPlan && !planError)

  useEffect(() => {
    if (!active && dialog.current?.open) dialog.current.close()
  }, [active])

  useEffect(() => {
    onBusyChange(active && busy)
    return () => onBusyChange(false)
  }, [active, busy, onBusyChange])
  useEffect(() => {
    onPlanningChange(active && planning)
    return () => onPlanningChange(false)
  }, [active, planning, onPlanningChange])

  useEffect(() => () => request.current?.abort(), [])

  useEffect(() => {
    if (!open || !active) return
    const controller = new AbortController()
    async function load() {
      const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)])
      try {
        if (useCatalog) {
          const result = await readTerraform<TerraformConfigurations>(root + '/configurations', { signal })
          if (controller.signal.aborted) return
          const current = activeConfiguration(result, boundFolder)
          if (!current && boundFolder !== undefined) {
            setLoadError('연결한 Terraform 폴더를 찾을 수 없습니다. 폴더 이름과 구성 파일을 확인하세요.')
            return
          }
          if (!current) throw new Error('Invalid configuration list')
          setCatalog(result)
          setSelected(current)
        } else {
          const result = await readTerraform<TerraformVariables>(root + '/variables', { signal })
          if (controller.signal.aborted) return
          if (!result.revision || !Array.isArray(result.variables)) throw new Error('Invalid variables response')
          setConfiguration(result)
          setDraft(Object.fromEntries(result.variables.map(({ name, value }) => [name, String(value)])))
        }
      } catch (error) {
        if (controller.signal.aborted) return
        if (useCatalog && variableEditing && error instanceof TerraformRequestError && [404, 405].includes(error.status)) {
          setLegacyOnly(true)
          setMode('variables')
        } else setLoadError(requestMessage(error))
      }
    }
    void load()
    return () => controller.abort()
  }, [active, attempt, open, root, useCatalog, variableEditing, boundFolder])

  useEffect(() => {
    if (!visible || !open || !active || !pendingPlan) return
    const controller = new AbortController()
    const requestedId = pendingPlan
    const version = planVersion.current
    let timer: number | undefined
    let pollAgain = true
    async function poll() {
      try {
        const result = await readTerraform<ReviewedPlan>(planRoute + '/' + encodeURIComponent(requestedId), {
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]),
        })
        if (controller.signal.aborted || version !== planVersion.current) return
        if (result.plan_id !== requestedId || (useCatalog
          && (!('configuration_id' in result) || !matchesConfigurationPlan(result, selected)))) {
          pollAgain = false
          setPlan(undefined)
          setPlanError('선택한 구성의 계획을 확인할 수 없습니다. 계획을 다시 확인하세요.')
          return
        }
        setPlan(result)
        setPlanError('')
        pollAgain = result.status === 'planning'
      } catch (error) {
        if (controller.signal.aborted || version !== planVersion.current) return
        setPlanError(requestMessage(error))
        if (!canRetryTerraformPlanRead(error)) {
          setPlan(undefined)
          pollAgain = false
        }
      } finally {
        if (!controller.signal.aborted && version === planVersion.current && pollAgain) timer = window.setTimeout(poll, 1000)
      }
    }
    timer = window.setTimeout(poll, 500)
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [visible, active, open, pendingPlan, planRoute, selected, useCatalog])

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
    setCatalog(undefined)
    setSelected('')
    setConfiguration(undefined)
    setDraft({})
    setLoadError('')
    setAttempt((previous) => previous + 1)
  }

  async function execute(stage: 'plan' | 'confirm', action: (signal: AbortSignal) => Promise<void>) {
    if (!active || !open || !enabled || busy || request.current) return
    const controller = new AbortController()
    request.current = controller
    setRunning(stage)
    setPlanError('')
    if (stage === 'confirm') onApplyPending(true)
    try {
      await action(AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]))
    } catch (error) {
      if (!controller.signal.aborted) {
        if (terraformPlanInvalidated(error)) setPlan(undefined)
        if (terraformExecutionBlocked(error)) onExecutionBlocked()
        if (!useCatalog && error instanceof TerraformRequestError && error.code === 'revision_conflict') {
          setConfiguration(undefined)
          setLoadError(requestMessage(error))
        } else setPlanError(requestMessage(error))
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
  const configurationInput = catalog?.configurations.some(({ id }) => id === selected) ? { configuration_id: selected } : undefined
  const variableInput = configuration?.variables.length && values ? { revision: configuration.revision, values } : undefined
  const input = useCatalog ? configurationInput : variableInput

  function preparePlan() {
    if (!input || !enabled || busy || request.current) return
    const version = ++planVersion.current
    setPlan(undefined)
    setExpired(false)
    void execute('plan', async (signal) => {
      const result = await postTerraform<ReviewedPlan>(planRoute, input, signal)
      if (signal.aborted || planVersion.current !== version) return
      if (useCatalog && (!('configuration_id' in result) || !matchesConfigurationPlan(result, selected))) {
        throw new Error('Mismatched configuration plan')
      }
      setPlan(result)
    })
  }

  // Only an explicit click requests a plan. Remounts, polling and retries never approve one.
  useEffect(() => {
    if (!planOnOpen.current || !open || !active || !visible || !enabled || busy || request.current
        || !boundFolder || selected !== boundFolder || !configurationInput) return
    planOnOpen.current = false
    preparePlan()
  })

  function approve() {
    if (!plan || expired || !canApprovePlan(plan, Date.now())) return
    if (useCatalog && (!('configuration_id' in plan) || plan.configuration_id !== selected)) return
    void execute('confirm', async (signal) => {
      const run = await postTerraform<TerraformRun>(planRoute + '/' + encodeURIComponent(plan.plan_id) + '/confirm', {}, signal)
      if (signal.aborted) return
      if (!run.run_id || run.stack_id !== stack.stack_id) throw new Error('Mismatched apply response')
      onRun(run)
      dialog.current?.close()
    })
  }

  const canApprove = !expired && canApprovePlan(plan, Date.now())
  const failed = plan?.status === 'failed'
  const blocksApply = failed && plan.error === 'apply_destructive'
  const blockedChanges = blocksApply && 'configuration_id' in plan && Array.isArray(plan.blocked_changes) ? plan.blocked_changes : []
  const planFailure = failed && !blocksApply ? operationGuidance(plan.error, undefined, undefined, {
    reason: '계획을 만들지 못했습니다.',
    next: '인프라 콘솔 로그에서 원인을 확인한 뒤 다시 시도하세요.',
  }) : undefined
  const loaded = useCatalog ? catalog : configuration
  const waiting = !loaded && !loadError || running === 'plan' || Boolean(pendingPlan)
  const dismissBlocked = Boolean(running || pendingPlan && !planError)

  return <>
    <button type="button" className="btn btn-solid ops-button" aria-haspopup="dialog" onClick={() => onTrigger(() => {
      if (request.current || !dialog.current || dialog.current.open) return
      setMode('configuration')
      setLegacyOnly(false)
      resetConfiguration()
      planOnOpen.current = Boolean(boundFolder)
      setOpen(true)
      onReviewChange(true)
      dialog.current.showModal()
    })}>인프라 구성</button>
    <Dialog ref={dialog} className="console-terraform-dialog" aria-labelledby="terraform-plan-title"
      dismissBlocked={dismissBlocked}
      onClose={() => { planOnOpen.current = false; onReviewChange(false); setOpen(false); discard() }}>
      <h3 id="terraform-plan-title">인프라 구성 계획</h3>
      <p><strong>{stack.display_name}</strong> · {boundFolder ?? stack.project} · {stack.region}</p>
      {useCatalog && !boundFolder && catalog && <TerraformConfigurationSelect configurations={catalog.configurations} value={selected}
        disabled={busy} onChange={(id) => {
          discard()
          setSelected(id)
        }} />}
      {!useCatalog && configuration && <div className="console-plan-variables">
        {configuration.variables.length ? configuration.variables.map((variable, index) => {
          const field = `terraform-variable-${index}`
          return <div key={variable.name}>
            <label htmlFor={field}>{variable.label}</label>
            <input id={field} type="number" inputMode="numeric" step="1" min={variable.minimum} max={variable.maximum}
              disabled={busy} value={draft[variable.name] ?? ''} aria-describedby={`${field}-bounds`}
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
      {waiting && <div className="console-destroy-loader" role="status"
        aria-label={loaded ? '계획을 만드는 중' : useCatalog ? '구성을 불러오는 중' : '변수를 불러오는 중'}>
        <LoaderCircle size={30} aria-hidden="true" />
      </div>}
      {loadError && <p className="console-destroy-state is-error" role="alert">{loadError}</p>}
      {planError && <p className="console-destroy-state is-error" role="alert">{planError}</p>}
      {blocksApply && <p className="console-destroy-state is-error" role="alert">
        {blockedChanges.length
          ? '아래 리소스 변경 때문에 이 계획을 적용할 수 없습니다. Terraform 파일과 기존 인프라를 확인하세요.'
          : '삭제·교체·가져오기 또는 리소스 이동이 포함된 계획은 이 화면에서 적용할 수 없습니다. 실행 콘솔에서 변경을 확인하세요.'}
      </p>}
      {blockedChanges.length > 0 && <ul className="console-plan-changes" aria-label="적용을 막은 리소스 변경" tabIndex={0}>
        {blockedChanges.map(({ address, action }, index) => <li key={address + ':' + index}>
          <code>{address}</code><span>{terraformChangeLabels[action] ?? terraformChangeLabels.unsupported}</span>
        </li>)}
      </ul>}
      {plan?.status === 'no_changes' && <div className="console-destroy-result" role="status">
        <p><strong>변경 없음</strong></p>
        <p>{configurationChangeCounts(plan.changes)}</p>
      </div>}
      {plan?.status === 'ready' && <div className="console-destroy-result">
        {'configuration_id' in plan && plan.telegram_sync === true &&
          <p>승인하면 이 계정과 리전의 SSM에 Telegram 설정을 저장합니다. 기존 값이 다르면 갱신하며 같은 경로를 쓰는 스택이 이 설정을 공유합니다.</p>}
        {hasPlanChanges(plan) ? <ul className="console-plan-changes" aria-label="예정된 리소스 변경" tabIndex={0}>
          {plan.changes.map(({ address, actions }, index) => <li key={`${address}:${index}`}>
            <code>{address}</code><span>{actions.map((action) => terraformChangeLabels[action] ?? action).join(' · ')}</span>
          </li>)}
        </ul> : !useCatalog && <p role="status">변경할 AWS 리소스가 없습니다. 승인한 변수 값은 적용이 성공한 뒤 저장됩니다.</p>}
        <p className="console-destroy-state">{configurationChangeCounts(plan.changes)}</p>
        {boundFolder && 'output_change_count' in plan && Boolean(plan.output_change_count) &&
          <p>Terraform 출력 변경 {plan.output_change_count}개</p>}
        {expired ? <p className="console-destroy-state is-error" role="alert">계획이 만료됐습니다. 계획을 다시 확인하세요.</p>
          : Number.isFinite(deadline) ? <p className="console-destroy-state"><Clock3 size={16} aria-hidden="true" />
            <span>계획 만료 <time dateTime={plan.expires_at ?? undefined}>{formatTime(deadline)} KST</time></span></p>
            : <p className="console-destroy-state is-error" role="alert">계획의 만료 시각을 확인할 수 없습니다.</p>}
      </div>}
      <OperationFeedback action="인프라 구성" guidance={busy ? undefined : block ?? planFailure} />
      <div className="inventory-actions">
        <button type="button" className="btn btn-outline ops-button" autoFocus disabled={dismissBlocked} onClick={() => dialog.current?.close()}>닫기</button>
        {!legacyOnly && variableEditing && <button type="button" className="btn btn-text ops-button" disabled={busy}
          onClick={() => { resetConfiguration(); setMode(useCatalog ? 'variables' : 'configuration') }}>
          {useCatalog ? '변수 편집' : '구성 선택'}
        </button>}
        {(loadError || planError && useCatalog || !useCatalog && configuration) && <button type="button" className="btn btn-outline ops-button" disabled={busy}
          onClick={resetConfiguration}>{useCatalog ? '구성 다시 불러오기' : '변수 다시 불러오기'}</button>}
        {plan?.status === 'no_changes' && <button type="button" className="btn btn-text ops-button" disabled={busy}
          onClick={() => { dialog.current?.close(); onViewConsole() }}>실행 콘솔 보기</button>}
        {(!boundFolder || !busy) && (useCatalog ? catalog : configuration?.variables.length) && <button type="button" className="btn btn-outline ops-button"
          disabled={!input || !enabled || busy} onClick={preparePlan}>{boundFolder && plan ? '계획 다시 확인' : '계획 확인'}</button>}
        {canApprove && <button type="button" className="btn btn-solid ops-button" disabled={!enabled || busy} onClick={approve}>
          {running === 'confirm' ? '승인 중' : '승인하고 적용'}
        </button>}
      </div>
    </Dialog>
  </>
}
