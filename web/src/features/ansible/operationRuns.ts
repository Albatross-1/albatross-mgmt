import { requestJson } from '../../api/client.ts' /* 작업 상태에 필요한 client.ts 모듈을 불러온다 */
const runStatuses = ['running', 'succeeded', 'failed'] as const /* 작업 상태의 runStatuses을 정한다 */
const eventStatuses = [...runStatuses, 'skipped'] as const /* 작업 상태의 eventStatuses을 정한다 */

export type OperationEvent = { /* 작업 상태에서 사용할 OperationEvent 타입을 정의한다 */
  seq: number /* seq 항목에 대응하는 값을 지정한다 */
  step: string /* 단계 항목에 대응하는 값을 지정한다 */
  status: typeof eventStatuses[number] /* 상태 항목에 대응하는 값을 지정한다 */
  observed_at: string /* 관측 시각 항목에 대응하는 값을 지정한다 */
  node_id: string | null /* 노드 ID 항목에 대응하는 값을 지정한다 */
  evidence: string | null /* 판정 근거 항목에 대응하는 값을 지정한다 */
} /* OperationEvent의 처리 범위를 닫는다 */

export type OperationRun = { /* 작업 상태에서 사용할 OperationRun 타입을 정의한다 */
  run_id: string /* 실행 ID 항목에 대응하는 값을 지정한다 */
  kind: 'deploy' | 'recovery' /* 유형 항목에 대응하는 값을 지정한다 */
  vpc_id: string /* VPC ID 항목에 대응하는 값을 지정한다 */
  inventory_set: string /* inventory_set 항목에 대응하는 값을 지정한다 */
  status: typeof runStatuses[number] /* 상태 항목에 대응하는 값을 지정한다 */
  updated_at: string /* 수정 시각 항목에 대응하는 값을 지정한다 */
  incident_id: string | null /* 사고 ID 항목에 대응하는 값을 지정한다 */
  events: OperationEvent[] /* 이벤트 목록 항목에 대응하는 값을 지정한다 */
} /* OperationRun의 처리 범위를 닫는다 */

export type OperationRunState = { /* 작업 상태에서 사용할 OperationRunState 타입을 정의한다 */
  runs: OperationRun[] /* 실행 목록 항목에 대응하는 값을 지정한다 */
  checkedAt?: number /* 확인 시각 항목에 대응하는 값을 지정한다 */
  disconnected?: boolean /* disconnected 항목에 대응하는 값을 지정한다 */
} /* OperationRunState의 처리 범위를 닫는다 */

export const operationRunPollInterval = 5_000 /* 작업 상태의 operationRunPollInterval을 정한다 */
export const emptyOperationRunState: OperationRunState = { runs: [] } /* 작업 상태의 emptyOperationRunState를 정한다 */

function isRecord(value: unknown): value is Record<string, unknown> { /* 작업 상태에서 record 조건을 확인한다 */
  return typeof value === 'object' && value !== null /* 작업 상태의 조건 충족 여부를 반환한다 */
} /* isRecord의 처리 범위를 닫는다 */

function isDate(value: unknown): value is string { /* 작업 상태에서 date 조건을 확인한다 */
  return typeof value === 'string' && Number.isFinite(Date.parse(value)) /* 작업 상태의 조건 충족 여부를 반환한다 */
} /* isDate의 처리 범위를 닫는다 */

function isNullableString(value: unknown): value is string | null { /* 작업 상태에서 nullable_string 조건을 확인한다 */
  return value === null || typeof value === 'string' /* 작업 상태의 조건 충족 여부를 반환한다 */
} /* isNullableString의 처리 범위를 닫는다 */

function isEvent(value: unknown): value is OperationEvent { /* 작업 상태에서 event 조건을 확인한다 */
  return isRecord(value) && typeof value.seq === 'number' && Number.isSafeInteger(value.seq) && value.seq >= 0 /* isRecord 호출 결과를 반환한다 */
    && typeof value.step === 'string' && value.step.length > 0 /* typeof 조건도 함께 만족해야 한다 */
    && eventStatuses.some((status) => status === value.status) && isDate(value.observed_at) /* eventStatuses.some 조건도 함께 만족해야 한다 */
    && isNullableString(value.node_id) && isNullableString(value.evidence) /* isNullableString 조건도 함께 만족해야 한다 */
} /* isEvent의 처리 범위를 닫는다 */

function isRun(value: unknown): value is OperationRun { /* 작업 상태에서 run 조건을 확인한다 */
  return isRecord(value) && typeof value.run_id === 'string' && /^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i.test(value.run_id) /* isRecord 호출 결과를 반환한다 */
    && (value.kind === 'deploy' || value.kind === 'recovery') && typeof value.vpc_id === 'string' /* value.kind 조건도 함께 만족해야 한다 */
    && typeof value.inventory_set === 'string' && value.inventory_set.length > 0 /* typeof 조건도 함께 만족해야 한다 */
    && runStatuses.some((status) => status === value.status) && isDate(value.updated_at) /* runStatuses.some 조건도 함께 만족해야 한다 */
    && isNullableString(value.incident_id) && Array.isArray(value.events) && value.events.every(isEvent) /* isNullableString 조건도 함께 만족해야 한다 */
} /* isRun의 처리 범위를 닫는다 */

async function fetchOperationRuns(vpcId: string, signal: AbortSignal): Promise<OperationRun[]> { /* 작업 상태에서 operation_runs을 조회한다 */
  const query = new URLSearchParams({ vpc_id: vpcId }) /* 작업 상태의 조회를 정한다 */
  const payload = await requestJson<unknown>('/api/operations/runs?' + query, 'Ansible 실행 기록을 조회하지 못했습니다.', { signal }) /* 비동기 작업을 마친 뒤 전송 데이터를 받는다 */
  if (!isRecord(payload) || !Array.isArray(payload.runs) || !payload.runs.every(isRun)) { /* isRecord 조건이 성립하지 않는 경우를 처리한다 */
    throw new Error('Ansible 실행 기록 형식을 확인하세요.') /* 작업 상태 오류를 호출한 곳에 전달한다 */
  } /* fetchOperationRuns의 처리 범위를 닫는다 */
  return payload.runs.filter(({ vpc_id }) => vpc_id === vpcId) /* filter 호출 결과를 반환한다 */
} /* fetchOperationRuns의 처리 범위를 닫는다 */

export function pollOperationRuns(vpcId: string, onUpdate: (state: OperationRunState) => void) { /* 작업 상태에서 operation_runs을 주기적으로 확인한다 */
  const controller = new AbortController() /* 작업 상태 요청을 취소할 제어 객체를 만든다 */
  let pending = false /* 대기 중인을 거짓으로 설정한다 */
  let state = emptyOperationRunState /* 작업 상태의 상태를 정한다 */

  async function load() { /* 작업 상태에서 load 작업을 처리한다 */
    if (pending) return /* 대기 중인 조건에 따라 작업 상태 처리를 나눈다 */
    pending = true /* 대기 중인을 참으로 설정한다 */
    try { /* 작업 상태 작업 중 발생할 예외를 이 범위에서 처리한다 */
      const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(10_000)]) /* any 호출 결과를 신호 값으로 사용한다 */
      state = { runs: await fetchOperationRuns(vpcId, signal), checkedAt: Date.now() } /* 현재 시점을 상태 값으로 기록한다 */
    } catch { /* 작업 상태에서 처리 중 발생한 오류를 받아 처리한다 */
      state = { ...state, disconnected: true } /* 작업 상태의 상태를 정한다 */
    } finally { /* 작업 상태 성공 여부와 관계없이 마무리한다 */
      pending = false /* 대기 중인을 거짓으로 설정한다 */
    } /* load의 처리 범위를 닫는다 */
    if (!controller.signal.aborted) onUpdate(state) /* 취소되지 않은 요청만 후속 처리를 진행한다 */
  } /* load의 처리 범위를 닫는다 */

  void load() /* 작업 상태 작업의 결과를 기다리지 않고 다음 처리를 계속한다 */
  const timer = setInterval(load, operationRunPollInterval) /* setInterval 호출 결과를 타이머 값으로 사용한다 */
  return () => { controller.abort(); clearInterval(timer) } /* 기존 작업 상태 예약을 취소해 중복 실행을 막는다 */
} /* pollOperationRuns의 처리 범위를 닫는다 */

export function currentOperationRuns(runs: readonly OperationRun[]): OperationRun[] { /* 실행 목록을 받아 작업 상태의 currentOperationRuns 작업을 처리한다 */
  const activeSets = new Set(runs.filter(({ status }) => status === 'running').map(({ inventory_set }) => inventory_set)) /* activeSets 항목의 중복을 없앤다 */
  const shownSets = new Set<string>() /* shownSets 항목의 중복을 없앤다 */
  return [...runs].sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at) || a.run_id.localeCompare(b.run_id)) /* 작업 상태 처리 결과를 호출부에 반환한다 */
    .filter(({ status, inventory_set }) => { /* 작업 상태에서 filter을 호출한다 */
      if (status === 'running') return true /* 상태 조건에 해당하면 여기서 결과를 반환한다 */
      if (activeSets.has(inventory_set) || shownSets.has(inventory_set)) return false /* activeSets.has 조건에 해당하면 여기서 결과를 반환한다 */
      shownSets.add(inventory_set) /* shownSets에 항목을 추가한다 */
      return true /* 작업 상태 조건의 판정 결과를 참으로 반환한다 */
    }) /* currentOperationRuns의 처리 범위를 닫는다 */
} /* currentOperationRuns의 처리 범위를 닫는다 */

export function recoveryOperationRuns(runs: readonly OperationRun[], incidentId: string | null, targetId: string): OperationRun[] { /* 실행 목록, 사고 ID를 받아 작업 상태의 recoveryOperationRuns 작업을 처리한다 */
  return runs.filter(({ kind, incident_id, events }) => kind === 'recovery' && incident_id === incidentId /* filter 호출 결과를 반환한다 */
    && events.some(({ node_id }) => node_id === targetId) /* events.some 조건도 함께 만족해야 한다 */
    && events.every(({ node_id }) => node_id === null || node_id === targetId)) /* events.every 값이 있는지 확인한다 */
} /* recoveryOperationRuns의 처리 범위를 닫는다 */

export function latestOperationSteps(events: readonly OperationEvent[]): OperationEvent[] { /* 이벤트 목록을 받아 작업 상태의 latestOperationSteps 작업을 처리한다 */
  const byStep = new Map<string, OperationEvent>() /* byStep 항목을 키별로 관리한다 */
  for (const event of events) { /* 작업 상태에서 이벤트를 하나씩 처리한다 */
    if (event.step === 'scap') continue // 이전 실행에만 있는 단계는 표시하지 않는다.
    const previous = byStep.get(event.step) /* get 호출 결과를 이전 값으로 사용한다 */
    if (!previous || previous.seq < event.seq) byStep.set(event.step, event) /* 이전 조건이 성립하지 않는 경우를 처리한다 */
  } /* latestOperationSteps의 처리 범위를 닫는다 */
  return [...byStep.values()].sort((a, b) => a.seq - b.seq) /* 작업 상태 처리 결과를 호출부에 반환한다 */
} /* latestOperationSteps의 처리 범위를 닫는다 */
