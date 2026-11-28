import { lazy, Suspense } from 'react'

const EnvironmentApp = lazy(__MGMT_ENV__ === 'dev' ? () => import('./DevApp') : () => import('./ProductionEntry'))

export function App() {
  return (
    <Suspense fallback={<p className="panel-body subtle" role="status">관리 화면을 불러오는 중입니다.</p>}>
      <EnvironmentApp />
    </Suspense>
  )
}
