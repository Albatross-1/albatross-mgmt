import { startPolling } from './polling' /* ALB 상태에 필요한 polling 모듈을 불러온다 */
import { requestJson } from '../api/client.ts' /* ALB 상태에 필요한 client.ts 모듈을 불러온다 */
import { scopedApi } from '../features/stacks/stackScope' /* ALB 상태에 필요한 stackScope 모듈을 불러온다 */
import { useEffect, useState } from 'react' /* ALB 상태에 필요한 React 기능을 불러온다 */

export type AlbEdge = { /* ALB 상태에서 사용할 AlbEdge 타입을 정의한다 */
  arn: string /* ARN 항목에 대응하는 값을 지정한다 */
  name: string /* 이름 항목에 대응하는 값을 지정한다 */
  subnet_ids?: string[] /* 서브넷 ID 목록 항목에 대응하는 값을 지정한다 */
  scheme?: string /* scheme 항목에 대응하는 값을 지정한다 */
  state?: string /* 상태 항목에 대응하는 값을 지정한다 */
  listeners: { /* listeners 항목에 대응하는 값을 지정한다 */
    arn?: string /* ARN 항목에 대응하는 값을 지정한다 */
    protocol: string /* protocol 항목에 대응하는 값을 지정한다 */
    port: number /* 포트 항목에 대응하는 값을 지정한다 */
    routes: { id: string; priority?: number | null; paths: string[]; hosts: string[]; other_conditions: string[]; default: boolean; forward: { group_arn: string; weight: number | null }[] }[] /* 경로 목록 항목에 대응하는 값을 지정한다 */
  }[] /* AlbEdge의 처리 단계를 마친다 */
  groups: { arn: string; name: string; port: number; target_type: string; load_balancing_algorithm?: string | null }[] /* 그룹 목록 항목에 대응하는 값을 지정한다 */
} /* AlbEdge의 처리 범위를 닫는다 */

export type AlbTarget = { /* ALB 상태에서 사용할 AlbTarget 타입을 정의한다 */
  id: string /* ID 항목에 대응하는 값을 지정한다 */
  port: number | null /* 포트 항목에 대응하는 값을 지정한다 */
  node_id: string | null /* 노드 ID 항목에 대응하는 값을 지정한다 */
  zone: string | null /* 영역 항목에 대응하는 값을 지정한다 */
  state: string /* 상태 항목에 대응하는 값을 지정한다 */
  reason?: string | null /* 사유 항목에 대응하는 값을 지정한다 */
} /* AlbTarget의 처리 범위를 닫는다 */

export type TrafficSnapshot = { /* ALB 상태에서 사용할 TrafficSnapshot 타입을 정의한다 */
  source: 'aws-elbv2' /* 원본 항목에 대응하는 값을 지정한다 */
  stack_id?: string | null /* 스택 ID 항목에 대응하는 값을 지정한다 */
  vpc_id: string | null /* VPC ID 항목에 대응하는 값을 지정한다 */
  collected_at: string /* 수집 시각 항목에 대응하는 값을 지정한다 */
  edges: AlbEdge[] /* edges 항목에 대응하는 값을 지정한다 */
  health: { group_arn: string; targets: AlbTarget[] }[] /* 상태 검사 항목에 대응하는 값을 지정한다 */
  probes: { /* 응답 검사 목록 항목에 대응하는 값을 지정한다 */
    edge_arn: string /* 외부 진입점 ARN 항목에 대응하는 값을 지정한다 */
    path: string /* 경로 항목에 대응하는 값을 지정한다 */
    outcome: 'observed' | 'unidentified' | 'unreachable' /* outcome 항목에 대응하는 값을 지정한다 */
    started_at?: string | null /* 시작 시각 항목에 대응하는 값을 지정한다 */
    status_code: number | null /* 상태 코드 항목에 대응하는 값을 지정한다 */
    node_id: string | null /* 노드 ID 항목에 대응하는 값을 지정한다 */
    database_state: 'connected' | 'unavailable' | 'unidentified' | null /* 데이터베이스 상태 항목에 대응하는 값을 지정한다 */
    database_node_id: string | null /* 데이터베이스 노드 ID 항목에 대응하는 값을 지정한다 */
  }[] /* TrafficSnapshot의 처리 단계를 마친다 */
  probe_error: string | null /* 응답 검사 오류 항목에 대응하는 값을 지정한다 */
  example_origin?: string | null /* example_origin 항목에 대응하는 값을 지정한다 */
} /* TrafficSnapshot의 처리 범위를 닫는다 */

export type TrafficState = { snapshot?: TrafficSnapshot; error?: string } /* ALB 상태에서 사용할 TrafficState 타입을 정의한다 */

export function useAlbTraffic(vpcId?: string, refresh = 0, { /* ALB 상태에서 alb_traffic를 관리한다 */
  stackId, includeProbes = true, routingFor, /* 스택 ID, includeProbes을 결과에서 나누어 받는다 */
}: { stackId?: string; includeProbes?: boolean; routingFor?: string } = {}): TrafficState { /* useAlbTraffic의 처리 단계를 마친다 */
  const scope = JSON.stringify([stackId, vpcId, includeProbes]) /* stringify 호출 결과를 범위 값으로 사용한다 */
  const [state, setState] = useState<{ scope: string; result: TrafficState }>() /* 상태를 화면 상태로 두고 갱신 함수를 받는다 */

  useEffect(() => { /* ALB 상태 상태와 외부 동작을 동기화한다 */
    if (!vpcId) return /* ALB 상태의 VPC 식별자 조건을 검사한다 */
    const query = new URLSearchParams()
    if (!includeProbes) query.set('include_probes', 'false')
    if (routingFor) query.set('routing_for', routingFor)
    const endpoint = scopedApi('/api/traffic/alb' + (query.size ? '?' + query : ''), stackId) /* 조건에 맞춰 엔드포인트를 선택한다 */

    return startPolling(async (signal) => { /* startPolling 호출 결과를 반환한다 */
      try { /* ALB 상태 작업 중 발생할 예외를 이 범위에서 처리한다 */
        const payload = await requestJson<TrafficSnapshot>(endpoint, 'ALB 상태를 조회하지 못했습니다.', { /* 비동기 작업을 마친 뒤 전송 데이터를 받는다 */
          signal: AbortSignal.any([signal, AbortSignal.timeout(15_000)]), /* 신호 항목에 대응하는 값을 지정한다 */
        }) /* useAlbTraffic의 처리 범위를 닫는다 */
        if (payload?.source !== 'aws-elbv2' || !Array.isArray(payload.edges) || !Array.isArray(payload.health) /* 전송 데이터 값이 비교 기준과 일치하는지 확인한다 */
          || (includeProbes && !Array.isArray(payload.probes))) { /* 앞 조건이 거짓이면 이 조건도 검사한다 */
          throw new Error('ALB 응답 형식을 확인하세요.') /* ALB 상태 오류를 호출한 곳에 전달한다 */
        } /* useAlbTraffic의 처리 범위를 닫는다 */
        if (payload.vpc_id !== vpcId || (stackId && payload.stack_id && payload.stack_id !== stackId)) { /* ALB 상태의 VPC 식별자 조건을 검사한다 */
          throw new Error('ALB 응답이 선택한 VPC 또는 스택과 일치하지 않습니다.') /* ALB 상태 오류를 호출한 곳에 전달한다 */
        } /* useAlbTraffic의 처리 범위를 닫는다 */
        const snapshot: TrafficSnapshot = includeProbes ? payload : { ...payload, probes: [], probe_error: null } /* 조건에 맞춰 스냅샷을 선택한다 */
        if (!signal.aborted) setState({ scope, result: { snapshot } }) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } catch (error) { /* ALB 상태에서 처리 중 발생한 오류를 받아 처리한다 */
        if (!signal.aborted) { /* 취소되지 않은 요청만 후속 처리를 진행한다 */
          const message = error instanceof Error ? error.message : 'ALB 상태를 조회하지 못했습니다.' /* 조건에 맞춰 메시지를 선택한다 */
          setState((previous) => ({ /* 상태를 새 상태로 갱신한다 */
            scope, result: { error: message, snapshot: !includeProbes && previous?.scope === scope ? previous.result.snapshot : undefined }, /* 범위를 관련 항목에 포함한다 */
          })) /* useAlbTraffic의 처리 범위를 닫는다 */
        } /* useAlbTraffic의 처리 범위를 닫는다 */
      } /* useAlbTraffic의 처리 범위를 닫는다 */
      return 5_000 /* 5_000를 호출부에 반환한다 */
    }).stop /* useAlbTraffic의 처리 단계를 마친다 */
  }, [vpcId, refresh, scope, stackId, includeProbes, routingFor]) /* ALB 상태에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  return vpcId && state?.scope === scope ? state.result : {} /* ALB 상태의 조건 충족 여부를 반환한다 */
} /* useAlbTraffic의 처리 범위를 닫는다 */
