import { requestJson } from '../api/client.ts' /* 서비스 상태에 필요한 client.ts 모듈을 불러온다 */
import { scopedApi } from '../features/stacks/stackScope' /* 서비스 상태에 필요한 stackScope 모듈을 불러온다 */
import { startPolling } from './polling' /* 서비스 상태에 필요한 polling 모듈을 불러온다 */
import { useEffect, useState } from 'react' /* 서비스 상태에 필요한 React 기능을 불러온다 */
import { parseMonitoring, parseNodeMonitoring } from '../features/monitoring/monitoringStatus' /* 서비스 상태에 필요한 monitoringStatus 모듈을 불러온다 */
import type { MonitoringObservation, NodeMonitoring } from '../features/monitoring/monitoringStatus' /* monitoringStatus에서 타입 정보만 가져온다 */

export type ServiceObservation = { /* 서비스 상태에서 사용할 ServiceObservation 타입을 정의한다 */
  node_id: string /* 노드 ID 항목에 대응하는 값을 지정한다 */
  name: string /* 이름 항목에 대응하는 값을 지정한다 */
  state: 'healthy' | 'unhealthy' | 'unknown' /* 상태 항목에 대응하는 값을 지정한다 */
  kind: 'service' | 'collector' /* 유형 항목에 대응하는 값을 지정한다 */
} /* ServiceObservation의 처리 범위를 닫는다 */

type HealthState = { /* 서비스 상태에서 사용할 HealthState 타입을 정의한다 */
  vpcId?: string /* VPC ID 항목에 대응하는 값을 지정한다 */
  servicesByNode: Map<string, ServiceObservation[]> /* servicesByNode 항목에 대응하는 값을 지정한다 */
  collectedAt?: number /* 수집 시각 항목에 대응하는 값을 지정한다 */
  error?: string /* 오류 항목에 대응하는 값을 지정한다 */
  byZone: Map<string, MonitoringObservation> /* byZone 항목에 대응하는 값을 지정한다 */
  byNode: Map<string, NodeMonitoring> /* byNode 항목에 대응하는 값을 지정한다 */
} /* HealthState의 처리 범위를 닫는다 */

export const healthPollInterval = 5_000 /* 서비스 상태의 healthPollInterval을 정한다 */
const emptyHealth: HealthState = { servicesByNode: new Map(), byZone: new Map(), byNode: new Map() } /* 비어 있는 상태 검사 항목을 키별로 관리한다 */

function observations<T>(value: unknown, parse: (entry: unknown) => T | undefined) { /* 값, parse를 받아 서비스 상태의 observations 작업을 처리한다 */
  const result = new Map<string, T>() /* 결과 항목을 키별로 관리한다 */
  if (value && typeof value === 'object') { /* 서비스 상태 값의 자료형을 검사한다 */
    for (const [key, entry] of Object.entries(value)) { /* 서비스 상태에서 [key, entry]를 하나씩 처리한다 */
      const observation = parse(entry) /* parse 호출 결과를 관측 값으로 사용한다 */
      if (observation) result.set(key, observation) /* 관측 조건에 따라 서비스 상태 처리를 나눈다 */
    } /* observations의 처리 범위를 닫는다 */
  } /* observations의 처리 범위를 닫는다 */
  return result /* 결과를 호출부에 반환한다 */
} /* observations의 처리 범위를 닫는다 */

async function fetchServiceHealth(signal: AbortSignal, stackId?: string): Promise<HealthState> { /* 서비스 상태에서 서비스 상태 검사를 조회한다 */
  const payload = await requestJson<{ /* 비동기 작업을 마친 뒤 전송 데이터를 받는다 */
    services: ServiceObservation[]; source: string; collected_at: string; stack_id?: string; vpc_id?: string /* 서비스 목록 항목에 대응하는 값을 지정한다 */
    az_status?: unknown; node_status?: unknown /* 가용 영역 상태 항목에 대응하는 값을 지정한다 */
  }>(scopedApi('/api/metrics/service-health', stackId), '서비스 상태를 조회하지 못했습니다.', { signal }) /* fetchServiceHealth의 처리 단계를 마친다 */
  if (payload?.source !== 'prometheus' || !Array.isArray(payload.services) || (stackId && payload.stack_id !== stackId)) { /* 서비스 상태의 스택 식별자 조건을 검사한다 */
    throw new Error('관리 API의 헬스체크 응답 형식을 확인하세요.') /* 서비스 상태 오류를 호출한 곳에 전달한다 */
  } /* fetchServiceHealth의 처리 범위를 닫는다 */

  const servicesByNode = new Map<string, ServiceObservation[]>() /* servicesByNode 항목을 키별로 관리한다 */
  for (const entry of payload.services) { /* 서비스 상태에서 항목을 하나씩 처리한다 */
    const kind = entry?.kind ?? (stackId ? undefined : 'service') /* 조건에 맞춰 유형을 선택한다 */
    if (typeof entry?.node_id !== 'string' || typeof entry.name !== 'string' /* 서비스 상태에서 값의 자료형이 맞는지 확인한다 */
      || !['healthy', 'unhealthy', 'unknown'].includes(entry.state) || (kind !== 'service' && kind !== 'collector')) { /* 앞 조건이 거짓이면 이 조건도 검사한다 */
      throw new Error('관리 API의 헬스체크 응답 형식을 확인하세요.') /* 서비스 상태 오류를 호출한 곳에 전달한다 */
    } /* fetchServiceHealth의 처리 범위를 닫는다 */
    const services = servicesByNode.get(entry.node_id) ?? [] /* get 호출 결과를 서비스 목록 값으로 사용한다 */
    services.push({ ...entry, kind }) /* 서비스 목록에 항목을 추가한다 */
    servicesByNode.set(entry.node_id, services) /* servicesByNode를 저장한다 */
  } /* fetchServiceHealth의 처리 범위를 닫는다 */
  const collectedAt = Date.parse(payload.collected_at) /* parse 호출 결과를 수집 시각 값으로 사용한다 */
  return { servicesByNode, vpcId: typeof payload.vpc_id === 'string' ? payload.vpc_id : undefined, collectedAt: Number.isFinite(collectedAt) ? collectedAt : undefined, /* 서비스 상태의 조건 충족 여부를 반환한다 */
    byZone: observations(payload.az_status, parseMonitoring), byNode: observations(payload.node_status, parseNodeMonitoring) } /* byZone 항목에 대응하는 값을 지정한다 */
} /* fetchServiceHealth의 처리 범위를 닫는다 */

export function useServiceHealth(active: boolean, stackId?: string, version = 0): HealthState { /* 서비스 상태에서 서비스 상태 검사를 관리한다 */
  const scope = JSON.stringify([stackId, version]) /* stringify 호출 결과를 범위 값으로 사용한다 */
  const [state, setState] = useState<{ scope: string; value: HealthState }>() /* 상태를 화면 상태로 두고 갱신 함수를 받는다 */

  useEffect(() => { /* 서비스 상태 상태와 외부 동작을 동기화한다 */
    if (!active) { /* 활성 조건이 성립하지 않는 경우를 처리한다 */
      setState(undefined) /* 상태를 새 상태로 갱신한다 */
      return /* 서비스 상태 처리를 여기서 끝낸다 */
    } /* useServiceHealth의 처리 범위를 닫는다 */
    return startPolling(async (signal) => { /* startPolling 호출 결과를 반환한다 */
      try { /* 서비스 상태 작업 중 발생할 예외를 이 범위에서 처리한다 */
        const next = await fetchServiceHealth(AbortSignal.any([signal, AbortSignal.timeout(15_000)]), stackId) /* 비동기 작업을 마친 뒤 다음을 받는다 */
        if (!signal.aborted) setState({ scope, value: next }) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } catch (error) { /* 서비스 상태에서 처리 중 발생한 오류를 받아 처리한다 */
        if (!signal.aborted) { /* 취소되지 않은 요청만 후속 처리를 진행한다 */
          const message = error instanceof Error ? error.message : '서비스 상태를 조회하지 못했습니다.' /* 조건에 맞춰 메시지를 선택한다 */
          setState({ scope, value: { ...emptyHealth, error: message } }) /* 상태를 새 상태로 갱신한다 */
        } /* useServiceHealth의 처리 범위를 닫는다 */
      } /* useServiceHealth의 처리 범위를 닫는다 */
      return healthPollInterval /* healthPollInterval을 호출부에 반환한다 */
    }).stop /* useServiceHealth의 처리 단계를 마친다 */
  }, [active, scope, stackId]) /* 서비스 상태에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  return active && state?.scope === scope ? state.value : emptyHealth /* 서비스 상태의 조건 충족 여부를 반환한다 */
} /* useServiceHealth의 처리 범위를 닫는다 */

export function healthForVpc(health: HealthState, vpcId?: string): HealthState { /* 상태 검사, VPC ID를 받아 서비스 상태의 healthForVpc 작업을 처리한다 */
  return health.vpcId && health.vpcId !== vpcId ? emptyHealth : health /* 서비스 상태의 조건 충족 여부를 반환한다 */
} /* healthForVpc의 처리 범위를 닫는다 */
