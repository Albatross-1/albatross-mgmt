import { managementFetch } from '../../api/client.ts' /* 복구 상태에 필요한 client.ts 모듈을 불러온다 */
import { startPolling } from '../../observations/polling' /* 복구 상태에 필요한 polling 모듈을 불러온다 */
import { scopedApi } from '../stacks/stackScope' /* 복구 상태에 필요한 stackScope 모듈을 불러온다 */
import { useEffect, useState } from 'react' /* 복구 상태에 필요한 React 기능을 불러온다 */
import { healthPollInterval } from '../../observations/serviceHealth' /* 복구 상태에 필요한 serviceHealth 모듈을 불러온다 */

const phases = ['restoring', 'switching_dns', 'dns_active', 'dns_observed', 'restore_failed', 'dns_failed'] as const /* 복구 상태의 phases을 정한다 */
const watchPhases = ['waiting', 'fenced', 'completed', 'failed'] as const /* 복구 상태의 watchPhases을 정한다 */
export type RecoveryPhase = typeof phases[number] /* 복구 상태에서 사용할 RecoveryPhase 타입을 정의한다 */

export type RecoveryStatus = { /* 복구 상태에서 사용할 RecoveryStatus 타입을 정의한다 */
  vpc_id: string /* VPC ID 항목에 대응하는 값을 지정한다 */
  primary_id: string /* Primary ID 항목에 대응하는 값을 지정한다 */
  target_id: string /* 대상 ID 항목에 대응하는 값을 지정한다 */
  backup_id: string /* 백업 ID 항목에 대응하는 값을 지정한다 */
  incident_id?: string | null /* 사고 ID 항목에 대응하는 값을 지정한다 */
  backup_created_at?: string | null /* 백업 생성 시각 항목에 대응하는 값을 지정한다 */
  endpoint: string /* 엔드포인트 항목에 대응하는 값을 지정한다 */
  phase: RecoveryPhase /* 단계 항목에 대응하는 값을 지정한다 */
  change_id?: string | null /* 변경 ID 항목에 대응하는 값을 지정한다 */
  updated_at: string /* 수정 시각 항목에 대응하는 값을 지정한다 */
} /* RecoveryStatus의 처리 범위를 닫는다 */

export type RecoveryWatch = { /* 복구 상태에서 사용할 RecoveryWatch 타입을 정의한다 */
  vpc_id: string /* VPC ID 항목에 대응하는 값을 지정한다 */
  primary_id: string /* Primary ID 항목에 대응하는 값을 지정한다 */
  target_id: string /* 대상 ID 항목에 대응하는 값을 지정한다 */
  phase: typeof watchPhases[number] /* 단계 항목에 대응하는 값을 지정한다 */
  updated_at: string /* 수정 시각 항목에 대응하는 값을 지정한다 */
} /* RecoveryWatch의 처리 범위를 닫는다 */

type RecoveryState = { /* 복구 상태에서 사용할 RecoveryState 타입을 정의한다 */
  vpcId?: string /* VPC ID 항목에 대응하는 값을 지정한다 */
  status?: RecoveryStatus | null /* 상태 항목에 대응하는 값을 지정한다 */
  watch?: RecoveryWatch | null /* watch 항목에 대응하는 값을 지정한다 */
  error?: string /* 오류 항목에 대응하는 값을 지정한다 */
  watchError?: string /* watchError 항목에 대응하는 값을 지정한다 */
} /* RecoveryState의 처리 범위를 닫는다 */

export function useRecoveryStatus(vpcId?: string): RecoveryState { /* 복구 상태에서 복구 상태를 관리한다 */
  const [state, setState] = useState<RecoveryState>({}) /* 상태를 화면 상태로 두고 갱신 함수를 받는다 */

  useEffect(() => { /* 복구 상태 상태와 외부 동작을 동기화한다 */
    setState({}) /* 상태를 새 상태로 갱신한다 */
    if (!vpcId) return /* 복구 상태의 VPC 식별자 조건을 검사한다 */
    async function recoveryStatus(signal: AbortSignal) { /* 신호를 받아 복구 상태의 recoveryStatus 작업을 처리한다 */
      const response = await managementFetch(scopedApi('/api/database/recovery?' + new URLSearchParams({ vpc_id: vpcId! })), { signal }) /* 비동기 작업을 마친 뒤 응답을 받는다 */
      if (!response.ok) throw new Error('DB 복구 기록을 조회하지 못했습니다.') /* HTTP 응답이 성공 범위인지 확인한다 */
      const status: RecoveryStatus | null = await response.json() /* 비동기 작업을 마친 뒤 상태를 받는다 */
      if (status && (!phases.includes(status.phase) || typeof status.backup_id !== 'string' || !Number.isFinite(Date.parse(status.updated_at)))) { /* 복구 상태 값의 자료형을 검사한다 */
        throw new Error('DB 복구 기록 형식을 확인하세요.') /* 복구 상태 오류를 호출한 곳에 전달한다 */
      } /* recoveryStatus의 처리 범위를 닫는다 */
      return status?.vpc_id === vpcId ? status : null /* 복구 상태의 조건 충족 여부를 반환한다 */
    } /* recoveryStatus의 처리 범위를 닫는다 */

    async function recoveryWatch(signal: AbortSignal) { /* 신호를 받아 복구 상태의 recoveryWatch 작업을 처리한다 */
      const response = await managementFetch(scopedApi('/api/database/recovery-watch?' + new URLSearchParams({ vpc_id: vpcId! })), { signal }) /* 비동기 작업을 마친 뒤 응답을 받는다 */
      if (response.status === 404) return undefined /* response.status 값이 있는지 확인한다 */
      if (!response.ok) throw new Error('DB 복구 감시 상태를 조회하지 못했습니다.') /* HTTP 응답이 성공 범위인지 확인한다 */
      const watch: RecoveryWatch | null = await response.json() /* 비동기 작업을 마친 뒤 watch을 받는다 */
      if (watch && (!watchPhases.includes(watch.phase) || !Number.isFinite(Date.parse(watch.updated_at)))) { /* watch 조건에 따라 복구 상태 처리를 나눈다 */
        throw new Error('DB 복구 감시 기록 형식을 확인하세요.') /* 복구 상태 오류를 호출한 곳에 전달한다 */
      } /* recoveryWatch의 처리 범위를 닫는다 */
      return watch?.vpc_id === vpcId ? watch : null /* 복구 상태의 조건 충족 여부를 반환한다 */
    } /* recoveryWatch의 처리 범위를 닫는다 */

    return startPolling(async (signal) => { /* startPolling 호출 결과를 반환한다 */
      const [recovery, observer] = await Promise.allSettled([recoveryStatus(signal), recoveryWatch(signal)]) /* 비동기 작업을 마친 뒤 복구를 받는다 */
      if (signal.aborted) return /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
      setState((previous) => { /* 상태를 새 상태로 갱신한다 */
        const last = previous.vpcId === vpcId ? previous : undefined /* 마지막 값을 결정할 조건을 비교한다 */
        return { /* 복구 상태 처리 결과를 호출부에 반환한다 */
          vpcId, /* VPC ID를 관련 항목에 포함한다 */
          status: recovery.status === 'fulfilled' ? recovery.value : last?.status, /* 상태 항목에 대응하는 값을 지정한다 */
          watch: observer.status === 'fulfilled' ? observer.value : last?.watch, /* watch 항목에 대응하는 값을 지정한다 */
          error: recovery.status === 'rejected' ? recovery.reason.message : undefined, /* 오류 항목에 대응하는 값을 지정한다 */
          watchError: observer.status === 'rejected' ? observer.reason.message : undefined, /* watchError 항목에 대응하는 값을 지정한다 */
        } /* useRecoveryStatus의 처리 범위를 닫는다 */
      }) /* useRecoveryStatus의 처리 범위를 닫는다 */
      return healthPollInterval /* healthPollInterval을 호출부에 반환한다 */
    }).stop /* useRecoveryStatus의 처리 단계를 마친다 */
  }, [vpcId]) /* 복구 상태에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  return state.vpcId === vpcId ? state : {} /* 복구 상태의 조건 충족 여부를 반환한다 */
} /* useRecoveryStatus의 처리 범위를 닫는다 */
