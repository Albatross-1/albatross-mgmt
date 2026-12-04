import { CircleAlert, CircleSlash, Clock3 } from 'lucide-react'
import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { ResourceMark } from './visuals'
import type { ResourceStatus } from './visuals'
import type { ManagedStack } from './stackScope'
import { postTerraform as post, readTerraform as read, TerraformRequestError } from './terraformActionApi'
import { TerraformPlanControl } from './TerraformPlanControl'
import type { TerraformRun } from './terraformProgressState'
import { terraformRunActive } from './terraformProgressState'

type Execution = {
  enabled: boolean; busy: boolean; variable_editing_enabled?: boolean; message?: string
  destroy_allowed?: boolean; destroy_message?: string; preserves_database_backup?: boolean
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
  apply_failed: 'Terraform 구성을 완료하지 못했습니다. 실행 기록과 현재 상태를 확인하세요.',
  destroy_failed: 'Terraform 삭제를 완료하지 못했습니다. 실행 기록과 현재 상태를 확인하세요.',
  backup_bucket_not_empty: '백업 또는 버전이 들어 있는 S3 버킷의 삭제가 AWS에서 거부됐습니다.',
  backup_retention_failed: 'DB 백업 S3를 삭제 대상에서 분리하지 못했습니다. 실행 기록을 확인하세요.',
  destroy_incomplete: 'Terraform 실행 뒤 관리 리소스가 남아 있습니다. 실행 기록을 확인하세요.',
  service_busy: '서비스 가동 또는 중지가 진행 중입니다.',
  service_stop_required: '서비스를 중지하고 확인한 뒤 인프라를 삭제하세요.',
  service_state_unavailable: '서비스 중지 상태를 확인한 뒤 인프라를 삭제할 수 있습니다.',
  execution_interrupted: '실행기가 중단되었습니다. 현재 상태를 확인한 뒤 다시 시도하세요.',
  runner_error: 'Terraform 실행기 설정을 확인하세요.',
}

export function TerraformActions({ stack, active, run, serviceBusy, onRun, onApplyPending, onPlanningChange, onBusyChange, onViewConsole }: {
  stack: ManagedStack; active: boolean; run?: TerraformRun; onRun: (run: TerraformRun) => void
  onApplyPending: (pending: boolean) => void; onPlanningChange: (pending: boolean) => void
  serviceBusy: boolean; onBusyChange: (busy: boolean) => void; onViewConsole: () => void
}) {
  const root = '/api/stacks/' + encodeURIComponent(stack.stack_id) + '/terraform'
  const destroyDialog = useRef<HTMLDialogElement>(null)
  const destroyDialogId = useId()
  const destroyRequest = useRef<AbortController | null>(null)
  const [execution, setExecution] = useState<Execution>()
  const [executionRefresh, setExecutionRefresh] = useState(0)
  const [statusError, setStatusError] = useState(false)
  const [destroying, setDestroying] = useState(false)
  const [destroyError, setDestroyError] = useState('')
  const [planBusy, setPlanBusy] = useState(false)
  const runActive = terraformRunActive(run)
  const executionBusy = Boolean(execution?.busy)
  const busy = destroying || planBusy || runActive || executionBusy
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

  useEffect(() => () => destroyRequest.current?.abort(), [])
  useEffect(() => {
    if (!active) destroyDialog.current?.close()
  }, [active])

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

  const disabled = !active || !execution?.enabled || executionBusy || runActive || serviceBusy || statusError
  const deleteDisabled = disabled || planBusy || destroying || execution?.destroy_allowed !== true

  async function destroy() {
    if (!destroyDialog.current?.open || deleteDisabled || destroyRequest.current) return
    const controller = new AbortController()
    destroyRequest.current = controller
    destroyDialog.current.close()
    setDestroying(true)
    setDestroyError('')
    try {
      const destroyRun = await post<TerraformRun>(root + '/destroy', undefined, controller.signal)
      if (controller.signal.aborted) return
      if (!destroyRun.run_id || destroyRun.stack_id !== stack.stack_id) throw new Error('선택한 스택의 삭제 실행을 확인하지 못했습니다.')
      onRun(destroyRun)
      onViewConsole()
    } catch (error) {
      if (controller.signal.aborted) return
      if (error instanceof TerraformRequestError) {
        setDestroyError(error.message)
        if (error.status === 409) refreshExecution()
      } else setDestroyError('삭제 요청 결과를 확인하지 못했습니다. 실행 기록을 확인하세요.')
    } finally {
      if (destroyRequest.current === controller) {
        destroyRequest.current = null
        if (!controller.signal.aborted) setDestroying(false)
      }
    }
  }

  const availability: ResourceStatus | undefined = statusError ? { label: 'Terraform 실행 가능 여부 조회 실패', tone: 'bad', icon: CircleAlert }
    : !execution ? { label: 'Terraform 실행 가능 여부 조회 중', tone: 'blue' }
    : (executionBusy || serviceBusy) && !runActive && !destroying ? { label: execution.message ?? '이 스택에서 다른 작업 실행 중', tone: 'muted', icon: Clock3 }
    : !execution.enabled ? { label: execution.message ?? 'Terraform 실행 비활성', tone: 'muted', icon: CircleSlash }
    : undefined

  return <div className="console-terraform-actions">
    <div className="inventory-actions">
      <TerraformPlanControl key={stack.stack_id} root={root} stack={stack} active={active}
        enabled={!disabled && !destroying} variableEditing={execution?.variable_editing_enabled === true}
        onRun={onRun} onApplyPending={onApplyPending} onPlanningChange={onPlanningChange} onBusyChange={setPlanBusy} onViewConsole={onViewConsole}
        onExecutionBlocked={refreshExecution} />
      <button type="button" className="btn btn-danger ops-button" aria-haspopup="dialog"
        onClick={() => destroyDialog.current?.showModal()}
        aria-busy={destroying} disabled={deleteDisabled}>{destroying ? '삭제 요청 중' : '인프라 삭제'}</button>
      {availability && <ResourceMark status={availability} />}
      {!availability && execution?.destroy_message && <span className="subtle">{execution.destroy_message}</span>}
    </div>
    <span className="visually-hidden" role="status">{availability?.label}</span>
    {destroyError && <p className="console-destroy-state is-error" role="alert">{destroyError}</p>}
    <dialog ref={destroyDialog} className="console-terraform-dialog" role="alertdialog"
      aria-labelledby={destroyDialogId} aria-describedby={destroyDialogId + '-description'}>
      <h3 id={destroyDialogId}>인프라를 삭제할까요?</h3>
      <div id={destroyDialogId + '-description'}>
        <p><strong>{stack.display_name}</strong> · {stack.project} · {stack.region}
          {stack.vpc_id && <> · {stack.vpc_id}</>}
        </p>
        <p>선택한 스택에서 Terraform이 관리하는 AWS 리소스를 삭제합니다.</p>
        {execution?.preserves_database_backup === true && <p>등록된 DB 백업 S3와 저장된 객체 버전은 보존합니다.</p>}
      </div>
      <div className="inventory-actions">
        <button type="button" className="btn btn-outline ops-button" onClick={() => destroyDialog.current?.close()}>취소</button>
        <button type="button" className="btn btn-danger ops-button" disabled={deleteDisabled}
          onClick={() => void destroy()}>삭제 실행</button>
      </div>
    </dialog>
  </div>
}
