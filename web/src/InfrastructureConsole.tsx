import { ArrowDown, ArrowDownToLine, ChevronDown, LoaderCircle, Plug, SquareTerminal, Unplug } from 'lucide-react' /* 실행 로그에 쓸 아이콘을 선택한다 */
import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react' /* 실행 로그에 필요한 React 기능을 불러온다 */
import { formatTime } from './utils/time' /* 실행 로그에 필요한 time 모듈을 불러온다 */
import { consoleLogText } from './utils/consoleLogText' /* 실행 로그에 필요한 consoleLogText 모듈을 불러온다 */
import './consoleDisclosure.css' /* 실행 로그 화면에 consoleDisclosure.css 스타일을 적용한다 */

type Connection = 'connecting' | 'ready' | 'reconnecting' | 'closed' /* 실행 로그에서 사용할 Connection 타입을 정의한다 */
type Tool = 'terraform' | 'ansible' | 'aws' /* 실행 로그에서 사용할 Tool 타입을 정의한다 */
type ConsoleEntry = { id: number; run_id: string; tool: Tool; at: string } & ( /* 실행 로그에서 사용할 ConsoleEntry 타입을 정의한다 */
  | { kind: 'log'; stream: 'stdout' | 'stderr'; text: string } /* 유형을 ConsoleEntry 처리에 사용한다 */
  | { kind: 'run'; status: 'running' | 'succeeded' | 'failed'; exit_code: number | null } /* 유형을 ConsoleEntry 처리에 사용한다 */
) /* ConsoleEntry의 인수 구성을 마친다 */

const connectionLabels: Record<Connection, string> = { /* 실행 로그의 연결 라벨 목록을 정한다 */
  connecting: '연결 중', /* connecting 값에 표시할 문구를 연결한다 */
  ready: '연결됨', /* 준비 여부 값에 표시할 문구를 연결한다 */
  reconnecting: '다시 연결 중', /* reconnecting 값에 표시할 문구를 연결한다 */
  closed: '연결 끊김', /* closed 값에 표시할 문구를 연결한다 */
} /* 실행 로그의 처리 범위를 닫는다 */
const runLabels = { running: '실행 시작', succeeded: '실행 완료', failed: '실행 실패' } /* 실행 로그의 실행 라벨 목록을 정한다 */
const maxEntries = 600 /* 실행 로그의 maxEntries을 정한다 */

function parseEntry(kind: ConsoleEntry['kind'], event: MessageEvent<string>): ConsoleEntry | undefined { /* 실행 로그에서 항목을 해석한다 */
  const id = Number(event.lastEventId) /* Number 호출 결과를 ID 값으로 사용한다 */
  if (!Number.isSafeInteger(id) || id < 1) return /* Number.isSafeInteger 조건이 성립하지 않는 경우를 처리한다 */
  try { /* 실행 로그 작업 중 발생할 예외를 이 범위에서 처리한다 */
    const { run_id, tool, at, stream, text, status, exit_code } = JSON.parse(event.data) /* parse 호출 결과를 실행 ID 값으로 사용한다 */
    if (!['terraform', 'ansible', 'aws'].includes(tool) || typeof run_id !== 'string' /* 실행 로그 값의 자료형을 검사한다 */
      || typeof at !== 'string' || !Number.isFinite(Date.parse(at))) return /* 앞 조건이 거짓이면 이 조건도 검사한다 */
    if (kind === 'log' && (stream === 'stdout' || stream === 'stderr') && typeof text === 'string') { /* 실행 로그 값의 자료형을 검사한다 */
      return { id, kind, run_id, tool, at, stream, text } /* 실행 로그 처리 결과를 호출부에 반환한다 */
    } /* parseEntry의 처리 범위를 닫는다 */
    if (kind === 'run' && (status === 'running' || status === 'succeeded' || status === 'failed') /* 유형 값이 비교 기준과 일치하는지 확인한다 */
      && (exit_code === null || Number.isInteger(exit_code))) { /* exit_code 값이 있는지 확인한다 */
      return { id, kind, run_id, tool, at, status, exit_code } /* 실행 로그 처리 결과를 호출부에 반환한다 */
    } /* parseEntry의 처리 범위를 닫는다 */
  } catch { /* 실행 로그에서 처리 중 발생한 오류를 받아 처리한다 */
    // A malformed event does not interrupt later output.
  } /* parseEntry의 처리 범위를 닫는다 */
} /* parseEntry의 처리 범위를 닫는다 */

function ConsoleRows({ entries }: { entries: ConsoleEntry[] }) { /* 실행 로그의 ConsoleRows을 화면에 구성한다 */
  if (!entries.length) return null /* entries.length 조건에 해당하면 여기서 결과를 반환한다 */
  return <ol className="infrastructure-console-entries">{/* 실행 로그 순서 목록을 배치한다 */}
    {entries.map((entry) => <li key={entry.id} data-error={entry.kind === 'log' ? entry.stream === 'stderr' : entry.status === 'failed'}>{/* entries을 순서대로 화면에 표시한다 */}
      <time dateTime={entry.at}>{formatTime(Date.parse(entry.at))}</time>{/* 실행 로그 시각을 배치한다 */}
      <span title={entry.tool === 'ansible' ? undefined : entry.run_id}>{entry.tool}</span>{/* entry.tool을 문구에 표시한다 */}
      <span>{entry.kind === 'log' ? consoleLogText(entry) : <strong>{runLabels[entry.status]}{/* entry.kind를 문구에 표시한다 */}
        {entry.exit_code !== null && <> · 종료 코드 {entry.exit_code}</>}</strong>}</span>{/* 표시 조건에 맞는 실행 로그 내용만 렌더링한다 */}
    </li>)}{/* 실행 로그 목록 항목을 닫는다 */}
  </ol> /* 실행 로그 순서 목록을 닫는다 */
} /* ConsoleRows의 처리 범위를 닫는다 */

export type DestroyConsoleUpdate = { runId: string; outcome: 'no_changes' | 'finished' } /* 실행 로그에서 사용할 DestroyConsoleUpdate 타입을 정의한다 */

export function InfrastructureConsole({ stackId, active, openRequest = 0, watchDestroyRun, onDestroyUpdate }: { /* 실행 로그의 InfrastructureConsole를 화면에 구성한다 */
  stackId: string; active: boolean; openRequest?: number /* 스택 ID 항목에 대응하는 값을 지정한다 */
  watchDestroyRun?: string; onDestroyUpdate?: (update: DestroyConsoleUpdate) => void /* watchDestroyRun 항목에 대응하는 값을 지정한다 */
}) { /* InfrastructureConsole의 처리 단계를 마친다 */
  const panelId = useId() /* 실행 로그에서 패널 ID를 관리할 훅을 호출한다 */
  const [expanded, setExpanded] = useState(false) /* expanded를 화면 상태로 두고 갱신 함수를 받는다 */
  const [entries, setEntries] = useState<ConsoleEntry[]>([]) /* entries을 화면 상태로 두고 갱신 함수를 받는다 */
  const [connection, setConnection] = useState<Connection>('connecting') /* 연결을 화면 상태로 두고 갱신 함수를 받는다 */
  const [following, setFollowing] = useState(true) /* following을 화면 상태로 두고 갱신 함수를 받는다 */
  const [cleared, setCleared] = useState<{ lastEntryId: number; height: number }>() /* cleared를 화면 상태로 두고 갱신 함수를 받는다 */
  const log = useRef<HTMLDivElement>(null) /* 렌더링 사이에 로그를 보관할 참조를 만든다 */
  const toggle = useRef<HTMLButtonElement>(null) /* 렌더링 사이에 toggle를 보관할 참조를 만든다 */
  const lastId = useRef(0) /* 렌더링 사이에 마지막 ID를 보관할 참조를 만든다 */
  const lastOpenRequest = useRef(0) /* 렌더링 사이에 마지막 열림 여부 요청을 보관할 참조를 만든다 */

  useEffect(() => { /* 실행 로그 상태와 외부 동작을 동기화한다 */
    if (!active || lastOpenRequest.current === openRequest) return /* 활성 값이 비교 기준과 일치하는지 확인한다 */
    lastOpenRequest.current = openRequest /* 실행 로그의 lastOpenRequest.current을 정한다 */
    setExpanded(true) /* Expanded를 새 상태로 갱신한다 */
    setFollowing(true) /* Following을 새 상태로 갱신한다 */
    const frame = window.requestAnimationFrame(() => toggle.current?.focus()) /* frame 값을 결정할 조건을 비교한다 */
    return () => window.cancelAnimationFrame(frame) /* 실행 로그 의존 값이 바뀌거나 화면을 떠날 때 정리한다 */
  }, [active, openRequest]) /* 실행 로그에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useEffect(() => { /* 실행 로그 상태와 외부 동작을 동기화한다 */
    if (!(active && expanded) && !watchDestroyRun) return /* 활성 조건이 성립하지 않는 경우를 처리한다 */
    let source: EventSource | undefined /* let을 InfrastructureConsole 처리에 사용한다 */
    function close() { /* 실행 로그에서 close 작업을 처리한다 */
      source?.close() /* 원본을 close 처리에 사용한다 */
      source = undefined /* 원본 값이 아직 없음을 나타낸다 */
    } /* close의 처리 범위를 닫는다 */
    function updateVisibility() { /* 실행 로그에서 visibility를 갱신한다 */
      if (document.hidden) { /* document.hidden 조건에 따라 실행 로그 처리를 나눈다 */
        close() /* 실행 로그에서 close를 호출한다 */
        return /* 실행 로그 처리를 여기서 끝낸다 */
      } /* updateVisibility의 처리 범위를 닫는다 */
      if (source) return /* 원본 조건에 따라 실행 로그 처리를 나눈다 */
      const path = '/api/stacks/' + encodeURIComponent(stackId) + '/console/stream' /* 경로를 현재 값에 맞춰 구성한다 */
      const stream = new EventSource(lastId.current ? `${path}?after=${lastId.current}` : path) /* 조건에 맞춰 스트림을 선택한다 */
      source = stream /* 실행 로그의 원본을 정한다 */
      setConnection('connecting') /* 연결을 새 상태로 갱신한다 */
      stream.addEventListener('ready', () => { /* 실행 로그에서 처리할 브라우저 이벤트를 등록한다 */
        if (source === stream) setConnection('ready') /* 원본 값이 비교 기준과 일치하는지 확인한다 */
      }) /* updateVisibility의 처리 범위를 닫는다 */
      stream.addEventListener('error', () => { /* 실행 로그에서 처리할 브라우저 이벤트를 등록한다 */
        if (source === stream) setConnection(stream.readyState === EventSource.CLOSED ? 'closed' : 'reconnecting') /* 원본 값이 비교 기준과 일치하는지 확인한다 */
      }) /* updateVisibility의 처리 범위를 닫는다 */
      stream.addEventListener('reset', () => { /* 실행 로그에서 처리할 브라우저 이벤트를 등록한다 */
        if (source !== stream) return /* 원본 값이 비교 기준과 일치하는지 확인한다 */
        lastId.current = 0 /* 실행 로그의 lastId.current을 정한다 */
        setEntries([]) /* Entries을 새 상태로 갱신한다 */
        setCleared(undefined) /* Cleared를 새 상태로 갱신한다 */
        setFollowing(true) /* Following을 새 상태로 갱신한다 */
      }) /* updateVisibility의 처리 범위를 닫는다 */
      for (const kind of ['log', 'run'] as const) { /* 실행 로그에서 유형을 하나씩 처리한다 */
        stream.addEventListener(kind, (event: MessageEvent<string>) => { /* 실행 로그에서 처리할 브라우저 이벤트를 등록한다 */
          if (source !== stream) return /* 원본 값이 비교 기준과 일치하는지 확인한다 */
          const entry = parseEntry(kind, event) /* parseEntry 호출 결과를 항목 값으로 사용한다 */
          if (!entry || lastId.current >= entry.id) return /* 항목 조건이 성립하지 않는 경우를 처리한다 */
          lastId.current = entry.id /* 실행 로그의 lastId.current을 정한다 */
          setEntries((previous) => [...previous.slice(1 - maxEntries), entry]) /* Entries을 새 상태로 갱신한다 */
        }) /* updateVisibility의 처리 범위를 닫는다 */
      } /* updateVisibility의 처리 범위를 닫는다 */
    } /* updateVisibility의 처리 범위를 닫는다 */
    updateVisibility() /* 실행 로그에서 updateVisibility를 호출한다 */
    document.addEventListener('visibilitychange', updateVisibility) /* 실행 로그에서 처리할 브라우저 이벤트를 등록한다 */
    return () => { /* 실행 로그 의존 값이 바뀌거나 화면을 떠날 때 정리한다 */
      document.removeEventListener('visibilitychange', updateVisibility) /* 더 이상 필요 없는 실행 로그 이벤트 연결을 해제한다 */
      close() /* 실행 로그에서 close를 호출한다 */
    } /* InfrastructureConsole의 처리 범위를 닫는다 */
  }, [active, expanded, stackId, watchDestroyRun]) /* 실행 로그에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useEffect(() => { /* 실행 로그 상태와 외부 동작을 동기화한다 */
    if (!watchDestroyRun || !onDestroyUpdate) return /* watchDestroyRun 조건이 성립하지 않는 경우를 처리한다 */
    const records = entries.filter((entry) => entry.run_id === watchDestroyRun && entry.tool === 'terraform') /* 기록 목록 조건에 맞는 항목만 남긴다 */
    if (records.some((entry) => entry.kind === 'log' && entry.stream === 'stdout' && entry.text === '삭제 대상 없음')) { /* records.some 값이 비교 기준과 일치하는지 확인한다 */
      onDestroyUpdate({ runId: watchDestroyRun, outcome: 'no_changes' }) /* 실행 로그에서 onDestroyUpdate를 호출한다 */
    } else if (records.some((entry) => entry.kind === 'run' && entry.status === 'succeeded')) { /* records.some 값이 비교 기준과 일치하는지 확인한다 */
      onDestroyUpdate({ runId: watchDestroyRun, outcome: 'finished' }) /* 실행 로그에서 onDestroyUpdate를 호출한다 */
    } /* InfrastructureConsole의 처리 범위를 닫는다 */
  }, [entries, onDestroyUpdate, watchDestroyRun]) /* 실행 로그에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  useLayoutEffect(() => { /* 실행 로그 상태와 외부 동작을 동기화한다 */
    if (expanded && following && log.current) log.current.scrollTop = log.current.scrollHeight /* expanded 조건에 따라 실행 로그 처리를 나눈다 */
  }, [entries, following, cleared, expanded]) /* 실행 로그에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  const lastEntry = entries.at(-1) /* at 호출 결과를 마지막 항목 값으로 사용한다 */
  const previous = cleared ? entries.filter(({ id }) => id <= cleared.lastEntryId) : [] /* 이전 조건에 맞는 항목만 남긴다 */
  const current = cleared ? entries.filter(({ id }) => id > cleared.lastEntryId) : entries /* 현재 조건에 맞는 항목만 남긴다 */

  function clearView() { /* 실행 로그에서 화면을 비운다 */
    if (!lastEntry || !log.current) return /* 마지막 항목 조건이 성립하지 않는 경우를 처리한다 */
    setCleared({ lastEntryId: lastEntry.id, height: log.current.offsetHeight }) /* Cleared를 새 상태로 갱신한다 */
    setFollowing(true) /* Following을 새 상태로 갱신한다 */
  } /* clearView의 처리 범위를 닫는다 */

  const ConnectionIcon = connection === 'ready' ? Plug : connection === 'closed' ? Unplug : LoaderCircle /* 연결 아이콘 값을 결정할 조건을 비교한다 */

  return <section className="card panel infrastructure-console" aria-labelledby="infrastructure-console-title">{/* 실행 로그 구역을 배치한다 */}
    <header className="panel-heading infrastructure-console-heading">{/* 실행 로그 머리글을 배치한다 */}
      <h2 id="infrastructure-console-title"><button ref={toggle} className="infrastructure-console-toggle" type="button" /* 실행 로그 구역 제목을 배치한다 */
        aria-expanded={expanded} aria-controls={panelId} onClick={() => { /* 실행 로그에서 접근성 상태를 보조 기기에 전달한다 */
          if (!expanded) setConnection('connecting') /* expanded 조건이 성립하지 않는 경우를 처리한다 */
          setExpanded(!expanded) /* Expanded를 새 상태로 갱신한다 */
        }}>{/* InfrastructureConsole의 처리 범위를 닫는다 */}
        <SquareTerminal size={16} aria-hidden="true" />인프라 콘솔 로그
        <ChevronDown className="console-disclosure-chevron" size={16} aria-hidden="true" />{/* 1행 실행 로그의 장식 요소를 화면 읽기 순서에서 뺀다 · 실행 로그의 장식 요소를 화면 읽기 순서에서 뺀다 */}
      </button></h2>{/* 실행 로그 버튼을 닫는다 */}
      {expanded && <span className="subtle infrastructure-console-status">읽기 전용
        <span className="infrastructure-console-connection" data-state={connection} title={connectionLabels[connection]}>{/* 1행 상태를 실행 로그 본문에 포함한다 · 실행 로그 문구를 배치한다 */}
          <ConnectionIcon size={18} aria-hidden="true" />{/* 실행 로그의 장식 요소를 화면 읽기 순서에서 뺀다 */}
          <span className="visually-hidden" role="status">{connectionLabels[connection]}</span>{/* 실행 로그 문구를 배치한다 */}
        </span>{/* 실행 로그 문구를 닫는다 */}
      </span>}{/* 실행 로그 문구를 닫는다 */}
    </header>{/* 실행 로그 머리글을 닫는다 */}
    <div id={panelId} hidden={!expanded}>{/* 실행 로그 영역을 배치한다 */}
      <div ref={log} className="infrastructure-console-output" style={cleared ? { blockSize: cleared.height } : undefined} /* 실행 로그 영역을 배치한다 */
        role="log" aria-label="인프라 실행 출력" aria-live="off" tabIndex={0} /* 실행 로그의 역할을 정한다 */
        onScroll={(event) => { /* onScroll을 하위 컴포넌트에 전달한다 */
          const { scrollHeight, scrollTop, clientHeight } = event.currentTarget /* 실행 로그의 scrollHeight을 정한다 */
          setFollowing(scrollHeight - scrollTop - clientHeight < 20) /* Following을 새 상태로 갱신한다 */
        }}>{/* InfrastructureConsole의 처리 범위를 닫는다 */}
        {cleared ? <>{/* 표시 조건에 맞는 실행 로그 내용만 렌더링한다 */}
          <ConsoleRows entries={previous} />{/* 실행 로그에서 ConsoleRows을 렌더링한다 */}
          <div className="infrastructure-console-since-clear">{/* 실행 로그 영역을 배치한다 */}
            {current.length ? <ConsoleRows entries={current} /> : <p>위로 스크롤하면 이전 로그를 볼 수 있습니다.</p>}{/* 표시 조건에 맞는 실행 로그 내용만 렌더링한다 */}
          </div>{/* 실행 로그 영역을 닫는다 */}
        </> : current.length ? <ConsoleRows entries={current} /> : <div className="infrastructure-console-empty" role="img" aria-label="실행 출력 대기" title="실행 출력 대기">{/* 실행 로그에서 여러 요소를 추가 태그 없이 묶는다 */}
          <SquareTerminal size={22} aria-hidden="true" />{/* 실행 로그의 장식 요소를 화면 읽기 순서에서 뺀다 */}
        </div>}{/* 실행 로그 영역을 닫는다 */}
      </div>{/* 실행 로그 영역을 닫는다 */}
      <div className="infrastructure-console-footer">{/* 실행 로그 영역을 배치한다 */}
        <span className="subtle">KST</span>{/* 실행 로그 문구를 배치한다 */}
        <div className="inventory-actions">{/* 실행 로그 영역을 배치한다 */}
          <button className="btn btn-outline ops-button infrastructure-console-clear" type="button" disabled={!lastEntry} /* 실행 로그 작업 버튼을 화면에 배치한다 */
            title="이후 로그 보기. 위로 스크롤하면 이전 로그를 볼 수 있습니다." onClick={clearView}>{/* 실행 로그의 제목을 정한다 */}
            <ArrowDownToLine size={14} aria-hidden="true" />비우기
          </button>{/* 1행 실행 로그의 장식 요소를 화면 읽기 순서에서 뺀다 · 실행 로그 버튼을 닫는다 */}
          <button className="btn btn-text ops-button infrastructure-console-follow" type="button" /* 실행 로그 작업 버튼을 화면에 배치한다 */
            aria-label="로그 맨 아래로 이동" title="로그 맨 아래로 이동" aria-disabled={following} onClick={() => { if (!following) setFollowing(true) }}>{/* 실행 로그에서 보조 기기가 읽을 이름을 지정한다 */}
            <ArrowDown size={17} aria-hidden="true" />{/* 실행 로그의 장식 요소를 화면 읽기 순서에서 뺀다 */}
          </button>{/* 실행 로그 버튼을 닫는다 */}
        </div>{/* 실행 로그 영역을 닫는다 */}
      </div>{/* 실행 로그 영역을 닫는다 */}
    </div>{/* 실행 로그 영역을 닫는다 */}
  </section> /* 실행 로그 구역을 닫는다 */
} /* InfrastructureConsole의 처리 범위를 닫는다 */
