type StopStage = { seq: number; step: string; status: string; code: string
  observed_at?: string; backup_id?: string; backup_at?: string | null }

// 호스트 워커와 관리 API가 함께 쓰는 ansible_workflow.py의 BACKUP_REASONS와 같은 코드를 쓴다.
export const stopBackupReasons: Record<string, string> = {
  db_server_stopped: '실행 중이 아닌 DB EC2가 있습니다.',
  db_ssm_offline: 'DB EC2의 SSM 연결이 끊겼습니다.',
  db_probe_failed: 'DB 서버의 PostgreSQL 상태를 확인하지 못했습니다.',
  db_service_stopped: '중지된 PostgreSQL이 있습니다.',
  backup_service_missing: 'DB 서버에 백업 서비스가 없습니다.',
  backup_primary_missing: '쓰기 가능한 Primary DB를 한 대로 확인하지 못했습니다.',
  backup_bucket_missing: '이 스택의 백업 S3 버킷을 찾지 못했습니다.',
  backup_permission_denied: '관리 VM의 AWS 계정에 EC2·SSM 또는 백업 S3 권한이 없습니다.',
  backup_aws_unavailable: 'AWS에 연결하지 못했습니다.',
  backup_upload_failed: '백업을 S3에 올리지 못했습니다.',
  backup_failed: 'DB 서버의 백업 서비스가 실패했습니다.',
  backup_timeout: '백업이 제한 시간 안에 끝나지 않았습니다.',
  backup_unverified: 'S3에서 완료된 백업을 확인하지 못했습니다.',
  backup_error: '백업 확인 중 오류가 발생했습니다.',
  stop_backup_missing: '이미 중지된 상태이고, 앞선 중지에서 확인한 백업이 없습니다.',
}

const skipReasons: Record<string, string> = {
  backup_disabled: 'S3 백업이 꺼진 스택',
  database_not_installed: 'PostgreSQL 설치 전',
  application_database_absent: '앱 DB 없음',
}

export const stopBackupNextStep = '이 상태로는 인프라 삭제가 막힙니다. 서비스 가동 후 다시 중지하세요.'

export type StopBackup =
  | { status: 'running' }
  | { status: 'failed'; reason: string }
  | { status: 'skipped'; reason: string }
  | { status: 'succeeded'; backupId: string; at?: string; earlier: boolean }

// 실패한 백업은 중지 자체의 실패가 아니므로 단계 표시와 따로 보여 준다.
export function stopBackup(run: { action: string; status: string; events: StopStage[] }): StopBackup | undefined {
  if (run.action !== 'stop') return undefined
  const event = run.events.filter(({ step }) => step === 'stop_backup').sort((a, b) => a.seq - b.seq).at(-1)
  if (!event) return undefined
  if (event.status === 'succeeded' && event.backup_id) {
    return { status: 'succeeded', backupId: event.backup_id, at: event.backup_at ?? undefined,
      earlier: event.code === 'earlier_backup_kept' }
  }
  if (event.status === 'skipped') return { status: 'skipped', reason: skipReasons[event.code] ?? '백업할 데이터 없음' }
  if (event.status === 'running' && (run.status === 'running' || run.status === 'queued')) return { status: 'running' }
  return { status: 'failed', reason: stopBackupReasons[event.code] ?? '백업이 끝나기 전에 작업이 중단됐습니다.' }
}
