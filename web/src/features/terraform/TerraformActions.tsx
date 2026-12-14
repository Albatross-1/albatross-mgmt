import { usePageVisible } from '../../observations/visibility'
import { ConfirmDialog } from '../../components/Dialog'
import { useCallback, useEffect, useId, useRef, useState } from 'react'
import type { ManagedStack } from '../stacks/stackScope'
import { OperationFeedback } from '../../components/OperationFeedback'
import { operationGuidance } from '../../operationGuidance'
import type { OperationGuidance } from '../../operationGuidance'
import { postTerraform as post, readTerraform as read, TerraformRequestError } from './terraformActionApi'
import { TerraformPlanControl } from './TerraformPlanControl'
import type { TerraformRun } from './terraformProgressState'
import { terraformRunActive } from './terraformProgressState'
import type { TerraformAction } from '../../shared/operationJobNotices'

type Execution = {
  enabled: boolean; busy: boolean; variable_editing_enabled?: boolean; message?: string; code?: string | null
  destroy_allowed?: boolean; destroy_message?: string; destroy_code?: string | null; preserves_database_backup?: boolean
}

export const executionErrors: Record<string, string> = {
  apply_destructive: '구성 계획에 삭제 또는 교체가 포함되어 중단했습니다.',
  state_changed: '등록된 Terraform 상태가 변경되었습니다. 현재 상태를 확인하세요.',
  configuration_changed: '등록한 Terraform 구성과 파일이 일치하지 않습니다.',
  aws_credentials: '실행기의 AWS 자격 증명을 확인하세요.',
  stale_plan: '계획을 세운 뒤 설정이나 상태가 바뀌었습니다. 새 계획을 확인하세요.',
  plan_expired: '계획이 만료되었습니다. 새 계획을 확인하세요.',
  plan_unsupported: 'Terraform 계획을 검증할 수 없습니다.',
  plan_failed: 'Terraform 계획을 만들지 못했습니다.',
  telegram_changed: '계획 확인 후 Telegram 설정이 바뀌었습니다. 계획을 다시 확인하세요.',
  telegram_invalid: '관리 VM의 deploy/.env에서 Telegram 봇 토큰과 채팅 ID를 확인한 뒤 update를 실행하세요.',
  telegram_sync_failed: 'Telegram 설정을 저장하지 못해 인프라 적용을 시작하지 않았습니다. SSM 읽기·쓰기 권한과 SecureString 형식을 확인하고 다시 시도하세요.',
  apply_failed: 'Terraform 구성을 완료하지 못했습니다. 실행 기록과 현재 상태를 확인하세요.',
  destroy_failed: 'Terraform 삭제를 완료하지 못했습니다. 실행 기록과 현재 상태를 확인하세요.',
  configuration_init_failed: 'Terraform 공급자나 모듈을 준비하지 못했습니다. 관리 VM의 레지스트리 연결과 Terraform 잠금 파일을 확인하세요.',
  backup_bucket_not_empty: '백업 또는 버전이 들어 있는 S3 버킷의 삭제가 AWS에서 거부됐습니다.',
  backup_retention_failed: 'DB 백업 S3를 삭제 대상에서 분리하지 못했습니다. 실행 기록을 확인하세요.',
  destroy_incomplete: 'Terraform 실행 뒤 관리 리소스가 남아 있습니다. 실행 기록을 확인하세요.',
  service_busy: '서비스 가동 또는 중지가 진행 중입니다.',
  service_stop_required: '서비스를 중지하고 확인한 뒤 인프라를 삭제하세요.',
  service_state_unavailable: '서비스 중지 상태를 확인한 뒤 인프라를 삭제할 수 있습니다.',
  execution_interrupted: '실행기가 중단되었습니다. 현재 상태를 확인한 뒤 다시 시도하세요.',
  runner_error: 'Terraform 실행기 설정을 확인하세요.',
}

export function TerraformActions({ stack, refresh, active, prerequisite, run, serviceBusy, onRun, onApplyPending, onPlanningChange, onBusyChange, onViewConsole }: {
  stack?: ManagedStack; refresh: number; active: boolean; prerequisite?: OperationGuidance; run?: TerraformRun; onRun: (run: TerraformRun, action: TerraformAction) => void
  onApplyPending: (pending: boolean) => void; onPlanningChange: (pending: boolean) => void
  serviceBusy: boolean; onBusyChange: (busy: boolean) => void; onViewConsole: () => void
}) {
  const root = stack && '/api/stacks/' + encodeURIComponent(stack.stack_id) + '/terraform'
  const enabledScope = active && !prerequisite && Boolean(root)
  const destroyDialog = useRef<HTMLDialogElement>(null)
  const destroyDialogId = useId()
  const destroyRequest = useRef<AbortController | null>(null)
  const visible = usePageVisible()
  const pending = useRef<{ action: 'apply' | 'destroy'; open: () => void } | undefined>(undefined)
  const planOpen = useRef(false)
  const [execution, setExecution] = useState<Execution>()
  const [executionRefresh, setExecutionRefresh] = useState(0)
  const [statusError, setStatusError] = useState<OperationGuidance>()
  const [destroying, setDestroying] = useState(false)
  const [selectedFeedback, setSelectedFeedback] = useState<'apply' | 'destroy'>()
  const [destroyError, setDestroyError] = useState<OperationGuidance>()
  const [planBusy, setPlanBusy] = useState(false)
  const runActive = terraformRunActive(run)
  const executionBusy = Boolean(execution?.busy)
  const busy = destroying || planBusy || runActive || executionBusy
  const refreshExecution = useCallback(() => {
    setExecution(undefined)
    setStatusError(undefined)
    setExecutionRefresh((previous) => previous + 1)
  }, [])

  useEffect(() => {
    onBusyChange(active && busy)
    return () => onBusyChange(false)
  }, [active, busy, onBusyChange])

  useEffect(() => () => destroyRequest.current?.abort(), [])
  useEffect(() => {
    if (!enabledScope) destroyDialog.current?.close()
  }, [enabledScope])

  useEffect(() => {
    if (!enabledScope || !root || !visible) {
      pending.current = undefined
      setExecution(undefined)
      setStatusError(undefined)
      return
    }
    const endpoint = root + '/execution'
    const controller = new AbortController()
    let timer: number | undefined
    async function update() {
      let locked = false
      try {
        const result = await read<Execution>(endpoint, { signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]) })
        if (!controller.signal.aborted) {
          locked = result.busy
          setExecution(result)
          setStatusError(undefined)
        }
      } catch (error) {
        if (controller.signal.aborted) return
        setExecution(undefined)
        setStatusError(error instanceof TerraformRequestError
          ? operationGuidance(error.code, error.message, error.status) : operationGuidance())
      } finally {
        // Recheck locks during review, not on a passive overview.
        if (!controller.signal.aborted && (locked || pending.current || destroyDialog.current?.open || planOpen.current)) {
          timer = window.setTimeout(() => {
            if (locked || destroyDialog.current?.open || planOpen.current) void update()
          }, 5_000)
        }
      }
    }
    void update()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [enabledScope, visible, root, runActive, executionRefresh, refresh, serviceBusy])

  const commonBlock = prerequisite ?? (!stack ? operationGuidance('stack_unselected')
    : !active ? operationGuidance('loading')
    : destroying || destroyRequest.current ? operationGuidance('submitting')
    : serviceBusy ? operationGuidance('service_busy')
    : runActive ? operationGuidance('terraform_running')
    : executionBusy ? operationGuidance(execution?.code ?? 'state_busy', execution?.message)
    : statusError ?? (!execution ? operationGuidance('loading')
      : execution.enabled !== true ? operationGuidance(execution.code, execution.message, undefined, operationGuidance('runner_disabled'))
      : undefined))
  const applyBlock = commonBlock ?? (planBusy ? operationGuidance('plan_running') : undefined)
  const deleteBlock = applyBlock ?? (execution?.destroy_allowed !== true
    ? operationGuidance(execution?.destroy_code, execution?.destroy_message, undefined, operationGuidance('deletion_unavailable')) : undefined)

  function review(action: 'apply' | 'destroy', open: () => void) {
    if (pending.current) return
    setDestroyError(undefined)
    setSelectedFeedback(action)
    if (!enabledScope || !visible || destroying || serviceBusy || runActive || planBusy) return
    pending.current = { action, open }
    refreshExecution()
  }

  useEffect(() => {
    const check = pending.current
    if (!check || (!execution && !statusError)) return
    pending.current = undefined
    if (!enabledScope || !visible || statusError || (check.action === 'apply' ? applyBlock : deleteBlock)) return
    setSelectedFeedback(undefined)
    check.open()
  }, [enabledScope, visible, execution, statusError, applyBlock, deleteBlock])

  async function destroy() {
    if (!stack || !root || !destroyDialog.current?.open || deleteBlock || destroyRequest.current) return
    const controller = new AbortController()
    destroyRequest.current = controller
    destroyDialog.current.close()
    setDestroying(true)
    setDestroyError(undefined)
    try {
      const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)])
      const destroyRun = await post<TerraformRun>(root + '/destroy', undefined, signal)
      if (controller.signal.aborted) return
      if (!destroyRun.run_id || destroyRun.stack_id !== stack.stack_id) throw new Error('선택한 스택의 삭제 실행을 확인하지 못했습니다.')
      onRun(destroyRun, 'destroy')
      onViewConsole()
    } catch (error) {
      if (controller.signal.aborted) return
      setSelectedFeedback('destroy')
      if (error instanceof TerraformRequestError) {
        setDestroyError(operationGuidance(error.code, error.message, error.status))
        if (error.status === 409) refreshExecution()
      } else {
        setDestroyError({
          reason: '삭제 요청의 결과를 확인하지 못했습니다.',
          next: '인프라 콘솔 로그와 실행 기록을 확인한 뒤 다시 시도하세요.',
        })
        refreshExecution()
      }
    } finally {
      if (destroyRequest.current === controller) {
        destroyRequest.current = null
        if (!controller.signal.aborted) setDestroying(false)
      }
    }
  }

  return <div className="console-terraform-actions">
    <div className="console-terraform-action-buttons">
      {stack && root ? <TerraformPlanControl key={stack.stack_id} root={root} stack={stack} active={enabledScope}
        block={commonBlock} variableEditing={execution?.variable_editing_enabled === true}
        onRun={(applied) => onRun(applied, 'apply')} onApplyPending={onApplyPending} onPlanningChange={onPlanningChange} onBusyChange={setPlanBusy} onViewConsole={onViewConsole}
        onExecutionBlocked={refreshExecution} onTrigger={(open) => review('apply', open)}
        onReviewChange={(open) => { planOpen.current = open }} />
        : <button type="button" className="btn btn-solid ops-button" onClick={() => setSelectedFeedback('apply')}>인프라 구성</button>}
      <button type="button" className="btn btn-danger ops-button" aria-haspopup="dialog"
        onClick={() => review('destroy', () => destroyDialog.current?.showModal())} aria-busy={destroying}>인프라 삭제</button>
    </div>
    <OperationFeedback action={selectedFeedback === 'apply' ? '인프라 구성' : selectedFeedback === 'destroy' ? '인프라 삭제' : undefined}
      guidance={selectedFeedback === 'apply' ? applyBlock : destroyError ?? deleteBlock} />
    {stack && <ConfirmDialog dialog={destroyDialog} className="console-terraform-dialog" danger
      titleId={destroyDialogId} title="인프라를 삭제할까요?" descriptionId={destroyDialogId + '-description'}
      confirmLabel="삭제 실행" disabled={Boolean(deleteBlock)} onConfirm={() => void destroy()}>
      <div id={destroyDialogId + '-description'}>
        <p><strong>{stack.display_name}</strong> · {stack.project} · {stack.region}
          {stack.vpc_id && <> · {stack.vpc_id}</>}
        </p>
        <p>선택한 스택에서 Terraform이 관리하는 AWS 리소스를 삭제합니다.</p>
        {execution?.preserves_database_backup === true && <p>등록된 DB 백업 S3와 저장된 객체 버전은 보존합니다.</p>}
      </div>
      <OperationFeedback action="인프라 삭제" guidance={deleteBlock} />
    </ConfirmDialog>}
  </div>
}
