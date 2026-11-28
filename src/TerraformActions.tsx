import { CircleAlert, CircleSlash, ClipboardList, Clock3, ListX, LoaderCircle } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { ResourceMark } from './ArchitectureMap'
import type { ResourceStatus } from './ArchitectureMap'
import { formatTime } from './time'
import type { ManagedStack } from './stackScope'
import type { TerraformRun } from './terraformProgressState'

type Execution = { enabled: boolean; busy: boolean; message?: string }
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
  stale_plan: '삭제 계획이 바뀌었습니다. 삭제 계획을 다시 조회하세요.',
  plan_expired: '삭제 계획이 만료되었습니다. 삭제 계획을 다시 조회하세요.',
  plan_unsupported: 'Terraform 계획을 검증할 수 없습니다.',
  plan_failed: 'Terraform 계획을 만들지 못했습니다.',
  apply_failed: 'Terraform 구성을 완료하지 못했습니다. 실행 기록과 현재 상태를 확인하세요.',
  destroy_failed: 'Terraform 삭제를 완료하지 못했습니다. 실행 기록과 현재 상태를 확인하세요.',
  execution_interrupted: '실행기가 중단되었습니다. 현재 상태를 확인한 뒤 다시 시도하세요.',
  runner_error: 'Terraform 실행기 설정을 확인하세요.',
}

async function read<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { cache: 'no-store', ...init })
  const payload = await response.json()
  if (!response.ok) throw new Error(payload?.detail?.message ?? 'Terraform 요청을 처리하지 못했습니다.')
  return payload as T
}

function post<T>(path: string, input: object) {
  return read<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Albatross-Terraform': '1' },
    body: JSON.stringify(input),
  })
}

export function TerraformActions({ stack, active, run, onRun, onApplyPending }: {
  stack: ManagedStack; active: boolean; run?: TerraformRun; onRun: (run: TerraformRun) => void
  onApplyPending: (pending: boolean) => void
}) {
  const root = '/api/stacks/' + encodeURIComponent(stack.stack_id) + '/terraform'
  const [execution, setExecution] = useState<Execution>()
  const [statusError, setStatusError] = useState(false)
  const [actionError, setActionError] = useState('')
  const [pending, setPending] = useState(false)
  const [open, setOpen] = useState(false)
  const [preview, setPreview] = useState<Preview>()
  const [previewError, setPreviewError] = useState('')
  const [expired, setExpired] = useState(false)
  const dialog = useRef<HTMLDialogElement>(null)
  const actions = useRef<HTMLDivElement>(null)
  const deleteButton = useRef<HTMLButtonElement>(null)
  const pendingRef = useRef(false)
  const applyRequest = useRef<string | undefined>(undefined)
  const planId = preview?.plan_id
  const previewStatus = preview?.status
  const runActive = run?.status === 'queued' || run?.status === 'running'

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
  }, [active, root, runActive, open])

  useEffect(() => {
    const element = dialog.current
    if (open && active && element && !element.open) element.showModal()
    if ((!open || !active) && element?.open) element.close()
  }, [open, active])

  useEffect(() => {
    if (!open || !active || !planId || previewStatus !== 'planning') return
    const controller = new AbortController()
    let timer: number | undefined
    async function update() {
      try {
        const result = await read<Preview>(root + '/destroy-plans/' + planId, { signal: controller.signal })
        if (!controller.signal.aborted) {
          setPreview(result)
          setPreviewError('')
          if (result.status === 'planning') timer = window.setTimeout(update, 1000)
        }
      } catch (error) {
        if (!controller.signal.aborted) setPreviewError((error as Error).message)
      }
    }
    timer = window.setTimeout(update, 500)
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [open, active, planId, previewStatus, root])

  useEffect(() => {
    if (!open || !preview?.expires_at) return
    const timer = window.setTimeout(() => setExpired(true), Math.max(0, Date.parse(preview.expires_at) - Date.now()))
    return () => window.clearTimeout(timer)
  }, [open, preview?.expires_at])

  async function act(action: () => Promise<void>, showError: (message: string) => void) {
    if (pendingRef.current) return
    pendingRef.current = true
    setPending(true)
    showError('')
    try {
      await action()
    } catch (error) {
      showError((error as Error).message)
    } finally {
      pendingRef.current = false
      setPending(false)
    }
  }

  function apply() {
    void act(async () => {
      onApplyPending(true)
      try {
        applyRequest.current ??= crypto.randomUUID()
        const result = await post<TerraformRun>(root + '/apply', { request_id: applyRequest.current })
        applyRequest.current = undefined
        onRun(result)
      } finally {
        onApplyPending(false)
      }
    }, setActionError)
  }

  function prepare() {
    setActionError('')
    setExpired(false)
    setPreview(undefined)
    setOpen(true)
    void act(async () => setPreview(await post<Preview>(root + '/destroy-plans', {})), setPreviewError)
  }

  function confirm() {
    if (!planId || expired || preview?.status !== 'ready' || !preview.resources.length) return
    void act(async () => {
      onRun(await post<TerraformRun>(root + '/destroy-plans/' + planId + '/confirm', {}))
      setOpen(false)
    }, setPreviewError)
  }

  const disabled = !execution?.enabled || execution.busy || runActive || pending || statusError
  const canConfirm = preview?.status === 'ready' && Boolean(preview.resources.length) && !expired
  const confirming = pending && previewStatus === 'ready'
  const planError = expired ? executionErrors.plan_expired : previewError || (previewStatus === 'failed'
    ? executionErrors[preview?.error ?? ''] ?? '삭제 계획을 조회하지 못했습니다.' : '')
  const loadingPlan = !planError && (!previewStatus || previewStatus === 'planning')
  const availability: ResourceStatus | undefined = statusError ? { label: 'Terraform 실행 가능 여부 조회 실패', tone: 'bad', icon: CircleAlert }
    : !execution ? { label: 'Terraform 실행 가능 여부 조회 중', tone: 'blue' }
    : execution.busy && !runActive && !pending ? { label: execution.message ?? '다른 Terraform 작업 실행 중', tone: 'muted', icon: Clock3 }
    : !execution.enabled ? { label: execution.message ?? 'Terraform 실행 비활성', tone: 'muted', icon: CircleSlash } : undefined

  return <div ref={actions} className="console-terraform-actions" tabIndex={-1}>
    <div className="inventory-actions">
      <button type="button" className="btn btn-solid ops-button" onClick={apply} disabled={disabled}>인프라 구성</button>
      <button ref={deleteButton} type="button" className="btn btn-danger ops-button" onClick={prepare} disabled={disabled}>인프라 삭제</button>
      {availability && <ResourceMark status={availability} />}
    </div>
    <span className="visually-hidden" role="status">{availability?.label}</span>
    {actionError && <p role="alert">{actionError}</p>}
    <dialog ref={dialog} className="console-terraform-dialog" aria-labelledby="terraform-destroy-title"
      onCancel={(event) => { if (confirming) event.preventDefault(); else setOpen(false) }}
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
        <button type="button" className="btn btn-outline ops-button" autoFocus disabled={confirming} onClick={() => setOpen(false)}>닫기</button>
        {canConfirm && <button type="button" className="btn btn-danger ops-button" disabled={pending} onClick={confirm}>삭제 실행</button>}
      </div>
    </dialog>
  </div>
}
