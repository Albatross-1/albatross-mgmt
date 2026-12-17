import { useEffect, useState } from 'react'
import { formatDateTimeWithSeconds, formatTime } from '../../utils/time'
import { serviceLogExpiry } from './serviceLogs'
import type { DatabaseActivity } from './databaseActivity'
import './databaseLogs.css'

const receiver = { streaming: 'WAL 수신 중', disconnected: 'WAL 수신 끊김', paused: 'WAL 적용 일시 중지' }

export function DatabaseLogStatus({ sample }: { sample?: DatabaseActivity }) {
  const observed = sample?.observed_at
  const [expired, setExpired] = useState<string>()
  useEffect(() => {
    if (!observed) return
    const timeout = window.setTimeout(() => setExpired(observed), Math.max(0, serviceLogExpiry(observed) - Date.now()))
    return () => window.clearTimeout(timeout)
  }, [observed])

  if (!sample || expired === observed || sample.role === 'unavailable') {
    return <p className="subtle">DB 역할 확인 대기 · KST</p>
  }
  const standby = sample.role === 'secondary'
  return <div className="db-log-status" aria-label="PostgreSQL 관측 상태">
    <div>
      <strong>{standby ? 'Secondary' : 'Primary'}</strong>
      {standby && sample.replication && <span>{receiver[sample.replication]}</span>}
      {standby && sample.pending_bytes != null && <span>적용 대기 {sample.pending_bytes.toLocaleString('ko-KR')} B</span>}
      <time dateTime={observed}>{formatTime(Date.parse(sample.observed_at))} KST</time>
    </div>
    {standby && sample.replication && <div className="db-wal">
      <span>수신 <code>{sample.received_lsn ?? '—'}</code></span>
      <span>적용 <code>{sample.replay_lsn ?? '—'}</code></span>
      <span>마지막 트랜잭션 {sample.last_replayed_at ? formatDateTimeWithSeconds(Date.parse(sample.last_replayed_at)) + ' KST' : '대기 중'}</span>
    </div>}
    {sample.sql_logging !== true && <div className="subtle">{sample.sql_logging === false
      ? 'SQL 수집 대기 · PostgreSQL 로그 설정을 확인하세요.' : 'SQL 수집 상태 미확인'}</div>}
  </div>
}
