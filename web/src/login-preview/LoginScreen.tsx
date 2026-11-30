import { ArrowRight, CheckCircle2, Eye, EyeOff, Info, Pause, Play } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import silkVideo from './blue-silk.mp4'
import silkPoster from './blue-silk.webp'

const reducedMotionQuery = '(prefers-reduced-motion: reduce)'
const korean = {
  region: 'Albatross 관리 콘솔', title: '인프라 운영의', titleEnd: '시작점.',
  description: 'AWS와 VMware의 구성, 서비스, 백업을 한곳에서 확인하세요.', heading: '로그인',
  instructions: '운영 계정으로 접속하세요.', identifier: '아이디', password: '비밀번호',
  identifierPlaceholder: '아이디 입력', passwordPlaceholder: '비밀번호 입력',
  missingIdentifier: '아이디를 입력하세요.', missingPassword: '비밀번호를 입력하세요.',
  show: '비밀번호 보기', hide: '비밀번호 숨기기', play: '배경 영상 재생', pause: '배경 영상 일시 정지',
  preview: '화면 시안입니다. 테스트용 정보를 입력하세요.', submitted: '입력 동작을 확인했습니다. 이 시안은 인증에 연결되어 있지 않습니다.',
}
const english = {
  region: 'Albatross Operations Console', title: 'Infrastructure,', titleEnd: 'in focus.',
  description: 'Monitor AWS and VMware from one console.', heading: 'Sign in',
  instructions: 'Use your Albatross account.', identifier: 'Username', password: 'Password',
  identifierPlaceholder: undefined, passwordPlaceholder: undefined,
  missingIdentifier: 'Enter your username.', missingPassword: 'Enter your password.',
  show: 'Show password', hide: 'Hide password', play: 'Play background video', pause: 'Pause background video',
  preview: 'Preview only. Use test credentials.', submitted: 'Form checked. This preview is offline.',
}

const silk = { video: silkVideo, poster: silkPoster, width: 1350, height: 900 }

export type LoginLook = 'silk' | 'water' | 'original' | 'glass'

function MountainScene({ poster }: { poster: string }) {
  return <>
    <img className="login-media login-mountain" src={poster} width="1400" height="791" alt="" fetchPriority="high" />
    <svg className="login-signal" viewBox="0 0 520 224" aria-hidden="true">
      <path className="login-signal-guide" d="M30 191 487 191M118 31V190M437 36V190" />
      <path className="login-signal-route" pathLength="1" d="M88 148C158 146 157 75 238 77S321 144 437 92" />
      <g className="login-signal-points">
        <circle cx="88" cy="148" r="8" /><circle cx="88" cy="148" r="3" />
        <circle cx="437" cy="92" r="8" /><circle cx="437" cy="92" r="3" />
      </g>
    </svg>
  </>
}

function LoginBackdrop({ backdrop, copy }: { backdrop: typeof silk; copy: typeof korean | typeof english }) {
  const video = useRef<HTMLVideoElement>(null)
  const [reducedMotion, setReducedMotion] = useState(() => matchMedia(reducedMotionQuery).matches)
  const [playing, setPlaying] = useState(false)
  const [videoUnavailable, setVideoUnavailable] = useState(false)
  const PlaybackIcon = playing ? Pause : Play

  useEffect(() => {
    const preference = matchMedia(reducedMotionQuery)
    function updateMotion(event: MediaQueryListEvent) {
      setReducedMotion(event.matches)
      if (event.matches) setPlaying(false)
    }
    preference.addEventListener('change', updateMotion)
    return () => preference.removeEventListener('change', updateMotion)
  }, [])

  function togglePlayback() {
    const media = video.current
    if (!media) return
    if (media.paused) {
      void media.play().catch(() => setPlaying(false))
    } else {
      media.pause()
    }
  }

  if (reducedMotion || videoUnavailable) {
    return <img className="login-media" src={backdrop.poster} width={backdrop.width} height={backdrop.height} alt="" />
  }

  const playbackLabel = playing ? copy.pause : copy.play
  return <>
    <video ref={video} className="login-media" src={backdrop.video} poster={backdrop.poster} aria-hidden="true"
      autoPlay muted loop playsInline onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)}
      onError={() => setVideoUnavailable(true)} />
    <button type="button" className="login-playback" onClick={togglePlayback}
      aria-label={playbackLabel} title={playbackLabel}>
      <PlaybackIcon size={16} aria-hidden="true" />
    </button>
  </>
}

export function LoginScreen({ look = 'silk', backdrop = silk, authenticate, renderRecovery }: {
  look?: LoginLook
  backdrop?: typeof silk
  authenticate?: (username: string, password: string) => Promise<void>
  renderRecovery?: (onReset: () => void) => ReactNode
}) {
  const copy = look === 'original' ? korean : english
  const identifier = useRef<HTMLInputElement>(null)
  const password = useRef<HTMLInputElement>(null)
  const [passwordVisible, setPasswordVisible] = useState(false)
  const [error, setError] = useState<{ field: 'identifier' | 'password'; message: string }>()
  const [previewed, setPreviewed] = useState(false)
  const [pending, setPending] = useState(false)
  const [authError, setAuthError] = useState('')
  const [resetComplete, setResetComplete] = useState(false)
  const VisibilityIcon = passwordVisible ? EyeOff : Eye

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending) return
    const accountField = identifier.current
    const passwordField = password.current
    if (!accountField || !passwordField) return

    if (!accountField.value.trim()) {
      setError({ field: 'identifier', message: copy.missingIdentifier })
      accountField.focus()
      return
    }
    if (!passwordField.value) {
      setError({ field: 'password', message: copy.missingPassword })
      passwordField.focus()
      return
    }

    setError(undefined)
    setAuthError('')
    setResetComplete(false)
    if (!authenticate) {
      passwordField.value = ''
      setPasswordVisible(false)
      setPreviewed(true)
      return
    }

    setPending(true)
    try {
      await authenticate(accountField.value.trim(), passwordField.value)
    } catch (error) {
      passwordField.value = ''
      setPasswordVisible(false)
      setAuthError(error instanceof Error ? error.message : 'Couldn’t sign in. Try again.')
      passwordField.focus()
    } finally {
      setPending(false)
    }
  }

  function edit(field: 'identifier' | 'password') {
    if (error?.field === field) setError(undefined)
    if (previewed) setPreviewed(false)
    if (authError) setAuthError('')
  }

  return <main className={`login-frame login-frame--${look}`} lang={look === 'original' ? 'ko' : 'en'}>
    <section className="login-scene" aria-label={copy.region}>
      {look === 'original' ? <MountainScene poster={backdrop.poster} /> : <LoginBackdrop backdrop={backdrop} copy={copy} />}
      <div className="login-scrim" aria-hidden="true" />

      <div className="login-wordmark">
        <span className="login-emblem"><img src="/albatross.svg" alt="" width="23" height="20" /></span>
        <span>Albatross</span>
      </div>

      <div className="login-scene-copy">
        <p className="login-scene-title">{copy.title}<br />{copy.titleEnd}</p>
        <p className="login-scene-description">{copy.description}</p>
      </div>
    </section>

    <section className="login-access" aria-labelledby="login-title">
      <div className="login-access-content">
        <header className="login-access-heading">
          <h1 id="login-title">{copy.heading}</h1>
          <p>{copy.instructions}</p>
        </header>

        <form noValidate onSubmit={submit} autoComplete={authenticate ? 'on' : 'off'} aria-busy={pending}>
          <div className="login-field">
            <label htmlFor="login-identifier">{copy.identifier}</label>
            <div className="login-control">
              <input ref={identifier} id="login-identifier" type="text" placeholder={copy.identifierPlaceholder}
                readOnly={pending} autoComplete={authenticate ? 'username' : 'off'}
                autoCapitalize="none" spellCheck={false} aria-required="true" aria-invalid={error?.field === 'identifier'}
                aria-describedby={error?.field === 'identifier' ? 'login-error' : undefined} onChange={() => edit('identifier')} />
            </div>
            {error?.field === 'identifier' && <p id="login-error" className="login-error" role="alert">{error.message}</p>}
          </div>

          <div className="login-field">
            <label htmlFor="login-password">{copy.password}</label>
            <div className="login-control login-password">
              <input ref={password} id="login-password" type={passwordVisible ? 'text' : 'password'} placeholder={copy.passwordPlaceholder}
                readOnly={pending} autoComplete={authenticate ? 'current-password' : 'off'} aria-required="true" aria-invalid={error?.field === 'password'}
                aria-describedby={error?.field === 'password' ? 'login-error' : undefined} onChange={() => edit('password')} />
              <button type="button" aria-label={passwordVisible ? copy.hide : copy.show}
                onClick={() => setPasswordVisible((visible) => !visible)}>
                <VisibilityIcon size={19} aria-hidden="true" />
              </button>
            </div>
            {error?.field === 'password' && <p id="login-error" className="login-error" role="alert">{error.message}</p>}
          </div>

          {authError && <p className="login-error" role="alert">{authError}</p>}
          <button className="login-submit" type="submit" disabled={pending}>
            <span>{pending ? 'Signing in…' : copy.heading}</span><ArrowRight size={19} aria-hidden="true" />
          </button>
        </form>

        {renderRecovery?.(() => {
          if (password.current) password.current.value = ''
          setPasswordVisible(false)
          setError(undefined)
          setAuthError('')
          setResetComplete(true)
          identifier.current?.focus()
        })}
        {resetComplete && <p className="account-notice" role="status" lang="ko">비밀번호를 바꿨습니다. 새 비밀번호로 로그인하세요.</p>}

        {!authenticate && <p className="login-preview-note" role="status" data-tested={previewed}>
          {previewed ? <CheckCircle2 size={16} aria-hidden="true" /> : <Info size={16} aria-hidden="true" />}
          {previewed ? copy.submitted : copy.preview}
        </p>}
      </div>
    </section>
  </main>
}
