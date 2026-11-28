import { ArrowDown, LoaderCircle, Plug, SquareTerminal, Unplug } from 'lucide-react'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { formatTime } from './time'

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

export function InfrastructureConsole({ stackId, active }: { stackId: string; active: boolean }) {
  const [entries, setEntries] = useState<ConsoleEntry[]>([])
  const [connection, setConnection] = useState<Connection>('connecting')
  const [following, setFollowing] = useState(true)
  const log = useRef<HTMLDivElement>(null)
  const lastId = useRef(0)

  useEffect(() => {
    let source: EventSource | undefined
    function close() {
      source?.close()
      source = undefined
    }
    function updateVisibility() {
      if (!active || document.hidden) {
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
  }, [active, stackId])

  useLayoutEffect(() => {
    if (following && log.current) log.current.scrollTop = log.current.scrollHeight
  }, [entries, following])

  const ConnectionIcon = connection === 'ready' ? Plug : connection === 'closed' ? Unplug : LoaderCircle

  return <section className="card panel infrastructure-console" aria-labelledby="infrastructure-console-title">
    <header className="panel-heading">
      <h2 id="infrastructure-console-title"><SquareTerminal size={16} aria-hidden="true" />인프라 실행 콘솔</h2>
      <span className="subtle infrastructure-console-status">읽기 전용
        <span className="infrastructure-console-connection" data-state={connection} title={connectionLabels[connection]}>
          <ConnectionIcon size={18} aria-hidden="true" />
          <span className="visually-hidden" role="status">{connectionLabels[connection]}</span>
        </span>
      </span>
    </header>
    <div ref={log} className="infrastructure-console-output" role="log" aria-label="인프라 실행 출력" aria-live="off" tabIndex={0}
      onScroll={(event) => {
        const { scrollHeight, scrollTop, clientHeight } = event.currentTarget
        setFollowing(scrollHeight - scrollTop - clientHeight < 20)
      }}>
      {entries.length ? <ol className="infrastructure-console-entries">
        {entries.map((entry) => <li key={entry.id} data-error={entry.kind === 'log' ? entry.stream === 'stderr' : entry.status === 'failed'}>
          <time dateTime={entry.at}>{formatTime(Date.parse(entry.at))}</time>
          <span title={entry.run_id}>{entry.tool}</span>
          <span>{entry.kind === 'log' ? entry.text : <strong>{runLabels[entry.status]}
            {entry.exit_code !== null && <> · 종료 코드 {entry.exit_code}</>}</strong>}</span>
        </li>)}
      </ol> : <div className="infrastructure-console-empty" role="img" aria-label="실행 출력 대기" title="실행 출력 대기">
        <SquareTerminal size={22} aria-hidden="true" />
      </div>}
    </div>
    <div className="infrastructure-console-footer">
      <span className="subtle">KST</span>
      <button className="btn btn-text ops-button infrastructure-console-follow" type="button"
        aria-label="로그 맨 아래로 이동" title="로그 맨 아래로 이동" aria-disabled={following} onClick={() => { if (!following) setFollowing(true) }}>
        <ArrowDown size={17} aria-hidden="true" />
      </button>
    </div>
  </section>
}
