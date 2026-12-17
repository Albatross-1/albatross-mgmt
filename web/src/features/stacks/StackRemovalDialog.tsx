import { AlertTriangle, X } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import { Dialog } from '../../components/Dialog'
import { previewRemoval, planRemoval, removeStack } from './stackRegistryApi'
import type { RemovalPreview, RemovalPlan } from './stackRegistryApi'
import type { ManagedStack } from './stackScope'
import './stackRemoval.css'

export function StackRemovalDialog({ stack, onClose, onDeleted }: {
  stack: ManagedStack
  onClose: () => void
  onDeleted: () => void
}) {
  const title = useId()
  const dialog = useRef<HTMLDialogElement>(null)
  const inFlight = useRef(false)
  const [preview, setPreview] = useState<RemovalPreview>()
  const [plan, setPlan] = useState<RemovalPlan>()
  const [error, setError] = useState('')
  const [typed, setTyped] = useState('')
  const [accepted, setAccepted] = useState(false)
  const [saving, setSaving] = useState(false)
  const [attempt, retry] = useState(0)
  const id = stack.stack_id

  useEffect(() => {
    if (dialog.current && !dialog.current.open) dialog.current.showModal()
    const request = new AbortController()
    previewRemoval(id, request.signal).then(value => {
      if (!request.signal.aborted) setPreview(value)
    }).catch(reason => {
      if (!request.signal.aborted) setError(reason.message)
    })
    return () => request.abort()
  }, [id, attempt])

  function close() {
    if (inFlight.current) return
    dialog.current?.close()
    onClose()
  }

  // 1회 승인한 미리보기만 전송한다. 실패한 요청은 자동 재전송하지 않는다.
  const needPlan = Boolean(preview?.backup && !preview.backup.removed && !plan)
  async function review() {
    if (!preview || !needPlan || inFlight.current) return
    inFlight.current = true
    setSaving(true)
    try {
      setPlan(await planRemoval(preview, new AbortController().signal))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '삭제 계획을 확인하세요.')
      setPreview(undefined)
    } finally {
      inFlight.current = false
      setSaving(false)
    }
  }
  const ready = !needPlan && preview && typed === id && accepted && !saving && !error
  async function confirm() {
    if (!ready || !preview || inFlight.current) return
    inFlight.current = true
    setSaving(true)
    try {
      await removeStack(preview, typed, accepted, new AbortController().signal, plan)
      dialog.current?.close()
      onDeleted()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '삭제 결과를 확인하세요.')
      setPreview(undefined)
      setPlan(undefined)
      setTyped('')
      setAccepted(false)
      inFlight.current = false
      setSaving(false)
    }
  }

  const backup = preview?.backup
  return <Dialog ref={dialog} className="console-source-dialog console-stack-dialog stack-removal"
    role="alertdialog" aria-labelledby={title} dismissBlocked={saving}
    onCancel={event => { event.preventDefault(); close() }}>
    <header className="console-source-header">
      <div><h2 id={title}>스택 삭제</h2><p>{preview?.display_name ?? stack.display_name} · {stack.region}</p></div>
      <button type="button" className="console-close" aria-label="닫기" disabled={saving} onClick={close}>
        <X size={19} aria-hidden="true" />
      </button>
    </header>
    <div className="console-source-body stack-removal-body">
      <div>스택 ID <code>{id}</code></div>
      {error ? <p role="alert">{error}</p> : !preview
        ? <p role="status">인프라 삭제 기록과 전용 백업을 확인하고 있습니다.</p>
        : <>
          <p>{preview.status === 'unused' ? '사용 전 스택입니다.' : '인프라 삭제를 확인했습니다.'}
            {' '}스택 등록과 전용 Terraform 상태, 저장된 계획을 삭제합니다.
            원본 폴더와 실행 이력은 남습니다.</p>
          {backup && <div className="stack-removal-backup">
            <strong>전용 S3 버킷</strong>
            <code>{backup.bucket}</code>
            <span>{backup.removed ? '버킷 삭제 확인 완료' :
              '객체 버전 ' + backup.versions + '개 · 삭제 마커 ' + backup.markers + '개'}</span>
          </div>}
          <div className="stack-removal-warning">
            <AlertTriangle size={18} aria-hidden="true" />
            <strong>{backup && !backup.removed
              ? '모든 백업 버전과 버킷도 영구 삭제합니다. 삭제 후 DB를 복원할 수 없습니다.'
              : '스택을 삭제하면 되돌릴 수 없습니다.'}</strong>
          </div>
          {needPlan ? <p role="status">{saving
            ? 'Terraform에서 백업 상태와 삭제 계획을 확인하고 있습니다.'
            : '기존 버킷은 별도 Terraform 상태로 가져옵니다. 이 단계에서는 삭제하지 않습니다.'}</p>
            : <>
          {plan && <div className="stack-removal-backup">
            <strong>{plan.imported ? '기존 S3 가져오기 완료' : '별도 상태 확인 완료'} · Terraform 삭제 계획</strong>
            <p>버킷 1개와 관련 설정 {plan.actions.length - 1}개 · 10분간 유효</p>
            <details><summary>삭제할 Terraform 리소스 {plan.actions.length}개</summary>
              {plan.actions.map(action => <div key={action}><code>{action}</code></div>)}
            </details>
          </div>}
          <label>확인을 위해 스택 ID를 입력하세요.
            <input autoComplete="off" spellCheck={false} disabled={saving}
              value={typed} onChange={event => setTyped(event.target.value)} />
          </label>
          <label className="stack-removal-ack">
            <input type="checkbox" checked={accepted} disabled={saving}
              onChange={event => setAccepted(event.target.checked)} />
            {backup && !backup.removed ? '스택과 S3 백업 전체를 영구 삭제합니다.' : '이 스택을 영구 삭제합니다.'}
          </label>
          </>}
        </>}
      <footer className="inventory-actions console-stack-dialog-actions">
        <button className="btn btn-outline ops-button" type="button" onClick={close} disabled={saving}>취소</button>
        {error
          ? <button type="button" className="btn btn-outline ops-button"
              onClick={() => { setError(''); retry(value => value + 1) }}>다시 확인</button>
          : needPlan ? <button type="button" className="btn btn-primary ops-button" disabled={saving}
              onClick={() => void review()}>{saving ? '계획 확인 중…' : '백업 연결 및 삭제 계획 확인'}</button>
          : <button type="button" className="btn ops-button stack-removal-confirm" disabled={!ready}
              onClick={() => void confirm()}>{saving ? '삭제 중…' : '영구 삭제'}</button>}
      </footer>
    </div>
  </Dialog>
}
