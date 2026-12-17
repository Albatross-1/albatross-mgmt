import { ArrowRight, CheckCircle2, Eye, EyeOff, Info, Pause, Play } from 'lucide-react' /* 로그인에 쓸 아이콘을 선택한다 */
import { useEffect, useRef, useState } from 'react' /* 로그인에 필요한 React 기능을 불러온다 */
import type { FormEvent, ReactNode } from 'react' /* react에서 타입 정보만 가져온다 */
import silkVideo from './blue-silk.mp4' /* 로그인에 필요한 blue-silk.mp4 모듈을 불러온다 */
import silkPoster from './blue-silk.webp' /* 로그인에 필요한 blue-silk.webp 모듈을 불러온다 */

const reducedMotionQuery = '(prefers-reduced-motion: reduce)' /* 로그인의 reducedMotionQuery를 정한다 */
const korean = { /* 로그인의 korean을 정한다 */
  region: 'Albatross 관리 콘솔', title: '인프라 운영의', titleEnd: '시작점.', /* 리전 값에 표시할 문구를 연결한다 */
  description: 'AWS와 VMware의 구성, 서비스, 백업을 한곳에서 확인하세요.', heading: '로그인', /* 설명 값에 표시할 문구를 연결한다 */
  instructions: '운영 계정으로 접속하세요.', identifier: '아이디', password: '비밀번호', /* instructions 값에 표시할 문구를 연결한다 */
  identifierPlaceholder: '아이디 입력', passwordPlaceholder: '비밀번호 입력', /* identifierPlaceholder 값에 표시할 문구를 연결한다 */
  missingIdentifier: '아이디를 입력하세요.', missingPassword: '비밀번호를 입력하세요.', /* 누락된 식별자 값에 표시할 문구를 연결한다 */
  show: '비밀번호 보기', hide: '비밀번호 숨기기', play: '배경 영상 재생', pause: '배경 영상 일시 정지', /* show 값에 표시할 문구를 연결한다 */
  preview: '화면 시안입니다. 테스트용 정보를 입력하세요.', submitted: '입력 동작을 확인했습니다. 이 시안은 인증에 연결되어 있지 않습니다.', /* 미리보기 값에 표시할 문구를 연결한다 */
} /* 로그인의 처리 범위를 닫는다 */
const english = { /* 로그인의 english을 정한다 */
  region: 'Albatross Operations Console', title: 'Infrastructure,', titleEnd: 'in focus.', /* 리전 항목에 대응하는 값을 지정한다 */
  description: 'Monitor AWS and VMware from one console.', heading: 'Sign in', /* 설명 항목에 대응하는 값을 지정한다 */
  instructions: 'Use your Albatross account.', identifier: 'Username', password: 'Password', /* instructions 항목에 대응하는 값을 지정한다 */
  identifierPlaceholder: undefined, passwordPlaceholder: undefined, /* identifierPlaceholder 항목에 대응하는 값을 지정한다 */
  missingIdentifier: 'Enter your username.', missingPassword: 'Enter your password.', /* 누락된 식별자 항목에 대응하는 값을 지정한다 */
  show: 'Show password', hide: 'Hide password', play: 'Play background video', pause: 'Pause background video', /* show 항목에 대응하는 값을 지정한다 */
  preview: 'Preview only. Use test credentials.', submitted: 'Form checked. This preview is offline.', /* 미리보기 항목에 대응하는 값을 지정한다 */
} /* 로그인의 처리 범위를 닫는다 */

const silk = { video: silkVideo, poster: silkPoster, width: 1350, height: 900 } /* 로그인의 silk을 정한다 */

export type LoginLook = 'silk' | 'water' | 'original' | 'glass' /* 로그인에서 사용할 LoginLook 타입을 정의한다 */

function MountainScene({ poster }: { poster: string }) { /* 로그인의 MountainScene를 화면에 구성한다 */
  return <>{/* 로그인에 표시할 요소를 반환한다 */}
    <img className="login-media login-mountain" src={poster} width="1400" height="791" alt="" fetchPriority="high" />{/* 로그인 img을 배치한다 */}
    <svg className="login-signal" viewBox="0 0 520 224" aria-hidden="true">{/* 로그인의 장식 요소를 화면 읽기 순서에서 뺀다 */}
      <path className="login-signal-guide" d="M30 191 487 191M118 31V190M437 36V190" />{/* 로그인 경로를 배치한다 */}
      <path className="login-signal-route" pathLength="1" d="M88 148C158 146 157 75 238 77S321 144 437 92" />{/* 로그인 경로를 배치한다 */}
      <g className="login-signal-points">{/* 로그인 도형 그룹을 배치한다 */}
        <circle cx="88" cy="148" r="8" /><circle cx="88" cy="148" r="3" />{/* 로그인 circle를 배치한다 */}
        <circle cx="437" cy="92" r="8" /><circle cx="437" cy="92" r="3" />{/* 로그인 circle를 배치한다 */}
      </g>{/* 로그인 도형 그룹을 닫는다 */}
    </svg>{/* 로그인 벡터 그림을 닫는다 */}
  </> /* 로그인에서 여러 요소를 추가 태그 없이 묶는다 */
} /* MountainScene의 처리 범위를 닫는다 */

function LoginBackdrop({ backdrop, copy }: { backdrop: typeof silk; copy: typeof korean | typeof english }) { /* 로그인의 LoginBackdrop을 화면에 구성한다 */
  const video = useRef<HTMLVideoElement>(null) /* 렌더링 사이에 video를 보관할 참조를 만든다 */
  const [reducedMotion, setReducedMotion] = useState(() => matchMedia(reducedMotionQuery).matches) /* reducedMotion을 화면 상태로 두고 갱신 함수를 받는다 */
  const [playing, setPlaying] = useState(false) /* playing을 화면 상태로 두고 갱신 함수를 받는다 */
  const [videoUnavailable, setVideoUnavailable] = useState(false) /* videoUnavailable를 화면 상태로 두고 갱신 함수를 받는다 */
  const PlaybackIcon = playing ? Pause : Play /* 조건에 맞춰 PlaybackIcon을 선택한다 */

  useEffect(() => { /* 로그인 상태와 외부 동작을 동기화한다 */
    const preference = matchMedia(reducedMotionQuery) /* matchMedia 호출 결과를 preference 값으로 사용한다 */
    function updateMotion(event: MediaQueryListEvent) { /* 로그인에서 motion을 갱신한다 */
      setReducedMotion(event.matches) /* ReducedMotion을 새 상태로 갱신한다 */
      if (event.matches) setPlaying(false) /* event.matches 조건에 따라 로그인 처리를 나눈다 */
    } /* updateMotion의 처리 범위를 닫는다 */
    preference.addEventListener('change', updateMotion) /* 로그인에서 처리할 브라우저 이벤트를 등록한다 */
    return () => preference.removeEventListener('change', updateMotion) /* 더 이상 필요 없는 로그인 이벤트 연결을 해제한다 */
  }, []) /* 로그인에서 같은 작업을 매번 다시 만들지 않는다 */

  function togglePlayback() { /* 로그인에서 playback을 전환한다 */
    const media = video.current /* 로그인의 media를 정한다 */
    if (!media) return /* media 조건이 성립하지 않는 경우를 처리한다 */
    if (media.paused) { /* media.paused 조건에 따라 로그인 처리를 나눈다 */
      void media.play().catch(() => setPlaying(false)) /* 로그인 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
    } else { /* 로그인에서 앞 조건에 해당하지 않는 경우를 처리한다 */
      media.pause() /* 로그인에서 pause를 호출한다 */
    } /* togglePlayback의 처리 범위를 닫는다 */
  } /* togglePlayback의 처리 범위를 닫는다 */

  if (reducedMotion || videoUnavailable) { /* reducedMotion 조건에 따라 로그인 처리를 나눈다 */
    return <img className="login-media" src={backdrop.poster} width={backdrop.width} height={backdrop.height} alt="" /> /* 로그인 img을 배치한다 */
  } /* LoginBackdrop의 처리 범위를 닫는다 */

  const playbackLabel = playing ? copy.pause : copy.play /* 조건에 맞춰 playbackLabel을 선택한다 */
  return <>{/* 로그인에 표시할 요소를 반환한다 */}
    <video ref={video} className="login-media" src={backdrop.video} poster={backdrop.poster} aria-hidden="true" /* 로그인의 장식 요소를 화면 읽기 순서에서 뺀다 */
      autoPlay muted loop playsInline onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)} /* 로그인에서 사용할 콜백의 입력과 동작을 지정한다 */
      onError={() => setVideoUnavailable(true)} />{/* onError을 하위 컴포넌트에 전달한다 */}
    <button type="button" className="login-playback" onClick={togglePlayback} /* 로그인 작업 버튼을 화면에 배치한다 */
      aria-label={playbackLabel} title={playbackLabel}>{/* 로그인에서 보조 기기가 읽을 이름을 지정한다 */}
      <PlaybackIcon size={16} aria-hidden="true" />{/* 로그인의 장식 요소를 화면 읽기 순서에서 뺀다 */}
    </button>{/* 로그인 버튼을 닫는다 */}
  </> /* 로그인에서 여러 요소를 추가 태그 없이 묶는다 */
} /* LoginBackdrop의 처리 범위를 닫는다 */

export function LoginScreen({ look = 'silk', backdrop = silk, authenticate, renderRecovery }: { /* 로그인의 LoginScreen을 화면에 구성한다 */
  look?: LoginLook /* look 항목에 대응하는 값을 지정한다 */
  backdrop?: typeof silk /* backdrop 항목에 대응하는 값을 지정한다 */
  authenticate?: (username: string, password: string) => Promise<void> /* authenticate 호출에 필요한 인수를 정한다 */
  renderRecovery?: (onReset: () => void) => ReactNode /* renderRecovery 호출에 필요한 인수를 정한다 */
}) { /* LoginScreen의 처리 단계를 마친다 */
  const copy = look === 'original' ? korean : english /* copy 값을 결정할 조건을 비교한다 */
  const identifier = useRef<HTMLInputElement>(null) /* 렌더링 사이에 식별자를 보관할 참조를 만든다 */
  const password = useRef<HTMLInputElement>(null) /* 렌더링 사이에 비밀번호를 보관할 참조를 만든다 */
  const [passwordVisible, setPasswordVisible] = useState(false) /* 비밀번호 표시 여부를 화면 상태로 두고 갱신 함수를 받는다 */
  const [error, setError] = useState<{ field: 'identifier' | 'password'; message: string }>() /* 오류를 화면 상태로 두고 갱신 함수를 받는다 */
  const [previewed, setPreviewed] = useState(false) /* previewed를 화면 상태로 두고 갱신 함수를 받는다 */
  const [pending, setPending] = useState(false) /* 대기 중인을 화면 상태로 두고 갱신 함수를 받는다 */
  const [authError, setAuthError] = useState('') /* 인증 오류를 화면 상태로 두고 갱신 함수를 받는다 */
  const [resetComplete, setResetComplete] = useState(false) /* resetComplete를 화면 상태로 두고 갱신 함수를 받는다 */
  const VisibilityIcon = passwordVisible ? EyeOff : Eye /* 조건에 맞춰 VisibilityIcon을 선택한다 */

  async function submit(event: FormEvent<HTMLFormElement>) { /* 이벤트를 받아 로그인의 submit 작업을 처리한다 */
    event.preventDefault() /* 로그인에서 preventDefault을 호출한다 */
    if (pending) return /* 대기 중인 조건에 따라 로그인 처리를 나눈다 */
    const accountField = identifier.current /* 로그인의 accountField를 정한다 */
    const passwordField = password.current /* 로그인의 passwordField를 정한다 */
    if (!accountField || !passwordField) return /* accountField 조건이 성립하지 않는 경우를 처리한다 */

    if (!accountField.value.trim()) { /* accountField.value.trim 조건이 성립하지 않는 경우를 처리한다 */
      setError({ field: 'identifier', message: copy.missingIdentifier }) /* 오류를 새 상태로 갱신한다 */
      accountField.focus() /* 로그인에서 focus을 호출한다 */
      return /* 로그인 처리를 여기서 끝낸다 */
    } /* submit의 처리 범위를 닫는다 */
    if (!passwordField.value) { /* passwordField.value 조건이 성립하지 않는 경우를 처리한다 */
      setError({ field: 'password', message: copy.missingPassword }) /* 오류를 새 상태로 갱신한다 */
      passwordField.focus() /* 로그인에서 focus을 호출한다 */
      return /* 로그인 처리를 여기서 끝낸다 */
    } /* submit의 처리 범위를 닫는다 */

    setError(undefined) /* 오류를 새 상태로 갱신한다 */
    setAuthError('') /* 인증 오류를 새 상태로 갱신한다 */
    setResetComplete(false) /* ResetComplete를 새 상태로 갱신한다 */
    if (!authenticate) { /* authenticate 조건이 성립하지 않는 경우를 처리한다 */
      passwordField.value = '' /* 로그인의 passwordField.value를 정한다 */
      setPasswordVisible(false) /* 비밀번호 표시 여부를 새 상태로 갱신한다 */
      setPreviewed(true) /* Previewed를 새 상태로 갱신한다 */
      return /* 로그인 처리를 여기서 끝낸다 */
    } /* submit의 처리 범위를 닫는다 */

    setPending(true) /* 대기 중인을 새 상태로 갱신한다 */
    try { /* 로그인 작업 중 발생할 예외를 이 범위에서 처리한다 */
      await authenticate(accountField.value.trim(), passwordField.value) /* 로그인에서 authenticate를 호출한다 */
    } catch (error) { /* 로그인에서 처리 중 발생한 오류를 받아 처리한다 */
      passwordField.value = '' /* 로그인의 passwordField.value를 정한다 */
      setPasswordVisible(false) /* 비밀번호 표시 여부를 새 상태로 갱신한다 */
      setAuthError(error instanceof Error ? error.message : 'Couldn’t sign in. Try again.') /* 인증 오류를 새 상태로 갱신한다 */
      passwordField.focus() /* 로그인에서 focus을 호출한다 */
    } finally { /* 로그인 성공 여부와 관계없이 마무리한다 */
      setPending(false) /* 대기 중인을 새 상태로 갱신한다 */
    } /* submit의 처리 범위를 닫는다 */
  } /* submit의 처리 범위를 닫는다 */

  function edit(field: 'identifier' | 'password') { /* field를 받아 로그인의 edit 작업을 처리한다 */
    if (error?.field === field) setError(undefined) /* 오류 값이 있는지 확인한다 */
    if (previewed) setPreviewed(false) /* previewed 조건에 따라 로그인 처리를 나눈다 */
    if (authError) setAuthError('') /* 인증 오류 조건에 따라 로그인 처리를 나눈다 */
  } /* edit의 처리 범위를 닫는다 */

  return <main className={`login-frame login-frame--${look}`} lang={look === 'original' ? 'ko' : 'en'}>{/* 로그인 본문을 배치한다 */}
    <section className="login-scene" aria-label={copy.region}>{/* 로그인 구역을 배치한다 */}
      {look === 'original' ? <MountainScene poster={backdrop.poster} /> : <LoginBackdrop backdrop={backdrop} copy={copy} />}{/* 표시 조건에 맞는 로그인 내용만 렌더링한다 */}
      <div className="login-scrim" aria-hidden="true" />{/* 로그인의 장식 요소를 화면 읽기 순서에서 뺀다 */}

      <div className="login-wordmark">{/* 로그인 영역을 배치한다 */}
        <span className="login-emblem"><img src="/albatross.svg" alt="" width="23" height="20" /></span>{/* 로그인 문구를 배치한다 */}
        <span>Albatross</span>{/* 로그인 문구를 배치한다 */}
      </div>{/* 로그인 영역을 닫는다 */}

      <div className="login-scene-copy">{/* 로그인 영역을 배치한다 */}
        <p className="login-scene-title">{copy.title}<br />{copy.titleEnd}</p>{/* copy.title를 문단에 표시한다 */}
        <p className="login-scene-description">{copy.description}</p>{/* copy.description을 문단에 표시한다 */}
      </div>{/* 로그인 영역을 닫는다 */}
    </section>{/* 로그인 구역을 닫는다 */}

    <section className="login-access" aria-labelledby="login-title">{/* 로그인 구역을 배치한다 */}
      <div className="login-access-content">{/* 로그인 영역을 배치한다 */}
        <header className="login-access-heading">{/* 로그인 머리글을 배치한다 */}
          <h1 id="login-title">{copy.heading}</h1>{/* 로그인 화면 제목을 배치한다 */}
          <p>{copy.instructions}</p>{/* copy.instructions을 문단에 표시한다 */}
        </header>{/* 로그인 머리글을 닫는다 */}

        <form noValidate onSubmit={submit} autoComplete={authenticate ? 'on' : 'off'} aria-busy={pending}>{/* 로그인 입력 양식을 배치한다 */}
          <div className="login-field">{/* 로그인 영역을 배치한다 */}
            <label htmlFor="login-identifier">{copy.identifier}</label>{/* 로그인 입력 안내를 배치한다 */}
            <div className="login-control">{/* 로그인 영역을 배치한다 */}
              <input ref={identifier} id="login-identifier" type="text" placeholder={copy.identifierPlaceholder} /* 로그인 입력란을 배치한다 */
                readOnly={pending} autoComplete={authenticate ? 'username' : 'off'} /* readOnly를 하위 컴포넌트에 전달한다 */
                autoCapitalize="none" spellCheck={false} aria-required="true" aria-invalid={error?.field === 'identifier'} /* autoCapitalize 값을 결정할 조건을 비교한다 */
                aria-describedby={error?.field === 'identifier' ? 'login-error' : undefined} onChange={() => edit('identifier')} />{/* 로그인에서 접근성 상태를 보조 기기에 전달한다 */}
            </div>{/* 로그인 영역을 닫는다 */}
            {error?.field === 'identifier' && <p id="login-error" className="login-error" role="alert">{error.message}</p>}{/* 표시 조건에 맞는 로그인 내용만 렌더링한다 */}
          </div>{/* 로그인 영역을 닫는다 */}

          <div className="login-field">{/* 로그인 영역을 배치한다 */}
            <label htmlFor="login-password">{copy.password}</label>{/* 로그인 입력 안내를 배치한다 */}
            <div className="login-control login-password">{/* 로그인 영역을 배치한다 */}
              <input ref={password} id="login-password" type={passwordVisible ? 'text' : 'password'} placeholder={copy.passwordPlaceholder} /* 로그인 입력란을 배치한다 */
                readOnly={pending} autoComplete={authenticate ? 'current-password' : 'off'} aria-required="true" aria-invalid={error?.field === 'password'} /* readOnly를 하위 컴포넌트에 전달한다 */
                aria-describedby={error?.field === 'password' ? 'login-error' : undefined} onChange={() => edit('password')} />{/* 로그인에서 접근성 상태를 보조 기기에 전달한다 */}
              <button type="button" aria-label={passwordVisible ? copy.hide : copy.show} /* 로그인 작업 버튼을 화면에 배치한다 */
                onClick={() => setPasswordVisible((visible) => !visible)}>{/* 로그인에서 클릭할 때 처리할 작업을 연결한다 */}
                <VisibilityIcon size={19} aria-hidden="true" />{/* 로그인의 장식 요소를 화면 읽기 순서에서 뺀다 */}
              </button>{/* 로그인 버튼을 닫는다 */}
            </div>{/* 로그인 영역을 닫는다 */}
            {error?.field === 'password' && <p id="login-error" className="login-error" role="alert">{error.message}</p>}{/* 표시 조건에 맞는 로그인 내용만 렌더링한다 */}
          </div>{/* 로그인 영역을 닫는다 */}

          {authError && <p className="login-error" role="alert">{authError}</p>}{/* 표시 조건에 맞는 로그인 내용만 렌더링한다 */}
          <button className="login-submit" type="submit" disabled={pending}>{/* 로그인 작업 버튼을 화면에 배치한다 */}
            <span>{pending ? 'Signing in…' : copy.heading}</span><ArrowRight size={19} aria-hidden="true" />{/* 로그인의 장식 요소를 화면 읽기 순서에서 뺀다 */}
          </button>{/* 로그인 버튼을 닫는다 */}
        </form>{/* 로그인 입력 양식을 닫는다 */}

        {renderRecovery?.(() => { /* 표시 조건에 맞는 로그인 내용만 렌더링한다 */
          if (password.current) password.current.value = '' /* password.current 조건에 따라 로그인 처리를 나눈다 */
          setPasswordVisible(false) /* 비밀번호 표시 여부를 새 상태로 갱신한다 */
          setError(undefined) /* 오류를 새 상태로 갱신한다 */
          setAuthError('') /* 인증 오류를 새 상태로 갱신한다 */
          setResetComplete(true) /* ResetComplete를 새 상태로 갱신한다 */
          identifier.current?.focus() /* 식별자를 LoginScreen 처리에 사용한다 */
        })}{/* LoginScreen의 처리 범위를 닫는다 */}
        {resetComplete && <p className="account-notice" role="status" lang="ko">비밀번호를 바꿨습니다. 새 비밀번호로 로그인하세요.</p>}{/* 표시 조건에 맞는 로그인 내용만 렌더링한다 */}

        {!authenticate && <p className="login-preview-note" role="status" data-tested={previewed}>{/* 표시 조건에 맞는 로그인 내용만 렌더링한다 */}
          {previewed ? <CheckCircle2 size={16} aria-hidden="true" /> : <Info size={16} aria-hidden="true" />}{/* 표시 조건에 맞는 로그인 내용만 렌더링한다 */}
          {previewed ? copy.submitted : copy.preview}{/* 표시 조건에 맞는 로그인 내용만 렌더링한다 */}
        </p>}{/* 로그인 문단을 닫는다 */}
      </div>{/* 로그인 영역을 닫는다 */}
    </section>{/* 로그인 구역을 닫는다 */}
  </main> /* 로그인 본문을 닫는다 */
} /* LoginScreen의 처리 범위를 닫는다 */
