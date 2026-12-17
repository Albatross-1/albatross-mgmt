import { managementFetch } from '../../api/client.ts' /* AWS 로그인에 필요한 client.ts 모듈을 불러온다 */
import { Dialog } from '../../components/Dialog' /* AWS 로그인에 필요한 Dialog 모듈을 불러온다 */
import { AlertCircle, ArrowRight, Cloud, LoaderCircle, X } from 'lucide-react' /* AWS 로그인에 쓸 아이콘을 선택한다 */
import { useCallback, useEffect, useRef, useState } from 'react' /* AWS 로그인에 필요한 React 기능을 불러온다 */

type AwsStatus = 'checking' | 'unsupported' | 'connected' | 'unconnected' | 'expired' | 'unavailable' /* AWS 로그인에서 사용할 AwsStatus 타입을 정의한다 */
type AwsConnection = { status: AwsStatus; account?: string } /* AWS 로그인에서 사용할 AwsConnection 타입을 정의한다 */

export function useAwsConnection() { /* AWS 로그인에서 AWS 연결을 관리한다 */
  const [connection, setConnection] = useState<AwsConnection>({ status: 'checking' }) /* 연결을 화면 상태로 두고 갱신 함수를 받는다 */
  const [version, setVersion] = useState(0) /* 버전을 화면 상태로 두고 갱신 함수를 받는다 */
  const activeRequest = useRef<Promise<AwsConnection> | null>(null) /* 렌더링 사이에 활성 요청을 보관할 참조를 만든다 */
  const lifetime = useRef<AbortController | null>(null) /* 렌더링 사이에 lifetime를 보관할 참조를 만든다 */
  const last = useRef<AwsConnection>({ status: 'checking' }) /* 렌더링 사이에 마지막을 보관할 참조를 만든다 */
  const connectedBefore = useRef(false) /* 렌더링 사이에 connectedBefore를 보관할 참조를 만든다 */

  const check = useCallback(() => { /* 검사 함수의 참조를 의존 값이 바뀔 때까지 유지한다 */
    if (activeRequest.current) return activeRequest.current /* activeRequest.current 조건에 해당하면 여기서 결과를 반환한다 */
    const controller = lifetime.current /* AWS 로그인의 제어 객체를 정한다 */
    if (!controller || controller.signal.aborted) return Promise.resolve(last.current) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    const signal = controller.signal /* AWS 로그인의 신호를 정한다 */

    async function load(): Promise<AwsConnection> { /* AWS 로그인에서 load 작업을 처리한다 */
      try { /* AWS 로그인 작업 중 발생할 예외를 이 범위에서 처리한다 */
        const response = await managementFetch('/api/team-setup/aws', { /* 비동기 작업을 마친 뒤 응답을 받는다 */
          signal: AbortSignal.any([signal, AbortSignal.timeout(15_000)]), /* 신호 항목에 대응하는 값을 지정한다 */
        }) /* load의 처리 범위를 닫는다 */
        if (response.status === 404 || response.status === 405) return { status: 'unsupported' } /* response.status 조건에 해당하면 여기서 결과를 반환한다 */
        if (!response.ok) return { status: 'unavailable' } /* HTTP 응답이 성공 범위인지 확인한다 */
        const data: { connected?: unknown; account?: unknown; session_expired?: unknown } | null = await response.json() /* 비동기 작업을 마친 뒤 데이터를 받는다 */
        if (data?.connected === true && typeof data.account === 'string') { /* AWS 로그인 값의 자료형을 검사한다 */
          connectedBefore.current = true /* connectedBefore.current을 참으로 설정한다 */
          return { status: 'connected', account: data.account } /* AWS 로그인 처리 결과를 호출부에 반환한다 */
        } /* load의 처리 범위를 닫는다 */
        if (data?.connected === false) { /* 데이터 값이 비교 기준과 일치하는지 확인한다 */
          return { status: data.session_expired === true || connectedBefore.current ? 'expired' : 'unconnected' } /* AWS 로그인의 조건 충족 여부를 반환한다 */
        } /* load의 처리 범위를 닫는다 */
      } catch { /* AWS 로그인에서 처리 중 발생한 오류를 받아 처리한다 */
        // A network error does not establish whether the AWS credentials expired.
      } /* load의 처리 범위를 닫는다 */
      return { status: 'unavailable' } /* AWS 로그인 처리 결과를 호출부에 반환한다 */
    } /* load의 처리 범위를 닫는다 */

    const request = load().then((next) => { /* 요청 값을 결정할 조건을 비교한다 */
      if (signal.aborted) return last.current /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
      const previous = last.current /* AWS 로그인의 이전을 정한다 */
      if (next.status === 'unavailable' && (previous.status === 'connected' || previous.status === 'unsupported')) return previous /* next.status 조건에 해당하면 여기서 결과를 반환한다 */
      if (next.status !== previous.status || next.account !== previous.account) { /* next.status 값이 비교 기준과 일치하는지 확인한다 */
        if (next.status === 'connected') setVersion((value) => value + 1) /* next.status 값이 비교 기준과 일치하는지 확인한다 */
        last.current = next /* AWS 로그인의 last.current을 정한다 */
        setConnection(next) /* 연결을 새 상태로 갱신한다 */
      } /* useAwsConnection의 처리 범위를 닫는다 */
      return next /* 다음을 호출부에 반환한다 */
    }).finally(() => { /* AWS 로그인 비동기 요청의 마무리 작업을 지정한다 */
      if (activeRequest.current === request) activeRequest.current = null /* activeRequest.current 값이 비교 기준과 일치하는지 확인한다 */
    }) /* useAwsConnection의 처리 범위를 닫는다 */
    activeRequest.current = request /* AWS 로그인의 activeRequest.current을 정한다 */
    return request /* 요청을 호출부에 반환한다 */
  }, []) /* AWS 로그인에서 같은 작업을 매번 다시 만들지 않는다 */

  useEffect(() => { /* AWS 로그인 상태와 외부 동작을 동기화한다 */
    const controller = new AbortController() /* AWS 로그인 요청을 취소할 제어 객체를 만든다 */
    lifetime.current = controller /* AWS 로그인의 lifetime.current을 정한다 */
    const onVisible = () => { if (!document.hidden) void check() } /* AWS 로그인에서 사용할 onVisible 함수를 정의한다 */
    void check() /* AWS 로그인 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
    const timer = window.setInterval(onVisible, 60_000) /* setInterval 호출 결과를 타이머 값으로 사용한다 */
    window.addEventListener('focus', onVisible) /* AWS 로그인에서 처리할 브라우저 이벤트를 등록한다 */
    document.addEventListener('visibilitychange', onVisible) /* AWS 로그인에서 처리할 브라우저 이벤트를 등록한다 */
    return () => { /* AWS 로그인 의존 값이 바뀌거나 화면을 떠날 때 정리한다 */
      controller.abort() /* 이전 AWS 로그인 요청을 중단한다 */
      activeRequest.current = null /* activeRequest.current 값이 아직 없음을 나타낸다 */
      window.clearInterval(timer) /* 기존 AWS 로그인 예약을 취소해 중복 실행을 막는다 */
      window.removeEventListener('focus', onVisible) /* 더 이상 필요 없는 AWS 로그인 이벤트 연결을 해제한다 */
      document.removeEventListener('visibilitychange', onVisible) /* 더 이상 필요 없는 AWS 로그인 이벤트 연결을 해제한다 */
    } /* useAwsConnection의 처리 범위를 닫는다 */
  }, [check]) /* AWS 로그인에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  return { ...connection, version, check, /* AWS 로그인 처리 결과를 호출부에 반환한다 */
    available: connection.status === 'connected' || connection.status === 'unsupported' } /* 가용 항목에 대응하는 값을 지정한다 */
} /* useAwsConnection의 처리 범위를 닫는다 */

type PopupState = /* AWS 로그인에서 사용할 PopupState 타입을 정의한다 */
  | { state: 'waiting' | 'blocked' | 'cancelled' | 'connected' } /* 상태를 PopupState 처리에 사용한다 */
  | { state: 'failed'; message?: string } /* 상태를 PopupState 처리에 사용한다 */

const noticeText = { /* AWS 로그인의 안내 문자열을 정한다 */
  checking: 'AWS 연결 확인 중', /* checking 항목에 대응하는 값을 지정한다 */
  unconnected: 'AWS 로그인이 필요합니다.', /* unconnected 항목에 대응하는 값을 지정한다 */
  expired: 'AWS 로그인 세션이 만료됐습니다.', /* expired 항목에 대응하는 값을 지정한다 */
  unavailable: 'AWS 연결을 확인하지 못했습니다.', /* unavailable 항목에 대응하는 값을 지정한다 */
} as const /* AWS 로그인의 처리 단계를 마친다 */

export function AwsLoginNotice({ page, connection }: { page: string; connection: ReturnType<typeof useAwsConnection> }) { /* AWS 로그인의 AwsLoginNotice를 화면에 구성한다 */
  const dialog = useRef<HTMLDialogElement>(null) /* 렌더링 사이에 대화상자를 보관할 참조를 만든다 */
  const trigger = useRef<HTMLButtonElement>(null) /* 렌더링 사이에 계기를 보관할 참조를 만든다 */
  const popup = useRef<Window | null>(null) /* 렌더링 사이에 popup을 보관할 참조를 만든다 */
  const channel = useRef<BroadcastChannel | null>(null) /* 렌더링 사이에 channel을 보관할 참조를 만든다 */
  const [result, setResult] = useState<PopupState>() /* 결과를 화면 상태로 두고 갱신 함수를 받는다 */
  const [announcement, setAnnouncement] = useState('') /* announcement을 화면 상태로 두고 갱신 함수를 받는다 */
  const [retrying, setRetrying] = useState(false) /* retrying을 화면 상태로 두고 갱신 함수를 받는다 */
  const { status, check } = connection /* AWS 로그인의 상태를 정한다 */
  const waiting = result?.state === 'waiting' /* waiting 값을 결정할 조건을 비교한다 */
  const returnTo = window.location.pathname + window.location.search + '#' + page /* AWS 로그인의 returnTo를 정한다 */
  const fallback = '/setup/aws/?' + new URLSearchParams({ return: returnTo }) /* fallback을 현재 값에 맞춰 구성한다 */
  const showNotice = status !== 'connected' && status !== 'unsupported' /* showNotice 값을 결정할 조건을 비교한다 */

  function release(closePopup: boolean) { /* closePopup을 받아 AWS 로그인의 release 작업을 처리한다 */
    channel.current?.close() /* channel을 release 처리에 사용한다 */
    channel.current = null /* channel.current 값이 아직 없음을 나타낸다 */
    if (closePopup) popup.current?.close() /* closePopup 조건에 따라 AWS 로그인 처리를 나눈다 */
    popup.current = null /* popup.current 값이 아직 없음을 나타낸다 */
  } /* release의 처리 범위를 닫는다 */

  useEffect(() => () => { /* AWS 로그인 상태와 외부 동작을 동기화한다 */
    channel.current?.close() /* channel을 AwsLoginNotice 처리에 사용한다 */
    popup.current?.close() /* popup을 AwsLoginNotice 처리에 사용한다 */
  }, []) /* AWS 로그인에서 같은 작업을 매번 다시 만들지 않는다 */

  useEffect(() => { /* AWS 로그인 상태와 외부 동작을 동기화한다 */
    if (!waiting) return /* waiting 조건이 성립하지 않는 경우를 처리한다 */
    const timer = window.setInterval(async () => { /* 타이머 값을 결정할 조건을 비교한다 */
      const opened = popup.current /* AWS 로그인의 opened를 정한다 */
      const verified = await check() /* 비동기 작업을 마친 뒤 verified를 받는다 */
      if (opened && opened === popup.current && opened.closed && document.hasFocus() /* opened 값이 비교 기준과 일치하는지 확인한다 */
          && (verified.status === 'unconnected' || verified.status === 'expired')) { /* verified.status 조건도 함께 만족해야 한다 */
        setResult((previous) => previous?.state === 'waiting' ? { state: 'cancelled' } : previous) /* 결과를 새 상태로 갱신한다 */
      } /* AwsLoginNotice의 처리 범위를 닫는다 */
    }, 5_000) /* AWS 로그인 콜백 실행 시점과 전달 인수를 정한다 */
    const deadline = window.setTimeout(() => { /* 마감 시각 타이머로 다음 처리를 예약한다 */
      setResult({ state: 'failed', message: '로그인 요청 시간이 지났습니다. 다시 시도하세요.' }) /* 결과를 새 상태로 갱신한다 */
    }, 300_000) /* AWS 로그인 콜백 실행 시점과 전달 인수를 정한다 */
    return () => { /* AWS 로그인 의존 값이 바뀌거나 화면을 떠날 때 정리한다 */
      window.clearInterval(timer) /* 기존 AWS 로그인 예약을 취소해 중복 실행을 막는다 */
      window.clearTimeout(deadline) /* 기존 AWS 로그인 예약을 취소해 중복 실행을 막는다 */
    } /* AwsLoginNotice의 처리 범위를 닫는다 */
  }, [waiting, check]) /* AWS 로그인에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useEffect(() => { /* AWS 로그인 상태와 외부 동작을 동기화한다 */
    if (status !== 'connected' || !dialog.current?.open) return /* 상태 값이 비교 기준과 일치하는지 확인한다 */
    release(false) /* AWS 로그인에서 release를 호출한다 */
    setResult({ state: 'connected' }) /* 결과를 새 상태로 갱신한다 */
    setAnnouncement('AWS에 연결했습니다.') /* Announcement을 새 상태로 갱신한다 */
    dialog.current.close() /* dialog.current을 닫는다 */
  }, [status]) /* AWS 로그인에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  async function retryStatus() { /* AWS 로그인에서 상태를 재시도한다 */
    setRetrying(true) /* Retrying을 새 상태로 갱신한다 */
    await check() /* AWS 로그인에서 check을 호출한다 */
    setRetrying(false) /* Retrying을 새 상태로 갱신한다 */
  } /* retryStatus의 처리 범위를 닫는다 */

  function openPopup() { /* AWS 로그인에서 popup을 연다 */
    release(true) /* AWS 로그인에서 release를 호출한다 */
    setAnnouncement('') /* Announcement을 새 상태로 갱신한다 */
    if (!dialog.current?.open) dialog.current?.showModal() /* dialog.current 조건이 성립하지 않는 경우를 처리한다 */
    const nonce = window.crypto.randomUUID?.() /* AWS 로그인의 nonce를 정한다 */
    if (!nonce) { /* nonce 조건이 성립하지 않는 경우를 처리한다 */
      setResult({ state: 'failed', message: '이 주소에서는 로그인 팝업을 열 수 없습니다.' }) /* 결과를 새 상태로 갱신한다 */
      return /* AWS 로그인 처리를 여기서 끝낸다 */
    } /* openPopup의 처리 범위를 닫는다 */
    const url = fallback + '&' + new URLSearchParams({ popup: nonce }) /* AWS 로그인의 URL을 정한다 */
    if (typeof BroadcastChannel === 'function') { /* AWS 로그인에서 값의 자료형이 맞는지 확인한다 */
      try { /* AWS 로그인 작업 중 발생할 예외를 이 범위에서 처리한다 */
        const listening = new BroadcastChannel('albatross:aws-login:' + nonce) /* AWS 로그인의 listening을 정한다 */
        channel.current = listening /* AWS 로그인의 channel.current을 정한다 */
        listening.onmessage = ({ data }) => { /* AWS 로그인에서 사용할 listening.onmessage 함수를 정의한다 */
          if (channel.current !== listening) return /* channel.current 값이 비교 기준과 일치하는지 확인한다 */
          if (data?.state === 'connected') { /* 데이터 값이 비교 기준과 일치하는지 확인한다 */
            void check() /* AWS 로그인 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
          } else if (data?.state === 'cancelled') { /* 데이터 값이 비교 기준과 일치하는지 확인한다 */
            setResult({ state: 'cancelled' }) /* 결과를 새 상태로 갱신한다 */
          } else if (data?.state === 'failed') { /* 데이터 값이 비교 기준과 일치하는지 확인한다 */
            setResult({ state: 'failed', message: typeof data.message === 'string' ? data.message : undefined }) /* 결과를 새 상태로 갱신한다 */
          } /* openPopup의 처리 범위를 닫는다 */
        } /* openPopup의 처리 범위를 닫는다 */
      } catch { /* AWS 로그인에서 처리 중 발생한 오류를 받아 처리한다 */
        // The status poll can still confirm a successful connection.
      } /* openPopup의 처리 범위를 닫는다 */
    } /* openPopup의 처리 범위를 닫는다 */

    try { /* AWS 로그인 작업 중 발생할 예외를 이 범위에서 처리한다 */
      popup.current = window.open('about:blank', '_blank', 'popup,width=620,height=760') /* open 호출 결과를 popup.current 값으로 사용한다 */
      if (!popup.current) throw new Error('Popup unavailable') /* popup.current 조건이 성립하지 않는 경우를 처리한다 */
      popup.current.sessionStorage.setItem('albatross.aws.popup', nonce) /* AWS 로그인에서 setItem을 호출한다 */
      popup.current.opener = null /* popup.current.opener 값이 아직 없음을 나타낸다 */
      popup.current.location.replace(url) /* AWS 로그인에서 replace를 호출한다 */
      setResult({ state: 'waiting' }) /* 결과를 새 상태로 갱신한다 */
    } catch { /* AWS 로그인에서 처리 중 발생한 오류를 받아 처리한다 */
      release(true) /* AWS 로그인에서 release를 호출한다 */
      setResult({ state: 'blocked' }) /* 결과를 새 상태로 갱신한다 */
    } /* openPopup의 처리 범위를 닫는다 */
  } /* openPopup의 처리 범위를 닫는다 */

  function dismiss() { /* AWS 로그인에서 dismiss 작업을 처리한다 */
    release(true) /* AWS 로그인에서 release를 호출한다 */
    if (result?.state === 'waiting' || result?.state === 'cancelled') setAnnouncement('AWS 로그인을 취소했습니다.') /* 결과 값이 비교 기준과 일치하는지 확인한다 */
    setResult(undefined) /* 결과를 새 상태로 갱신한다 */
    window.requestAnimationFrame(() => { /* AWS 로그인에서 requestAnimationFrame를 호출한다 */
      (trigger.current ?? document.querySelector<HTMLElement>('main h1'))?.focus({ preventScroll: true }) /* 계기를 dismiss 처리에 사용한다 */
    }) /* dismiss의 처리 범위를 닫는다 */
  } /* dismiss의 처리 범위를 닫는다 */

  return <>{/* AWS 로그인에 표시할 요소를 반환한다 */}
    {showNotice && <section className="aws-login-notice" aria-label="AWS 연결">{/* 표시 조건에 맞는 AWS 로그인 내용만 렌더링한다 */}
      {status === 'checking' || retrying ? <LoaderCircle className="aws-login-spinner" size={20} aria-hidden="true" /> /* 표시 조건에 맞는 AWS 로그인 내용만 렌더링한다 */
        : status === 'unavailable' ? <AlertCircle size={20} aria-hidden="true" /> : <Cloud size={20} aria-hidden="true" />}{/* AWS 로그인 조건이 거짓일 때 사용할 값을 정한다 */}
      <p role="status"><strong>{noticeText[status]}</strong>{/* AWS 로그인 문단을 배치한다 */}
        {status !== 'checking' && <span> AWS 계정의 리소스와 사용량을 보려면 연결이 필요합니다.</span>}</p>{/* 표시 조건에 맞는 AWS 로그인 내용만 렌더링한다 */}
      {status === 'unavailable' ? <button type="button" className="btn btn-outline ops-button" onClick={() => void retryStatus()} disabled={retrying}>다시 확인</button> /* 표시 조건에 맞는 AWS 로그인 내용만 렌더링한다 */
        : status !== 'checking' && <button ref={trigger} type="button" className="btn btn-solid ops-button" aria-haspopup="dialog" onClick={openPopup}>AWS 로그인</button>}{/* AWS 로그인 조건이 거짓일 때 사용할 값을 정한다 */}
    </section>}{/* AWS 로그인 구역을 닫는다 */}
    <span className="visually-hidden" role="status">{announcement}</span>{/* announcement을 문구에 표시한다 */}
    <Dialog ref={dialog} className="account-dialog aws-login-dialog" aria-labelledby="aws-login-title" onClose={dismiss}>{/* AWS 로그인에서 Dialog을 렌더링한다 */}
      <header className="account-heading">{/* AWS 로그인 머리글을 배치한다 */}
        <div><h2 id="aws-login-title">AWS 연결</h2><p>공식 AWS 화면에서 로그인을 완료하세요.</p></div>{/* ‘공식 AWS 화면에서 로그인을 완료하세요.’ 영역을 표시한다 */}
        <button type="button" className="account-close" aria-label="AWS 연결 닫기" onClick={() => dialog.current?.close()}><X size={20} aria-hidden="true" /></button>{/* AWS 로그인 작업 버튼을 화면에 배치한다 */}
      </header>{/* AWS 로그인 머리글을 닫는다 */}
      <p className="aws-login-dialog-state" role="status">{/* AWS 로그인 문단을 배치한다 */}
        {result?.state === 'waiting' && <><LoaderCircle className="aws-login-spinner" size={18} aria-hidden="true" /> AWS 로그인 완료를 기다리고 있습니다.</>}{/* 표시 조건에 맞는 AWS 로그인 내용만 렌더링한다 */}
        {result?.state === 'blocked' && <><AlertCircle size={18} aria-hidden="true" /> 브라우저가 팝업을 차단했습니다.</>}{/* 표시 조건에 맞는 AWS 로그인 내용만 렌더링한다 */}
        {result?.state === 'cancelled' && 'AWS 로그인이 취소됐습니다.'}{/* 표시 조건에 맞는 AWS 로그인 내용만 렌더링한다 */}
        {result?.state === 'failed' && <><AlertCircle size={18} aria-hidden="true" /> {result.message ?? 'AWS 로그인에 실패했습니다.'}</>}{/* 표시 조건에 맞는 AWS 로그인 내용만 렌더링한다 */}
      </p>{/* AWS 로그인 문단을 닫는다 */}
      <div className="aws-login-dialog-actions">{/* AWS 로그인 영역을 배치한다 */}
        <a className="btn btn-outline ops-button" href={fallback}>이 탭에서 계속 <ArrowRight size={15} aria-hidden="true" /></a>{/* ‘이 탭에서 계속’ 링크를 표시한다 */}
        {!waiting && <button type="button" className="btn btn-solid ops-button" onClick={openPopup}>다시 시도</button>}{/* 표시 조건에 맞는 AWS 로그인 내용만 렌더링한다 */}
        {waiting && <button type="button" className="btn btn-outline ops-button" onClick={() => dialog.current?.close()}>취소</button>}{/* 표시 조건에 맞는 AWS 로그인 내용만 렌더링한다 */}
      </div>{/* AWS 로그인 영역을 닫는다 */}
    </Dialog>{/* AWS 로그인 Dialog을 닫는다 */}
  </> /* AWS 로그인에서 여러 요소를 추가 태그 없이 묶는다 */
} /* AwsLoginNotice의 처리 범위를 닫는다 */
