import { startPolling } from './polling' /* DB 백업에 필요한 polling 모듈을 불러온다 */
import { requestJson } from '../api/client.ts' /* DB 백업에 필요한 client.ts 모듈을 불러온다 */
import { useEffect, useMemo, useState } from 'react' /* DB 백업에 필요한 React 기능을 불러온다 */

export type DatabaseBackup = { /* DB 백업에서 사용할 DatabaseBackup 타입을 정의한다 */
  stack_id: string /* 스택 ID 항목에 대응하는 값을 지정한다 */
  vpc_id: string | null /* VPC ID 항목에 대응하는 값을 지정한다 */
  status: 'verified' | 'no_backup' | 'not_configured' | 'unavailable' /* 상태 항목에 대응하는 값을 지정한다 */
  destination: { bucket_name: string; region: string; configured_source_instance_id: string } | null /* destination 항목에 대응하는 값을 지정한다 */
  latest_backup: { /* 최근 백업 항목에 대응하는 값을 지정한다 */
    backup_id: string; source_instance_id: string; created_at: string | null; observed_at: string; evidence: 's3_manifest' /* 백업 ID 항목에 대응하는 값을 지정한다 */
  } | null /* DatabaseBackup의 처리 단계를 마친다 */
  schedule?: { status: 'active' | 'inactive'; on_calendar: string | null; enabled: boolean; next_run_at: string | null; observed_at: string } | null /* 일정 항목에 대응하는 값을 지정한다 */
} /* DatabaseBackup의 처리 범위를 닫는다 */

export function backupScheduleLabel(schedule: DatabaseBackup['schedule']) { /* 일정을 받아 DB 백업의 backupScheduleLabel 작업을 처리한다 */
  if (!schedule) return '주기 미확인' /* 일정 조건에 해당하면 여기서 결과를 반환한다 */
  if (schedule.status === 'inactive' || !schedule.enabled) return '자동 실행 꺼짐' /* schedule.status 조건에 해당하면 여기서 결과를 반환한다 */
  const rule = schedule.on_calendar /* DB 백업의 규칙을 정한다 */
  const seoulDaily = rule?.match(/^\*-\*-\* (\d{2}:\d{2}):00 Asia\/Seoul$/) /* DB 백업의 seoulDaily를 정한다 */
  return seoulDaily ? `매일 ${seoulDaily[1]} KST` : rule ?? '주기 미확인' /* DB 백업 처리 결과를 호출부에 반환한다 */
} /* backupScheduleLabel의 처리 범위를 닫는다 */

export function useDatabaseBackup(stackId?: string, vpcId?: string, completedDestroy?: string) { /* DB 백업에서 데이터베이스 백업을 관리한다 */
  const scope = useMemo(() => stackId && vpcId ? { stackId, vpcId, completedDestroy } : undefined, /* 범위 계산 결과를 의존 값이 바뀔 때까지 재사용한다 */
    [stackId, vpcId, completedDestroy]) /* 스택 ID를 useDatabaseBackup 처리에 사용한다 */
  const [snapshot, setSnapshot] = useState<{ scope: NonNullable<typeof scope>; data: DatabaseBackup }>() /* 스냅샷을 화면 상태로 두고 갱신 함수를 받는다 */
  useEffect(() => { /* DB 백업 상태와 외부 동작을 동기화한다 */
    if (!scope) return /* 범위 조건이 성립하지 않는 경우를 처리한다 */
    const requestScope = scope /* DB 백업의 요청 범위를 정한다 */
    const { stackId, vpcId } = requestScope /* DB 백업의 스택 ID를 정한다 */
    return startPolling(async (signal) => { /* startPolling 호출 결과를 반환한다 */
      try { /* DB 백업 작업 중 발생할 예외를 이 범위에서 처리한다 */
        const data = await requestJson<DatabaseBackup>('/api/stacks/' + encodeURIComponent(stackId) + '/database-backup', /* 비동기 작업을 마친 뒤 데이터를 받는다 */
          'DB 백업 정보를 조회하지 못했습니다.', { signal: AbortSignal.any([signal, AbortSignal.timeout(20_000)]) }) /* ‘백업 정보를 조회하지 못했습니다’ 문구를 DB 백업에 포함한다 */
        if (!signal.aborted) { /* 취소되지 않은 요청만 후속 처리를 진행한다 */
          setSnapshot(data?.stack_id === stackId && data.vpc_id === vpcId ? { scope: requestScope, data } : undefined) /* 스냅샷을 새 상태로 갱신한다 */
        } /* useDatabaseBackup의 처리 범위를 닫는다 */
      } catch { /* DB 백업에서 처리 중 발생한 오류를 받아 처리한다 */
        if (!signal.aborted) setSnapshot(undefined) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
      } /* useDatabaseBackup의 처리 범위를 닫는다 */
      return 60_000 /* 60_000를 호출부에 반환한다 */
    }).stop /* useDatabaseBackup의 처리 단계를 마친다 */
  }, [scope]) /* DB 백업에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
  return snapshot?.scope === scope ? snapshot?.data : undefined /* DB 백업의 조건 충족 여부를 반환한다 */
} /* useDatabaseBackup의 처리 범위를 닫는다 */
