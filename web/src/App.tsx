import { lazy, Suspense } from 'react' /* 콘솔 진입에 필요한 React 기능을 불러온다 */

const EnvironmentApp = lazy(__MGMT_ENV__ === 'dev' ? () => import('./DevApp') : () => import('./ProductionEntry')) /* 실행 환경 애플리케이션 값을 결정할 조건을 비교한다 */

export function App() { /* 콘솔 진입의 App을 화면에 구성한다 */
  return ( /* 콘솔 진입 처리 결과를 호출부에 반환한다 */
    <Suspense fallback={<p className="panel-body subtle" role="status">관리 화면을 불러오는 중입니다.</p>}>{/* ‘관리 화면을 불러오는 중입니다.’ Suspense를 표시한다 */}
      <EnvironmentApp />{/* 콘솔 진입에서 EnvironmentApp을 렌더링한다 */}
    </Suspense> /* 콘솔 진입 Suspense를 닫는다 */
  ) /* App의 인수 구성을 마친다 */
} /* App의 처리 범위를 닫는다 */
