import { lazy, Suspense, useEffect, useRef, useState } from 'react' /* 운영 로그인에 필요한 React 기능을 불러온다 */
import { AccountControl } from './features/auth/AccountControl' /* 운영 로그인에 필요한 AccountControl 모듈을 불러온다 */
import { AuthError, getSession, signIn, signOut } from './features/auth/authApi' /* 운영 로그인에 필요한 authApi 모듈을 불러온다 */
import type { Session } from './features/auth/authApi' /* authApi에서 타입 정보만 가져온다 */
import { PasswordRecovery } from './features/auth/PasswordRecovery' /* 운영 로그인에 필요한 PasswordRecovery 모듈을 불러온다 */
import { LoginScreen } from './login-preview/LoginScreen' /* 운영 로그인에 필요한 LoginScreen 모듈을 불러온다 */
import './login-preview/login.css' /* 운영 로그인 화면에 login.css 스타일을 적용한다 */
import './auth.css' /* 운영 로그인 화면에 auth.css 스타일을 적용한다 */

function loadDashboard() { return import('./ProdApp') } /* 운영 로그인에서 dashboard를 불러온다 */
const Dashboard = lazy(loadDashboard) /* lazy 호출 결과를 Dashboard 값으로 사용한다 */

export default function ProductionEntry() { /* 운영 로그인의 ProductionEntry를 화면에 구성한다 */
  const [session, setSession] = useState<Session | null>() /* 세션을 화면 상태로 두고 갱신 함수를 받는다 */
  const [unavailable, setUnavailable] = useState(false) /* unavailable를 화면 상태로 두고 갱신 함수를 받는다 */
  const [attempt, setAttempt] = useState(0) /* attempt을 화면 상태로 두고 갱신 함수를 받는다 */
  const [entering, setEntering] = useState(false) /* entering을 화면 상태로 두고 갱신 함수를 받는다 */
  const login = useRef<HTMLDivElement>(null) /* 렌더링 사이에 login을 보관할 참조를 만든다 */
  const dashboard = useRef<HTMLDivElement>(null) /* 렌더링 사이에 dashboard를 보관할 참조를 만든다 */
  const sessionVersion = useRef(0) /* 렌더링 사이에 세션 버전을 보관할 참조를 만든다 */

  useEffect(() => { /* 운영 로그인 상태와 외부 동작을 동기화한다 */
    const controller = new AbortController() /* 운영 로그인 요청을 취소할 제어 객체를 만든다 */
    getSession(controller.signal).then((result) => { /* 운영 로그인에서 getSession을 호출한다 */
      if (!controller.signal.aborted) setSession(result) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    }).catch(() => { /* 운영 로그인 비동기 요청이 실패한 경우를 처리한다 */
      if (!controller.signal.aborted) setUnavailable(true) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    }) /* ProductionEntry의 처리 범위를 닫는다 */
    return () => controller.abort() /* 이전 운영 로그인 요청을 중단한다 */
  }, [attempt]) /* 운영 로그인에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  const username = session?.username /* 운영 로그인의 사용자 이름을 정한다 */
  useEffect(() => { /* 운영 로그인 상태와 외부 동작을 동기화한다 */
    if (!username) return /* 사용자 이름 조건이 성립하지 않는 경우를 처리한다 */
    const controller = new AbortController() /* 운영 로그인 요청을 취소할 제어 객체를 만든다 */
    let checking = false /* checking을 거짓으로 설정한다 */
    async function check() { /* 운영 로그인에서 check을 호출할 때 필요한 입력과 처리 순서를 정의한다 */
      if (checking || document.hidden) return /* checking 조건에 따라 운영 로그인 처리를 나눈다 */
      checking = true /* checking을 참으로 설정한다 */
      const startedAt = sessionVersion.current /* 운영 로그인의 시작 시각을 정한다 */
      try { /* 운영 로그인 작업 중 발생할 예외를 이 범위에서 처리한다 */
        const current = await getSession(controller.signal) /* 비동기 작업을 마친 뒤 현재를 받는다 */
        if (!controller.signal.aborted && startedAt === sessionVersion.current) { /* 취소되지 않은 요청만 후속 처리를 진행한다 */
          if (!current) setEntering(false) /* 현재 조건이 성립하지 않는 경우를 처리한다 */
          setSession(current) /* 세션을 새 상태로 갱신한다 */
        } /* check의 처리 범위를 닫는다 */
      } catch { /* 운영 로그인에서 처리 중 발생한 오류를 받아 처리한다 */
        // An unavailable API does not establish that the server revoked this session.
      } finally { /* 운영 로그인 성공 여부와 관계없이 마무리한다 */
        checking = false /* checking을 거짓으로 설정한다 */
      } /* check의 처리 범위를 닫는다 */
    } /* check의 처리 범위를 닫는다 */
    const timer = window.setInterval(check, 30_000) /* setInterval 호출 결과를 타이머 값으로 사용한다 */
    window.addEventListener('focus', check) /* 운영 로그인에서 처리할 브라우저 이벤트를 등록한다 */
    document.addEventListener('visibilitychange', check) /* 운영 로그인에서 처리할 브라우저 이벤트를 등록한다 */
    return () => { /* 운영 로그인 의존 값이 바뀌거나 화면을 떠날 때 정리한다 */
      controller.abort() /* 이전 운영 로그인 요청을 중단한다 */
      window.clearInterval(timer) /* 기존 운영 로그인 예약을 취소해 중복 실행을 막는다 */
      window.removeEventListener('focus', check) /* 더 이상 필요 없는 운영 로그인 이벤트 연결을 해제한다 */
      document.removeEventListener('visibilitychange', check) /* 더 이상 필요 없는 운영 로그인 이벤트 연결을 해제한다 */
    } /* ProductionEntry의 처리 범위를 닫는다 */
  }, [username]) /* 운영 로그인에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useEffect(() => { /* 운영 로그인 상태와 외부 동작을 동기화한다 */
    if (!entering || !username) return /* entering 조건이 성립하지 않는 경우를 처리한다 */
    dashboard.current?.focus({ preventScroll: true }) /* dashboard를 ProductionEntry 처리에 사용한다 */
  }, [entering, username]) /* 운영 로그인에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  async function authenticate(username: string, password: string) { /* 사용자 이름, 비밀번호를 받아 운영 로그인의 authenticate 작업을 처리한다 */
    // Warm the view while the server checks the credentials.
    const ready = loadDashboard().then(() => true, () => false) /* 준비 여부 값을 결정할 조건을 비교한다 */
    try { /* 운영 로그인 작업 중 발생할 예외를 이 범위에서 처리한다 */
      await signIn(username, password) /* 운영 로그인에서 signIn을 호출한다 */
    } catch (error) { /* 운영 로그인에서 처리 중 발생한 오류를 받아 처리한다 */
      if (error instanceof AuthError && [401, 422].includes(error.status)) { /* 오류 조건에 따라 운영 로그인 처리를 나눈다 */
        throw new Error('The username or password is incorrect.') /* 운영 로그인 오류를 호출한 곳에 전달한다 */
      } /* authenticate의 처리 범위를 닫는다 */
      if (error instanceof AuthError && error.status === 429) { /* 오류 값이 비교 기준과 일치하는지 확인한다 */
        throw new Error('Too many attempts. Wait a moment and try again.') /* 운영 로그인 오류를 호출한 곳에 전달한다 */
      } /* authenticate의 처리 범위를 닫는다 */
      throw new Error('Sign-in is temporarily unavailable. Try again.') /* 운영 로그인 오류를 호출한 곳에 전달한다 */
    } /* authenticate의 처리 범위를 닫는다 */

    const confirmed = await getSession().catch(() => null) /* 비동기 작업을 마친 뒤 confirmed를 받는다 */
    if (!confirmed) throw new Error('Couldn’t start a session. Check that cookies are enabled and try again.') /* confirmed 조건이 성립하지 않는 경우를 처리한다 */
    if (!(await ready)) throw new Error('The dashboard couldn’t load. Reload the page to continue.') /* await 조건이 성립하지 않는 경우를 처리한다 */

    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches /* matchMedia 호출 결과를 reduced 값으로 사용한다 */
    const duration = reduced ? 80 : 170 /* 조건에 맞춰 경과 시간을 선택한다 */
    const exit = login.current?.animate?.([{ opacity: 1 }, { opacity: 0 }], { /* 운영 로그인의 exit을 정한다 */
      duration, easing: 'ease-out', fill: 'forwards', /* 경과 시간을 관련 항목에 포함한다 */
    }) /* authenticate의 처리 범위를 닫는다 */
    if (exit) { /* exit 조건에 따라 운영 로그인 처리를 나눈다 */
      let deadline: number | undefined /* let을 authenticate 처리에 사용한다 */
      const fallback = new Promise<void>((resolve) => { deadline = window.setTimeout(resolve, duration + 100) }) /* fallback 타이머로 다음 처리를 예약한다 */
      await Promise.race([exit.finished.catch(() => undefined), fallback]) /* 운영 로그인에서 race를 호출한다 */
      window.clearTimeout(deadline) /* 기존 운영 로그인 예약을 취소해 중복 실행을 막는다 */
    } /* authenticate의 처리 범위를 닫는다 */
    setEntering(true) /* Entering을 새 상태로 갱신한다 */
    setSession(confirmed) /* 세션을 새 상태로 갱신한다 */
  } /* authenticate의 처리 범위를 닫는다 */

  async function logout() { /* 운영 로그인에서 logout 작업을 처리한다 */
    sessionVersion.current++ /* 세션 버전을 logout 처리에 사용한다 */
    try { /* 운영 로그인 작업 중 발생할 예외를 이 범위에서 처리한다 */
      await signOut() /* 운영 로그인에서 signOut을 호출한다 */
    } catch (error) { /* 운영 로그인에서 처리 중 발생한 오류를 받아 처리한다 */
      if (!(error instanceof AuthError) || error.status !== 401) throw error /* 오류 값이 비교 기준과 일치하는지 확인한다 */
    } /* logout의 처리 범위를 닫는다 */
    const url = new URL(window.location.href) /* 운영 로그인의 URL을 정한다 */
    url.hash = 'home' /* 운영 로그인의 url.hash을 정한다 */
    window.history.replaceState(window.history.state, '', url) /* 운영 로그인에서 replaceState를 호출한다 */
    setEntering(false) /* Entering을 새 상태로 갱신한다 */
    setSession(null) /* 세션을 새 상태로 갱신한다 */
  } /* logout의 처리 범위를 닫는다 */

  if (session === undefined) { /* 세션 값이 있는지 확인한다 */
    return <main className="auth-connection" lang="en">{/* 운영 로그인 본문을 배치한다 */}
      {unavailable ? <>{/* 표시 조건에 맞는 운영 로그인 내용만 렌더링한다 */}
        <p role="alert">The sign-in service is unavailable.</p>{/* 운영 로그인 오류를 보조 기기에도 즉시 알린다 */}
        <button type="button" className="btn btn-outline ops-button" onClick={() => { setUnavailable(false); setAttempt(attempt + 1) }}>Try again</button>{/* 운영 로그인 작업 버튼을 화면에 배치한다 */}
      </> : <p role="status">Checking your session…</p>}{/* 운영 로그인에서 여러 요소를 추가 태그 없이 묶는다 */}
    </main> /* 운영 로그인 본문을 닫는다 */
  } /* ProductionEntry의 처리 범위를 닫는다 */
  if (!session) return <div key="sign-in" ref={login}><LoginScreen authenticate={authenticate} /* 세션 조건에 해당하면 여기서 결과를 반환한다 */
    renderRecovery={(onReset) => <PasswordRecovery onReset={onReset} />} /></div> /* renderRecovery를 하위 컴포넌트에 전달한다 */

  return <div key="dashboard" className={entering ? 'auth-dashboard-enter' : undefined} ref={dashboard} tabIndex={-1}>{/* 운영 로그인 영역을 배치한다 */}
    <Suspense fallback={<p className="panel-body subtle" role="status" lang="en">Opening the dashboard…</p>}>{/* 운영 로그인에서 Suspense를 렌더링한다 */}
      <Dashboard account={<AccountControl username={session.username} logout={logout} /* 운영 로그인에서 Dashboard를 렌더링한다 */
        onPasswordChanged={() => { sessionVersion.current++ }} />} />{/* onPasswordChanged를 하위 컴포넌트에 전달한다 */}
    </Suspense>{/* 운영 로그인 Suspense를 닫는다 */}
  </div> /* 운영 로그인 영역을 닫는다 */
} /* ProductionEntry의 처리 범위를 닫는다 */
