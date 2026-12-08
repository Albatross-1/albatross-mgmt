import { ArrowRight, ArrowRightLeft, Check, Clock3, TriangleAlert } from 'lucide-react'
import { useEffect, useState } from 'react'
import { workloadNames } from './FailoverDemo'
import type { DemoNode, DemoWrite, Workload } from './FailoverDemo'
import { formatDateTimeWithSeconds } from './time'

const titles = {
  requested: '시연 요청', accepted: 'AWS 요청 접수 확인', service_down: '서비스 중지 관측', ec2_down: 'EC2 중지 관측',
  ec2_running: 'EC2 재기동 확인', other_response: '다른 AZ HTTP 응답 확인', restore_requested: '조기 복구 요청',
  service_up: '서비스 복구 확인', web_rejoined: '재기동한 EC2의 Web 응답 확인', api_rejoined: '재기동한 EC2의 FastAPI 응답 확인',
  db_promoted: '새 PostgreSQL Primary 승격', db_writer_verified: '예시 앱의 Writer 쓰기 확인',
  db_replica_rejoined: '기존 PostgreSQL 노드 복제 재합류', completed: '시연 완료',
  unverified: '시연 관측 결과 확인 필요', failed: '시연 요청 또는 실행 실패',
}

export type DemoEvent = {
  run_id: string; kind: keyof typeof titles; action: 'service' | 'ec2'; workload?: Workload; observed_at: string
  target: DemoNode; response: { node: DemoNode; http_status: number } | null; message: string | null
  standby?: DemoNode | null; db_write?: DemoWrite | null
}
type History = { events: DemoEvent[]; error?: boolean }

export function DemoObservation({ event }: { event: DemoEvent }) {
  const { kind } = event
  const style = kind === 'service_down' || kind === 'ec2_down' || kind === 'failed' ? { tone: 'bad', Icon: TriangleAlert }
    : kind === 'service_up' || kind === 'web_rejoined' || kind === 'api_rejoined' || kind === 'db_replica_rejoined' || kind === 'completed'
      ? { tone: 'good', Icon: Check }
      : kind === 'other_response' || kind === 'db_promoted' || kind === 'db_writer_verified' ? { tone: 'blue', Icon: ArrowRightLeft }
        : { tone: 'blue', Icon: Clock3 }
  const at = Date.parse(event.observed_at)
  const alternative = kind === 'other_response' ? event.response?.node : event.standby ?? event.db_write?.node
  return <li className="availability-row">
    <span className={`alert-icon ${style.tone}`}><style.Icon size={16} aria-hidden="true" /></span>
    <div className="availability-event">
      <div className="availability-event-title">
        <strong>{titles[kind]}</strong>
        <span className="availability-event-target">{event.target.name} · {event.target.zone}{alternative && <>
          <ArrowRight size={13} role="img" aria-label="에서" />{alternative.name} · {alternative.zone}
        </>}</span>
      </div>
      <small>{workloadNames[event.workload ?? 'web']} {event.action === 'service' ? '서비스 시연' : 'EC2 시연'}
        {event.response && <> · HTTP {event.response.http_status}</>}
        {event.db_write && <> · {event.db_write.via.name} 경유 · 임시 쓰기와 롤백</>}
        {event.message && <> · {event.message}</>}
      </small>
    </div>
    <time className="mono" dateTime={event.observed_at} >{formatDateTimeWithSeconds(at)}</time>
  </li>
}

export function useDemoHistory(stackId?: string, vpcId?: string): History {
  const [data, setData] = useState<History & { scope: string }>()
  const scope = stackId && vpcId ? `${stackId}:${vpcId}` : undefined
  useEffect(() => {
    if (!stackId || !vpcId) return
    const requestScope = `${stackId}:${vpcId}`
    const path = `/api/stacks/${encodeURIComponent(stackId)}/failover-demo/timeline?` + new URLSearchParams({ vpc_id: vpcId })
    const controller = new AbortController()
    let timer: number | undefined
    let available = true
    async function poll() {
      try {
        const response = await fetch(path, { cache: 'no-store',
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(8_000)]) })
        if (response.status === 404) {
          available = false
          if (!controller.signal.aborted) setData({ scope: requestScope, events: [] })
          return
        }
        if (!response.ok) throw new Error('Failover history unavailable')
        const rows: DemoEvent[] = await response.json()
        if (!Array.isArray(rows) || rows.some((row) => !Object.hasOwn(titles, row.kind) || !Number.isFinite(Date.parse(row.observed_at)))) {
          throw new Error('Invalid failover history')
        }
        if (!controller.signal.aborted) setData({ scope: requestScope, events: rows })
      } catch {
        if (!controller.signal.aborted) setData((previous) => ({ scope: requestScope, events: previous?.scope === requestScope ? previous.events : [], error: true }))
      } finally {
        if (!controller.signal.aborted && available) timer = window.setTimeout(poll, 5_000)
      }
    }
    void poll()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [stackId, vpcId])
  return data && data.scope === scope ? data : { events: [] }
}
