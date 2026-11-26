import { useEffect, useState } from 'react'

export type AuditTarget = { id: string; name: string; allow_auditd_repair: boolean }
export type AuditScope = 'auto' | 'linux' | 'nginx' | 'fastapi' | 'postgresql'
export type Catalog = {
  revision: string
  ready: boolean
  targets: AuditTarget[]
  scopes?: { id: AuditScope; label: string; service: string | null }[]
}
export type Verdict = 'pass' | 'fail' | 'unknown'
export type FindingGuide = {
  edition?: number | null
  page?: number | null
  severity?: '상' | '중' | '하' | null
  category: string
  check: string
  remediation: string
  method: 'automatic' | 'manual'
  script?: boolean
}
export type Finding = {
  code: string
  scope: string
  title: string
  status: Verdict
  evidence: string
  cce?: string | null
  remedy?: 'enable_auditd' | null
  guide?: FindingGuide | null
}
export type AuditRun = {
  id: string
  node_id: string
  node_name: string
  revision: string
  audit_scope?: AuditScope
  kind: 'scan' | 'repair'
  state: 'queued' | 'running' | 'succeeded' | 'failed'
  previous_id: string | null
  requested_at: string
  started_at: string | null
  finished_at: string | null
  error: string | null
}
export type AuditDetail = AuditRun & {
  report: { platform: { label: string }; address?: string | null; services: { name: string; unit: string }[]; findings: Finding[] } | null
  previous_findings: Finding[]
}

export const pendingRun = (run: AuditRun) => run.state === 'queued' || run.state === 'running'
export const coversLinux = (run: AuditRun) => !run.audit_scope || run.audit_scope === 'auto' || run.audit_scope === 'linux'

export function auditScopeLabel(catalog?: Catalog, scope: AuditScope = 'auto') {
  return catalog?.scopes?.find(({ id }) => id === scope)?.label ?? (scope === 'auto' ? '운영체제와 발견한 서비스' : scope)
}

async function auditRequest<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`/api/audit${path}`, { cache: 'no-store', ...options })
  const body = await response.json().catch(() => null)
  if (!response.ok || body === null) {
    const detail = body?.detail
    const message = typeof detail === 'string' ? detail : detail?.message
    throw new Error(message ?? '점검 API에 연결하지 못했습니다.')
  }
  return body
}

function post<T>(path: string, body: object = {}) {
  return auditRequest<T>(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
}

export const getCatalog = (signal: AbortSignal) => auditRequest<Catalog>('/catalog', { signal })
export const syncCatalog = () => post<Catalog>('/catalog/sync')
export const startScans = (nodeIds: string[], scope: AuditScope = 'auto') => post<AuditRun[]>('/runs', {
  node_ids: nodeIds, ...(scope === 'auto' ? {} : { audit_scope: scope }),
})
export const getAuditReport = (id: string, signal: AbortSignal) => auditRequest<AuditDetail>(`/runs/${encodeURIComponent(id)}`, { signal })
export const requestRepair = (id: string) => post<AuditRun>(`/runs/${encodeURIComponent(id)}/repair`)
export const requestRecheck = (id: string) => post<AuditRun>(`/runs/${encodeURIComponent(id)}/recheck`)

export function useAuditCatalog(active: boolean) {
  const [state, setState] = useState<{ catalog?: Catalog; error?: string }>({})

  useEffect(() => {
    if (!active) {
      setState({})
      return
    }

    const controller = new AbortController()
    let timer: number | undefined
    async function load() {
      try {
        const catalog = await getCatalog(controller.signal)
        if (!controller.signal.aborted) setState({ catalog })
      } catch (error) {
        if (!controller.signal.aborted) {
          setState({ error: error instanceof Error ? error.message : '점검 설정을 조회하지 못했습니다.' })
        }
      }
      if (!controller.signal.aborted) timer = window.setTimeout(load, 5_000)
    }
    void load()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [active])

  return state
}

export function useAuditHistory() {
  const [state, setState] = useState<{ runs?: AuditRun[]; error?: string }>({})
  const [refresh, setRefresh] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    let timer: number | undefined
    async function load() {
      try {
        const runs = await auditRequest<AuditRun[]>('/runs', { signal: controller.signal })
        if (controller.signal.aborted) return
        setState({ runs })
        if (runs.some(pendingRun)) timer = window.setTimeout(load, 2000)
      } catch (error) {
        if (!controller.signal.aborted) setState((previous) => ({ ...previous, error: String(error instanceof Error ? error.message : error) }))
      }
    }
    void load()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [refresh])
  return { ...state, reload: () => setRefresh((value) => value + 1) }
}
