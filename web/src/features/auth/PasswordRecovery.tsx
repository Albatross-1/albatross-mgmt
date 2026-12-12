import { Dialog } from '../../components/Dialog'
import { X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { AuthError, passwordRecoveryEnabled, resetPassword } from './authApi'

function requestError(error: unknown) {
  if (error instanceof AuthError) {
    if (error.status === 403 || error.status === 404) return '이 주소에서는 초기화할 수 없습니다. 개인 VM의 로컬 접속 주소를 확인하세요.'
    if (error.status === 422) return '비밀번호는 12~128자로 입력하세요.'
    if (error.status === 429) return '요청이 너무 많습니다. 잠시 기다린 뒤 다시 시도하세요.'
  }
  return '비밀번호를 바꾸지 못했습니다. 잠시 뒤 다시 시도하세요.'
}

export function PasswordRecovery({ onReset }: { onReset: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const form = useRef<HTMLFormElement>(null)
  const password = useRef<HTMLInputElement>(null)
  const confirmation = useRef<HTMLInputElement>(null)
  const completed = useRef(false)
  const [enabled, setEnabled] = useState(false)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<{ field?: 'password' | 'confirmation'; message: string }>()

  useEffect(() => {
    const controller = new AbortController()
    void passwordRecoveryEnabled(controller.signal).then((value) => {
      if (!controller.signal.aborted) setEnabled(value)
    }).catch(() => {
      // Recovery stays hidden when this installation has no local recovery route.
    })
    return () => controller.abort()
  }, [])

  function close() {
    form.current?.reset()
    setError(undefined)
    if (completed.current) {
      completed.current = false
      onReset()
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending || !password.current || !confirmation.current) return
    const value = password.current.value
    const length = [...value].length
    if (length < 12 || length > 128) {
      setError({ field: 'password', message: '비밀번호는 12~128자로 입력하세요.' })
      password.current.focus()
      return
    }
    if (value !== confirmation.current.value) {
      setError({ field: 'confirmation', message: '새 비밀번호와 확인 값이 일치하지 않습니다.' })
      confirmation.current.focus()
      return
    }

    setPending(true)
    setError(undefined)
    try {
      await resetPassword(value)
      completed.current = true
      dialog.current?.close()
    } catch (failure) {
      setError({ message: requestError(failure) })
    } finally {
      setPending(false)
    }
  }

  if (!enabled) return null

  return <div lang="ko">
    <button type="button" className="btn btn-text ops-button password-recovery-trigger" aria-haspopup="dialog"
      onClick={() => {
        dialog.current?.showModal()
        password.current?.focus()
      }}>비밀번호 초기화</button>
    <Dialog className="account-dialog" ref={dialog} aria-labelledby="reset-title" onClose={close}
      dismissBlocked={pending}>
      <header className="account-heading">
        <div>
          <h2 id="reset-title">비밀번호 초기화</h2>
          <p>새 비밀번호를 설정하면 이 관리 계정으로 로그인한 세션이 모두 종료됩니다.</p>
        </div>
        <button type="button" className="account-close" aria-label="비밀번호 초기화 닫기" disabled={pending}
          onClick={() => dialog.current?.close()}><X size={20} aria-hidden="true" /></button>
      </header>
      <form ref={form} onSubmit={submit} noValidate aria-busy={pending}>
        <label htmlFor="reset-password">새 비밀번호</label>
        <input ref={password} id="reset-password" name="new_password" type="password" autoComplete="new-password" required
          readOnly={pending} aria-invalid={error?.field === 'password'}
          aria-describedby={error?.field === 'password' ? 'reset-error' : 'reset-length'}
          onChange={() => setError(undefined)} />
        <p className="account-password-length" id="reset-length">12~128자로 입력하세요.</p>
        <label htmlFor="reset-confirmation">새 비밀번호 확인</label>
        <input ref={confirmation} id="reset-confirmation" name="confirmation" type="password" autoComplete="new-password" required
          readOnly={pending} aria-invalid={error?.field === 'confirmation'}
          aria-describedby={error?.field === 'confirmation' ? 'reset-error' : undefined}
          onChange={() => setError(undefined)} />
        {error && <p id="reset-error" className="account-error" role="alert">{error.message}</p>}
        <button type="submit" className="btn btn-solid ops-button account-save" disabled={pending}>
          {pending ? '비밀번호를 바꾸는 중…' : '새 비밀번호 저장'}
        </button>
      </form>
    </Dialog>
  </div>
}
