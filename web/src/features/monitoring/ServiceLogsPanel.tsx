import { DatabaseLogStatus } from './DatabaseLogStatus'
import { databaseRows } from './databaseActivity'
import { usePageVisible } from '../../observations/visibility' /* Loki 로그에 필요한 visibility 모듈을 불러온다 */
import { requestJson } from '../../api/client.ts' /* Loki 로그에 필요한 client.ts 모듈을 불러온다 */
import { Dialog } from '../../components/Dialog' /* Loki 로그에 필요한 Dialog 모듈을 불러온다 */
import { ArrowDownToLine, Maximize2, RefreshCw, X } from 'lucide-react' /* Loki 로그에 쓸 아이콘을 선택한다 */
import { memo, useMemo, useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react' /* Loki 로그에 필요한 React 기능을 불러온다 */
import { ResourceMark } from '../../components/visuals' /* Loki 로그에 필요한 visuals 모듈을 불러온다 */
import { mergeServiceLogHistory, parseNodeLogs, parseServiceLogs, serviceLogExpiry, withoutSuccessfulHealthChecks } from './serviceLogs' /* Loki 로그에 필요한 serviceLogs 모듈을 불러온다 */
import type { LogSnapshot, NodeLogStatus, ServiceLogHistory, ServiceLogNode, ServiceLogRow } from './serviceLogs' /* serviceLogs에서 타입 정보만 가져온다 */
import { formatTime } from '../../utils/time' /* Loki 로그에 필요한 time 모듈을 불러온다 */

const lokiMessages = { /* Loki 로그의 lokiMessages을 정한다 */
  preparing: 'Loki 연결 준비 중', /* preparing 항목에 대응하는 값을 지정한다 */
  unavailable: 'Loki 로그 조회 불가', /* unavailable 항목에 대응하는 값을 지정한다 */
  permission_denied: 'Loki 로그 조회 권한이 필요합니다.', /* permission_denied 항목에 대응하는 값을 지정한다 */
  not_monitored: '로그 수집 대상이 아닙니다.', /* not_monitored 값에 표시할 문구를 연결한다 */
} /* Loki 로그의 처리 범위를 닫는다 */

export function ProxyLogsPanel({ stackId }: { stackId: string }) { /* Loki 로그의 ProxyLogsPanel을 화면에 구성한다 */
  return <section className="console-service-logs" aria-label="서비스 로그">{/* Loki 로그 구역을 배치한다 */}
    <ServiceLogViewer key={stackId} stackId={stackId} service="proxy" />{/* Loki 로그에서 ServiceLogViewer을 렌더링한다 */}
  </section> /* Loki 로그 구역을 닫는다 */
} /* ProxyLogsPanel의 처리 범위를 닫는다 */

export function NodeLogsPanel({ stackId, node, availabilityZone }: { stackId: string; node: ServiceLogNode; availabilityZone: string | null }) { /* Loki 로그의 NodeLogsPanel을 화면에 구성한다 */
  return <section className="console-service-logs" aria-label="Loki 로그">{/* Loki 로그 구역을 배치한다 */}
    <ServiceLogViewer key={JSON.stringify([stackId, node.id, availabilityZone])} stackId={stackId} node={node} availabilityZone={availabilityZone} />{/* Loki 로그에서 ServiceLogViewer을 렌더링한다 */}
  </section> /* Loki 로그 구역을 닫는다 */
} /* NodeLogsPanel의 처리 범위를 닫는다 */

const LogRows = memo(function LogRows({ rows, raw, database }: { rows: ServiceLogRow[]; raw: boolean; database: boolean }) { /* memo 호출 결과를 로그 조회한 행 값으로 사용한다 */
  if (!rows.length) return null /* rows.length 조건에 해당하면 여기서 결과를 반환한다 */
  return <ol className="console-service-log-rows">{rows.map(({ key, position, node, stream, timestamp, message }) => /* Loki 로그 순서 목록을 배치한다 */
    <li key={key} data-log-position={position} className={database ? 'db-log-line' : undefined}
      data-error={database && /^(?:ERROR|FATAL|PANIC)\b/.test(message)}>
      {database && timestamp && Number.isFinite(Date.parse(timestamp)) &&
        <time dateTime={timestamp}>{formatTime(Date.parse(timestamp))}</time>}{/* Loki 로그 목록 항목을 배치한다 */}
      {!raw && <small>{node} · {stream}{timestamp ? ` · ${timestamp}` : ''}</small>}{/* 표시 조건에 맞는 Loki 로그 내용만 렌더링한다 */}
      <span>{message}</span>{/* 메시지를 문구에 표시한다 */}
    </li>)}</ol> /* Loki 로그 목록 항목을 닫는다 */
}) /* Loki 로그의 처리 범위를 닫는다 */

type LogBoundary = { position: number } /* Loki 로그에서 사용할 LogBoundary 타입을 정의한다 */
type LogView = { /* Loki 로그에서 사용할 LogView 타입을 정의한다 */
  snapshot?: LogSnapshot /* 스냅샷 항목에 대응하는 값을 지정한다 */
  lokiStatus?: Exclude<NodeLogStatus, 'observed'> /* Loki 상태 항목에 대응하는 값을 지정한다 */
  history: ServiceLogHistory /* 이력 항목에 대응하는 값을 지정한다 */
  failed?: boolean /* 실패 항목에 대응하는 값을 지정한다 */
  boundary?: LogBoundary /* 경계 항목에 대응하는 값을 지정한다 */
} /* LogView의 처리 범위를 닫는다 */
const emptyLogView: LogView = { history: { rows: [], snapshotKeys: new Set() } } /* 비어 있는 로그 화면 항목의 중복을 없앤다 */

function LogContent({ label, snapshot, rows, boundary, warning, loki, lokiStatus, includeHealth, database }: { /* Loki 로그의 LogContent을 화면에 구성한다 */
  label: string; snapshot?: LogSnapshot; rows: ServiceLogRow[]; boundary?: LogBoundary; warning: boolean /* 라벨 항목에 대응하는 값을 지정한다 */
  database: boolean; loki: boolean; lokiStatus?: Exclude<NodeLogStatus, 'observed'>; includeHealth: boolean /* Loki 항목에 대응하는 값을 지정한다 */
}) { /* LogContent의 처리 단계를 마친다 */
  const output = useRef<HTMLDivElement>(null) /* 렌더링 사이에 출력을 보관할 참조를 만든다 */
  const following = useRef(true) /* 렌더링 사이에 following을 보관할 참조를 만든다 */
  const past = boundary ? rows.filter(({ position }) => position <= boundary.position) : [] /* past 조건에 맞는 항목만 남긴다 */
  const latest = boundary ? rows.filter(({ position }) => position > boundary.position) : rows /* 최근 조건에 맞는 항목만 남긴다 */
  const collectedAt = snapshot?.collected_at /* Loki 로그의 수집 시각을 정한다 */
  const current = !warning && !lokiStatus /* 현재 값을 결정할 조건을 비교한다 */
  const hasAvailableSource = Boolean(snapshot?.sources.some(({ status }) => status === 'ok')) /* hasAvailableSource 조건을 만족하는 항목을 찾는다 */
  const allowEmptyNotice = !loki || current /* 허용 비어 있는 안내 값을 결정할 조건을 비교한다 */
  const loadingLabel = loki ? 'Loki 로그 조회 중' : '서비스 로그 조회 중' /* 조건에 맞춰 로딩 여부 라벨을 선택한다 */
  const hasUnavailableSource = snapshot?.sources.some(({ status }) => status === 'unavailable') /* hasUnavailableSource 조건을 만족하는 항목을 찾는다 */
  const recentEmpty = hasUnavailableSource /* Loki 로그의 recentEmpty를 정한다 */
    ? '조회된 스트림의 최근 30분 로그가 없습니다.' /* Loki 로그 조건이 참일 때 사용할 값을 정한다 */
    : database ? '최근 30분에 표시할 SQL이나 복제 기록이 없습니다.'
    : includeHealth ? '최근 30분에 확인된 로그가 없습니다.' : '최근 30분 동안 정상 헬스체크 외에 표시할 로그가 없습니다.' /* Loki 로그 조건이 거짓일 때 사용할 값을 정한다 */

  useLayoutEffect(() => { following.current = true }, [boundary, includeHealth]) /* Loki 로그 상태와 외부 동작을 동기화한다 */
  useLayoutEffect(() => { /* Loki 로그 상태와 외부 동작을 동기화한다 */
    if (following.current && output.current) output.current.scrollTop = output.current.scrollHeight /* following.current 조건에 따라 Loki 로그 처리를 나눈다 */
  }, [rows, boundary, includeHealth]) /* Loki 로그에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  return <>{/* Loki 로그에 표시할 요소를 반환한다 */}
    {!snapshot && current && <p className="subtle" role="status"><ResourceMark status={{ label: loadingLabel, tone: 'blue' }} />{/* 표시 조건에 맞는 Loki 로그 내용만 렌더링한다 */}
      <span className="visually-hidden">{loadingLabel}</span></p>}{/* 로딩 여부 라벨을 문구에 표시한다 */}
    {lokiStatus && <p className="subtle" role="status">{/* 표시 조건에 맞는 Loki 로그 내용만 렌더링한다 */}
      {lokiStatus === 'preparing' && <span aria-hidden="true"><ResourceMark status={{ label: lokiMessages.preparing, tone: 'blue' }} /></span>}{/* 표시 조건에 맞는 Loki 로그 내용만 렌더링한다 */}
      {lokiMessages[lokiStatus]}{rows.length > 0 && ' · 마지막 로그를 표시합니다.'}{/* 표시 조건에 맞는 Loki 로그 내용만 렌더링한다 */}
    </p>}{/* Loki 로그 문단을 닫는다 */}
    {warning && !lokiStatus && <p role="status">{snapshot ? '로그 갱신이 끊겼습니다. 마지막 로그를 표시합니다.' : '로그를 불러오지 못했습니다. 자동으로 다시 확인합니다.'}</p>}{/* 표시 조건에 맞는 Loki 로그 내용만 렌더링한다 */}
    {database && snapshot && <DatabaseLogStatus sample={current ? snapshot.database : undefined} />}
    {collectedAt && !database && <p className="subtle">{!loki || current ? '최근 수집' : '마지막 수집'} <time dateTime={collectedAt}>{formatTime(Date.parse(collectedAt))} KST</time></p>}{/* 표시 조건에 맞는 Loki 로그 내용만 렌더링한다 */}
    {snapshot && (snapshot.sources.length === 0 ? allowEmptyNotice && <p className="subtle">{/* 표시 조건에 맞는 Loki 로그 내용만 렌더링한다 */}
      {loki ? recentEmpty : '표시할 로그가 없습니다.'}{/* 표시 조건에 맞는 Loki 로그 내용만 렌더링한다 */}
    </p> /* Loki 로그 문단을 닫는다 */
      : loki ? hasUnavailableSource && <p className="subtle">일부 로그 스트림을 조회하지 못했습니다.</p> /* Loki 로그 조건이 거짓일 때 사용할 값을 정한다 */
        : snapshot.sources.filter(({ status }) => status === 'unavailable').map(({ node: sourceNode, stream }, index) => /* Loki 로그 조건이 거짓일 때 사용할 값을 정한다 */
          <p className="subtle" key={`${sourceNode}/${stream}/${index}`}>{sourceNode} · {stream} 로그를 수집하지 못했습니다.</p>))}{/* 원본 노드를 문단에 표시한다 */}
    {(rows.length > 0 || (loki ? hasAvailableSource && allowEmptyNotice : Boolean(snapshot?.sources.length))) && <div className="console-service-log-output" data-raw={loki || undefined} ref={output} /* 표시 조건에 맞는 Loki 로그 내용만 렌더링한다 */
      role="log" aria-live="off" aria-label={`${label} 로그 출력`} tabIndex={0} onScroll={(event) => { /* 역할 값을 결정할 조건을 비교한다 */
        const { scrollHeight, scrollTop, clientHeight } = event.currentTarget /* Loki 로그의 scrollHeight을 정한다 */
        following.current = scrollHeight - scrollTop - clientHeight < 20 /* following.current 값을 결정할 조건을 비교한다 */
      }}>{/* LogContent의 처리 범위를 닫는다 */}
      <LogRows rows={past} raw={loki} database={database} />{/* Loki 로그에서 LogRows을 렌더링한다 */}
      <div className={boundary ? 'console-service-log-since-flush' : undefined}>{/* Loki 로그 영역을 배치한다 */}
        <LogRows rows={latest} raw={loki} database={database} />{/* Loki 로그에서 LogRows을 렌더링한다 */}
        {!latest.length && (boundary || allowEmptyNotice) && <p className="console-service-log-empty subtle">{/* 표시 조건에 맞는 Loki 로그 내용만 렌더링한다 */}
          {boundary ? '새 로그를 기다리는 중입니다. 위로 스크롤하면 이전 로그를 볼 수 있습니다.' : loki ? recentEmpty : '최근 로그가 없습니다.'}{/* 표시 조건에 맞는 Loki 로그 내용만 렌더링한다 */}
        </p>}{/* Loki 로그 문단을 닫는다 */}
      </div>{/* Loki 로그 영역을 닫는다 */}
    </div>}{/* Loki 로그 영역을 닫는다 */}
  </> /* Loki 로그에서 여러 요소를 추가 태그 없이 묶는다 */
} /* LogContent의 처리 범위를 닫는다 */

type LogViewerProps = { stackId: string } & ( /* Loki 로그에서 사용할 LogViewerProps 타입을 정의한다 */
  { node?: never; service: 'proxy'; availabilityZone?: never } /* 표시 조건에 맞는 Loki 로그 내용만 렌더링한다 */
  | { node: ServiceLogNode; service?: never; availabilityZone: string | null } /* 노드를 LogViewerProps 처리에 사용한다 */
) /* LogViewerProps의 인수 구성을 마친다 */

function ServiceLogViewer({ stackId, node, service, availabilityZone }: LogViewerProps) { /* Loki 로그의 ServiceLogViewer을 화면에 구성한다 */
  const [includeHealth, setIncludeHealth] = useState(false) /* includeHealth을 화면 상태로 두고 갱신 함수를 받는다 */
  const [views, setViews] = useState<Partial<Record<'all' | 'withoutHealth', LogView>>>({}) /* views을 화면 상태로 두고 갱신 함수를 받는다 */
  const [staleTimestamp, setStaleTimestamp] = useState<string>() /* 오래된 기록 시각을 화면 상태로 두고 갱신 함수를 받는다 */
  const [refreshing, setRefreshing] = useState(false) /* refreshing을 화면 상태로 두고 갱신 함수를 받는다 */
  const [expanded, setExpanded] = useState(false) /* expanded를 화면 상태로 두고 갱신 함수를 받는다 */
  const dialogId = useId() /* Loki 로그에서 대화상자 ID를 관리할 훅을 호출한다 */
  const dialog = useRef<HTMLDialogElement>(null) /* 렌더링 사이에 대화상자를 보관할 참조를 만든다 */
  const expandButton = useRef<HTMLButtonElement>(null) /* 렌더링 사이에 expandButton을 보관할 참조를 만든다 */
  const timer = useRef<number | undefined>(undefined) /* 렌더링 사이에 타이머를 보관할 참조를 만든다 */
  const request = useRef<{ controller: AbortController; refresh: boolean } | undefined>(undefined) /* 렌더링 사이에 요청을 보관할 참조를 만든다 */
  const nodeId = node?.id /* Loki 로그의 노드 ID를 정한다 */
  const loki = !service /* Loki 로그의 Loki를 정한다 */
  const filter = loki && !includeHealth ? 'withoutHealth' : 'all' /* 필터 값을 결정할 조건을 비교한다 */
  const { snapshot, lokiStatus, history, failed, boundary } = views[filter] ?? emptyLogView /* Loki 로그의 스냅샷을 정한다 */
  const updateView = useCallback((update: (previous: LogView) => LogView) => { /* 갱신 화면 함수의 참조를 의존 값이 바뀔 때까지 유지한다 */
    setViews((previous) => ({ ...previous, [filter]: update(previous[filter] ?? emptyLogView) })) /* Views을 새 상태로 갱신한다 */
  }, [filter]) /* Loki 로그에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  const load = useCallback(async function load(refresh = false) { /* load 함수의 참조를 의존 값이 바뀔 때까지 유지한다 */
    if (request.current?.refresh || (!refresh && request.current)) return /* request.current 조건에 따라 Loki 로그 처리를 나눈다 */
    window.clearTimeout(timer.current) /* 기존 Loki 로그 예약을 취소해 중복 실행을 막는다 */
    request.current?.controller.abort() /* 이전 Loki 로그 요청을 중단한다 */
    const controller = new AbortController() /* Loki 로그 요청을 취소할 제어 객체를 만든다 */
    request.current = { controller, refresh } /* Loki 로그의 request.current을 정한다 */
    setRefreshing(refresh) /* Refreshing을 새 상태로 갱신한다 */
    try { /* Loki 로그 작업 중 발생할 예외를 이 범위에서 처리한다 */
      const root = '/api/stacks/' + encodeURIComponent(stackId) /* 루트를 현재 값에 맞춰 구성한다 */
      const path = service /* Loki 로그의 경로를 정한다 */
        ? root + '/service-logs' + (refresh ? '/refresh?' : '?') + new URLSearchParams({ service }) /* Loki 로그 조건이 참일 때 사용할 값을 정한다 */
        : root + '/nodes/' + encodeURIComponent(nodeId ?? '') + '/logs?' + new URLSearchParams({ include_health: String(includeHealth) }) /* Loki 로그 조건이 거짓일 때 사용할 값을 정한다 */
      const signal = service ? controller.signal : AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]) /* 조건에 맞춰 신호를 선택한다 */
      const payload = await requestJson<unknown>(path, '로그를 불러오지 못했습니다.', /* 비동기 작업을 마친 뒤 전송 데이터를 받는다 */
        { method: service && refresh ? 'POST' : 'GET', signal }) /* 표시 조건에 맞는 Loki 로그 내용만 렌더링한다 */
      if (controller.signal.aborted) return /* 취소된 요청의 응답이 현재 화면을 바꾸지 않도록 확인한다 */
      const result = service ? parseServiceLogs(payload, stackId, service) /* 조건에 맞춰 결과를 선택한다 */
        : parseNodeLogs(payload, stackId, nodeId ?? '', availabilityZone ?? null) /* Loki 로그 조건이 거짓일 때 사용할 값을 정한다 */
      if (!result) throw new Error('Invalid service log response') /* 결과 조건이 성립하지 않는 경우를 처리한다 */
      updateView((previous) => { /* Loki 로그에서 updateView를 호출한다 */
        if (previous.snapshot && Date.parse(result.collected_at) < Date.parse(previous.snapshot.collected_at)) return previous /* previous.snapshot 조건에 해당하면 여기서 결과를 반환한다 */
        if ('status' in result && result.status !== 'observed') { /* Loki 로그 값이 비교 기준과 일치하는지 확인한다 */
          return { ...previous, lokiStatus: result.status, failed: false } /* Loki 로그 처리 결과를 호출부에 반환한다 */
        } /* ServiceLogViewer의 처리 범위를 닫는다 */
        const sources = filter === 'withoutHealth' ? withoutSuccessfulHealthChecks(result.sources) : result.sources /* sources 값을 결정할 조건을 비교한다 */
        const available = service ? sources : sources.filter(({ status }) => status === 'ok') /* 가용 조건에 맞는 항목만 남긴다 */
        return { ...previous, lokiStatus: undefined, failed: false, /* Loki 로그 처리 결과를 호출부에 반환한다 */
          history: mergeServiceLogHistory(previous.history, available), /* 이력 항목에 대응하는 값을 지정한다 */
          snapshot: { database: result.database, collected_at: result.collected_at, sources } } /* 스냅샷 항목에 대응하는 값을 지정한다 */
      }) /* ServiceLogViewer의 처리 범위를 닫는다 */
    } catch { /* Loki 로그에서 처리 중 발생한 오류를 받아 처리한다 */
      if (!controller.signal.aborted) updateView((previous) => ({ ...previous, lokiStatus: undefined, failed: true })) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
    } finally { /* Loki 로그 성공 여부와 관계없이 마무리한다 */
      if (request.current?.controller === controller) { /* request.current 값이 비교 기준과 일치하는지 확인한다 */
        request.current = undefined /* request.current 값이 아직 없음을 나타낸다 */
        if (!controller.signal.aborted) { /* 취소되지 않은 요청만 후속 처리를 진행한다 */
          if (refresh) setRefreshing(false) /* refresh 조건에 따라 Loki 로그 처리를 나눈다 */
          if (!document.hidden) timer.current = window.setTimeout(load, 5000) /* document.hidden 조건이 성립하지 않는 경우를 처리한다 */
        } /* ServiceLogViewer의 처리 범위를 닫는다 */
      } /* ServiceLogViewer의 처리 범위를 닫는다 */
    } /* ServiceLogViewer의 처리 범위를 닫는다 */
  }, [availabilityZone, filter, includeHealth, nodeId, service, stackId, updateView]) /* Loki 로그에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  const visible = usePageVisible() /* Loki 로그에서 표시 여부를 관리할 훅을 호출한다 */
  useEffect(() => () => { /* Loki 로그 상태와 외부 동작을 동기화한다 */
    request.current?.controller.abort() /* 이전 Loki 로그 요청을 중단한다 */
    request.current = undefined /* request.current 값이 아직 없음을 나타낸다 */
    window.clearTimeout(timer.current) /* 기존 Loki 로그 예약을 취소해 중복 실행을 막는다 */
  }, [load]) /* Loki 로그에서 이 값들이 바뀔 때 동작을 다시 계산한다 */
  useEffect(() => { /* Loki 로그 상태와 외부 동작을 동기화한다 */
    if (visible) { /* 표시 여부 조건에 따라 Loki 로그 처리를 나눈다 */
      void load() /* Loki 로그 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
    } else { /* Loki 로그에서 앞 조건에 해당하지 않는 경우를 처리한다 */
      window.clearTimeout(timer.current) /* 기존 Loki 로그 예약을 취소해 중복 실행을 막는다 */
      // A user-initiated refresh may be a POST. Pause only scheduled reads.
      if (!request.current?.refresh) { /* request.current 조건이 성립하지 않는 경우를 처리한다 */
        request.current?.controller.abort() /* 이전 Loki 로그 요청을 중단한다 */
        request.current = undefined /* request.current 값이 아직 없음을 나타낸다 */
      } /* ServiceLogViewer의 처리 범위를 닫는다 */
    } /* ServiceLogViewer의 처리 범위를 닫는다 */
  }, [visible, load]) /* Loki 로그에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  const collectedAt = snapshot?.collected_at /* Loki 로그의 수집 시각을 정한다 */
  useEffect(() => { /* Loki 로그 상태와 외부 동작을 동기화한다 */
    if (!collectedAt) return /* 수집 시각 조건이 성립하지 않는 경우를 처리한다 */
    const remaining = serviceLogExpiry(collectedAt) - Date.now() /* 현재 시점을 remaining 값으로 기록한다 */
    if (remaining <= 0) { /* remaining 조건에 따라 Loki 로그 처리를 나눈다 */
      setStaleTimestamp(collectedAt) /* 오래된 기록 시각을 새 상태로 갱신한다 */
      return /* Loki 로그 처리를 여기서 끝낸다 */
    } /* ServiceLogViewer의 처리 범위를 닫는다 */
    const staleTimer = window.setTimeout(() => setStaleTimestamp(collectedAt), remaining) /* 오래된 타이머 타이머로 다음 처리를 예약한다 */
    return () => window.clearTimeout(staleTimer) /* 기존 Loki 로그 예약을 취소해 중복 실행을 막는다 */
  }, [collectedAt]) /* Loki 로그에서 이 값들이 바뀔 때 동작을 다시 계산한다 */

  function flush() { /* Loki 로그에서 flush 작업을 처리한다 */
    const position = history.rows.at(-1)?.position /* at 호출 결과를 position 값으로 사용한다 */
    if (position !== undefined) updateView((previous) => ({ ...previous, boundary: { position } })) /* position 값이 있는지 확인한다 */
  } /* flush의 처리 범위를 닫는다 */

  function showFullLog() { /* Loki 로그에서 full_log을 보여 준다 */
    if (!dialog.current || dialog.current.open) return /* dialog.current 조건이 성립하지 않는 경우를 처리한다 */
    dialog.current.showModal() /* Loki 로그에서 showModal을 호출한다 */
    setExpanded(true) /* Expanded를 새 상태로 갱신한다 */
  } /* showFullLog의 처리 범위를 닫는다 */

  const label = service ? 'HAProxy' : 'Loki' /* 조건에 맞춰 라벨을 선택한다 */
  const monitored = lokiStatus !== 'not_monitored' /* monitored 값을 결정할 조건을 비교한다 */
  const database = Boolean(node?.database)
  const ordered = useMemo(() => database ? databaseRows(history.rows) : history.rows, [database, history.rows])
  const content = { label, database, snapshot: monitored ? snapshot : undefined, rows: monitored ? ordered : [], boundary, /* 조건에 맞춰 내용을 선택한다 */
    loki, lokiStatus, includeHealth, /* Loki를 관련 항목에 포함한다 */
    warning: failed || Boolean(collectedAt && collectedAt === staleTimestamp) } /* warning 항목에 대응하는 값을 지정한다 */
  const actions = <>{/* Loki 로그의 작업 목록을 정한다 */}
    {loki && <label className="form-check form-switch console-log-health-switch">{/* 표시 조건에 맞는 Loki 로그 내용만 렌더링한다 */}
      <input className="form-check-input" type="checkbox" role="switch" checked={includeHealth} onChange={(event) => { /* Loki 로그 입력란을 배치한다 */
        request.current?.controller.abort() /* 이전 Loki 로그 요청을 중단한다 */
        setRefreshing(false) /* Refreshing을 새 상태로 갱신한다 */
        setIncludeHealth(event.currentTarget.checked) /* IncludeHealth을 새 상태로 갱신한다 */
      }} />{/* ServiceLogViewer의 처리 범위를 닫는다 */}
      <span>{database ? 'Patroni 반복 로그' : '헬스체크 포함'}</span>
    </label>}{/* Loki 로그 입력 안내를 닫는다 */}
    <button type="button" className="btn btn-text ops-button" aria-label={loki ? 'Loki 로그 새로고침' : '서비스 로그 새로고침'} aria-busy={refreshing} /* Loki 로그 작업 버튼을 화면에 배치한다 */
      disabled={refreshing} onClick={() => void load(true)}><RefreshCw size={14} aria-hidden="true" />새로고침</button>{/* Loki 로그에서 조작을 막을 조건을 지정한다 */}
    <button type="button" className="btn btn-outline ops-button" disabled={!content.rows.length} /* Loki 로그 작업 버튼을 화면에 배치한다 */
      title="이후 로그 보기. 위로 스크롤하면 이전 로그를 볼 수 있습니다." onClick={flush}><ArrowDownToLine size={14} aria-hidden="true" />비우기</button>{/* Loki 로그의 제목을 정한다 */}
  </> /* Loki 로그에서 여러 요소를 추가 태그 없이 묶는다 */

  return <>{/* Loki 로그에 표시할 요소를 반환한다 */}
    <div className="console-service-log-heading">{/* Loki 로그 영역을 배치한다 */}
      <h3>{label} 로그</h3>{/* Loki 로그 항목 제목을 배치한다 */}
      <div className="inventory-actions">{/* Loki 로그 영역을 배치한다 */}
        {actions}{/* 작업 목록을 화면에 표시한다 */}
        <button type="button" className="btn btn-outline ops-button" ref={expandButton} aria-controls={dialogId} /* Loki 로그 작업 버튼을 화면에 배치한다 */
          aria-haspopup="dialog" onClick={showFullLog}><Maximize2 size={14} aria-hidden="true" />전체보기</button>{/* Loki 로그에서 접근성 상태를 보조 기기에 전달한다 */}
      </div>{/* Loki 로그 영역을 닫는다 */}
    </div>{/* Loki 로그 영역을 닫는다 */}
    <LogContent {...content} />{/* Loki 로그에서 LogContent을 렌더링한다 */}
    <Dialog ref={dialog} id={dialogId} className="console-service-log-dialog" aria-labelledby={dialogId + '-title'} /* Loki 로그에서 Dialog을 렌더링한다 */
      onClose={() => { setExpanded(false); expandButton.current?.focus({ preventScroll: true }) }}>{/* onClose를 하위 컴포넌트에 전달한다 */}
      <header className="console-service-log-dialog-header">{/* Loki 로그 머리글을 배치한다 */}
        <div>{/* Loki 로그 영역을 배치한다 */}
          <h2 id={dialogId + '-title'}>{label} 로그 전체보기</h2>{/* Loki 로그 구역 제목을 배치한다 */}
          <p className="subtle"><span>{stackId}</span>{node && <> · <span className="mono">{node.name || node.id}</span></>}</p>{/* 스택 ID를 문단에 표시한다 */}
        </div>{/* Loki 로그 영역을 닫는다 */}
        <button className="console-close" type="button" aria-label="로그 전체보기 닫기" /* Loki 로그 작업 버튼을 화면에 배치한다 */
          onClick={() => dialog.current?.close()}><X size={19} aria-hidden="true" /></button>{/* Loki 로그에서 클릭할 때 처리할 작업을 연결한다 */}
      </header>{/* Loki 로그 머리글을 닫는다 */}
      <div className="console-service-log-dialog-body">{/* Loki 로그 영역을 배치한다 */}
        <div className="inventory-actions">{actions}</div>{/* Loki 로그 영역을 배치한다 */}
        {expanded && <LogContent {...content} />}{/* 표시 조건에 맞는 Loki 로그 내용만 렌더링한다 */}
      </div>{/* Loki 로그 영역을 닫는다 */}
    </Dialog>{/* Loki 로그 Dialog을 닫는다 */}
  </> /* Loki 로그에서 여러 요소를 추가 태그 없이 묶는다 */
} /* ServiceLogViewer의 처리 범위를 닫는다 */
