import { readActivity, type DatabaseActivity } from './databaseActivity.ts'

export type ServiceLogKind = 'web' | 'api' | 'db' | 'proxy' /* 로그 필터에서 사용할 ServiceLogKind 타입을 정의한다 */
export type ServiceLogLine = { id?: string | null; timestamp: string | null; message: string } /* 로그 필터에서 사용할 ServiceLogLine 타입을 정의한다 */
export type ServiceLogSource = { node: string; node_id?: string | null; stream: string; status: 'ok' | 'unavailable'; lines: ServiceLogLine[] } /* 로그 필터에서 사용할 ServiceLogSource 타입을 정의한다 */
export type LogSnapshot = { database?: DatabaseActivity; collected_at: string; sources: ServiceLogSource[] } /* 로그 필터에서 사용할 LogSnapshot 타입을 정의한다 */
export type ServiceLogs = LogSnapshot & { stack_id: string; service: ServiceLogKind } /* 로그 필터에서 사용할 ServiceLogs 타입을 정의한다 */
export type NodeLogStatus = 'observed' | 'preparing' | 'unavailable' | 'permission_denied' | 'not_monitored' /* 로그 필터에서 사용할 NodeLogStatus 타입을 정의한다 */
export type NodeLogs = LogSnapshot & { /* 로그 필터에서 사용할 NodeLogs 타입을 정의한다 */
  stack_id: string; node_id: string; availability_zone: string | null /* 스택 ID 항목에 대응하는 값을 지정한다 */
  source: 'loki'; status: NodeLogStatus; reason: string | null /* 원본 항목에 대응하는 값을 지정한다 */
} /* NodeLogs의 처리 범위를 닫는다 */
export type ServiceLogNode = { database?: boolean; id: string; name?: string | null } /* 로그 필터에서 사용할 ServiceLogNode 타입을 정의한다 */
export type ServiceLogRow = ServiceLogLine & { key: string; position: number; node: string; stream: string } /* 로그 필터에서 사용할 ServiceLogRow 타입을 정의한다 */
export type ServiceLogHistory = { rows: ServiceLogRow[]; snapshotKeys: ReadonlySet<string> } /* 로그 필터에서 사용할 ServiceLogHistory 타입을 정의한다 */

const historyLimit = 2400 /* 로그 필터의 이력 한도를 정한다 */
const nodeLogStatuses: readonly NodeLogStatus[] = ['observed', 'preparing', 'unavailable', 'permission_denied', 'not_monitored'] /* 로그 필터의 nodeLogStatuses을 정한다 */

export function mergeServiceLogHistory(history: ServiceLogHistory, sources: ServiceLogSource[]): ServiceLogHistory { /* 로그 필터에서 서비스 로그 이력을 합친다 */
  const known = new Set(history.snapshotKeys) /* known 항목의 중복을 없앤다 */
  for (const row of history.rows) known.add(row.key) /* 로그 필터에서 행을 하나씩 처리한다 */
  const snapshotKeys = new Set<string>() /* snapshotKeys 항목의 중복을 없앤다 */
  const occurrences = new Map<string, number>() /* occurrences 항목을 키별로 관리한다 */
  const rows = [...history.rows] /* 로그 필터의 조회한 행을 정한다 */
  let position = rows.at(-1)?.position ?? 0 /* at 호출 결과를 position 값으로 사용한다 */
  for (const { node, node_id, stream, lines } of sources) { /* 로그 필터에서 { node, node_id, stream, lines }를 하나씩 처리한다 */
    const source = node_id || node /* 원본 값을 결정할 조건을 비교한다 */
    for (const line of lines) { /* 로그 필터에서 한 줄을 하나씩 처리한다 */
      let key: string /* let을 mergeServiceLogHistory 처리에 사용한다 */
      if (line.id) { /* line.id 조건에 따라 로그 필터 처리를 나눈다 */
        key = JSON.stringify([source, stream, 'id', line.id]) /* stringify 호출 결과를 키 값으로 사용한다 */
      } else { /* 로그 필터에서 앞 조건에 해당하지 않는 경우를 처리한다 */
        const signature = JSON.stringify([source, stream, line.timestamp, line.message]) /* stringify 호출 결과를 서명 값으로 사용한다 */
        const occurrence = (occurrences.get(signature) ?? 0) + 1 /* 로그 필터의 occurrence를 정한다 */
        occurrences.set(signature, occurrence) /* occurrences을 저장한다 */
        key = JSON.stringify([signature, occurrence]) /* stringify 호출 결과를 키 값으로 사용한다 */
      } /* mergeServiceLogHistory의 처리 범위를 닫는다 */
      snapshotKeys.add(key) /* snapshotKeys에 항목을 추가한다 */
      if (known.has(key)) continue /* known.has 조건에 따라 로그 필터 처리를 나눈다 */
      known.add(key) /* known에 항목을 추가한다 */
      rows.push({ ...line, key, position: ++position, node, stream }) /* 조회한 행에 항목을 추가한다 */
    } /* mergeServiceLogHistory의 처리 범위를 닫는다 */
  } /* mergeServiceLogHistory의 처리 범위를 닫는다 */
  return { rows: rows.length === history.rows.length ? history.rows : rows.slice(-historyLimit), snapshotKeys } /* 로그 필터의 조건 충족 여부를 반환한다 */
} /* mergeServiceLogHistory의 처리 범위를 닫는다 */

const probePaths = new Set(['/healthz', '/nginx_status', '/api/v1/utils/health-check', '/api/v1/utils/db-readiness']) /* 응답 검사 경로 목록 항목의 중복을 없앤다 */
// 구 API가 반환하는 일반 따옴표와 Telegraf의 \" 표기를 모두 인식하고 원문은 바꾸지 않는다.
const probeAccessLine = /^(?:message=")?(?:\S+ \S+ \S+ \[[^\]\r\n]+\] |(?:INFO:\s+)?\S+ - )\\?"(?:GET|HEAD) (\S+) HTTP\/\d+(?:\.\d+)?\\?" 2\d{2}(?=\s|$)/

export function withoutSuccessfulHealthChecks(sources: ServiceLogSource[]): ServiceLogSource[] { /* sources을 받아 로그 필터의 withoutSuccessfulHealthChecks 작업을 처리한다 */
  return sources.map((source) => ({ /* map 호출 결과를 반환한다 */
    ...source, /* 로그 필터에서 앞 단계의 결과에 source, 처리를 이어 간다 */
    lines: source.lines.filter(({ message }) => { /* 줄 목록 항목에 대응하는 값을 지정한다 */
      const match = probeAccessLine.exec(message) /* exec 호출 결과를 일치 결과 값으로 사용한다 */
      return !match || !probePaths.has(match[1].split('?')[0].replace(/\/$/, '')) /* 로그 필터의 조건 충족 여부를 반환한다 */
    }), /* withoutSuccessfulHealthChecks의 처리 범위를 닫는다 */
  })) /* withoutSuccessfulHealthChecks의 처리 범위를 닫는다 */
} /* withoutSuccessfulHealthChecks의 처리 범위를 닫는다 */

export function serviceLogExpiry(collectedAt: string) { /* 수집 시각을 받아 로그 필터의 serviceLogExpiry 작업을 처리한다 */
  return Date.parse(collectedAt) + 45_000 /* parse 호출 결과를 반환한다 */
} /* serviceLogExpiry의 처리 범위를 닫는다 */

function isRecord(value: unknown): value is Record<string, unknown> { /* 로그 필터에서 record 조건을 확인한다 */
  return typeof value === 'object' && value !== null && !Array.isArray(value) /* 로그 필터의 조건 충족 여부를 반환한다 */
} /* isRecord의 처리 범위를 닫는다 */

function isLine(value: unknown): value is ServiceLogLine { /* 로그 필터에서 line 조건을 확인한다 */
  return isRecord(value) && (value.id == null || typeof value.id === 'string') /* isRecord 호출 결과를 반환한다 */
    && (value.timestamp === null || typeof value.timestamp === 'string') && typeof value.message === 'string' /* value.timestamp 값이 있는지 확인한다 */
} /* isLine의 처리 범위를 닫는다 */

function isSource(value: unknown, requireLineId = false): value is ServiceLogSource { /* 로그 필터에서 source 조건을 확인한다 */
  return isRecord(value) && typeof value.node === 'string' && (value.node_id == null || typeof value.node_id === 'string') && typeof value.stream === 'string' /* isRecord 호출 결과를 반환한다 */
    && (value.status === 'ok' || value.status === 'unavailable') && Array.isArray(value.lines) /* value.status 조건도 함께 만족해야 한다 */
    && value.lines.every((line) => isLine(line) && (!requireLineId || typeof line.id === 'string' && line.id.length > 0)) /* value.lines.every 조건도 함께 만족해야 한다 */
} /* isSource의 처리 범위를 닫는다 */

export function parseServiceLogs(value: unknown, stackId: string, service: ServiceLogKind): ServiceLogs | undefined { /* 로그 필터에서 서비스 로그를 해석한다 */
  if (!isRecord(value) || value.stack_id !== stackId || value.service !== service || typeof value.collected_at !== 'string' /* 로그 필터 값의 자료형을 검사한다 */
    || !Number.isFinite(Date.parse(value.collected_at)) || !Array.isArray(value.sources) || !value.sources.every((source) => isSource(source))) return /* 앞 조건이 거짓이면 이 조건도 검사한다 */
  return { stack_id: stackId, service, collected_at: value.collected_at, sources: value.sources } /* 로그 필터 처리 결과를 호출부에 반환한다 */
} /* parseServiceLogs의 처리 범위를 닫는다 */

export function parseNodeLogs(value: unknown, stackId: string, nodeId: string, availabilityZone: string | null): NodeLogs | undefined { /* 로그 필터에서 노드 로그를 해석한다 */
  if (!isRecord(value) || value.source !== 'loki' || value.stack_id !== stackId || value.node_id !== nodeId /* 로그 필터의 스택 식별자 조건을 검사한다 */
    || value.availability_zone !== availabilityZone || !nodeLogStatuses.includes(value.status as NodeLogStatus) /* 앞 조건이 거짓이면 이 조건도 검사한다 */
    || (value.reason !== null && typeof value.reason !== 'string') /* 앞 조건이 거짓이면 이 조건도 검사한다 */
    || typeof value.collected_at !== 'string' || !Number.isFinite(Date.parse(value.collected_at)) /* 앞 조건이 거짓이면 이 조건도 검사한다 */
    || !Array.isArray(value.sources) || !value.sources.every((entry) => /* 앞 조건이 거짓이면 이 조건도 검사한다 */
      isSource(entry, true) && entry.node_id === nodeId)) return /* 로그 필터에서 isSource를 호출한다 */
  const database = readActivity(value.database, value.collected_at)
  return { ...(database ? {database} : {}), stack_id: stackId, node_id: nodeId, availability_zone: availabilityZone, source: 'loki', /* 로그 필터 처리 결과를 호출부에 반환한다 */
    status: value.status as NodeLogStatus, reason: value.reason, collected_at: value.collected_at, sources: value.sources } /* 상태 항목에 대응하는 값을 지정한다 */
} /* parseNodeLogs의 처리 범위를 닫는다 */
