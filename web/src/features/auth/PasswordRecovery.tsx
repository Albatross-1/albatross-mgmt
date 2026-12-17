import { Dialog } from '../../components/Dialog' /* 비밀번호 복구에 필요한 Dialog 모듈을 불러온다 */
import { X } from 'lucide-react' /* 비밀번호 복구에 쓸 아이콘을 선택한다 */
import { useEffect, useRef, useState } from 'react' /* 비밀번호 복구에 필요한 React 기능을 불러온다 */
import type { FormEvent } from 'react' /* react에서 타입 정보만 가져온다 */
import { AuthError, passwordRecoveryEnabled, resetPassword } from './authApi' /* 비밀번호 복구에 필요한 authApi 모듈을 불러온다 */

function requestError(error: unknown) { /* 오류를 받아 비밀번호 복구의 requestError 작업을 처리한다 */
  if (error instanceof AuthError) { /* 오류 조건에 따라 비밀번호 복구 처리를 나눈다 */
    if (error.status === 403 || error.status === 404) return '이 주소에서는 초기화할 수 없습니다. 개인 VM의 로컬 접속 주소를 확인하세요.' /* error.status 조건에 해당하면 여기서 결과를 반환한다 */
    if (error.status === 422) return '비밀번호는 12~128자로 입력하세요.' /* error.status 조건에 해당하면 여기서 결과를 반환한다 */
    if (error.status === 429) return '요청이 너무 많습니다. 잠시 기다린 뒤 다시 시도하세요.' /* error.status 조건에 해당하면 여기서 결과를 반환한다 */
  } /* requestError의 처리 범위를 닫는다 */
  return '비밀번호를 바꾸지 못했습니다. 잠시 뒤 다시 시도하세요.' /* 비밀번호 복구 처리 결과를 호출부에 반환한다 */
} /* requestError의 처리 범위를 닫는다 */

export function PasswordRecovery({ onReset }: { onReset: () => void }) { /* 비밀번호 복구의 PasswordRecovery를 화면에 구성한다 */
  const dialog = useRef<HTMLDialogElement>(null) /* 렌더링 사이에 대화상자를 보관할 참조를 만든다 */
  const form = useRef<HTMLFormElement>(null) /* 렌더링 사이에 form을 보관할 참조를 만든다 */
  const password = useRef<HTMLInputElement>(null) /* 렌더링 사이에 비밀번호를 보관할 참조를 만든다 */
  const confirmation = useRef<HTMLInputElement>(null) /* 렌더링 사이에 confirmation을 보관할 참조를 만든다 */
  const completed = useRef(false) /* 렌더링 사이에 완료를 보관할 참조를 만든다 */
  const [enabled, setEnabled] = useState(false) /* 사용 여부를 화면 상태로 두고 갱신 함수를 받는다 */
  const [pending, setPending] = useState(false) /* 대기 중인을 화면 상태로 두고 갱신 함수를 받는다 */
  const [error, setError] = useState<{ field?: 'password' | 'confirmation'; message: string }>() /* 오류를 화면 상태로 두고 갱신 함수를 받는다 */

  useEffect(() => { /* 비밀번호 복구 상태와 외부 동작을 동기화한다 */
    const controller = new AbortController() /* 비밀번호 복구 요청을 취소할 제어 객체를 만든다 */
    void passwordRecoveryEnabled(controller.signal).then((value) => { /* 비밀번호 복구 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
      if (!controller.signal.aborted) setEnabled(value) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    }).catch(() => { /* 비밀번호 복구 비동기 요청이 실패한 경우를 처리한다 */
      // Recovery stays hidden when this installation has no local recovery route.
    }) /* PasswordRecovery의 처리 범위를 닫는다 */
    return () => controller.abort() /* 이전 비밀번호 복구 요청을 중단한다 */
  }, []) /* 비밀번호 복구에서 같은 작업을 매번 다시 만들지 않는다 */

  function close() { /* 비밀번호 복구에서 close 작업을 처리한다 */
    form.current?.reset() /* form을 close 처리에 사용한다 */
    setError(undefined) /* 오류를 새 상태로 갱신한다 */
    if (completed.current) { /* completed.current 조건에 따라 비밀번호 복구 처리를 나눈다 */
      completed.current = false /* completed.current을 거짓으로 설정한다 */
      onReset() /* 비밀번호 복구에서 onReset을 호출한다 */
    } /* close의 처리 범위를 닫는다 */
  } /* close의 처리 범위를 닫는다 */

  async function submit(event: FormEvent<HTMLFormElement>) { /* 이벤트를 받아 비밀번호 복구의 submit 작업을 처리한다 */
    event.preventDefault() /* 비밀번호 복구에서 preventDefault을 호출한다 */
    if (pending || !password.current || !confirmation.current) return /* 대기 중인 조건에 따라 비밀번호 복구 처리를 나눈다 */
    const value = password.current.value /* 비밀번호 복구의 값을 정한다 */
    const length = [...value].length /* 항목 수를 읽어 length 계산에 쓴다 */
    if (length < 12 || length > 128) { /* length 조건에 따라 비밀번호 복구 처리를 나눈다 */
      setError({ field: 'password', message: '비밀번호는 12~128자로 입력하세요.' }) /* 오류를 새 상태로 갱신한다 */
      password.current.focus() /* 비밀번호 복구에서 focus을 호출한다 */
      return /* 비밀번호 복구 처리를 여기서 끝낸다 */
    } /* submit의 처리 범위를 닫는다 */
    if (value !== confirmation.current.value) { /* 값 값이 비교 기준과 일치하는지 확인한다 */
      setError({ field: 'confirmation', message: '새 비밀번호와 확인 값이 일치하지 않습니다.' }) /* 오류를 새 상태로 갱신한다 */
      confirmation.current.focus() /* 비밀번호 복구에서 focus을 호출한다 */
      return /* 비밀번호 복구 처리를 여기서 끝낸다 */
    } /* submit의 처리 범위를 닫는다 */

    setPending(true) /* 대기 중인을 새 상태로 갱신한다 */
    setError(undefined) /* 오류를 새 상태로 갱신한다 */
    try { /* 비밀번호 복구 작업 중 발생할 예외를 이 범위에서 처리한다 */
      await resetPassword(value) /* 비밀번호 복구에서 resetPassword를 호출한다 */
      completed.current = true /* completed.current을 참으로 설정한다 */
      dialog.current?.close() /* 대화상자를 submit 처리에 사용한다 */
    } catch (failure) { /* 비밀번호 복구에서 처리 중 발생한 오류를 받아 처리한다 */
      setError({ message: requestError(failure) }) /* 오류를 새 상태로 갱신한다 */
    } finally { /* 비밀번호 복구 성공 여부와 관계없이 마무리한다 */
      setPending(false) /* 대기 중인을 새 상태로 갱신한다 */
    } /* submit의 처리 범위를 닫는다 */
  } /* submit의 처리 범위를 닫는다 */

  if (!enabled) return null /* 사용 여부 조건에 해당하면 여기서 결과를 반환한다 */

  return <div lang="ko">{/* 비밀번호 복구 영역을 배치한다 */}
    <button type="button" className="btn btn-text ops-button password-recovery-trigger" aria-haspopup="dialog" /* 비밀번호 복구 작업 버튼을 화면에 배치한다 */
      onClick={() => { /* 비밀번호 복구에서 클릭할 때 처리할 작업을 연결한다 */
        dialog.current?.showModal() /* 대화상자를 PasswordRecovery 처리에 사용한다 */
        password.current?.focus() /* 비밀번호를 PasswordRecovery 처리에 사용한다 */
      }}>비밀번호 초기화</button>{/* PasswordRecovery의 처리 단계를 마친다 */}
    <Dialog className="account-dialog" ref={dialog} aria-labelledby="reset-title" onClose={close} /* 비밀번호 복구에서 Dialog을 렌더링한다 */
      dismissBlocked={pending}>{/* dismissBlocked를 하위 컴포넌트에 전달한다 */}
      <header className="account-heading">{/* 비밀번호 복구 머리글을 배치한다 */}
        <div>{/* 비밀번호 복구 영역을 배치한다 */}
          <h2 id="reset-title">비밀번호 초기화</h2>{/* ‘비밀번호 초기화’ 구역 제목을 표시한다 */}
          <p>새 비밀번호를 설정하면 이 관리 계정으로 로그인한 세션이 모두 종료됩니다.</p>{/* 비밀번호 복구 문단을 배치한다 */}
        </div>{/* 비밀번호 복구 영역을 닫는다 */}
        <button type="button" className="account-close" aria-label="비밀번호 초기화 닫기" disabled={pending} /* 비밀번호 복구 작업 버튼을 화면에 배치한다 */
          onClick={() => dialog.current?.close()}><X size={20} aria-hidden="true" /></button>{/* 비밀번호 복구에서 클릭할 때 처리할 작업을 연결한다 */}
      </header>{/* 비밀번호 복구 머리글을 닫는다 */}
      <form ref={form} onSubmit={submit} noValidate aria-busy={pending}>{/* 비밀번호 복구 입력 양식을 배치한다 */}
        <label htmlFor="reset-password">새 비밀번호</label>{/* ‘새 비밀번호’ 입력 안내를 표시한다 */}
        <input ref={password} id="reset-password" name="new_password" type="password" autoComplete="new-password" required /* 비밀번호 복구 입력란을 배치한다 */
          readOnly={pending} aria-invalid={error?.field === 'password'} /* readOnly를 하위 컴포넌트에 전달한다 */
          aria-describedby={error?.field === 'password' ? 'reset-error' : 'reset-length'} /* 비밀번호 복구에서 접근성 상태를 보조 기기에 전달한다 */
          onChange={() => setError(undefined)} />{/* 비밀번호 복구에서 입력값이 바뀔 때 상태를 갱신한다 */}
        <p className="account-password-length" id="reset-length">12~128자로 입력하세요.</p>{/* 비밀번호 복구 문단을 배치한다 */}
        <label htmlFor="reset-confirmation">새 비밀번호 확인</label>{/* ‘새 비밀번호 확인’ 입력 안내를 표시한다 */}
        <input ref={confirmation} id="reset-confirmation" name="confirmation" type="password" autoComplete="new-password" required /* 비밀번호 복구 입력란을 배치한다 */
          readOnly={pending} aria-invalid={error?.field === 'confirmation'} /* readOnly를 하위 컴포넌트에 전달한다 */
          aria-describedby={error?.field === 'confirmation' ? 'reset-error' : undefined} /* 비밀번호 복구에서 접근성 상태를 보조 기기에 전달한다 */
          onChange={() => setError(undefined)} />{/* 비밀번호 복구에서 입력값이 바뀔 때 상태를 갱신한다 */}
        {error && <p id="reset-error" className="account-error" role="alert">{error.message}</p>}{/* 표시 조건에 맞는 비밀번호 복구 내용만 렌더링한다 */}
        <button type="submit" className="btn btn-solid ops-button account-save" disabled={pending}>{/* 비밀번호 복구 작업 버튼을 화면에 배치한다 */}
          {pending ? '비밀번호를 바꾸는 중…' : '새 비밀번호 저장'}{/* 표시 조건에 맞는 비밀번호 복구 내용만 렌더링한다 */}
        </button>{/* 비밀번호 복구 버튼을 닫는다 */}
      </form>{/* 비밀번호 복구 입력 양식을 닫는다 */}
    </Dialog>{/* 비밀번호 복구 Dialog을 닫는다 */}
  </div> /* 비밀번호 복구 영역을 닫는다 */
} /* PasswordRecovery의 처리 범위를 닫는다 */
