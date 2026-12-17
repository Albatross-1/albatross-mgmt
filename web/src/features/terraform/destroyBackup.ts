import type { TerraformEvent, TerraformRun } from './terraformProgressState' /* terraformProgressState에서 타입 정보만 가져온다 */

// 관리 API의 terraform_destroy_backup.py가 기록하는 실패 코드와 같다.
export const destroyBackupErrors: Record<string, string> = { /* 삭제 전 백업의 destroyBackupErrors을 정한다 */
  db_server_stopped: 'DB EC2가 실행 중이 아니어서 DB를 백업하지 못했습니다. EC2를 시작하고 서비스를 확인한 뒤 다시 삭제하세요.', /* db_server_stopped 항목에 대응하는 값을 지정한다 */
  db_ssm_offline: 'DB EC2의 SSM 연결이 끊겨 DB를 백업하지 못했습니다. SSM Agent와 네트워크를 확인한 뒤 다시 삭제하세요.', /* db_ssm_offline 항목에 대응하는 값을 지정한다 */
  db_probe_failed: 'DB 서버의 PostgreSQL 상태를 확인하지 못했습니다. 서비스 상태를 확인한 뒤 다시 삭제하세요.', /* DB 응답 검사 실패 항목에 대응하는 값을 지정한다 */
  db_service_stopped: 'PostgreSQL이 중지되어 DB를 백업하지 못했습니다. 서비스 가동 후 다시 삭제하세요.', /* db_service_stopped 항목에 대응하는 값을 지정한다 */
  backup_service_missing: 'DB 서버에 백업 서비스가 없습니다. 서비스 가동을 다시 실행한 뒤 삭제하세요.', /* 백업 서비스 누락된 항목에 대응하는 값을 지정한다 */
  backup_primary_missing: '쓰기 가능한 Primary DB를 한 대로 확인하지 못했습니다. Patroni 상태를 확인한 뒤 다시 삭제하세요.', /* 백업 Primary 누락된 값에 표시할 문구를 연결한다 */
  backup_disabled: '이 스택은 S3 백업이 꺼져 있어 삭제 전 백업을 할 수 없습니다.', /* 백업 비활성 상태 값에 표시할 문구를 연결한다 */
  backup_bucket_missing: '이 스택의 백업 S3 버킷을 찾지 못했습니다.', /* 백업 버킷 누락된 값에 표시할 문구를 연결한다 */
  backup_permission_denied: '관리 VM의 AWS 계정에 EC2·SSM 또는 백업 S3 권한이 없습니다. 권한을 확인한 뒤 다시 삭제하세요.', /* backup_permission_denied 값에 표시할 문구를 연결한다 */
  backup_aws_unavailable: 'AWS에 연결하지 못해 DB를 백업하지 못했습니다. AWS 로그인과 네트워크를 확인하세요.', /* backup_aws_unavailable 항목에 대응하는 값을 지정한다 */
  backup_upload_failed: 'DB 백업을 S3에 올리지 못했습니다. DB 서버의 S3 쓰기 권한과 연결을 확인하세요.', /* backup_upload_failed 항목에 대응하는 값을 지정한다 */
  backup_failed: 'DB 백업 서비스가 실패했습니다. DB 서버에서 albatross-db-backup.service 로그를 확인하세요.', /* 백업 실패 항목에 대응하는 값을 지정한다 */
  backup_timeout: 'DB 백업이 제한 시간 안에 끝나지 않았습니다. 잠시 뒤 다시 삭제하면 실행 중인 백업에 이어서 확인합니다.', /* 백업 제한 시간 항목에 대응하는 값을 지정한다 */
  backup_unverified: '백업 서비스는 끝났지만 S3에서 완료된 백업을 확인하지 못했습니다.', /* 백업 확인 필요 값에 표시할 문구를 연결한다 */
  backup_error: 'DB 백업 확인 중 오류가 발생했습니다. 관리 API 로그를 확인하세요.', /* 백업 오류 항목에 대응하는 값을 지정한다 */
} /* 삭제 전 백업의 처리 범위를 닫는다 */

const skipReasons: Record<string, string> = { /* 삭제 전 백업의 skipReasons을 정한다 */
  database_server_absent: '삭제할 DB 서버 없음', /* database_server_absent 값에 표시할 문구를 연결한다 */
  database_not_installed: 'PostgreSQL 설치 전', /* database_not_installed 항목에 대응하는 값을 지정한다 */
  application_database_absent: '앱 DB 없음', /* application_database_absent 값에 표시할 문구를 연결한다 */
} /* 삭제 전 백업의 처리 범위를 닫는다 */

export type DestroyBackup = /* 삭제 전 백업에서 사용할 DestroyBackup 타입을 정의한다 */
  | { status: 'running' } /* 상태를 DestroyBackup 처리에 사용한다 */
  | { status: 'failed' } /* 상태를 DestroyBackup 처리에 사용한다 */
  | { status: 'skipped'; reason: string } /* 상태를 DestroyBackup 처리에 사용한다 */
  | { status: 'succeeded'; backupId: string; checkedAt?: string; previous: boolean; atStop?: true } /* 상태를 DestroyBackup 처리에 사용한다 */

function isDestroy(run?: TerraformRun): run is TerraformRun { /* 삭제 전 백업에서 destroy 조건을 확인한다 */
  return run?.source === 'dashboard' && run.events?.find(({ seq }) => seq === 1)?.step === 'destroy' /* 삭제 전 백업의 조건 충족 여부를 반환한다 */
} /* isDestroy의 처리 범위를 닫는다 */

function lastEvent(run: TerraformRun, step: string): TerraformEvent | undefined { /* 실행, 단계를 받아 삭제 전 백업의 lastEvent 작업을 처리한다 */
  return run.events?.filter((event) => event.step === step).at(-1) /* 삭제 전 백업의 조건 충족 여부를 반환한다 */
} /* lastEvent의 처리 범위를 닫는다 */

export function destroyBackup(run?: TerraformRun): DestroyBackup | undefined { /* 삭제 전 백업에서 백업을 삭제한다 */
  if (!isDestroy(run)) return undefined /* isDestroy 값이 있는지 확인한다 */
  if (lastEvent(run, 'skip_backup')) return { status: 'skipped', reason: '운영자가 백업 없이 삭제 승인' } /* 마지막 이벤트 조건에 해당하면 여기서 결과를 반환한다 */
  const event = lastEvent(run, 'backup_database') /* lastEvent 호출 결과를 이벤트 값으로 사용한다 */
  if (event?.status === 'succeeded' && event.aws_id) { /* 이벤트 값이 비교 기준과 일치하는지 확인한다 */
    return { status: 'succeeded', backupId: event.aws_id, checkedAt: event.observed_at, /* 삭제 전 백업 처리 결과를 호출부에 반환한다 */
      previous: event.evidence === 'previous_backup_reused', /* 이전 항목에 대응하는 값을 지정한다 */
      ...(event.evidence === 'stop_backup_reused' && { atStop: true as const }) } /* 삭제 전 백업에서 를 호출한다 */
  } /* destroyBackup의 처리 범위를 닫는다 */
  if (event?.status === 'skipped') return { status: 'skipped', reason: skipReasons[event.evidence ?? ''] ?? '백업할 데이터 없음' } /* skipped 조건에 해당하면 여기서 결과를 반환한다 */
  if (event?.status === 'failed') return { status: 'failed' } /* 이벤트 조건에 해당하면 여기서 결과를 반환한다 */
  // 끝난 실행에 진행 중 기록만 있으면 백업 도중 중단된 것이다.
  return event && { status: run.status === 'running' ? 'running' : 'failed' } /* 삭제 전 백업의 조건 충족 여부를 반환한다 */
} /* destroyBackup의 처리 범위를 닫는다 */

// 백업 단계에서 멈춘 마지막 삭제에만 예외 삭제를 제공한다. 서버가 같은 조건을 다시 확인한다.
export function failedDestroyBackup(run?: TerraformRun): { runId: string; code: string; reason: string } | undefined { /* 실행을 받아 삭제 전 백업의 failedDestroyBackup 작업을 처리한다 */
  if (!isDestroy(run) || run.status !== 'failed') return undefined /* isDestroy 값이 있는지 확인한다 */
  const event = lastEvent(run, 'backup_database') /* lastEvent 호출 결과를 이벤트 값으로 사용한다 */
  if (event?.status !== 'failed' || !event.evidence) return undefined /* 이벤트 값이 있는지 확인한다 */
  return { runId: run.run_id, code: event.evidence, /* 삭제 전 백업 처리 결과를 호출부에 반환한다 */
    reason: destroyBackupErrors[event.evidence] ?? 'DB 백업을 하지 못해 삭제를 중단했습니다.' } /* 사유 항목에 대응하는 값을 지정한다 */
} /* failedDestroyBackup의 처리 범위를 닫는다 */

export function skipBackupRequest(run: TerraformRun | undefined, stackName: string, typed: string) { /* 실행, 스택 이름을 받아 삭제 전 백업의 skipBackupRequest 작업을 처리한다 */
  const failed = failedDestroyBackup(run) /* failedDestroyBackup 호출 결과를 실패 값으로 사용한다 */
  return failed && typed === stackName /* 삭제 전 백업의 조건 충족 여부를 반환한다 */
    ? { skip_backup: { failed_run_id: failed.runId, stack_name: typed } } : undefined /* 삭제 전 백업 조건이 참일 때 사용할 값을 정한다 */
} /* skipBackupRequest의 처리 범위를 닫는다 */
