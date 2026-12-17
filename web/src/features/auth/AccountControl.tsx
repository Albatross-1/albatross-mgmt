import { Dialog } from '../../components/Dialog' /* 계정 관리에 필요한 Dialog 모듈을 불러온다 */
import { LogOut, UserRound, Volume2, VolumeX, X } from 'lucide-react' /* 계정 관리에 쓸 아이콘을 선택한다 */
import { useRef, useState } from 'react' /* 계정 관리에 필요한 React 기능을 불러온다 */
import type { FormEvent } from 'react' /* react에서 타입 정보만 가져온다 */
import { AuthError, changePassword } from './authApi' /* 계정 관리에 필요한 authApi 모듈을 불러온다 */
import { useOperationToastSound } from '../../shared/operationToastSoundSettings' /* 계정 관리에 필요한 operationToastSoundSettings 모듈을 불러온다 */

export function AccountControl({ username, logout, onPasswordChanged }: { /* 계정 관리의 AccountControl을 화면에 구성한다 */
  username: string /* 사용자 이름 항목에 대응하는 값을 지정한다 */
  logout: () => Promise<void> /* logout 호출에 필요한 인수를 정한다 */
  onPasswordChanged: () => void /* onPasswordChanged 호출에 필요한 인수를 정한다 */
}) { /* AccountControl의 처리 단계를 마친다 */
  const sounds = useOperationToastSound() /* 계정 관리에서 sounds을 관리할 훅을 호출한다 */
  const SoundIcon = sounds.enabled ? Volume2 : VolumeX /* 조건에 맞춰 SoundIcon을 선택한다 */
  const dialog = useRef<HTMLDialogElement>(null) /* 렌더링 사이에 대화상자를 보관할 참조를 만든다 */
  const form = useRef<HTMLFormElement>(null) /* 렌더링 사이에 form을 보관할 참조를 만든다 */
  const [busy, setBusy] = useState<'password' | 'logout'>() /* 작업 진행 여부를 화면 상태로 두고 갱신 함수를 받는다 */
  const [error, setError] = useState('') /* 오류를 화면 상태로 두고 갱신 함수를 받는다 */
  const [notice, setNotice] = useState('') /* 안내를 화면 상태로 두고 갱신 함수를 받는다 */

  function clearFeedback() { /* 계정 관리에서 feedback을 비운다 */
    setError('') /* 오류를 새 상태로 갱신한다 */
    setNotice('') /* 안내를 새 상태로 갱신한다 */
  } /* clearFeedback의 처리 범위를 닫는다 */

  async function submit(event: FormEvent<HTMLFormElement>) { /* 이벤트를 받아 계정 관리의 submit 작업을 처리한다 */
    event.preventDefault() /* 계정 관리에서 preventDefault을 호출한다 */
    if (busy) return /* 작업 진행 여부 조건에 따라 계정 관리 처리를 나눈다 */
    const data = new FormData(event.currentTarget) /* 계정 관리의 데이터를 정한다 */
    const current = String(data.get('current') ?? '') /* 현재를 읽고 키가 없을 때의 처리를 정한다 */
    const next = String(data.get('next') ?? '') /* 다음을 읽고 키가 없을 때의 처리를 정한다 */
    clearFeedback() /* 계정 관리에서 clearFeedback을 호출한다 */
    if (next !== data.get('confirmation')) { /* confirmation 값이 비교 기준과 일치하는지 확인한다 */
      setError('The new passwords don’t match.') /* 오류를 새 상태로 갱신한다 */
      dialog.current?.querySelector<HTMLInputElement>('#account-confirmation')?.focus() /* 대화상자를 submit 처리에 사용한다 */
      return /* 계정 관리 처리를 여기서 끝낸다 */
    } /* submit의 처리 범위를 닫는다 */

    setBusy('password') /* 작업 진행 여부를 새 상태로 갱신한다 */
    try { /* 계정 관리 작업 중 발생할 예외를 이 범위에서 처리한다 */
      await changePassword(current, next) /* 계정 관리에서 changePassword를 호출한다 */
      onPasswordChanged() /* 계정 관리에서 onPasswordChanged를 호출한다 */
      form.current?.reset() /* form을 submit 처리에 사용한다 */
      setNotice('Password updated.') /* 안내를 새 상태로 갱신한다 */
    } catch (failure) { /* 계정 관리에서 처리 중 발생한 오류를 받아 처리한다 */
      if (failure instanceof AuthError && failure.status === 401) setError('Check your current password and try again.') /* 실패 값이 비교 기준과 일치하는지 확인한다 */
      else if (failure instanceof AuthError && failure.status === 429) setError('Too many attempts. Wait a moment and try again.') /* 실패 값이 비교 기준과 일치하는지 확인한다 */
      else if (failure instanceof AuthError && [400, 409, 422].includes(failure.status)) { /* 실패 조건에 따라 계정 관리 처리를 나눈다 */
        setError('Choose a different password with 12 to 128 characters.') /* 오류를 새 상태로 갱신한다 */
      } else setError('Couldn’t update your password. Try again.') /* 계정 관리에서 앞 조건에 해당하지 않는 경우를 처리한다 */
    } finally { /* 계정 관리 성공 여부와 관계없이 마무리한다 */
      setBusy(undefined) /* 작업 진행 여부를 새 상태로 갱신한다 */
    } /* submit의 처리 범위를 닫는다 */
  } /* submit의 처리 범위를 닫는다 */

  async function signOut() { /* 계정 관리에서 signOut 작업을 처리한다 */
    if (busy) return /* 작업 진행 여부 조건에 따라 계정 관리 처리를 나눈다 */
    clearFeedback() /* 계정 관리에서 clearFeedback을 호출한다 */
    setBusy('logout') /* 작업 진행 여부를 새 상태로 갱신한다 */
    try { /* 계정 관리 작업 중 발생할 예외를 이 범위에서 처리한다 */
      await logout() /* 계정 관리에서 logout을 호출한다 */
    } catch { /* 계정 관리에서 처리 중 발생한 오류를 받아 처리한다 */
      setError('Couldn’t sign out. Try again.') /* 오류를 새 상태로 갱신한다 */
      setBusy(undefined) /* 작업 진행 여부를 새 상태로 갱신한다 */
    } /* signOut의 처리 범위를 닫는다 */
  } /* signOut의 처리 범위를 닫는다 */

  return <div className="account-control" lang="en">{/* 계정 관리 영역을 배치한다 */}
    <button type="button" className="account-trigger" aria-haspopup="dialog" onClick={() => dialog.current?.showModal()}>{/* 계정 관리 작업 버튼을 화면에 배치한다 */}
      <UserRound size={17} aria-hidden="true" /> Account
    </button>{/* 1행 계정 관리의 장식 요소를 화면 읽기 순서에서 뺀다 · 계정 관리 버튼을 닫는다 */}
    <Dialog ref={dialog} className="account-dialog" aria-labelledby="account-title" /* 계정 관리에서 Dialog을 렌더링한다 */
      dismissBlocked={Boolean(busy)} /* dismissBlocked를 하위 컴포넌트에 전달한다 */
      onClose={() => { form.current?.reset(); clearFeedback() }}>{/* onClose를 하위 컴포넌트에 전달한다 */}
      <header className="account-heading">{/* 계정 관리 머리글을 배치한다 */}
        <div><h2 id="account-title">Account</h2><p>{username}</p></div>{/* 계정 관리 영역을 배치한다 */}
        <button type="button" className="account-close" aria-label="Close account" disabled={Boolean(busy)} /* 계정 관리 작업 버튼을 화면에 배치한다 */
          onClick={() => dialog.current?.close()}><X size={20} aria-hidden="true" /></button>{/* 계정 관리에서 클릭할 때 처리할 작업을 연결한다 */}
      </header>{/* 계정 관리 머리글을 닫는다 */}
      <form ref={form} onSubmit={submit} onInput={clearFeedback} aria-busy={busy === 'password'}>{/* 계정 관리 입력 양식을 배치한다 */}
        <h3>Change password</h3>{/* 계정 관리 항목 제목을 배치한다 */}
        <label htmlFor="account-current">Current password</label>{/* 계정 관리 입력 안내를 배치한다 */}
        <input id="account-current" name="current" type="password" autoComplete="current-password" required readOnly={Boolean(busy)} />{/* 계정 관리 입력란을 배치한다 */}
        <label htmlFor="account-new">New password</label>{/* 계정 관리 입력 안내를 배치한다 */}
        <input id="account-new" name="next" type="password" autoComplete="new-password" minLength={12} maxLength={128} /* 계정 관리 입력란을 배치한다 */
          aria-describedby="account-password-length" required readOnly={Boolean(busy)} />{/* 계정 관리에서 접근성 상태를 보조 기기에 전달한다 */}
        <p id="account-password-length" className="account-password-length">Use 12 to 128 characters.</p>{/* 계정 관리 문단을 배치한다 */}
        <label htmlFor="account-confirmation">Confirm new password</label>{/* 계정 관리 입력 안내를 배치한다 */}
        <input id="account-confirmation" name="confirmation" type="password" autoComplete="new-password" maxLength={128} /* 계정 관리 입력란을 배치한다 */
          required readOnly={Boolean(busy)} />{/* required를 AccountControl 처리에 사용한다 */}
        <button className="btn btn-solid ops-button account-save" type="submit" disabled={Boolean(busy)}>{/* 계정 관리 작업 버튼을 화면에 배치한다 */}
          {busy === 'password' ? 'Saving…' : 'Save password'}{/* 표시 조건에 맞는 계정 관리 내용만 렌더링한다 */}
        </button>{/* 계정 관리 버튼을 닫는다 */}
      </form>{/* 계정 관리 입력 양식을 닫는다 */}
      {error && <p className="account-error" role="alert">{error}</p>}{/* 표시 조건에 맞는 계정 관리 내용만 렌더링한다 */}
      {notice && <p className="account-notice" role="status">{notice}</p>}{/* 표시 조건에 맞는 계정 관리 내용만 렌더링한다 */}
      <footer>{/* 계정 관리 바닥글을 배치한다 */}
        <button type="button" className="account-sound-toggle" role="switch" aria-checked={sounds.enabled} /* 계정 관리 작업 버튼을 화면에 배치한다 */
          onClick={() => sounds.setEnabled(!sounds.enabled)}>{/* 계정 관리에서 클릭할 때 처리할 작업을 연결한다 */}
          <SoundIcon size={17} aria-hidden="true" /> Notification sounds
          <span aria-hidden="true">{sounds.enabled ? 'On' : 'Off'}</span>{/* 1행 계정 관리의 장식 요소를 화면 읽기 순서에서 뺀다 · 계정 관리의 장식 요소를 화면 읽기 순서에서 뺀다 */}
        </button>{/* 계정 관리 버튼을 닫는다 */}
        <button type="button" className="account-logout" disabled={Boolean(busy)} onClick={signOut}>{/* 계정 관리 작업 버튼을 화면에 배치한다 */}
          <LogOut size={17} aria-hidden="true" /> {busy === 'logout' ? 'Signing out…' : 'Sign out'}{/* 계정 관리의 장식 요소를 화면 읽기 순서에서 뺀다 */}
        </button>{/* 계정 관리 버튼을 닫는다 */}
      </footer>{/* 계정 관리 바닥글을 닫는다 */}
    </Dialog>{/* 계정 관리 Dialog을 닫는다 */}
  </div> /* 계정 관리 영역을 닫는다 */
} /* AccountControl의 처리 범위를 닫는다 */
