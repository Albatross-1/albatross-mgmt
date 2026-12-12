import { managementFetch } from '../../api/client.ts'
import { Dialog } from '../../components/Dialog'
import { AlertCircle, ArrowRight, Cloud, LoaderCircle, X } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'

type AwsStatus = 'checking' | 'unsupported' | 'connected' | 'unconnected' | 'expired' | 'unavailable'
type AwsConnection = { status: AwsStatus; account?: string }

export function useAwsConnection() {
  const [connection, setConnection] = useState<AwsConnection>({ status: 'checking' })
  const [version, setVersion] = useState(0)
  const activeRequest = useRef<Promise<AwsConnection> | null>(null)
  const lifetime = useRef<AbortController | null>(null)
  const last = useRef<AwsConnection>({ status: 'checking' })
  const connectedBefore = useRef(false)

  const check = useCallback(() => {
    if (activeRequest.current) return activeRequest.current
    const controller = lifetime.current
    if (!controller || controller.signal.aborted) return Promise.resolve(last.current)
    const signal = controller.signal

    async function load(): Promise<AwsConnection> {
      try {
        const response = await managementFetch('/api/team-setup/aws', {
          signal: AbortSignal.any([signal, AbortSignal.timeout(15_000)]),
        })
        if (response.status === 404 || response.status === 405) return { status: 'unsupported' }
        if (!response.ok) return { status: 'unavailable' }
        const data: { connected?: unknown; account?: unknown; session_expired?: unknown } | null = await response.json()
        if (data?.connected === true && typeof data.account === 'string') {
          connectedBefore.current = true
          return { status: 'connected', account: data.account }
        }
        if (data?.connected === false) {
          return { status: data.session_expired === true || connectedBefore.current ? 'expired' : 'unconnected' }
        }
      } catch {
        // A network error does not establish whether the AWS credentials expired.
      }
      return { status: 'unavailable' }
    }

    const request = load().then((next) => {
      if (signal.aborted) return last.current
      const previous = last.current
      if (next.status === 'unavailable' && (previous.status === 'connected' || previous.status === 'unsupported')) return previous
      if (next.status !== previous.status || next.account !== previous.account) {
        if (next.status === 'connected') setVersion((value) => value + 1)
        last.current = next
        setConnection(next)
      }
      return next
    }).finally(() => {
      if (activeRequest.current === request) activeRequest.current = null
    })
    activeRequest.current = request
    return request
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    lifetime.current = controller
    const onVisible = () => { if (!document.hidden) void check() }
    void check()
    const timer = window.setInterval(onVisible, 60_000)
    window.addEventListener('focus', onVisible)
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      controller.abort()
      activeRequest.current = null
      window.clearInterval(timer)
      window.removeEventListener('focus', onVisible)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [check])

  return { ...connection, version, check,
    available: connection.status === 'connected' || connection.status === 'unsupported' }
}

type PopupState =
  | { state: 'waiting' | 'blocked' | 'cancelled' | 'connected' }
  | { state: 'failed'; message?: string }

const noticeText = {
  checking: 'AWS 연결 확인 중',
  unconnected: 'AWS 로그인이 필요합니다.',
  expired: 'AWS 로그인 세션이 만료됐습니다.',
  unavailable: 'AWS 연결을 확인하지 못했습니다.',
} as const

export function AwsLoginNotice({ page, connection }: { page: string; connection: ReturnType<typeof useAwsConnection> }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const popup = useRef<Window | null>(null)
  const channel = useRef<BroadcastChannel | null>(null)
  const [result, setResult] = useState<PopupState>()
  const [announcement, setAnnouncement] = useState('')
  const [retrying, setRetrying] = useState(false)
  const { status, check } = connection
  const waiting = result?.state === 'waiting'
  const returnTo = window.location.pathname + window.location.search + '#' + page
  const fallback = '/setup/aws/?' + new URLSearchParams({ return: returnTo })
  const showNotice = status !== 'connected' && status !== 'unsupported'

  function release(closePopup: boolean) {
    channel.current?.close()
    channel.current = null
    if (closePopup) popup.current?.close()
    popup.current = null
  }

  useEffect(() => () => {
    channel.current?.close()
    popup.current?.close()
  }, [])

  useEffect(() => {
    if (!waiting) return
    const timer = window.setInterval(async () => {
      const opened = popup.current
      const verified = await check()
      if (opened && opened === popup.current && opened.closed && document.hasFocus()
          && (verified.status === 'unconnected' || verified.status === 'expired')) {
        setResult((previous) => previous?.state === 'waiting' ? { state: 'cancelled' } : previous)
      }
    }, 5_000)
    const deadline = window.setTimeout(() => {
      setResult({ state: 'failed', message: '로그인 요청 시간이 지났습니다. 다시 시도하세요.' })
    }, 300_000)
    return () => {
      window.clearInterval(timer)
      window.clearTimeout(deadline)
    }
  }, [waiting, check])

  useEffect(() => {
    if (status !== 'connected' || !dialog.current?.open) return
    release(false)
    setResult({ state: 'connected' })
    setAnnouncement('AWS에 연결했습니다.')
    dialog.current.close()
  }, [status])

  async function retryStatus() {
    setRetrying(true)
    await check()
    setRetrying(false)
  }

  function openPopup() {
    release(true)
    setAnnouncement('')
    if (!dialog.current?.open) dialog.current?.showModal()
    const nonce = window.crypto.randomUUID?.()
    if (!nonce) {
      setResult({ state: 'failed', message: '이 주소에서는 로그인 팝업을 열 수 없습니다.' })
      return
    }
    const url = fallback + '&' + new URLSearchParams({ popup: nonce })
    if (typeof BroadcastChannel === 'function') {
      try {
        const listening = new BroadcastChannel('albatross:aws-login:' + nonce)
        channel.current = listening
        listening.onmessage = ({ data }) => {
          if (channel.current !== listening) return
          if (data?.state === 'connected') {
            void check()
          } else if (data?.state === 'cancelled') {
            setResult({ state: 'cancelled' })
          } else if (data?.state === 'failed') {
            setResult({ state: 'failed', message: typeof data.message === 'string' ? data.message : undefined })
          }
        }
      } catch {
        // The status poll can still confirm a successful connection.
      }
    }

    try {
      popup.current = window.open('about:blank', '_blank', 'popup,width=620,height=760')
      if (!popup.current) throw new Error('Popup unavailable')
      popup.current.sessionStorage.setItem('albatross.aws.popup', nonce)
      popup.current.opener = null
      popup.current.location.replace(url)
      setResult({ state: 'waiting' })
    } catch {
      release(true)
      setResult({ state: 'blocked' })
    }
  }

  function dismiss() {
    release(true)
    if (result?.state === 'waiting' || result?.state === 'cancelled') setAnnouncement('AWS 로그인을 취소했습니다.')
    setResult(undefined)
    window.requestAnimationFrame(() => {
      (trigger.current ?? document.querySelector<HTMLElement>('main h1'))?.focus({ preventScroll: true })
    })
  }

  return <>
    {showNotice && <section className="aws-login-notice" aria-label="AWS 연결">
      {status === 'checking' || retrying ? <LoaderCircle className="aws-login-spinner" size={20} aria-hidden="true" />
        : status === 'unavailable' ? <AlertCircle size={20} aria-hidden="true" /> : <Cloud size={20} aria-hidden="true" />}
      <p role="status"><strong>{noticeText[status]}</strong>
        {status !== 'checking' && <span> AWS 계정의 리소스와 사용량을 보려면 연결이 필요합니다.</span>}</p>
      {status === 'unavailable' ? <button type="button" className="btn btn-outline ops-button" onClick={() => void retryStatus()} disabled={retrying}>다시 확인</button>
        : status !== 'checking' && <button ref={trigger} type="button" className="btn btn-solid ops-button" aria-haspopup="dialog" onClick={openPopup}>AWS 로그인</button>}
    </section>}
    <span className="visually-hidden" role="status">{announcement}</span>
    <Dialog ref={dialog} className="account-dialog aws-login-dialog" aria-labelledby="aws-login-title" onClose={dismiss}>
      <header className="account-heading">
        <div><h2 id="aws-login-title">AWS 연결</h2><p>공식 AWS 화면에서 로그인을 완료하세요.</p></div>
        <button type="button" className="account-close" aria-label="AWS 연결 닫기" onClick={() => dialog.current?.close()}><X size={20} aria-hidden="true" /></button>
      </header>
      <p className="aws-login-dialog-state" role="status">
        {result?.state === 'waiting' && <><LoaderCircle className="aws-login-spinner" size={18} aria-hidden="true" /> AWS 로그인 완료를 기다리고 있습니다.</>}
        {result?.state === 'blocked' && <><AlertCircle size={18} aria-hidden="true" /> 브라우저가 팝업을 차단했습니다.</>}
        {result?.state === 'cancelled' && 'AWS 로그인이 취소됐습니다.'}
        {result?.state === 'failed' && <><AlertCircle size={18} aria-hidden="true" /> {result.message ?? 'AWS 로그인에 실패했습니다.'}</>}
      </p>
      <div className="aws-login-dialog-actions">
        <a className="btn btn-outline ops-button" href={fallback}>이 탭에서 계속 <ArrowRight size={15} aria-hidden="true" /></a>
        {!waiting && <button type="button" className="btn btn-solid ops-button" onClick={openPopup}>다시 시도</button>}
        {waiting && <button type="button" className="btn btn-outline ops-button" onClick={() => dialog.current?.close()}>취소</button>}
      </div>
    </Dialog>
  </>
}
