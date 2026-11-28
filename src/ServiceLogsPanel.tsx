import { SquareTerminal } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { ResourceMark } from './ArchitectureMap'
import { parseServiceLogs, serviceLogExpiry } from './serviceLogs'
import type { ServiceLogKind, ServiceLogs } from './serviceLogs'
import { formatTime } from './time'

const services = [
  { id: 'web', label: 'NGINX' }, { id: 'api', label: 'FastAPI' },
  { id: 'db', label: 'PostgreSQL' }, { id: 'proxy', label: 'HAProxy' },
] as const

export function ServiceLogsPanel({ stackId, active }: { stackId: string; active: boolean }) {
  const [open, setOpen] = useState(false)
  const [service, setService] = useState<ServiceLogKind>('web')
  const [snapshot, setSnapshot] = useState<ServiceLogs>()
  const [failedScope, setFailedScope] = useState<string>()
  const [staleTimestamp, setStaleTimestamp] = useState<string>()
  const selectionVersion = useRef(0)
  const scope = `${stackId}/${service}`
  const current = snapshot?.stack_id === stackId && snapshot.service === service ? snapshot : undefined
  const collectedAt = current?.collected_at
  const failed = failedScope === scope || Boolean(collectedAt && collectedAt === staleTimestamp)

  useEffect(() => {
    if (!open || !active || !collectedAt) return
    const remaining = serviceLogExpiry(collectedAt) - Date.now()
    if (remaining <= 0) {
      setStaleTimestamp(collectedAt)
      return
    }
    const timer = window.setTimeout(() => setStaleTimestamp(collectedAt), remaining)
    return () => window.clearTimeout(timer)
  }, [active, collectedAt, open])

  useEffect(() => {
    if (!open || !active) return
    const controller = new AbortController()
    const version = selectionVersion.current
    const path = '/api/stacks/' + encodeURIComponent(stackId) + '/service-logs?' + new URLSearchParams({ service })
    let timer: number | undefined
    async function poll() {
      try {
        const response = await fetch(path, { cache: 'no-store', signal: controller.signal })
        if (!response.ok) throw new Error('Service log request failed')
        const result = parseServiceLogs(await response.json(), stackId, service)
        if (!result) throw new Error('Invalid service log response')
        if (!controller.signal.aborted && version === selectionVersion.current) {
          setSnapshot(result)
          setFailedScope(undefined)
        }
      } catch {
        if (!controller.signal.aborted && version === selectionVersion.current) setFailedScope(scope)
      } finally {
        if (!controller.signal.aborted && version === selectionVersion.current) timer = window.setTimeout(poll, 7000)
      }
    }
    void poll()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [active, open, scope, service, stackId])

  return <details className="card panel console-service-logs" onToggle={(event) => {
    if (!event.currentTarget.open) selectionVersion.current++
    setOpen(event.currentTarget.open)
  }}>
    <summary className="panel-heading"><SquareTerminal size={17} aria-hidden="true" />서비스 로그</summary>
    {open && <div className="panel-body console-service-log-body">
      <div className="inventory-actions" role="group" aria-label="서비스 로그 선택">
        {services.map(({ id, label }) => <button key={id} type="button" aria-pressed={service === id}
          className={`btn ${service === id ? 'btn-solid' : 'btn-outline'} ops-button`} onClick={() => {
            if (id === service) return
            selectionVersion.current++
            setSnapshot(undefined)
            setFailedScope(undefined)
            setService(id)
          }}>{label}</button>)}
      </div>
      {!current && !failed && <p role="status"><ResourceMark status={{ label: '서비스 로그 조회 중', tone: 'blue' }} />
        <span className="visually-hidden">서비스 로그 조회 중</span></p>}
      {failed && <p role="status">{current ? '로그 갱신이 끊겼습니다. 마지막으로 확인한 로그를 표시합니다.' : '로그를 불러오지 못했습니다. 자동으로 다시 확인합니다.'}</p>}
      {current && <>
        <p>최근 수집 <time dateTime={current.collected_at}>{formatTime(Date.parse(current.collected_at))} KST</time></p>
        {current.sources.length === 0 && <p>표시할 로그가 없습니다.</p>}
        {current.sources.map(({ node, stream, status, lines }, index) => <section key={`${node}/${stream}/${index}`} className="console-service-log-source">
          <h3>{node} <small>{stream}</small></h3>
          {status === 'unavailable' && <p>이 서버의 로그를 수집하지 못했습니다.</p>}
          {lines.length ? <pre tabIndex={0} aria-label={`${node} ${stream} 로그`}>
            {lines.map(({ timestamp, message }) => timestamp ? `${timestamp} ${message}` : message).join('\n')}
          </pre> : status === 'ok' && <p>최근 로그가 없습니다.</p>}
        </section>)}
      </>}
    </div>}
  </details>
}
