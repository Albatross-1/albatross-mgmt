import { Cloud } from 'lucide-react'
import { useEffect, useState } from 'react'

export function AwsLoginNotice({ page }: { page: string }) {
  const [needsLogin, setNeedsLogin] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    let checking = false

    async function check() {
      if (checking || document.hidden) return
      checking = true
      try {
        const response = await fetch('/api/team-setup/aws', { cache: 'no-store', signal })
        if (!response.ok) return
        const status: { connected?: unknown } | null = await response.json()
        if (!signal.aborted && typeof status?.connected === 'boolean') setNeedsLogin(!status.connected)
      } catch {
        // Keep the last known state while the management API is unavailable.
      } finally {
        checking = false
      }
    }

    void check()
    const timer = window.setInterval(check, 60_000)
    window.addEventListener('focus', check)
    document.addEventListener('visibilitychange', check)
    return () => {
      controller.abort()
      window.clearInterval(timer)
      window.removeEventListener('focus', check)
      document.removeEventListener('visibilitychange', check)
    }
  }, [])

  if (!needsLogin) return null

  const params = new URLSearchParams({ return: `/${window.location.search}#${page}` })
  return <section className="aws-login-notice" aria-label="AWS 연결">
    <Cloud size={20} aria-hidden="true" />
    <p role="status"><strong>AWS 로그인이 필요합니다.</strong> AWS 계정의 리소스와 사용량을 보려면 로그인하세요.</p>
    <a className="btn btn-solid ops-button" href={`/setup/aws/?${params}`}>AWS 로그인</a>
  </section>
}
