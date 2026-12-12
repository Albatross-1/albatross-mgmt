import { usePageVisible } from '../../observations/visibility'
import { requestJson } from '../../api/client.ts'
import { Dialog } from '../../components/Dialog'
import { ArrowDownToLine, Maximize2, RefreshCw, X } from 'lucide-react'
import { memo, useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { ResourceMark } from '../../components/visuals'
import { mergeServiceLogHistory, parseNodeLogs, parseServiceLogs, serviceLogExpiry, sourcesForNode, withoutSuccessfulHealthChecks } from './serviceLogs'
import type { LogSnapshot, NodeLogStatus, ServiceLogHistory, ServiceLogKind, ServiceLogNode, ServiceLogRow } from './serviceLogs'
import { formatTime } from '../../utils/time'

const labels: Record<ServiceLogKind, string> = { web: 'NGINX', api: 'FastAPI', db: 'PostgreSQL', proxy: 'HAProxy' }
const lokiMessages = {
  preparing: 'Loki 연결 준비 중',
  unavailable: 'Loki 로그 조회 불가',
  permission_denied: 'Loki 로그 조회 권한이 필요합니다.',
  not_monitored: '로그 수집 대상이 아닙니다.',
}

export function ServiceLogsPanel({ stackId, node, kinds }: { stackId: string; node?: ServiceLogNode; kinds: ServiceLogKind[] }) {
  const [selected, setSelected] = useState<ServiceLogKind>()
  const service = selected && kinds.includes(selected) ? selected : kinds[0]

  return <section className="console-service-logs" aria-label="서비스 로그">
    {!service && <div className="console-service-log-heading">
      <h3>로그</h3>
      <ResourceMark status={{ label: '로그를 연결할 서비스 확인 중', tone: 'blue' }} />
    </div>}
    {kinds.length > 1 && <div className="inventory-actions console-service-log-choices" role="group" aria-label="서비스 로그 선택">
      {kinds.map((kind) => <button key={kind} type="button" aria-pressed={service === kind}
        className={`btn ${service === kind ? 'btn-solid' : 'btn-outline'} ops-button`}
        onClick={() => setSelected(kind)}>{labels[kind]}</button>)}
    </div>}
    {service && <ServiceLogViewer key={JSON.stringify([stackId, node?.id, node?.name, service])} stackId={stackId} node={node} service={service} />}
  </section>
}

export function NodeLogsPanel({ stackId, node, availabilityZone }: { stackId: string; node: ServiceLogNode; availabilityZone: string | null }) {
  return <section className="console-service-logs" aria-label="Loki 로그">
    <ServiceLogViewer key={JSON.stringify([stackId, node.id, availabilityZone])} stackId={stackId} node={node} availabilityZone={availabilityZone} />
  </section>
}

const LogRows = memo(function LogRows({ rows, raw }: { rows: ServiceLogRow[]; raw: boolean }) {
  if (!rows.length) return null
  return <ol className="console-service-log-rows">{rows.map(({ key, position, node, stream, timestamp, message }) =>
    <li key={key} data-log-position={position}>
      {!raw && <small>{node} · {stream}{timestamp ? ` · ${timestamp}` : ''}</small>}
      <span>{message}</span>
    </li>)}</ol>
})

type LogBoundary = { position: number }
type LogView = {
  snapshot?: LogSnapshot
  lokiStatus?: Exclude<NodeLogStatus, 'observed'>
  history: ServiceLogHistory
  failed?: boolean
  boundary?: LogBoundary
}
const emptyLogView: LogView = { history: { rows: [], snapshotKeys: new Set() } }

function LogContent({ label, snapshot, rows, boundary, warning, selectedNode, loki, lokiStatus, includeHealth }: {
  label: string; snapshot?: LogSnapshot; rows: ServiceLogRow[]; boundary?: LogBoundary; warning: boolean; selectedNode: boolean
  loki: boolean; lokiStatus?: Exclude<NodeLogStatus, 'observed'>; includeHealth: boolean
}) {
  const output = useRef<HTMLDivElement>(null)
  const following = useRef(true)
  const past = boundary ? rows.filter(({ position }) => position <= boundary.position) : []
  const latest = boundary ? rows.filter(({ position }) => position > boundary.position) : rows
  const collectedAt = snapshot?.collected_at
  const current = !warning && !lokiStatus
  const hasAvailableSource = Boolean(snapshot?.sources.some(({ status }) => status === 'ok'))
  const allowEmptyNotice = !loki || current
  const loadingLabel = loki ? 'Loki 로그 조회 중' : '서비스 로그 조회 중'
  const hasUnavailableSource = snapshot?.sources.some(({ status }) => status === 'unavailable')
  const recentEmpty = hasUnavailableSource
    ? '조회된 스트림의 최근 30분 로그가 없습니다.'
    : includeHealth ? '최근 30분에 확인된 로그가 없습니다.' : '최근 30분 동안 정상 헬스체크 외에 표시할 로그가 없습니다.'

  useLayoutEffect(() => { following.current = true }, [boundary, includeHealth])
  useLayoutEffect(() => {
    if (following.current && output.current) output.current.scrollTop = output.current.scrollHeight
  }, [rows, boundary, includeHealth])

  return <>
    {!snapshot && current && <p className="subtle" role="status"><ResourceMark status={{ label: loadingLabel, tone: 'blue' }} />
      <span className="visually-hidden">{loadingLabel}</span></p>}
    {lokiStatus && <p className="subtle" role="status">
      {lokiStatus === 'preparing' && <span aria-hidden="true"><ResourceMark status={{ label: lokiMessages.preparing, tone: 'blue' }} /></span>}
      {lokiMessages[lokiStatus]}{rows.length > 0 && ' · 마지막 로그를 표시합니다.'}
    </p>}
    {warning && !lokiStatus && <p role="status">{snapshot ? '로그 갱신이 끊겼습니다. 마지막 로그를 표시합니다.' : '로그를 불러오지 못했습니다. 자동으로 다시 확인합니다.'}</p>}
    {collectedAt && <p className="subtle">{!loki || current ? '최근 수집' : '마지막 수집'} <time dateTime={collectedAt}>{formatTime(Date.parse(collectedAt))} KST</time></p>}
    {snapshot && (snapshot.sources.length === 0 ? allowEmptyNotice && <p className="subtle">
      {loki ? recentEmpty : selectedNode ? '이 노드에서 확인된 로그가 없습니다.' : '표시할 로그가 없습니다.'}
    </p>
      : loki ? hasUnavailableSource && <p className="subtle">일부 로그 스트림을 조회하지 못했습니다.</p>
        : snapshot.sources.filter(({ status }) => status === 'unavailable').map(({ node: sourceNode, stream }, index) =>
          <p className="subtle" key={`${sourceNode}/${stream}/${index}`}>{sourceNode} · {stream} 로그를 수집하지 못했습니다.</p>))}
    {(rows.length > 0 || (loki ? hasAvailableSource && allowEmptyNotice : Boolean(snapshot?.sources.length))) && <div className="console-service-log-output" data-raw={loki || undefined} ref={output}
      role="log" aria-live="off" aria-label={`${label} 로그 출력`} tabIndex={0} onScroll={(event) => {
        const { scrollHeight, scrollTop, clientHeight } = event.currentTarget
        following.current = scrollHeight - scrollTop - clientHeight < 20
      }}>
      <LogRows rows={past} raw={loki} />
      <div className={boundary ? 'console-service-log-since-flush' : undefined}>
        <LogRows rows={latest} raw={loki} />
        {!latest.length && (boundary || allowEmptyNotice) && <p className="console-service-log-empty subtle">
          {boundary ? '새 로그를 기다리는 중입니다. 위로 스크롤하면 이전 로그를 볼 수 있습니다.' : loki ? recentEmpty : '최근 로그가 없습니다.'}
        </p>}
      </div>
    </div>}
  </>
}

type LogViewerProps = { stackId: string } & (
  { node?: ServiceLogNode; service: ServiceLogKind; availabilityZone?: never }
  | { node: ServiceLogNode; service?: never; availabilityZone: string | null }
)

function ServiceLogViewer({ stackId, node, service, availabilityZone }: LogViewerProps) {
  const [includeHealth, setIncludeHealth] = useState(false)
  const [views, setViews] = useState<Partial<Record<'all' | 'withoutHealth', LogView>>>({})
  const [staleTimestamp, setStaleTimestamp] = useState<string>()
  const [refreshing, setRefreshing] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const dialogId = useId()
  const dialog = useRef<HTMLDialogElement>(null)
  const expandButton = useRef<HTMLButtonElement>(null)
  const timer = useRef<number | undefined>(undefined)
  const request = useRef<{ controller: AbortController; refresh: boolean } | undefined>(undefined)
  const nodeId = node?.id
  const nodeName = node?.name
  const loki = !service
  const filter = loki && !includeHealth ? 'withoutHealth' : 'all'
  const { snapshot, lokiStatus, history, failed, boundary } = views[filter] ?? emptyLogView
  const updateView = useCallback((update: (previous: LogView) => LogView) => {
    setViews((previous) => ({ ...previous, [filter]: update(previous[filter] ?? emptyLogView) }))
  }, [filter])

  const load = useCallback(async function load(refresh = false) {
    if (request.current?.refresh || (!refresh && request.current)) return
    window.clearTimeout(timer.current)
    request.current?.controller.abort()
    const controller = new AbortController()
    request.current = { controller, refresh }
    setRefreshing(refresh)
    try {
      const root = '/api/stacks/' + encodeURIComponent(stackId)
      const path = service
        ? root + '/service-logs' + (refresh ? '/refresh?' : '?') + new URLSearchParams({ service })
        : root + '/nodes/' + encodeURIComponent(nodeId ?? '') + '/logs?' + new URLSearchParams({ include_health: String(includeHealth) })
      const signal = service ? controller.signal : AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)])
      const payload = await requestJson<unknown>(path, '로그를 불러오지 못했습니다.',
        { method: service && refresh ? 'POST' : 'GET', signal })
      if (controller.signal.aborted) return
      const result = service ? parseServiceLogs(payload, stackId, service)
        : parseNodeLogs(payload, stackId, nodeId ?? '', availabilityZone ?? null)
      if (!result) throw new Error('Invalid service log response')
      updateView((previous) => {
        if (previous.snapshot && Date.parse(result.collected_at) < Date.parse(previous.snapshot.collected_at)) return previous
        if ('status' in result && result.status !== 'observed') {
          return { ...previous, lokiStatus: result.status, failed: false }
        }
        const nodeSources = service ? sourcesForNode(result.sources, nodeId ? { id: nodeId, name: nodeName } : undefined) : result.sources
        const sources = filter === 'withoutHealth' ? withoutSuccessfulHealthChecks(nodeSources) : nodeSources
        const available = service ? sources : sources.filter(({ status }) => status === 'ok')
        return { ...previous, lokiStatus: undefined, failed: false,
          history: mergeServiceLogHistory(previous.history, available),
          snapshot: { collected_at: result.collected_at, sources } }
      })
    } catch {
      if (!controller.signal.aborted) updateView((previous) => ({ ...previous, lokiStatus: undefined, failed: true }))
    } finally {
      if (request.current?.controller === controller) {
        request.current = undefined
        if (!controller.signal.aborted) {
          if (refresh) setRefreshing(false)
          if (!document.hidden) timer.current = window.setTimeout(load, 5000)
        }
      }
    }
  }, [availabilityZone, filter, includeHealth, nodeId, nodeName, service, stackId, updateView])

  const visible = usePageVisible()
  useEffect(() => () => {
    request.current?.controller.abort()
    request.current = undefined
    window.clearTimeout(timer.current)
  }, [load])
  useEffect(() => {
    if (visible) {
      void load()
    } else {
      window.clearTimeout(timer.current)
      // A user-initiated refresh may be a POST. Pause only scheduled reads.
      if (!request.current?.refresh) {
        request.current?.controller.abort()
        request.current = undefined
      }
    }
  }, [visible, load])

  const collectedAt = snapshot?.collected_at
  useEffect(() => {
    if (!collectedAt) return
    const remaining = serviceLogExpiry(collectedAt) - Date.now()
    if (remaining <= 0) {
      setStaleTimestamp(collectedAt)
      return
    }
    const staleTimer = window.setTimeout(() => setStaleTimestamp(collectedAt), remaining)
    return () => window.clearTimeout(staleTimer)
  }, [collectedAt])

  function flush() {
    const position = history.rows.at(-1)?.position
    if (position !== undefined) updateView((previous) => ({ ...previous, boundary: { position } }))
  }

  function showFullLog() {
    if (!dialog.current || dialog.current.open) return
    dialog.current.showModal()
    setExpanded(true)
  }

  const label = service ? labels[service] : 'Loki'
  const monitored = lokiStatus !== 'not_monitored'
  const content = { label, snapshot: monitored ? snapshot : undefined, rows: monitored ? history.rows : [], boundary,
    selectedNode: Boolean(node), loki, lokiStatus, includeHealth,
    warning: failed || Boolean(collectedAt && collectedAt === staleTimestamp) }
  const actions = <>
    {loki && <label className="form-check form-switch console-log-health-switch">
      <input className="form-check-input" type="checkbox" role="switch" checked={includeHealth} onChange={(event) => {
        request.current?.controller.abort()
        setRefreshing(false)
        setIncludeHealth(event.currentTarget.checked)
      }} />
      <span>헬스체크 포함</span>
    </label>}
    <button type="button" className="btn btn-text ops-button" aria-label={loki ? 'Loki 로그 새로고침' : '서비스 로그 새로고침'} aria-busy={refreshing}
      disabled={refreshing} onClick={() => void load(true)}><RefreshCw size={14} aria-hidden="true" />새로고침</button>
    <button type="button" className="btn btn-outline ops-button" disabled={!content.rows.length}
      title="이후 로그 보기. 위로 스크롤하면 이전 로그를 볼 수 있습니다." onClick={flush}><ArrowDownToLine size={14} aria-hidden="true" />비우기</button>
  </>

  return <>
    <div className="console-service-log-heading">
      <h3>{label} 로그</h3>
      <div className="inventory-actions">
        {actions}
        <button type="button" className="btn btn-outline ops-button" ref={expandButton} aria-controls={dialogId}
          aria-haspopup="dialog" onClick={showFullLog}><Maximize2 size={14} aria-hidden="true" />전체보기</button>
      </div>
    </div>
    <LogContent {...content} />
    <Dialog ref={dialog} id={dialogId} className="console-service-log-dialog" aria-labelledby={dialogId + '-title'}
      onClose={() => { setExpanded(false); expandButton.current?.focus({ preventScroll: true }) }}>
      <header className="console-service-log-dialog-header">
        <div>
          <h2 id={dialogId + '-title'}>{label} 로그 전체보기</h2>
          <p className="subtle"><span>{stackId}</span>{node && <> · <span className="mono">{node.name || node.id}</span></>}</p>
        </div>
        <button className="console-close" type="button" aria-label="로그 전체보기 닫기"
          onClick={() => dialog.current?.close()}><X size={19} aria-hidden="true" /></button>
      </header>
      <div className="console-service-log-dialog-body">
        <div className="inventory-actions">{actions}</div>
        {expanded && <LogContent {...content} />}
      </div>
    </Dialog>
  </>
}
