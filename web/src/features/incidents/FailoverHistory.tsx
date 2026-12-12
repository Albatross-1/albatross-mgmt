import { usePageVisible } from '../../observations/visibility'
import { managementFetch } from '../../api/client.ts'
import { ArrowRight, ArrowRightLeft, Check, Clock3, TriangleAlert } from 'lucide-react'
import { useEffect, useState } from 'react'
import { workloadNames } from './FailoverDemo'
import type { DemoNode, DemoWrite, Workload } from './FailoverDemo'
import { formatDateTimeWithSeconds } from '../../utils/time'

const titles = {
  requested: '시연 요청', accepted: 'AWS 요청 접수 확인', service_down: '서비스 중지 관측', ec2_down: 'EC2 중지 관측',
  monitor_start: '모니터링 서버가 EC2 시작 요청', systemd_restart: 'systemd 재시작 확인',
  db_primary_returned: '기존 Primary 쓰기·복제 확인', ec2_running: 'EC2 재기동 확인', other_response: '다른 AZ HTTP 응답 확인', restore_requested: '조기 복구 요청',
  service_up: '서비스 복구 확인', web_rejoined: '재기동한 EC2의 Web 응답 확인', api_rejoined: '재기동한 EC2의 FastAPI 응답 확인',
  db_promoted: '새 PostgreSQL Primary 승격', db_writer_verified: '예시 앱의 Writer 쓰기 확인',
  db_replica_rejoined: '기존 PostgreSQL 노드 복제 재합류', completed: '시연 완료',
  unverified: '시연 관측 결과 확인 필요', failed: '시연 요청 또는 실행 실패',
}

export type DemoEvent = {
  run_id: string; kind: keyof typeof titles; action: 'service' | 'ec2'; workload?: Workload; observed_at: string
  target: DemoNode; response: { node: DemoNode; http_status: number } | null; message: string | null
  standby?: DemoNode | null; db_write?: DemoWrite | null; vpc_id?: string; monitor_zone?: string | null
}
type History = { events: DemoEvent[]; error?: boolean; loading?: boolean }

export function DemoObservation({ event, currentVpcId }: { event: DemoEvent; currentVpcId?: string | null }) {
  const { kind } = event
  const style = kind === 'service_down' || kind === 'ec2_down' || kind === 'failed' ? { tone: 'bad', Icon: TriangleAlert }
    : kind === 'service_up' || kind === 'web_rejoined' || kind === 'api_rejoined' || kind === 'db_replica_rejoined' || kind === 'db_primary_returned' || kind === 'completed'
      ? { tone: 'good', Icon: Check }
      : kind === 'other_response' || kind === 'db_promoted' || kind === 'db_writer_verified' ? { tone: 'blue', Icon: ArrowRightLeft }
        : { tone: 'blue', Icon: Clock3 }
  const at = Date.parse(event.observed_at)
  const alternative = kind === 'other_response' ? event.response?.node : event.standby ?? event.db_write?.node
  return <li className="availability-row">
    <span className={`alert-icon ${style.tone}`}><style.Icon size={16} aria-hidden="true" /></span>
    <div className="availability-event">
      <div className="availability-event-title">
        <strong>{titles[kind]}</strong><span className="app-environment is-demo">모의 사고</span>
        <span className="availability-event-target">{event.target.name} · {event.target.zone}{alternative && <>
          <ArrowRight size={13} role="img" aria-label="에서" />{alternative.name} · {alternative.zone}
        </>}</span>
      </div>
      <small>{workloadNames[event.workload ?? 'web']} {event.action === 'service' ? '서비스 시연' : 'EC2 시연'}
        {event.vpc_id && event.vpc_id !== currentVpcId && <> · 이전 VPC <code>{event.vpc_id}</code></>}
        {event.response && <> · HTTP {event.response.http_status}</>}
        {event.db_write && <> · {event.db_write.via.name} 경유 · 임시 쓰기와 롤백</>}
        {event.monitor_zone && <> · {event.monitor_zone}</>}
        {event.message && <> · {event.message}</>}
      </small>
    </div>
    <time className="mono" dateTime={event.observed_at} >{formatDateTimeWithSeconds(at)}</time>
  </li>
}

export function useDemoHistory(stackId?: string, vpcId?: string): History {
  const [data, setData] = useState<History & { scope: string }>()
  const scope = stackId ? `${stackId}:${vpcId ?? ''}` : undefined
  const visible = usePageVisible()
  useEffect(() => {
    if (!stackId || !scope) return
    if (!visible) return
    const requestScope = scope
    const path = `/api/stacks/${encodeURIComponent(stackId)}/failover-demo/timeline`
    let legacy = false
    const controller = new AbortController()
    let timer: number | undefined
    let available = true
    async function poll() {
      try {
        const read = (url: string) => managementFetch(url, {
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(8_000)]) })
        const oldPath = vpcId && path + '?' + new URLSearchParams({ vpc_id: vpcId })
        let response = await read(legacy && oldPath ? oldPath : path)
        if (!legacy && response.status === 422 && oldPath) {
          legacy = true
          response = await read(oldPath)
        }
        if (response.status === 404 || (response.status === 422 && !vpcId)) {
          available = false
          if (!controller.signal.aborted) setData({ scope: requestScope, events: [] })
          return
        }
        if (!response.ok) throw new Error('Failover history unavailable')
        const rows: DemoEvent[] = await response.json()
        if (!Array.isArray(rows) || rows.some((row) => !Object.hasOwn(titles, row.kind) || !Number.isFinite(Date.parse(row.observed_at)))) {
          throw new Error('Invalid failover history')
        }
        if (!controller.signal.aborted) setData({ scope: requestScope, events: rows.map((row) =>
          legacy && !row.vpc_id && vpcId ? { ...row, vpc_id: vpcId } : row)
          .filter((row) => !legacy || row.vpc_id === vpcId) })
      } catch {
        if (!controller.signal.aborted) setData((previous) => ({ scope: requestScope, events: previous?.scope === requestScope ? previous.events : [], error: true }))
      } finally {
        if (!controller.signal.aborted && available) timer = window.setTimeout(poll, 5_000)
      }
    }
    void poll()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [visible, scope, stackId, vpcId])
  return data && data.scope === scope ? data : { events: [], loading: Boolean(stackId) }
}
