import type { ServiceLogRow } from './serviceLogs.ts'

export type DatabaseActivity = {
  role: 'primary' | 'secondary' | 'unavailable'
  observed_at: string
  sql_logging: boolean | null
  replication: 'streaming' | 'disconnected' | 'paused' | null
  received_lsn: string | null
  replay_lsn: string | null
  pending_bytes: number | null
  last_replayed_at: string | null
}

// 서버 이름이나 부팅 때 지정한 역할로 현재 Primary를 추정하지 않는다.
export function readActivity(value: unknown, collectedAt: string): DatabaseActivity | undefined {
  if (!value || typeof value !== 'object') return
  const sample = value as DatabaseActivity
  if (typeof sample.observed_at !== 'string') return
  const age = Date.parse(collectedAt) - Date.parse(sample.observed_at)
  if (!Number.isFinite(age) || age < 0 || age > 45_000
    || !['primary', 'secondary', 'unavailable'].includes(sample.role)
    || (sample.sql_logging != null && typeof sample.sql_logging !== 'boolean')
    || (sample.replication != null && !['streaming', 'disconnected', 'paused'].includes(sample.replication))
    || (sample.pending_bytes != null && (!Number.isSafeInteger(sample.pending_bytes) || sample.pending_bytes < 0))
    || (sample.last_replayed_at != null && (typeof sample.last_replayed_at !== 'string' || !Number.isFinite(Date.parse(sample.last_replayed_at))))
    || [sample.received_lsn, sample.replay_lsn].some(lsn => lsn != null && (typeof lsn !== 'string' || !/^[0-9A-F]{1,8}\/[0-9A-F]{1,8}$/.test(lsn)))) return
  return sample
}

// Loki의 스트림별 묶음을 실행 시각 순으로 읽는다. 비우기 경계는 최초 수신 순번을 유지한다.
export function databaseRows(rows: ServiceLogRow[]) {
  return [...rows].sort((a, b) => Date.parse(a.timestamp ?? '') - Date.parse(b.timestamp ?? '') || a.position - b.position)
}
