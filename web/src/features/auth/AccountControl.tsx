import { Dialog } from '../../components/Dialog'
import { LogOut, UserRound, Volume2, VolumeX, X } from 'lucide-react'
import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { AuthError, changePassword } from './authApi'
import { useOperationToastSound } from '../../shared/operationToastSoundSettings'

export function AccountControl({ username, logout, onPasswordChanged }: {
  username: string
  logout: () => Promise<void>
  onPasswordChanged: () => void
}) {
  const sounds = useOperationToastSound()
  const SoundIcon = sounds.enabled ? Volume2 : VolumeX
  const dialog = useRef<HTMLDialogElement>(null)
  const form = useRef<HTMLFormElement>(null)
  const [busy, setBusy] = useState<'password' | 'logout'>()
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  function clearFeedback() {
    setError('')
    setNotice('')
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    const data = new FormData(event.currentTarget)
    const current = String(data.get('current') ?? '')
    const next = String(data.get('next') ?? '')
    clearFeedback()
    if (next !== data.get('confirmation')) {
      setError('The new passwords don’t match.')
      dialog.current?.querySelector<HTMLInputElement>('#account-confirmation')?.focus()
      return
    }

    setBusy('password')
    try {
      await changePassword(current, next)
      onPasswordChanged()
      form.current?.reset()
      setNotice('Password updated.')
    } catch (failure) {
      if (failure instanceof AuthError && failure.status === 401) setError('Check your current password and try again.')
      else if (failure instanceof AuthError && failure.status === 429) setError('Too many attempts. Wait a moment and try again.')
      else if (failure instanceof AuthError && [400, 409, 422].includes(failure.status)) {
        setError('Choose a different password with 12 to 128 characters.')
      } else setError('Couldn’t update your password. Try again.')
    } finally {
      setBusy(undefined)
    }
  }

  async function signOut() {
    if (busy) return
    clearFeedback()
    setBusy('logout')
    try {
      await logout()
    } catch {
      setError('Couldn’t sign out. Try again.')
      setBusy(undefined)
    }
  }

  return <div className="account-control" lang="en">
    <button type="button" className="account-trigger" aria-haspopup="dialog" onClick={() => dialog.current?.showModal()}>
      <UserRound size={17} aria-hidden="true" /> Account
    </button>
    <Dialog ref={dialog} className="account-dialog" aria-labelledby="account-title"
      dismissBlocked={Boolean(busy)}
      onClose={() => { form.current?.reset(); clearFeedback() }}>
      <header className="account-heading">
        <div><h2 id="account-title">Account</h2><p>{username}</p></div>
        <button type="button" className="account-close" aria-label="Close account" disabled={Boolean(busy)}
          onClick={() => dialog.current?.close()}><X size={20} aria-hidden="true" /></button>
      </header>
      <form ref={form} onSubmit={submit} onInput={clearFeedback} aria-busy={busy === 'password'}>
        <h3>Change password</h3>
        <label htmlFor="account-current">Current password</label>
        <input id="account-current" name="current" type="password" autoComplete="current-password" required readOnly={Boolean(busy)} />
        <label htmlFor="account-new">New password</label>
        <input id="account-new" name="next" type="password" autoComplete="new-password" minLength={12} maxLength={128}
          aria-describedby="account-password-length" required readOnly={Boolean(busy)} />
        <p id="account-password-length" className="account-password-length">Use 12 to 128 characters.</p>
        <label htmlFor="account-confirmation">Confirm new password</label>
        <input id="account-confirmation" name="confirmation" type="password" autoComplete="new-password" maxLength={128}
          required readOnly={Boolean(busy)} />
        <button className="btn btn-solid ops-button account-save" type="submit" disabled={Boolean(busy)}>
          {busy === 'password' ? 'Saving…' : 'Save password'}
        </button>
      </form>
      {error && <p className="account-error" role="alert">{error}</p>}
      {notice && <p className="account-notice" role="status">{notice}</p>}
      <footer>
        <button type="button" className="account-sound-toggle" role="switch" aria-checked={sounds.enabled}
          onClick={() => sounds.setEnabled(!sounds.enabled)}>
          <SoundIcon size={17} aria-hidden="true" /> Notification sounds
          <span aria-hidden="true">{sounds.enabled ? 'On' : 'Off'}</span>
        </button>
        <button type="button" className="account-logout" disabled={Boolean(busy)} onClick={signOut}>
          <LogOut size={17} aria-hidden="true" /> {busy === 'logout' ? 'Signing out…' : 'Sign out'}
        </button>
      </footer>
    </Dialog>
  </div>
}
