import { CircleAlert, CircleSlash, ClipboardList, Clock3, ListX, LoaderCircle } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { ResourceMark } from './visuals'
import type { ResourceStatus } from './visuals'
import { formatTime } from './time'
import type { ManagedStack } from './stackScope'
import {
  canRetryTerraformPlanRead, postTerraform as post, readTerraform as read,
  terraformExecutionBlocked, terraformPlanInvalidated,
} from './terraformActionApi'
import { TerraformPlanControl } from './TerraformPlanControl'
import type { TerraformRun } from './terraformProgressState'

type Execution = {
  enabled: boolean; busy: boolean; variable_editing_enabled?: boolean; message?: string
  destroy_allowed?: boolean; destroy_message?: string
}
type Preview = {
  plan_id: string
  status: 'planning' | 'ready' | 'failed'
  expires_at?: string
  resources: string[]
  error?: string
}

export const executionErrors: Record<string, string> = {
  apply_destructive: '구성 계획에 삭제 또는 교체가 포함되어 중단했습니다.',
  state_changed: '등록된 Terraform 상태가 변경되었습니다. 현재 상태를 확인하세요.',
  configuration_changed: '등록한 Terraform 구성과 파일이 일치하지 않습니다.',
  aws_credentials: '실행기의 AWS 자격 증명을 확인하세요.',
  aws_account_mismatch: '실행기의 AWS 계정이 등록 대상과 일치하지 않습니다.',
  stale_plan: '계획을 세운 뒤 설정이나 상태가 바뀌었습니다. 새 계획을 확인하세요.',
  plan_expired: '계획이 만료되었습니다. 새 계획을 확인하세요.',
  plan_unsupported: 'Terraform 계획을 검증할 수 없습니다.',
  plan_failed: 'Terraform 계획을 만들지 못했습니다.',
  apply_failed: 'Terraform 구성을 완료하지 못했습니다. 실행 기록과 현재 상태를 확인하세요.',
  destroy_failed: 'Terraform 삭제를 완료하지 못했습니다. 실행 기록과 현재 상태를 확인하세요.',
  backup_bucket_not_empty: '백업 또는 버전이 들어 있는 S3 버킷의 삭제가 AWS에서 거부됐습니다.',
  service_busy: '서비스 가동 또는 중지가 진행 중입니다.',
  service_stop_required: '서비스를 중지하고 확인한 뒤 인프라를 삭제하세요.',
  service_state_unavailable: '서비스 중지 상태를 확인한 뒤 인프라를 삭제할 수 있습니다.',
  execution_interrupted: '실행기가 중단되었습니다. 현재 상태를 확인한 뒤 다시 시도하세요.',
  runner_error: 'Terraform 실행기 설정을 확인하세요.',
}

export function TerraformActions({ stack, active, run, serviceBusy, onRun, onApplyPending, onBusyChange, onViewConsole }: {
  stack: ManagedStack; active: boolean; run?: TerraformRun; onRun: (run: TerraformRun) => void
  onApplyPending: (pending: boolean) => void
  serviceBusy: boolean; onBusyChange: (busy: boolean) => void; onViewConsole: () => void
}) {
  const root = '/api/stacks/' + encodeURIComponent(stack.stack_id) + '/terraform'
  const [execution, setExecution] = useState<Execution>()
  const [executionRefresh, setExecutionRefresh] = useState(0)
  const [statusError, setStatusError] = useState(false)
  const [pending, setPending] = useState(false)
  const [open, setOpen] = useState(false)
  const [preview, setPreview] = useState<Preview>()
  const [previewError, setPreviewError] = useState('')
  const [expired, setExpired] = useState(false)
  const [planBusy, setPlanBusy] = useState(false)
  const dialog = useRef<HTMLDialogElement>(null)
  const actions = useRef<HTMLDivElement>(null)
  const deleteButton = useRef<HTMLButtonElement>(null)
  const pendingRef = useRef(false)
  const planId = preview?.plan_id
  const previewStatus = preview?.status
  const deadline = preview?.status === 'ready' && preview.resources.length && preview.expires_at
    ? Date.parse(preview.expires_at) : NaN
  const runActive = run?.status === 'queued' || run?.status === 'running'
  const destroyBusy = pending || open && previewStatus === 'planning'
  const executionBusy = Boolean(execution?.busy)
  const busy = destroyBusy || planBusy || runActive || executionBusy
  const refreshExecution = useCallback(() => {
    setExecution((previous) => previous && {
      ...previous, enabled: false, message: 'Terraform 실행 가능 여부 다시 확인 중',
    })
    setExecutionRefresh((previous) => previous + 1)
  }, [])

  useEffect(() => {
    onBusyChange(active && busy)
    return () => onBusyChange(false)
  }, [active, busy, onBusyChange])

  useEffect(() => {
    if (!active) return
    const controller = new AbortController()
    let timer: number | undefined
    async function update() {
      try {
        const result = await read<Execution>(root + '/execution', { signal: controller.signal })
        if (!controller.signal.aborted) {
          setExecution(result)
          setStatusError(false)
        }
      } catch {
        if (!controller.signal.aborted) setStatusError(true)
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(update, 5000)
      }
    }
    void update()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [active, root, runActive, executionRefresh])

  useEffect(() => {
    const element = dialog.current
    if (open && active && element && !element.open) element.showModal()
    if ((!open || !active) && element?.open) element.close()
  }, [open, active])

  useEffect(() => {
    if (!open || !active || !planId || previewStatus !== 'planning') return
    const requestedId = planId
    const controller = new AbortController()
    let timer: number | undefined
    async function update() {
      try {
        const result = await read<Preview>(root + '/destroy-plans/' + encodeURIComponent(requestedId), { signal: controller.signal })
        if (!controller.signal.aborted) {
          if (result.plan_id !== requestedId) {
            setPreview(undefined)
            setPreviewError('요청한 삭제 계획을 확인하지 못했습니다. 다시 확인하세요.')
            return
          }
          setPreview(result)
          setPreviewError('')
          if (result.status === 'planning') timer = window.setTimeout(update, 1000)
        }
      } catch (error) {
        if (!controller.signal.aborted) {
          setPreviewError(error instanceof Error ? error.message : '삭제 계획을 조회하지 못했습니다.')
          if (canRetryTerraformPlanRead(error)) timer = window.setTimeout(update, 1000)
          else setPreview(undefined)
        }
      }
    }
    timer = window.setTimeout(update, 500)
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [open, active, planId, previewStatus, root])

  useEffect(() => {
    if (!open || !Number.isFinite(deadline)) return
    const timer = window.setTimeout(() => setExpired(true), Math.max(0, deadline - Date.now()))
    return () => window.clearTimeout(timer)
  }, [open, deadline])

  async function act(action: () => Promise<void>) {
    if (pendingRef.current) return
    pendingRef.current = true
    setPending(true)
    setPreviewError('')
    try {
      await action()
    } catch (error) {
      if (terraformPlanInvalidated(error)) setPreview(undefined)
      if (terraformExecutionBlocked(error)) refreshExecution()
      setPreviewError(error instanceof Error ? error.message : '삭제 요청을 처리하지 못했습니다.')
    } finally {
      pendingRef.current = false
      setPending(false)
    }
  }

  function prepare() {
    if (deleteDisabled || pendingRef.current) return
    setExpired(false)
    setPreview(undefined)
    setOpen(true)
    void act(async () => setPreview(await post<Preview>(root + '/destroy-plans', {})))
  }

  function confirm() {
    if (!planId || !canConfirm || deadline <= Date.now() || deleteDisabled || pendingRef.current) return
    void act(async () => {
      const destroyRun = await post<TerraformRun>(root + '/destroy-plans/' + encodeURIComponent(planId) + '/confirm', {})
      if (!destroyRun.run_id || destroyRun.stack_id !== stack.stack_id) throw new Error('선택한 스택의 삭제 실행을 확인하지 못했습니다.')
      onRun(destroyRun)
      setOpen(false)
    })
  }

  const disabled = !active || !execution?.enabled || executionBusy || runActive || serviceBusy || statusError
  const deleteDisabled = disabled || planBusy || destroyBusy || execution?.destroy_allowed !== true
  const missingDeadline = previewStatus === 'ready' && Boolean(preview?.resources.length) && !Number.isFinite(deadline)
  const canConfirm = preview?.status === 'ready' && Boolean(preview.resources.length) && !expired && !missingDeadline
  const dismissBlocked = pending || previewStatus === 'planning' && !previewError
  const planError = expired ? executionErrors.plan_expired : previewError || (previewStatus === 'failed'
    ? executionErrors[preview?.error ?? ''] ?? '삭제 계획을 조회하지 못했습니다.'
    : missingDeadline ? '삭제 계획의 만료 시각을 확인할 수 없습니다. 다시 확인하세요.' : '')
  const loadingPlan = !planError && (!previewStatus || previewStatus === 'planning')
  const canReplan = Boolean(planError && (!previewStatus || previewStatus === 'failed' || expired || missingDeadline))
  const availability: ResourceStatus | undefined = statusError ? { label: 'Terraform 실행 가능 여부 조회 실패', tone: 'bad', icon: CircleAlert }
    : !execution ? { label: 'Terraform 실행 가능 여부 조회 중', tone: 'blue' }
    : (executionBusy || serviceBusy) && !runActive && !pending ? { label: execution.message ?? '이 스택에서 다른 작업 실행 중', tone: 'muted', icon: Clock3 }
    : !execution.enabled ? { label: execution.message ?? 'Terraform 실행 비활성', tone: 'muted', icon: CircleSlash }
    : undefined

  return <div ref={actions} className="console-terraform-actions" tabIndex={-1}>
    <div className="inventory-actions">
      <TerraformPlanControl key={stack.stack_id} root={root} stack={stack} active={active}
        enabled={!disabled && !destroyBusy} variableEditing={execution?.variable_editing_enabled === true}
        onRun={onRun} onApplyPending={onApplyPending} onBusyChange={setPlanBusy} onViewConsole={onViewConsole}
        onExecutionBlocked={refreshExecution} />
      <button ref={deleteButton} type="button" className="btn btn-danger ops-button" onClick={prepare} disabled={deleteDisabled}>인프라 삭제</button>
      {availability && <ResourceMark status={availability} />}
      {!availability && execution?.destroy_message && <span className="subtle">{execution.destroy_message}</span>}
    </div>
    <span className="visually-hidden" role="status">{availability?.label}</span>
    <dialog ref={dialog} className="console-terraform-dialog" aria-labelledby="terraform-destroy-title"
      onCancel={(event) => { if (dismissBlocked) event.preventDefault(); else setOpen(false) }}
      onClose={() => {
        setOpen(false)
        if (active) (deleteButton.current?.disabled ? actions.current : deleteButton.current)?.focus()
      }}>
      <h3 id="terraform-destroy-title">인프라 삭제 확인</h3>
      <p><strong>{stack.display_name}</strong> · {stack.project} · {stack.region}</p>
      <span className="visually-hidden" role="status">{open && (loadingPlan ? '삭제 예정 리소스 조회 중'
        : previewStatus === 'ready' && (preview?.resources.length ? `삭제할 리소스 ${preview.resources.length}개` : '삭제 대상 없음'))}</span>
      <div className="console-destroy-preview" aria-busy={loadingPlan}>
        {loadingPlan && <div className="console-destroy-loader" aria-hidden="true">
          <LoaderCircle size={32} strokeWidth={2.5} absoluteStrokeWidth />
        </div>}
        {preview?.status === 'ready' && <div className="console-destroy-result">
          {preview.resources.length ? <>
            <p className="console-destroy-state"><ClipboardList size={16} aria-hidden="true" />삭제할 리소스 {preview.resources.length}개</p>
            <ul tabIndex={0} aria-label="삭제 예정 리소스">{preview.resources.map((address) => <li key={address}><code>{address}</code></li>)}</ul>
            {preview.expires_at && <p className="console-destroy-state"><Clock3 size={16} aria-hidden="true" />
              <span>계획 만료 <time dateTime={preview.expires_at}>{formatTime(Date.parse(preview.expires_at))} KST</time></span></p>}
          </> : <p className="console-destroy-state"><ListX size={16} aria-hidden="true" />삭제 대상 없음</p>}
        </div>}
        {planError && <p className="console-destroy-state is-error" role="alert"><CircleAlert size={16} aria-hidden="true" />{planError}</p>}
      </div>
      <div className="inventory-actions">
        <button type="button" className="btn btn-outline ops-button" autoFocus disabled={dismissBlocked} onClick={() => setOpen(false)}>닫기</button>
        {canReplan && <button type="button" className="btn btn-outline ops-button"
          disabled={deleteDisabled} onClick={prepare}>삭제 계획 다시 확인</button>}
        {previewStatus === 'ready' && preview?.resources.length === 0 && <button type="button" className="btn btn-text ops-button"
          onClick={() => { setOpen(false); onViewConsole() }}>실행 콘솔 보기</button>}
        {canConfirm && <button type="button" className="btn btn-danger ops-button" disabled={deleteDisabled} onClick={confirm}>삭제 실행</button>}
      </div>
    </dialog>
  </div>
}
