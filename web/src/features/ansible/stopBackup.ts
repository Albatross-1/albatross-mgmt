type StopStage = { seq: number; step: string; status: string; code: string /* 서비스 중지 백업에서 사용할 StopStage 타입을 정의한다 */
  observed_at?: string; backup_id?: string; backup_at?: string | null } /* 관측 시각 항목에 대응하는 값을 지정한다 */

// 호스트 워커와 관리 API가 함께 쓰는 ansible_workflow.py의 BACKUP_REASONS와 같은 코드를 쓴다.
export const stopBackupReasons: Record<string, string> = { /* 서비스 중지 백업의 stopBackupReasons을 정한다 */
  db_server_stopped: '실행 중이 아닌 DB EC2가 있습니다.', /* db_server_stopped 값에 표시할 문구를 연결한다 */
  db_ssm_offline: 'DB EC2의 SSM 연결이 끊겼습니다.', /* db_ssm_offline 항목에 대응하는 값을 지정한다 */
  db_probe_failed: 'DB 서버의 PostgreSQL 상태를 확인하지 못했습니다.', /* DB 응답 검사 실패 항목에 대응하는 값을 지정한다 */
  db_service_stopped: '중지된 PostgreSQL이 있습니다.', /* db_service_stopped 값에 표시할 문구를 연결한다 */
  backup_service_missing: 'DB 서버에 백업 서비스가 없습니다.', /* 백업 서비스 누락된 항목에 대응하는 값을 지정한다 */
  backup_primary_missing: '쓰기 가능한 Primary DB를 한 대로 확인하지 못했습니다.', /* 백업 Primary 누락된 값에 표시할 문구를 연결한다 */
  backup_bucket_missing: '이 스택의 백업 S3 버킷을 찾지 못했습니다.', /* 백업 버킷 누락된 값에 표시할 문구를 연결한다 */
  backup_permission_denied: '관리 VM의 AWS 계정에 EC2·SSM 또는 백업 S3 권한이 없습니다.', /* backup_permission_denied 값에 표시할 문구를 연결한다 */
  backup_aws_unavailable: 'AWS에 연결하지 못했습니다.', /* backup_aws_unavailable 항목에 대응하는 값을 지정한다 */
  backup_upload_failed: '백업을 S3에 올리지 못했습니다.', /* backup_upload_failed 값에 표시할 문구를 연결한다 */
  backup_failed: 'DB 서버의 백업 서비스가 실패했습니다.', /* 백업 실패 항목에 대응하는 값을 지정한다 */
  backup_timeout: '백업이 제한 시간 안에 끝나지 않았습니다.', /* 백업 제한 시간 값에 표시할 문구를 연결한다 */
  backup_unverified: 'S3에서 완료된 백업을 확인하지 못했습니다.', /* 백업 확인 필요 항목에 대응하는 값을 지정한다 */
  backup_error: '백업 확인 중 오류가 발생했습니다.', /* 백업 오류 값에 표시할 문구를 연결한다 */
  stop_backup_missing: '이미 중지된 상태이고, 앞선 중지에서 확인한 백업이 없습니다.', /* stop_backup_missing 값에 표시할 문구를 연결한다 */
} /* 서비스 중지 백업의 처리 범위를 닫는다 */

const skipReasons: Record<string, string> = { /* 서비스 중지 백업의 skipReasons을 정한다 */
  backup_disabled: 'S3 백업이 꺼진 스택', /* 백업 비활성 상태 항목에 대응하는 값을 지정한다 */
  database_not_installed: 'PostgreSQL 설치 전', /* database_not_installed 항목에 대응하는 값을 지정한다 */
  application_database_absent: '앱 DB 없음', /* application_database_absent 값에 표시할 문구를 연결한다 */
} /* 서비스 중지 백업의 처리 범위를 닫는다 */

export const stopBackupNextStep = '이 상태로는 인프라 삭제가 막힙니다. 서비스 가동 후 다시 중지하세요.' /* 서비스 중지 백업의 stopBackupNextStep을 정한다 */

export type StopBackup = /* 서비스 중지 백업에서 사용할 StopBackup 타입을 정의한다 */
  | { status: 'running' } /* 상태를 StopBackup 처리에 사용한다 */
  | { status: 'failed'; reason: string } /* 상태를 StopBackup 처리에 사용한다 */
  | { status: 'skipped'; reason: string } /* 상태를 StopBackup 처리에 사용한다 */
  | { status: 'succeeded'; backupId: string; at?: string; earlier: boolean } /* 상태를 StopBackup 처리에 사용한다 */

// 실패한 백업은 중지 자체의 실패가 아니므로 단계 표시와 따로 보여 준다.
export function stopBackup(run: { action: string; status: string; events: StopStage[] }): StopBackup | undefined { /* 서비스 중지 백업에서 백업을 중지한다 */
  if (run.action !== 'stop') return undefined /* run.action 값이 있는지 확인한다 */
  const event = run.events.filter(({ step }) => step === 'stop_backup').sort((a, b) => a.seq - b.seq).at(-1) /* 이벤트 조건에 맞는 항목만 남긴다 */
  if (!event) return undefined /* 이벤트 값이 있는지 확인한다 */
  if (event.status === 'succeeded' && event.backup_id) { /* event.status 값이 비교 기준과 일치하는지 확인한다 */
    return { status: 'succeeded', backupId: event.backup_id, at: event.backup_at ?? undefined, /* 서비스 중지 백업 처리 결과를 호출부에 반환한다 */
      earlier: event.code === 'earlier_backup_kept' } /* earlier 항목에 대응하는 값을 지정한다 */
  } /* stopBackup의 처리 범위를 닫는다 */
  if (event.status === 'skipped') return { status: 'skipped', reason: skipReasons[event.code] ?? '백업할 데이터 없음' } /* skipped 조건에 해당하면 여기서 결과를 반환한다 */
  if (event.status === 'running' && (run.status === 'running' || run.status === 'queued')) return { status: 'running' } /* event.status 조건에 해당하면 여기서 결과를 반환한다 */
  return { status: 'failed', reason: stopBackupReasons[event.code] ?? '백업이 끝나기 전에 작업이 중단됐습니다.' } /* 서비스 중지 백업 처리 결과를 호출부에 반환한다 */
} /* stopBackup의 처리 범위를 닫는다 */
