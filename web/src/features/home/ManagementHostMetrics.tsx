import { managementFetch } from '../../api/client.ts'
import { startPolling } from '../../observations/polling'
import { Cpu, MemoryStick, Server } from 'lucide-react'
import { useEffect, useState } from 'react'
import { formatMetric } from '../monitoring/metricFormat'
import { formatTime } from '../../utils/time'
import { ResourceMark } from '../../components/visuals'

type HostSnapshot = {
  status: 'ready' | 'warming_up' | 'unavailable'
  observed_at: string | null
  cpu_percent: number | null
  memory_used_bytes: number | null
  memory_total_bytes: number | null
}

const memorySize = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 2 })
function gib(bytes: number | null) {
  return bytes === null ? '미확인' : memorySize.format(bytes / 2 ** 30) + ' GiB'
}

async function readHost(signal: AbortSignal): Promise<HostSnapshot> {
  const response = await managementFetch('/api/metrics/management-host', { signal })
  if (!response.ok) throw new Error('관리 VM 지표 조회 불가')
  const value = await response.json()
  if (!['ready', 'warming_up', 'unavailable'].includes(value?.status)) throw new Error('관리 VM 지표 응답 오류')
  const number = (input: unknown, min: number, max = Number.MAX_SAFE_INTEGER) =>
    typeof input === 'number' && Number.isFinite(input) && input >= min && input <= max ? input : null
  const total = number(value.memory_total_bytes, 1)
  return {
    status: value.status,
    observed_at: typeof value.observed_at === 'string' && Number.isFinite(Date.parse(value.observed_at)) ? value.observed_at : null,
    cpu_percent: number(value.cpu_percent, 0, 100),
    memory_used_bytes: total === null ? null : number(value.memory_used_bytes, 0, total),
    memory_total_bytes: total,
  }
}

const unavailable: HostSnapshot = { status: 'unavailable', observed_at: null, cpu_percent: null, memory_used_bytes: null, memory_total_bytes: null }

export function ManagementHostMetrics() {
  const [snapshot, setSnapshot] = useState<HostSnapshot>()
  const [delayed, setDelayed] = useState(false)
  useEffect(() => {
    return startPolling(async (signal) => {
      try {
        const value = await readHost(AbortSignal.any([signal, AbortSignal.timeout(8_000)]))
        if (!signal.aborted) {
          setDelayed(value.status === 'unavailable')
          setSnapshot((previous) => value.status === 'unavailable' && previous?.status === 'ready' ? previous : value)
        }
      } catch {
        if (!signal.aborted) {
          setDelayed(true)
          setSnapshot((previous) => previous ?? unavailable)
        }
      }
      return 5_000
    }).stop
  }, [])

  const cpu = snapshot?.cpu_percent ?? null
  const used = snapshot?.memory_used_bytes ?? null
  const total = snapshot?.memory_total_bytes ?? null
  const observed = snapshot?.observed_at
  return <section className="card panel home-host" aria-labelledby="home-host-title">
    <header className="home-host-heading">
      <div><Server size={19} aria-hidden="true" /><h2 id="home-host-title">관리 VM</h2></div>
      <div className="home-host-time">
        {!snapshot || snapshot.status === 'warming_up' ? <span role="status">
          <span aria-hidden="true"><ResourceMark status={{ label: '첫 수집 대기', tone: 'blue' }} /></span>첫 수집 대기
        </span> : snapshot.status === 'unavailable' ? <span role="status">조회 불가</span> : delayed ? <span role="status">최근 자료 표시 중</span> : null}
        {observed ? <time dateTime={observed}>최근 수집 {formatTime(Date.parse(observed))} KST</time> : <span>수집 시각 미확인</span>}
      </div>
    </header>
    <dl className="home-host-readings">
      <div>
        <dt><Cpu size={16} aria-hidden="true" />CPU 사용률</dt>
        <dd>{cpu === null ? <span className="subtle">미확인</span> : <><strong>{formatMetric(cpu, '%')}</strong>
          <meter min={0} max={100} value={cpu} aria-label="CPU 사용률" /></>}</dd>
      </div>
      <div>
        <dt><MemoryStick size={16} aria-hidden="true" />RAM 사용량</dt>
        <dd><strong>{gib(used)}</strong>{total !== null && <small> / {gib(total)}</small>}
          {used !== null && total !== null && <meter min={0} max={total} value={used} aria-label="RAM 사용량"
            aria-valuetext={gib(used) + ' / ' + gib(total)} />}</dd>
      </div>
    </dl>
  </section>
}
