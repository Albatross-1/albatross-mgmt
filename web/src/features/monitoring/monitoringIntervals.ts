export type MonitoringIntervals = {
  collection?: string | null
  prometheus_scrape?: string | null
  loki_flush?: string | null
}

type Source = { stack_id?: string | null; monitoring_intervals?: MonitoringIntervals | null }

// 같은 스택의 워크로드에서만 Telegraf 설정을 표시한다. 모니터링 호스트는 수집 방식이 다르다.
export function nodeIntervals(source?: Source, stackId?: string, role?: string | null) {
  if (!stackId || source?.stack_id !== stackId || !role || !['web', 'api', 'db', 'db_standby', 'db_restore'].includes(role)) return
  return source.monitoring_intervals ?? undefined
}

function duration(value: unknown): value is string {
  return typeof value === 'string' && value.length <= 24 && /[1-9]/.test(value)
    && /^(?:[0-9]+(?:\.[0-9]+)?(?:ms|s|m|h))+$/.test(value)
}

export function intervalLabel(kind: 'metrics' | 'logs', intervals?: MonitoringIntervals) {
  const value = kind === 'metrics' ? intervals?.collection : intervals?.loki_flush
  if (!duration(value)) return
  const scrape = intervals?.prometheus_scrape
  const title = kind === 'logs' ? 'Loki 로그 전송 주기 ' + value
    : 'Telegraf 지표 수집 주기 ' + value + (duration(scrape) ? ' · Prometheus 수집 주기 ' + scrape : '')
  return { value, title }
}
