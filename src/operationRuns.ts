const runStatuses = ['running', 'succeeded', 'failed'] as const
const eventStatuses = [...runStatuses, 'skipped'] as const

export type OperationEvent = {
  seq: number
  step: string
  status: typeof eventStatuses[number]
  observed_at: string
  node_id: string | null
  evidence: string | null
}

export type OperationRun = {
  run_id: string
  kind: 'deploy' | 'recovery'
  vpc_id: string
  inventory_set: string
  status: typeof runStatuses[number]
  updated_at: string
  incident_id: string | null
  events: OperationEvent[]
}

export type OperationRunState = {
  runs: OperationRun[]
  checkedAt?: number
  disconnected?: boolean
}

export const operationRunPollInterval = 5_000
export const emptyOperationRunState: OperationRunState = { runs: [] }

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

function isDate(value: unknown): value is string {
  return typeof value === 'string' && Number.isFinite(Date.parse(value))
}

function isNullableString(value: unknown): value is string | null {
  return value === null || typeof value === 'string'
}

function isEvent(value: unknown): value is OperationEvent {
  return isRecord(value) && typeof value.seq === 'number' && Number.isSafeInteger(value.seq) && value.seq >= 0
    && typeof value.step === 'string' && value.step.length > 0
    && eventStatuses.some((status) => status === value.status) && isDate(value.observed_at)
    && isNullableString(value.node_id) && isNullableString(value.evidence)
}

function isRun(value: unknown): value is OperationRun {
  return isRecord(value) && typeof value.run_id === 'string' && /^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i.test(value.run_id)
    && (value.kind === 'deploy' || value.kind === 'recovery') && typeof value.vpc_id === 'string'
    && typeof value.inventory_set === 'string' && value.inventory_set.length > 0
    && runStatuses.some((status) => status === value.status) && isDate(value.updated_at)
    && isNullableString(value.incident_id) && Array.isArray(value.events) && value.events.every(isEvent)
}

async function fetchOperationRuns(vpcId: string, signal: AbortSignal): Promise<OperationRun[]> {
  const query = new URLSearchParams({ vpc_id: vpcId })
  const response = await fetch('/api/operations/runs?' + query, { signal, cache: 'no-store' })
  if (!response.ok) throw new Error('Ansible 실행 기록을 조회하지 못했습니다.')
  const payload: unknown = await response.json()
  if (!isRecord(payload) || !Array.isArray(payload.runs) || !payload.runs.every(isRun)) {
    throw new Error('Ansible 실행 기록 형식을 확인하세요.')
  }
  return payload.runs.filter(({ vpc_id }) => vpc_id === vpcId)
}

export function pollOperationRuns(vpcId: string, onUpdate: (state: OperationRunState) => void) {
  const controller = new AbortController()
  let pending = false
  let state = emptyOperationRunState

  async function load() {
    if (pending) return
    pending = true
    try {
      const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(10_000)])
      state = { runs: await fetchOperationRuns(vpcId, signal), checkedAt: Date.now() }
    } catch {
      state = { ...state, disconnected: true }
    } finally {
      pending = false
    }
    if (!controller.signal.aborted) onUpdate(state)
  }

  void load()
  const timer = setInterval(load, operationRunPollInterval)
  return () => { controller.abort(); clearInterval(timer) }
}

export function currentOperationRuns(runs: readonly OperationRun[]): OperationRun[] {
  const activeSets = new Set(runs.filter(({ status }) => status === 'running').map(({ inventory_set }) => inventory_set))
  const shownSets = new Set<string>()
  return [...runs].sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at) || a.run_id.localeCompare(b.run_id))
    .filter(({ status, inventory_set }) => {
      if (status === 'running') return true
      if (activeSets.has(inventory_set) || shownSets.has(inventory_set)) return false
      shownSets.add(inventory_set)
      return true
    })
}

export function recoveryOperationRuns(runs: readonly OperationRun[], incidentId: string | null, targetId: string): OperationRun[] {
  return runs.filter(({ kind, incident_id, events }) => kind === 'recovery' && incident_id === incidentId
    && events.some(({ node_id }) => node_id === targetId)
    && events.every(({ node_id }) => node_id === null || node_id === targetId))
}

export function latestOperationSteps(events: readonly OperationEvent[]): OperationEvent[] {
  const byStep = new Map<string, OperationEvent>()
  for (const event of events) {
    const previous = byStep.get(event.step)
    if (!previous || previous.seq < event.seq) byStep.set(event.step, event)
  }
  return [...byStep.values()].sort((a, b) => a.seq - b.seq)
}
