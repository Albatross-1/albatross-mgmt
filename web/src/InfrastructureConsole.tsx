import { ArrowDown, ArrowDownToLine, ChevronDown, LoaderCircle, Plug, SquareTerminal, Unplug } from 'lucide-react'
import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { formatTime } from './utils/time'
import { consoleLogText } from './utils/consoleLogText'
import './consoleDisclosure.css'

type Connection = 'connecting' | 'ready' | 'reconnecting' | 'closed'
type Tool = 'terraform' | 'ansible' | 'aws'
type ConsoleEntry = { id: number; run_id: string; tool: Tool; at: string } & (
  | { kind: 'log'; stream: 'stdout' | 'stderr'; text: string }
  | { kind: 'run'; status: 'running' | 'succeeded' | 'failed'; exit_code: number | null }
)

const connectionLabels: Record<Connection, string> = {
  connecting: '연결 중',
  ready: '연결됨',
  reconnecting: '다시 연결 중',
  closed: '연결 끊김',
}
const runLabels = { running: '실행 시작', succeeded: '실행 완료', failed: '실행 실패' }
const maxEntries = 600

function parseEntry(kind: ConsoleEntry['kind'], event: MessageEvent<string>): ConsoleEntry | undefined {
  const id = Number(event.lastEventId)
  if (!Number.isSafeInteger(id) || id < 1) return
  try {
    const { run_id, tool, at, stream, text, status, exit_code } = JSON.parse(event.data)
    if (!['terraform', 'ansible', 'aws'].includes(tool) || typeof run_id !== 'string'
      || typeof at !== 'string' || !Number.isFinite(Date.parse(at))) return
    if (kind === 'log' && (stream === 'stdout' || stream === 'stderr') && typeof text === 'string') {
      return { id, kind, run_id, tool, at, stream, text }
    }
    if (kind === 'run' && (status === 'running' || status === 'succeeded' || status === 'failed')
      && (exit_code === null || Number.isInteger(exit_code))) {
      return { id, kind, run_id, tool, at, status, exit_code }
    }
  } catch {
    // A malformed event does not interrupt later output.
  }
}

function ConsoleRows({ entries }: { entries: ConsoleEntry[] }) {
  if (!entries.length) return null
  return <ol className="infrastructure-console-entries">
    {entries.map((entry) => <li key={entry.id} data-error={entry.kind === 'log' ? entry.stream === 'stderr' : entry.status === 'failed'}>
      <time dateTime={entry.at}>{formatTime(Date.parse(entry.at))}</time>
      <span title={entry.tool === 'ansible' ? undefined : entry.run_id}>{entry.tool}</span>
      <span>{entry.kind === 'log' ? consoleLogText(entry) : <strong>{runLabels[entry.status]}
        {entry.exit_code !== null && <> · 종료 코드 {entry.exit_code}</>}</strong>}</span>
    </li>)}
  </ol>
}

export type DestroyConsoleUpdate = { runId: string; outcome: 'no_changes' | 'finished' }

export function InfrastructureConsole({ stackId, active, openRequest = 0, watchDestroyRun, onDestroyUpdate }: {
  stackId: string; active: boolean; openRequest?: number
  watchDestroyRun?: string; onDestroyUpdate?: (update: DestroyConsoleUpdate) => void
}) {
  const panelId = useId()
  const [expanded, setExpanded] = useState(false)
  const [entries, setEntries] = useState<ConsoleEntry[]>([])
  const [connection, setConnection] = useState<Connection>('connecting')
  const [following, setFollowing] = useState(true)
  const [cleared, setCleared] = useState<{ lastEntryId: number; height: number }>()
  const log = useRef<HTMLDivElement>(null)
  const toggle = useRef<HTMLButtonElement>(null)
  const lastId = useRef(0)
  const lastOpenRequest = useRef(0)

  useEffect(() => {
    if (!active || lastOpenRequest.current === openRequest) return
    lastOpenRequest.current = openRequest
    setExpanded(true)
    setFollowing(true)
    const frame = window.requestAnimationFrame(() => toggle.current?.focus())
    return () => window.cancelAnimationFrame(frame)
  }, [active, openRequest])

  useEffect(() => {
    if (!(active && expanded) && !watchDestroyRun) return
    let source: EventSource | undefined
    function close() {
      source?.close()
      source = undefined
    }
    function updateVisibility() {
      if (document.hidden) {
        close()
        return
      }
      if (source) return
      const path = '/api/stacks/' + encodeURIComponent(stackId) + '/console/stream'
      const stream = new EventSource(lastId.current ? `${path}?after=${lastId.current}` : path)
      source = stream
      setConnection('connecting')
      stream.addEventListener('ready', () => {
        if (source === stream) setConnection('ready')
      })
      stream.addEventListener('error', () => {
        if (source === stream) setConnection(stream.readyState === EventSource.CLOSED ? 'closed' : 'reconnecting')
      })
      stream.addEventListener('reset', () => {
        if (source !== stream) return
        lastId.current = 0
        setEntries([])
        setCleared(undefined)
        setFollowing(true)
      })
      for (const kind of ['log', 'run'] as const) {
        stream.addEventListener(kind, (event: MessageEvent<string>) => {
          if (source !== stream) return
          const entry = parseEntry(kind, event)
          if (!entry || lastId.current >= entry.id) return
          lastId.current = entry.id
          setEntries((previous) => [...previous.slice(1 - maxEntries), entry])
        })
      }
    }
    updateVisibility()
    document.addEventListener('visibilitychange', updateVisibility)
    return () => {
      document.removeEventListener('visibilitychange', updateVisibility)
      close()
    }
  }, [active, expanded, stackId, watchDestroyRun])

  useEffect(() => {
    if (!watchDestroyRun || !onDestroyUpdate) return
    const records = entries.filter((entry) => entry.run_id === watchDestroyRun && entry.tool === 'terraform')
    if (records.some((entry) => entry.kind === 'log' && entry.stream === 'stdout' && entry.text === '삭제 대상 없음')) {
      onDestroyUpdate({ runId: watchDestroyRun, outcome: 'no_changes' })
    } else if (records.some((entry) => entry.kind === 'run' && entry.status === 'succeeded')) {
      onDestroyUpdate({ runId: watchDestroyRun, outcome: 'finished' })
    }
  }, [entries, onDestroyUpdate, watchDestroyRun])

  useLayoutEffect(() => {
    if (expanded && following && log.current) log.current.scrollTop = log.current.scrollHeight
  }, [entries, following, cleared, expanded])

  const lastEntry = entries.at(-1)
  const previous = cleared ? entries.filter(({ id }) => id <= cleared.lastEntryId) : []
  const current = cleared ? entries.filter(({ id }) => id > cleared.lastEntryId) : entries

  function clearView() {
    if (!lastEntry || !log.current) return
    setCleared({ lastEntryId: lastEntry.id, height: log.current.offsetHeight })
    setFollowing(true)
  }

  const ConnectionIcon = connection === 'ready' ? Plug : connection === 'closed' ? Unplug : LoaderCircle

  return <section className="card panel infrastructure-console" aria-labelledby="infrastructure-console-title">
    <header className="panel-heading infrastructure-console-heading">
      <h2 id="infrastructure-console-title"><button ref={toggle} className="infrastructure-console-toggle" type="button"
        aria-expanded={expanded} aria-controls={panelId} onClick={() => {
          if (!expanded) setConnection('connecting')
          setExpanded(!expanded)
        }}>
        <SquareTerminal size={16} aria-hidden="true" />인프라 콘솔 로그
        <ChevronDown className="console-disclosure-chevron" size={16} aria-hidden="true" />
      </button></h2>
      {expanded && <span className="subtle infrastructure-console-status">읽기 전용
        <span className="infrastructure-console-connection" data-state={connection} title={connectionLabels[connection]}>
          <ConnectionIcon size={18} aria-hidden="true" />
          <span className="visually-hidden" role="status">{connectionLabels[connection]}</span>
        </span>
      </span>}
    </header>
    <div id={panelId} hidden={!expanded}>
      <div ref={log} className="infrastructure-console-output" style={cleared ? { blockSize: cleared.height } : undefined}
        role="log" aria-label="인프라 실행 출력" aria-live="off" tabIndex={0}
        onScroll={(event) => {
          const { scrollHeight, scrollTop, clientHeight } = event.currentTarget
          setFollowing(scrollHeight - scrollTop - clientHeight < 20)
        }}>
        {cleared ? <>
          <ConsoleRows entries={previous} />
          <div className="infrastructure-console-since-clear">
            {current.length ? <ConsoleRows entries={current} /> : <p>위로 스크롤하면 이전 로그를 볼 수 있습니다.</p>}
          </div>
        </> : current.length ? <ConsoleRows entries={current} /> : <div className="infrastructure-console-empty" role="img" aria-label="실행 출력 대기" title="실행 출력 대기">
          <SquareTerminal size={22} aria-hidden="true" />
        </div>}
      </div>
      <div className="infrastructure-console-footer">
        <span className="subtle">KST</span>
        <div className="inventory-actions">
          <button className="btn btn-outline ops-button infrastructure-console-clear" type="button" disabled={!lastEntry}
            title="이후 로그 보기. 위로 스크롤하면 이전 로그를 볼 수 있습니다." onClick={clearView}>
            <ArrowDownToLine size={14} aria-hidden="true" />비우기
          </button>
          <button className="btn btn-text ops-button infrastructure-console-follow" type="button"
            aria-label="로그 맨 아래로 이동" title="로그 맨 아래로 이동" aria-disabled={following} onClick={() => { if (!following) setFollowing(true) }}>
            <ArrowDown size={17} aria-hidden="true" />
          </button>
        </div>
      </div>
    </div>
  </section>
}
