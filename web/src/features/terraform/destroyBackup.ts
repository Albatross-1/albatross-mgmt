import type { TerraformEvent, TerraformRun } from './terraformProgressState'

// 관리 API의 terraform_destroy_backup.py가 기록하는 실패 코드와 같다.
export const destroyBackupErrors: Record<string, string> = {
  db_server_stopped: 'DB EC2가 실행 중이 아니어서 DB를 백업하지 못했습니다. EC2를 시작하고 서비스를 확인한 뒤 다시 삭제하세요.',
  db_ssm_offline: 'DB EC2의 SSM 연결이 끊겨 DB를 백업하지 못했습니다. SSM Agent와 네트워크를 확인한 뒤 다시 삭제하세요.',
  db_probe_failed: 'DB 서버의 PostgreSQL 상태를 확인하지 못했습니다. 서비스 상태를 확인한 뒤 다시 삭제하세요.',
  db_service_stopped: 'PostgreSQL이 중지되어 DB를 백업하지 못했습니다. 서비스 가동 후 다시 삭제하세요.',
  backup_service_missing: 'DB 서버에 백업 서비스가 없습니다. 서비스 가동을 다시 실행한 뒤 삭제하세요.',
  backup_primary_missing: '쓰기 가능한 Primary DB를 한 대로 확인하지 못했습니다. Patroni 상태를 확인한 뒤 다시 삭제하세요.',
  backup_disabled: '이 스택은 S3 백업이 꺼져 있어 삭제 전 백업을 할 수 없습니다.',
  backup_bucket_missing: '이 스택의 백업 S3 버킷을 찾지 못했습니다.',
  backup_permission_denied: '관리 VM의 AWS 계정에 EC2·SSM 또는 백업 S3 권한이 없습니다. 권한을 확인한 뒤 다시 삭제하세요.',
  backup_aws_unavailable: 'AWS에 연결하지 못해 DB를 백업하지 못했습니다. AWS 로그인과 네트워크를 확인하세요.',
  backup_upload_failed: 'DB 백업을 S3에 올리지 못했습니다. DB 서버의 S3 쓰기 권한과 연결을 확인하세요.',
  backup_failed: 'DB 백업 서비스가 실패했습니다. DB 서버에서 albatross-db-backup.service 로그를 확인하세요.',
  backup_timeout: 'DB 백업이 제한 시간 안에 끝나지 않았습니다. 잠시 뒤 다시 삭제하면 실행 중인 백업에 이어서 확인합니다.',
  backup_unverified: '백업 서비스는 끝났지만 S3에서 완료된 백업을 확인하지 못했습니다.',
  backup_error: 'DB 백업 확인 중 오류가 발생했습니다. 관리 API 로그를 확인하세요.',
}

const skipReasons: Record<string, string> = {
  database_server_absent: '삭제할 DB 서버 없음',
  database_not_installed: 'PostgreSQL 설치 전',
  application_database_absent: '앱 DB 없음',
}

export type DestroyBackup =
  | { status: 'running' }
  | { status: 'failed' }
  | { status: 'skipped'; reason: string }
  | { status: 'succeeded'; backupId: string; checkedAt?: string; previous: boolean; atStop?: true }

function isDestroy(run?: TerraformRun): run is TerraformRun {
  return run?.source === 'dashboard' && run.events?.find(({ seq }) => seq === 1)?.step === 'destroy'
}

function lastEvent(run: TerraformRun, step: string): TerraformEvent | undefined {
  return run.events?.filter((event) => event.step === step).at(-1)
}

export function destroyBackup(run?: TerraformRun): DestroyBackup | undefined {
  if (!isDestroy(run)) return undefined
  if (lastEvent(run, 'skip_backup')) return { status: 'skipped', reason: '운영자가 백업 없이 삭제 승인' }
  const event = lastEvent(run, 'backup_database')
  if (event?.status === 'succeeded' && event.aws_id) {
    return { status: 'succeeded', backupId: event.aws_id, checkedAt: event.observed_at,
      previous: event.evidence === 'previous_backup_reused',
      ...(event.evidence === 'stop_backup_reused' && { atStop: true as const }) }
  }
  if (event?.status === 'skipped') return { status: 'skipped', reason: skipReasons[event.evidence ?? ''] ?? '백업할 데이터 없음' }
  if (event?.status === 'failed') return { status: 'failed' }
  // 끝난 실행에 진행 중 기록만 있으면 백업 도중 중단된 것이다.
  return event && { status: run.status === 'running' ? 'running' : 'failed' }
}

// 백업 단계에서 멈춘 마지막 삭제에만 예외 삭제를 제공한다. 서버가 같은 조건을 다시 확인한다.
export function failedDestroyBackup(run?: TerraformRun): { runId: string; code: string; reason: string } | undefined {
  if (!isDestroy(run) || run.status !== 'failed') return undefined
  const event = lastEvent(run, 'backup_database')
  if (event?.status !== 'failed' || !event.evidence) return undefined
  return { runId: run.run_id, code: event.evidence,
    reason: destroyBackupErrors[event.evidence] ?? 'DB 백업을 하지 못해 삭제를 중단했습니다.' }
}

export function skipBackupRequest(run: TerraformRun | undefined, stackName: string, typed: string) {
  const failed = failedDestroyBackup(run)
  return failed && typed === stackName
    ? { skip_backup: { failed_run_id: failed.runId, stack_name: typed } } : undefined
}
