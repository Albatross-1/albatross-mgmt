import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { AccountControl } from './features/auth/AccountControl'
import { AuthError, getSession, signIn, signOut } from './features/auth/authApi'
import type { Session } from './features/auth/authApi'
import { PasswordRecovery } from './features/auth/PasswordRecovery'
import { LoginScreen } from './login-preview/LoginScreen'
import './login-preview/login.css'
import './auth.css'

function loadDashboard() { return import('./ProdApp') }
const Dashboard = lazy(loadDashboard)

export default function ProductionEntry() {
  const [session, setSession] = useState<Session | null>()
  const [unavailable, setUnavailable] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [entering, setEntering] = useState(false)
  const login = useRef<HTMLDivElement>(null)
  const dashboard = useRef<HTMLDivElement>(null)
  const sessionVersion = useRef(0)

  useEffect(() => {
    const controller = new AbortController()
    getSession(controller.signal).then((result) => {
      if (!controller.signal.aborted) setSession(result)
    }).catch(() => {
      if (!controller.signal.aborted) setUnavailable(true)
    })
    return () => controller.abort()
  }, [attempt])

  const username = session?.username
  useEffect(() => {
    if (!username) return
    const controller = new AbortController()
    let checking = false
    async function check() {
      if (checking || document.hidden) return
      checking = true
      const startedAt = sessionVersion.current
      try {
        const current = await getSession(controller.signal)
        if (!controller.signal.aborted && startedAt === sessionVersion.current) {
          if (!current) setEntering(false)
          setSession(current)
        }
      } catch {
        // An unavailable API does not establish that the server revoked this session.
      } finally {
        checking = false
      }
    }
    const timer = window.setInterval(check, 30_000)
    window.addEventListener('focus', check)
    document.addEventListener('visibilitychange', check)
    return () => {
      controller.abort()
      window.clearInterval(timer)
      window.removeEventListener('focus', check)
      document.removeEventListener('visibilitychange', check)
    }
  }, [username])

  useEffect(() => {
    if (!entering || !username) return
    dashboard.current?.focus({ preventScroll: true })
  }, [entering, username])

  async function authenticate(username: string, password: string) {
    // Warm the view while the server checks the credentials.
    const ready = loadDashboard().then(() => true, () => false)
    try {
      await signIn(username, password)
    } catch (error) {
      if (error instanceof AuthError && [401, 422].includes(error.status)) {
        throw new Error('The username or password is incorrect.')
      }
      if (error instanceof AuthError && error.status === 429) {
        throw new Error('Too many attempts. Wait a moment and try again.')
      }
      throw new Error('Sign-in is temporarily unavailable. Try again.')
    }

    const confirmed = await getSession().catch(() => null)
    if (!confirmed) throw new Error('Couldn’t start a session. Check that cookies are enabled and try again.')
    if (!(await ready)) throw new Error('The dashboard couldn’t load. Reload the page to continue.')

    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const duration = reduced ? 80 : 170
    const exit = login.current?.animate?.([{ opacity: 1 }, { opacity: 0 }], {
      duration, easing: 'ease-out', fill: 'forwards',
    })
    if (exit) {
      let deadline: number | undefined
      const fallback = new Promise<void>((resolve) => { deadline = window.setTimeout(resolve, duration + 100) })
      await Promise.race([exit.finished.catch(() => undefined), fallback])
      window.clearTimeout(deadline)
    }
    setEntering(true)
    setSession(confirmed)
  }

  async function logout() {
    sessionVersion.current++
    try {
      await signOut()
    } catch (error) {
      if (!(error instanceof AuthError) || error.status !== 401) throw error
    }
    const url = new URL(window.location.href)
    url.hash = 'home'
    window.history.replaceState(window.history.state, '', url)
    setEntering(false)
    setSession(null)
  }

  if (session === undefined) {
    return <main className="auth-connection" lang="en">
      {unavailable ? <>
        <p role="alert">The sign-in service is unavailable.</p>
        <button type="button" className="btn btn-outline ops-button" onClick={() => { setUnavailable(false); setAttempt(attempt + 1) }}>Try again</button>
      </> : <p role="status">Checking your session…</p>}
    </main>
  }
  if (!session) return <div key="sign-in" ref={login}><LoginScreen authenticate={authenticate}
    renderRecovery={(onReset) => <PasswordRecovery onReset={onReset} />} /></div>

  return <div key="dashboard" className={entering ? 'auth-dashboard-enter' : undefined} ref={dashboard} tabIndex={-1}>
    <Suspense fallback={<p className="panel-body subtle" role="status" lang="en">Opening the dashboard…</p>}>
      <Dashboard account={<AccountControl username={session.username} logout={logout}
        onPasswordChanged={() => { sessionVersion.current++ }} />} />
    </Suspense>
  </div>
}
