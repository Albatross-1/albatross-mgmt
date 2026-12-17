import { managementFetch } from '../../api/client.ts' /* Nginx 복구에 필요한 client.ts 모듈을 불러온다 */
import { startPolling } from '../../observations/polling' /* Nginx 복구에 필요한 polling 모듈을 불러온다 */
import { useEffect, useState } from 'react' /* Nginx 복구에 필요한 React 기능을 불러온다 */
import { scopedApi } from '../stacks/stackScope' /* Nginx 복구에 필요한 stackScope 모듈을 불러온다 */

export type NginxNode = { restarts: number; last_restart_at: string | null; observed_at: string } /* Nginx 복구에서 사용할 NginxNode 타입을 정의한다 */
export type NginxRecoveryEvent = { /* Nginx 복구에서 사용할 NginxRecoveryEvent 타입을 정의한다 */
  id: string /* ID 항목에 대응하는 값을 지정한다 */
  node_id: string /* 노드 ID 항목에 대응하는 값을 지정한다 */
  node_name: string /* 노드 이름 항목에 대응하는 값을 지정한다 */
  observed_at: string /* 관측 시각 항목에 대응하는 값을 지정한다 */
  restarted_at: string | null /* restarted_at 항목에 대응하는 값을 지정한다 */
  response_at: string | null /* 응답 시각 항목에 대응하는 값을 지정한다 */
  restarts_before: number /* restarts_before 항목에 대응하는 값을 지정한다 */
  restarts_after: number /* restarts_after 항목에 대응하는 값을 지정한다 */
  status: 'pending' | 'recovered' | 'failed' /* 상태 항목에 대응하는 값을 지정한다 */
} /* NginxRecoveryEvent의 처리 범위를 닫는다 */

type History = { nodes: Record<string, NginxNode>; events: NginxRecoveryEvent[]; error?: boolean; loading?: boolean } /* Nginx 복구에서 사용할 History 타입을 정의한다 */
const empty: History = { nodes: {}, events: [] } /* Nginx 복구의 비어 있는을 정한다 */

export function useNginxRecovery(stackId?: string, vpcId?: string): History { /* Nginx 복구에서 Nginx 복구를 관리한다 */
  const [result, setResult] = useState<History & { scope: string }>() /* 결과를 화면 상태로 두고 갱신 함수를 받는다 */
  const scope = stackId && vpcId ? `${stackId}:${vpcId}` : undefined /* 범위 값을 결정할 조건을 비교한다 */
  useEffect(() => { /* Nginx 복구 상태와 외부 동작을 동기화한다 */
    if (!stackId || !vpcId || !scope) return /* Nginx 복구의 VPC 식별자 조건을 검사한다 */
    const requestScope = scope /* Nginx 복구의 요청 범위를 정한다 */
    const path = scopedApi('/api/metrics/nginx-recovery?' + new URLSearchParams({ vpc_id: vpcId }), stackId) /* scopedApi 호출 결과를 경로 값으로 사용한다 */
    return startPolling(async (signal) => { /* startPolling 호출 결과를 반환한다 */
      try { /* Nginx 복구 작업 중 발생할 예외를 이 범위에서 처리한다 */
        const response = await managementFetch(path, { /* 비동기 작업을 마친 뒤 응답을 받는다 */
          signal: AbortSignal.any([signal, AbortSignal.timeout(8_000)]) }) /* 신호 항목에 대응하는 값을 지정한다 */
        if (response.status === 404) { /* response.status 값이 비교 기준과 일치하는지 확인한다 */
          if (!signal.aborted) setResult({ ...empty, scope: requestScope }) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
          return /* Nginx 복구 처리를 여기서 끝낸다 */
        } /* useNginxRecovery의 처리 범위를 닫는다 */
        if (!response.ok) throw new Error('Nginx recovery history unavailable') /* HTTP 응답이 성공 범위인지 확인한다 */
        const data: History = await response.json() /* 비동기 작업을 마친 뒤 데이터를 받는다 */
        if (!Array.isArray(data.events) || !data.nodes || typeof data.nodes !== 'object' /* Nginx 복구 값의 자료형을 검사한다 */
          || data.events.some((event) => !Number.isFinite(Date.parse(event.observed_at)))) { /* 앞 조건이 거짓이면 이 조건도 검사한다 */
          throw new Error('Invalid Nginx recovery history') /* Nginx 복구 오류를 호출한 곳에 전달한다 */
        } /* useNginxRecovery의 처리 범위를 닫는다 */
        if (!signal.aborted) setResult({ ...data, scope: requestScope }) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } catch { /* Nginx 복구에서 처리 중 발생한 오류를 받아 처리한다 */
        if (!signal.aborted) setResult((previous) => /* 취소되지 않은 요청만 후속 처리를 진행한다 */
          ({ ...(previous?.scope === requestScope ? previous : empty), scope: requestScope, error: true })) /* Nginx 복구 값과 기대값을 비교한다 */
      } /* useNginxRecovery의 처리 범위를 닫는다 */
      return 5_000 /* 5_000를 호출부에 반환한다 */
    }).stop /* useNginxRecovery의 처리 단계를 마친다 */
  }, [scope, stackId, vpcId]) /* Nginx 복구에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
  return result && result.scope === scope ? result : scope ? { ...empty, loading: true } : empty /* Nginx 복구의 조건 충족 여부를 반환한다 */
} /* useNginxRecovery의 처리 범위를 닫는다 */
