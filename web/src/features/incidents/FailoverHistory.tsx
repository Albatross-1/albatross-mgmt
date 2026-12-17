import { usePageVisible } from '../../observations/visibility'
import { managementFetch } from '../../api/client.ts'
import { ArrowRight, ArrowRightLeft, Check, Clock3, TriangleAlert } from 'lucide-react'
import { useEffect, useState } from 'react'
import { workloadNames } from './FailoverDemo'
import { titles } from './demoRecords'
import type { DemoEvent } from './demoRecords'
import { formatDateTimeWithSeconds } from '../../utils/time'

export type DemoHistory = { events: DemoEvent[]; error?: boolean; loading?: boolean }

export function DemoObservation({ event, currentVpcId, onSelect }: { event: DemoEvent; currentVpcId?: string | null; onSelect: () => void }) {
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
        <button type="button" className="sr-link" onClick={onSelect}>{titles[kind]}</button><span className="app-environment is-demo">모의 사고</span>
        <span className="availability-event-target">{event.target.name} · {event.target.zone}{alternative && <>
          <ArrowRight size={13} role="img" aria-label="에서" />{alternative.name} · {alternative.zone}
        </>}</span>
      </div>
      <small>{workloadNames[event.workload ?? 'web']} {event.action === 'service' ? '서비스 시연' : 'EC2 시연'}
        {currentVpcId && event.vpc_id && event.vpc_id !== currentVpcId && <> · 이전 VPC <code>{event.vpc_id}</code></>}
        {event.response && <> · HTTP {event.response.http_status}</>}
        {event.db_write && <> · {event.db_write.via.name} 경유 · 임시 쓰기와 롤백</>}
        {event.monitor_zone && <> · {event.monitor_zone}</>}
        {event.message && <> · {event.message}</>}
      </small>
    </div>
    <time className="mono" dateTime={event.observed_at} >{formatDateTimeWithSeconds(at)}</time>
  </li>
}

export function useDemoHistory(stackId?: string, vpcId?: string, revision = 0): DemoHistory {
  const [data, setData] = useState<DemoHistory & { scope: string }>()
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
        if (!Array.isArray(rows) || rows.some((row) =>
          !row?.run_id || !row.target?.id || !['ec2', 'service'].includes(row.action) ||
          !Object.hasOwn(titles, row.kind) || !Number.isFinite(Date.parse(row.observed_at)))) {
          throw new Error('Invalid failover history')
        }
        if (!controller.signal.aborted) setData({ scope: requestScope, events: rows.map((row): DemoEvent =>
          row.manual_start && row.action === 'ec2' && row.kind === 'restore_requested' ? { ...row, kind: 'manual_request' } : row)
          .map((row) => legacy && !row.vpc_id && vpcId ? { ...row, vpc_id: vpcId } : row)
          .filter((row) => !legacy || row.vpc_id === vpcId) })
      } catch {
        if (!controller.signal.aborted) setData((previous) => ({ scope: requestScope, events: previous?.scope === requestScope ? previous.events : [], error: true }))
      } finally {
        if (!controller.signal.aborted && available) timer = window.setTimeout(poll, 5_000)
      }
    }
    void poll()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [visible, scope, stackId, vpcId, revision])
  return data && data.scope === scope ? data : { events: [], loading: Boolean(stackId) }
}
