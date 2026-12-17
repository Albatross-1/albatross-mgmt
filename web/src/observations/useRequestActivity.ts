import { managementFetch } from '../api/client.ts' /* 사용자 요청 집계에 필요한 client.ts 모듈을 불러온다 */
import { useEffect, useRef, useState } from 'react' /* 사용자 요청 집계에 필요한 React 기능을 불러온다 */
import { startPolling } from './polling' /* 사용자 요청 집계에 필요한 polling 모듈을 불러온다 */
import { newlyObservedRequests, parseRequestActivity } from './requestActivity' /* 사용자 요청 집계에 필요한 requestActivity 모듈을 불러온다 */
import type { RequestActivitySnapshot } from './requestActivity' /* requestActivity에서 타입 정보만 가져온다 */

const interval = 10_000 /* 사용자 요청 집계의 주기를 정한다 */
type Activity = { snapshot?: RequestActivitySnapshot; recentNodes?: ReadonlySet<string>; failed?: boolean } /* 사용자 요청 집계에서 사용할 Activity 타입을 정의한다 */

export function useRequestActivity(active: boolean, stackId?: string, vpcId?: string, version = 0, refreshRequest = 0) { /* 사용자 요청 집계에서 request_activity를 관리한다 */
  const scope = JSON.stringify([stackId, vpcId, version]) /* stringify 호출 결과를 범위 값으로 사용한다 */
  const lastObservation = useRef<{ scope: string; snapshot: RequestActivitySnapshot } | undefined>(undefined) /* 렌더링 사이에 마지막 관측을 보관할 참조를 만든다 */
  const [state, setState] = useState<{ scope: string; activity: Activity }>() /* 상태를 화면 상태로 두고 갱신 함수를 받는다 */
  useEffect(() => { /* 사용자 요청 집계 상태와 외부 동작을 동기화한다 */
    if (!active || !stackId || !vpcId) return /* 사용자 요청 집계의 VPC 식별자 조건을 검사한다 */
    let latest = lastObservation.current?.scope === scope ? lastObservation.current.snapshot : undefined /* 최근 값을 결정할 조건을 비교한다 */
    const url = '/api/stacks/' + encodeURIComponent(stackId) + '/request-activity' /* URL을 현재 값에 맞춰 구성한다 */
    return startPolling(async (signal) => { /* startPolling 호출 결과를 반환한다 */
      const started = performance.now() /* now 호출 결과를 시작 값으로 사용한다 */
      try { /* 사용자 요청 집계 작업 중 발생할 예외를 이 범위에서 처리한다 */
        const response = await managementFetch(url, { signal: AbortSignal.any([signal, AbortSignal.timeout(15_000)]) }) /* 비동기 작업을 마친 뒤 응답을 받는다 */
        if (signal.aborted) return /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
        if (response.status === 404) { /* response.status 값이 비교 기준과 일치하는지 확인한다 */
          lastObservation.current = undefined /* lastObservation.current 값이 아직 없음을 나타낸다 */
          setState(undefined) /* 상태를 새 상태로 갱신한다 */
          return /* 사용자 요청 집계 처리를 여기서 끝낸다 */
        } /* useRequestActivity의 처리 범위를 닫는다 */
        if (!response.ok) throw new Error('Request activity unavailable') /* HTTP 응답이 성공 범위인지 확인한다 */
        const snapshot = parseRequestActivity(await response.json(), stackId, vpcId) /* 비동기 작업을 마친 뒤 스냅샷을 받는다 */
        if (signal.aborted) return /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
        if (!snapshot) throw new Error('Unexpected request activity scope or response') /* 스냅샷 조건이 성립하지 않는 경우를 처리한다 */
        if (!latest || snapshot.collectedAt >= latest.collectedAt) { /* 최근 조건이 성립하지 않는 경우를 처리한다 */
          setState({ scope, activity: { snapshot, recentNodes: newlyObservedRequests(snapshot, latest) } }) /* 상태를 새 상태로 갱신한다 */
          lastObservation.current = { scope, snapshot } /* 사용자 요청 집계의 lastObservation.current을 정한다 */
          latest = snapshot /* 사용자 요청 집계의 최근을 정한다 */
        } /* useRequestActivity의 처리 범위를 닫는다 */
      } catch { /* 사용자 요청 집계에서 처리 중 발생한 오류를 받아 처리한다 */
        if (!signal.aborted) setState({ scope, activity: { failed: true } }) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } /* useRequestActivity의 처리 범위를 닫는다 */
      return Math.max(1_000, interval - (performance.now() - started)) /* max 호출 결과를 반환한다 */
    }).stop /* useRequestActivity의 처리 단계를 마친다 */
  }, [active, scope, stackId, vpcId, refreshRequest]) /* 사용자 요청 집계에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  return active && state?.scope === scope ? state.activity : undefined /* 사용자 요청 집계의 조건 충족 여부를 반환한다 */
} /* useRequestActivity의 처리 범위를 닫는다 */
